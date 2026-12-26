"""Tests for SQLite WAL schema, Alembic migrations, ORM constraints, and triggers (Issue #7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db.session import create_app_engine, create_session_factory, transition_job_status
from app.db.sqlite_queue import claim_next_task, enqueue_task, finish_task
from app.models import (
    AppSetting,
    CandidateProfile,
    Company,
    CompanyBoard,
    CompanyBriefing,
    Job,
    JobEvaluation,
    JobSource,
    JobStatusHistory,
    RunJob,
    SearchRun,
    TaskEvent,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]

EXPECTED_TABLES = {
    "alembic_version",
    "app_settings",
    "candidate_profiles",
    "companies",
    "company_boards",
    "company_briefings",
    "import_tasks",
    "job_evaluations",
    "job_sources",
    "job_status_history",
    "jobs",
    "run_jobs",
    "run_source_logs",
    "search_query_history",
    "search_runs",
    "task_events",
}

EXPECTED_INDEXES = {
    "uq_companies_slug_no_domain",
    "idx_company_briefings_active",
    "idx_import_tasks_queue",
    "idx_search_runs_queue",
    "idx_task_events_stream",
    "idx_jobs_dedup",
    "idx_jobs_active_status",
    "idx_job_sources_job_id",
    "idx_job_status_history_job_id",
}


def _make_alembic_config(db_path: Path) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def _migrate_head(db_path: Path) -> Config:
    cfg = _make_alembic_config(db_path)
    command.upgrade(cfg, "head")
    return cfg


@pytest.mark.asyncio
async def test_alembic_round_trip_and_pragmas(tmp_path: Path) -> None:
    db_path = tmp_path / "roundtrip.db"
    cfg = _migrate_head(db_path)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    engine = create_app_engine(db_path)
    try:
        async with engine.begin() as conn:
            journal_mode = (await conn.execute(text("PRAGMA journal_mode"))).scalar_one()
            foreign_keys = (await conn.execute(text("PRAGMA foreign_keys"))).scalar_one()
            busy_timeout = (await conn.execute(text("PRAGMA busy_timeout"))).scalar_one()

            tables = {
                row[0]
                for row in (
                    await conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    )
                ).fetchall()
            }
            indexes = {
                row[0]
                for row in (
                    await conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='index'")
                    )
                ).fetchall()
            }

        assert journal_mode.lower() == "wal"
        assert foreign_keys == 1
        assert busy_timeout == 5000
        assert EXPECTED_TABLES.issubset(tables)
        assert EXPECTED_INDEXES.issubset(indexes)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_company_partial_unique_index_and_domain_uniqueness(tmp_path: Path) -> None:
    db_path = tmp_path / "companies.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            session.add(Company(slug="acme", name="Acme One", canonical_domain=None))
            await session.commit()

        # Duplicate slug with canonical_domain=None must fail
        async with session_factory() as session:
            session.add(Company(slug="acme", name="Acme Two", canonical_domain=None))
            with pytest.raises(IntegrityError):
                await session.commit()

        # Same slug with distinct non-null canonical_domain values must succeed
        async with session_factory() as session:
            session.add_all(
                [
                    Company(slug="acme", name="Acme US", canonical_domain="acme.com"),
                    Company(slug="acme", name="Acme BR", canonical_domain="acme.com.br"),
                ]
            )
            await session.commit()

        # Duplicate canonical_domain must fail
        async with session_factory() as session:
            session.add(Company(slug="acme-dup", name="Acme Dup", canonical_domain="acme.com"))
            with pytest.raises(IntegrityError):
                await session.commit()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_uniqueness_constraints_across_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "constraints.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            company = Company(slug="corp", name="Corp", canonical_domain="corp.io")
            profile = CandidateProfile(name="Dev", preferred_currency="BRL")
            session.add_all([company, profile])
            await session.flush()

            board = CompanyBoard(
                company_id=company.id,
                ats_type="greenhouse",
                ats_token="corp",
                board_url="https://boards.greenhouse.io/corp",
            )
            job = Job(
                company_id=company.id,
                dedup_fingerprint="fp-1",
                title="SRE",
            )
            run = SearchRun(
                profile_id=profile.id,
                profile_version=1,
                trigger_type="manual",
            )
            session.add_all([board, job, run])
            await session.flush()

            session.add(
                JobSource(job_id=job.id, source_id="greenhouse", external_id="ext-1")
            )
            session.add(
                JobEvaluation(
                    job_id=job.id,
                    profile_id=profile.id,
                    profile_version=1,
                    prompt_version="v1",
                    model_used="gemini-2.5-flash",
                    fit_score=85,
                    recommendation="strong_apply",
                )
            )
            session.add(
                RunJob(run_id=run.id, job_id=job.id, source_id="greenhouse", outcome="new")
            )
            await session.commit()

            company_id = company.id
            job_id = job.id
            profile_id = profile.id
            run_id = run.id

        # Duplicate CompanyBoard (ats_type, ats_token)
        async with session_factory() as session:
            session.add(
                CompanyBoard(
                    company_id=company_id,
                    ats_type="greenhouse",
                    ats_token="corp",
                    board_url="https://boards.greenhouse.io/corp",
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()

        # Duplicate JobSource (source_id, external_id)
        async with session_factory() as session:
            session.add(
                JobSource(job_id=job_id, source_id="greenhouse", external_id="ext-1")
            )
            with pytest.raises(IntegrityError):
                await session.commit()

        # Duplicate JobEvaluation (job_id, profile_version, prompt_version, model_used)
        async with session_factory() as session:
            session.add(
                JobEvaluation(
                    job_id=job_id,
                    profile_id=profile_id,
                    profile_version=1,
                    prompt_version="v1",
                    model_used="gemini-2.5-flash",
                    fit_score=90,
                    recommendation="strong_apply",
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()

        # Duplicate RunJob composite PK (run_id, job_id, source_id)
        async with session_factory() as session:
            session.add(
                RunJob(run_id=run_id, job_id=job_id, source_id="greenhouse", outcome="dup")
            )
            with pytest.raises(IntegrityError):
                await session.commit()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_job_initial_status_history_and_transition(tmp_path: Path) -> None:
    db_path = tmp_path / "status_history.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            company = Company(slug="tiamat", name="Tiamat", canonical_domain="tiamat.dev")
            session.add(company)
            await session.flush()

            job = Job(
                company_id=company.id,
                dedup_fingerprint="fp-sre",
                title="Infra Engineer",
            )
            session.add(job)
            await session.commit()
            job_id = job.id

        async with session_factory() as session:
            history_rows = (
                await session.scalars(
                    select(JobStatusHistory)
                    .where(JobStatusHistory.job_id == job_id)
                    .order_by(JobStatusHistory.changed_at.asc())
                )
            ).all()
            assert len(history_rows) == 1
            assert history_rows[0].from_status is None
            assert history_rows[0].to_status == "new"

            job = await session.get(Job, job_id)
            assert job is not None

            with pytest.raises(ValueError, match="Invalid job status"):
                await transition_job_status(session, job, "invalid_state")

            await transition_job_status(session, job, "reviewing", note="Triaged")
            await transition_job_status(session, job, "applied", note="Sent CV")
            await session.commit()

        async with session_factory() as session:
            job = await session.get(Job, job_id)
            assert job is not None
            assert job.user_status == "applied"

            history_rows = (
                await session.scalars(
                    select(JobStatusHistory)
                    .where(JobStatusHistory.job_id == job_id)
                    .order_by(JobStatusHistory.changed_at.asc())
                )
            ).all()
            assert [(r.from_status, r.to_status, r.note) for r in history_rows] == [
                (None, "new", None),
                ("new", "reviewing", "Triaged"),
                ("reviewing", "applied", "Sent CV"),
            ]

            # DB CheckConstraint rejects invalid user_status directly
            with pytest.raises(IntegrityError):
                await session.execute(
                    text("UPDATE jobs SET user_status = 'bogus' WHERE id = :id"),
                    {"id": job_id},
                )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_foreign_keys_cascades_and_app_settings(tmp_path: Path) -> None:
    db_path = tmp_path / "fk_settings.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    try:
        # Invalid FK raises IntegrityError
        async with session_factory() as session:
            session.add(
                Job(
                    company_id="00000000-0000-0000-0000-000000000000",
                    dedup_fingerprint="fp-missing",
                    title="Ghost Job",
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()

        # AppSetting CRUD
        async with session_factory() as session:
            session.add(
                AppSetting(
                    key="tier2_opt_in",
                    value_json={"enabled": True, "tos_version": "2026-12"},
                )
            )
            await session.commit()

        async with session_factory() as session:
            setting = await session.get(AppSetting, "tier2_opt_in")
            assert setting is not None
            assert setting.value_json == {"enabled": True, "tos_version": "2026-12"}

        # Board deletion sets jobs.company_board_id = NULL; Company deletion cascades
        async with session_factory() as session:
            company = Company(slug="beta", name="Beta", canonical_domain="beta.io")
            session.add(company)
            await session.flush()

            board = CompanyBoard(
                company_id=company.id,
                ats_type="lever",
                ats_token="beta",
                board_url="https://jobs.lever.co/beta",
            )
            session.add(board)
            await session.flush()

            job = Job(
                company_id=company.id,
                company_board_id=board.id,
                dedup_fingerprint="fp-beta",
                title="Platform Engineer",
            )
            briefing = CompanyBriefing(
                company_id=company.id,
                briefing_status="verified",
                model_used="gemini-2.5-pro",
                prompt_version="v1",
                expires_at=datetime.now(UTC) + timedelta(days=14),
            )
            session.add_all([job, briefing])
            await session.commit()

            company_id = company.id
            board_id = board.id
            job_id = job.id

        async with session_factory() as session:
            board = await session.get(CompanyBoard, board_id)
            assert board is not None
            await session.delete(board)
            await session.commit()

        async with session_factory() as session:
            job = await session.get(Job, job_id)
            assert job is not None
            assert job.company_board_id is None

            company = await session.get(Company, company_id)
            assert company is not None
            await session.delete(company)
            await session.commit()

        async with session_factory() as session:
            assert await session.get(Job, job_id) is None
            briefings = (
                await session.scalars(
                    select(CompanyBriefing).where(CompanyBriefing.company_id == company_id)
                )
            ).all()
            assert briefings == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_sqlite_queue_compatible_with_alembic_schema(tmp_path: Path) -> None:
    db_path = tmp_path / "queue_compat.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    try:
        await enqueue_task(engine, "task-001", input_type="url")
        claimed = await claim_next_task(engine, "worker-a")
        assert claimed is not None
        assert claimed.id == "task-001"
        assert claimed.status == "running"
        assert claimed.attempts == 1

        finished = await finish_task(engine, "task-001", "worker-a", status="completed")
        assert finished is True

        async with session_factory() as session:
            evt = TaskEvent(
                stream_type="import_task",
                stream_id="task-001",
                event_type="stream_closed",
                payload_json={"status": "completed"},
            )
            session.add(evt)
            await session.commit()
            assert evt.id is not None
    finally:
        await engine.dispose()
