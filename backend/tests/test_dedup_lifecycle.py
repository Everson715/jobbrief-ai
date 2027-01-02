"""Integration tests for 2-level deduplication (run_jobs) and job lifecycle (Issue #24)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.collectors.base import CollectedJob, CollectionResult
from app.db.session import create_app_engine, create_session_factory
from app.models import (
    CandidateProfile,
    Company,
    CompanyBoard,
    Job,
    JobSource,
    RunJob,
    RunSourceLog,
    SearchRun,
)
from app.services.normalizer import (
    JobNormalizerService,
    ingest_collected_job,
    ingest_collection_result,
    trigram_jaccard,
)


def _migrate_head(db_path: Path) -> None:
    alembic_cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")


def _make_collected(
    *,
    source_id: str,
    external_id: str,
    title: str,
    company_name: str = "Acme Cloud",
    company_domain: str | None = "acme.dev",
    company_board_id: str | None = None,
    location_raw: str | None = "Remote",
    remote_type: str = "remote",
    salary_raw: str | None = None,
    salary_min: float | None = None,
    salary_max: float | None = None,
    salary_currency: str | None = None,
) -> CollectedJob:
    return CollectedJob(
        source_id=source_id,
        external_id=external_id,
        title=title,
        company_name=company_name,
        company_domain=company_domain,
        company_board_id=company_board_id,
        location_raw=location_raw,
        remote_type=remote_type,  # type: ignore[arg-type]
        salary_raw=salary_raw,
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=salary_currency,
        description_md=f"Role: {title}",
        canonical_url=f"https://example.com/{source_id}/{external_id}",
        source_url=f"https://example.com/{source_id}/{external_id}",
    )


def test_trigram_jaccard_similarity_thresholds() -> None:
    similar = trigram_jaccard(
        "Senior Backend Engineer (Python)",
        "Senior Backend Engineer - Python",
    )
    distinct = trigram_jaccard(
        "Senior Backend Engineer (Python)",
        "Staff Product Designer",
    )
    assert similar >= 0.85
    assert distinct < 0.50


@pytest.mark.asyncio
async def test_level1_and_level2_cross_source_dedup_with_run_jobs(tmp_path: Path) -> None:
    db_path = tmp_path / "dedup.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    t0 = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)

    try:
        async with session_factory() as session:
            profile = CandidateProfile(
                version=1,
                name="Dev",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            session.add(profile)
            await session.flush()

            run1 = SearchRun(profile_id=profile.id, profile_version=1, status="running")
            run2 = SearchRun(profile_id=profile.id, profile_version=1, status="running")
            session.add_all([run1, run2])
            await session.flush()

            # 1. New Greenhouse job in run1
            gh_job = _make_collected(
                source_id="greenhouse",
                external_id="gh-101",
                title="Senior Backend Engineer (Python)",
            )
            out1 = await ingest_collected_job(session, gh_job, run_id=run1.id, now=t0)
            assert out1.outcome == "new"
            assert out1.dedup_level == "none"

            # 2. Same Greenhouse job in run2 -> Level 1 source_exact
            out2 = await ingest_collected_job(
                session, gh_job, run_id=run2.id, now=t0 + timedelta(hours=1)
            )
            assert out2.job_id == out1.job_id
            assert out2.outcome == "duplicate"
            assert out2.dedup_level == "source_exact"

            # 3. Near-identical title from Lever in run2 -> Level 2 trigram_jaccard
            lever_dup = _make_collected(
                source_id="lever",
                external_id="lv-999",
                title="Senior Backend Engineer - Python",
                location_raw="Remote - US",
                salary_raw="USD 160000-190000",
                salary_min=160000.0,
                salary_max=190000.0,
                salary_currency="USD",
            )
            out3 = await ingest_collected_job(
                session, lever_dup, run_id=run2.id, now=t0 + timedelta(hours=2)
            )
            assert out3.job_id == out1.job_id
            assert out3.outcome == "duplicate"
            assert out3.dedup_level == "trigram_jaccard"

            # 4. Different role at same company -> new job
            other_job = _make_collected(
                source_id="lever",
                external_id="lv-1000",
                title="Staff Product Designer",
            )
            out4 = await ingest_collected_job(
                session, other_job, run_id=run2.id, now=t0 + timedelta(hours=2)
            )
            assert out4.job_id != out1.job_id
            assert out4.outcome == "new"

            # 5. Same title but explicit conflicting remote_type -> NOT merged
            onsite_job = _make_collected(
                source_id="ashby",
                external_id="ab-500",
                title="Senior Backend Engineer (Python)",
                location_raw="New York, NY",
                remote_type="onsite",
            )
            out5 = await ingest_collected_job(
                session, onsite_job, run_id=run2.id, now=t0 + timedelta(hours=2)
            )
            assert out5.job_id not in {out1.job_id, out4.job_id}
            assert out5.outcome == "new"

            await session.commit()

            jobs = (await session.scalars(select(Job))).all()
            sources = (await session.scalars(select(JobSource))).all()
            run2_jobs = (
                await session.scalars(select(RunJob).where(RunJob.run_id == run2.id))
            ).all()

            assert len(jobs) == 3
            assert len(sources) == 4  # gh-101, lv-999 -> job1; lv-1000 -> job2; ab-500 -> job3
            job1 = await session.scalar(select(Job).where(Job.id == out1.job_id))
            assert job1 is not None
            assert job1.salary_currency == "USD"
            assert job1.salary_min == 160000.0
            job1_sources = (
                await session.scalars(select(JobSource).where(JobSource.job_id == out1.job_id))
            ).all()
            assert len(job1_sources) == 2

            outcomes_by_source = {(rj.source_id, rj.job_id): rj.outcome for rj in run2_jobs}
            assert outcomes_by_source[("greenhouse", out1.job_id)] == "duplicate"
            assert outcomes_by_source[("lever", out1.job_id)] == "duplicate"
            assert outcomes_by_source[("lever", out4.job_id)] == "new"
            assert outcomes_by_source[("ashby", out5.job_id)] == "new"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_board_lifecycle_missed_runs_only_on_success_and_reactivation(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "lifecycle.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    t0 = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)

    try:
        async with session_factory() as session:
            profile = CandidateProfile(
                version=1,
                name="Dev",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            company = Company(canonical_domain="acme.dev", slug="acme", name="Acme Cloud")
            session.add_all([profile, company])
            await session.flush()

            board = CompanyBoard(
                company_id=company.id,
                ats_type="greenhouse",
                ats_token="acmecloud",
                board_url="https://boards.greenhouse.io/acmecloud",
                is_active=True,
            )
            session.add(board)
            await session.flush()

            runs = [
                SearchRun(profile_id=profile.id, profile_version=1, status="running")
                for _ in range(6)
            ]
            session.add_all(runs)
            await session.flush()

            job_a = _make_collected(
                source_id="greenhouse",
                external_id="A",
                title="Backend Engineer",
                company_board_id=board.id,
            )
            job_b = _make_collected(
                source_id="greenhouse",
                external_id="B",
                title="Data Engineer",
                company_board_id=board.id,
            )

            service = JobNormalizerService(max_missed_runs=2)

            # Run 1 (success): both A and B present
            s1 = await service.ingest_result(
                session,
                CollectionResult(
                    source_id="greenhouse",
                    ats_token="acmecloud",
                    company_board_id=board.id,
                    status="success",
                    jobs=[job_a, job_b],
                    raw_count=2,
                ),
                run_id=runs[0].id,
                now=t0,
            )
            assert s1.new_count == 2
            assert s1.expired_count == 0

            # Run 2 (error) & Run 3 (rate_limited): must NOT increment missed_runs_count
            s2 = await service.ingest_result(
                session,
                CollectionResult(
                    source_id="greenhouse",
                    ats_token="acmecloud",
                    company_board_id=board.id,
                    status="error",
                    error_message="HTTP 500",
                ),
                run_id=runs[1].id,
                now=t0 + timedelta(hours=1),
            )
            s3 = await service.ingest_result(
                session,
                CollectionResult(
                    source_id="greenhouse",
                    ats_token="acmecloud",
                    company_board_id=board.id,
                    status="rate_limited",
                    http_status=429,
                    error_message="HTTP 429",
                ),
                run_id=runs[2].id,
                now=t0 + timedelta(hours=2),
            )
            assert s2.expired_count == 0
            assert s3.expired_count == 0

            db_b = await session.scalar(
                select(Job).where(Job.id == s1.seen_job_ids[1])
            )
            assert db_b is not None
            assert db_b.missed_runs_count == 0
            assert db_b.is_active is True

            # Run 4 (success): only A seen -> B missed_runs_count = 1 (still active)
            s4 = await service.ingest_result(
                session,
                CollectionResult(
                    source_id="greenhouse",
                    ats_token="acmecloud",
                    company_board_id=board.id,
                    status="success",
                    jobs=[job_a],
                    raw_count=1,
                ),
                run_id=runs[3].id,
                now=t0 + timedelta(hours=3),
            )
            assert s4.duplicate_count == 1
            assert s4.expired_count == 0
            await session.refresh(db_b)
            assert db_b.missed_runs_count == 1
            assert db_b.is_active is True
            assert db_b.closed_at is None

            # Run 5 (success): only A seen -> B missed_runs_count = 2 -> closed!
            s5 = await service.ingest_result(
                session,
                CollectionResult(
                    source_id="greenhouse",
                    ats_token="acmecloud",
                    company_board_id=board.id,
                    status="success",
                    jobs=[job_a],
                    raw_count=1,
                ),
                run_id=runs[4].id,
                now=t0 + timedelta(hours=4),
            )
            assert s5.expired_count == 1
            await session.refresh(db_b)
            assert db_b.missed_runs_count == 2
            assert db_b.is_active is False
            assert db_b.closed_at is not None

            # Run 6 (success): B reappears -> reactivated!
            s6 = await service.ingest_result(
                session,
                CollectionResult(
                    source_id="greenhouse",
                    ats_token="acmecloud",
                    company_board_id=board.id,
                    status="success",
                    jobs=[job_a, job_b],
                    raw_count=2,
                ),
                run_id=runs[5].id,
                now=t0 + timedelta(hours=5),
            )
            assert s6.duplicate_count == 2
            await session.refresh(db_b)
            assert db_b.is_active is True
            assert db_b.missed_runs_count == 0
            assert db_b.closed_at is None

            logs = (await session.scalars(select(RunSourceLog))).all()
            assert len(logs) == 6
            assert [log.status for log in logs] == [
                "success",
                "error",
                "rate_limited",
                "success",
                "success",
                "success",
            ]
            await session.commit()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_non_board_jobs_never_expire_automatically(tmp_path: Path) -> None:
    db_path = tmp_path / "non_board.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    t0 = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)

    try:
        async with session_factory() as session:
            manual_job = _make_collected(
                source_id="feed",
                external_id="feed-1",
                title="Principal Platform Engineer",
                company_board_id=None,
            )
            out = await ingest_collected_job(session, manual_job, now=t0)

            # Subsequent empty feed collection with company_board_id=None must not expire it
            for step in range(3):
                summary = await ingest_collection_result(
                    session,
                    CollectionResult(
                        source_id="feed",
                        ats_token="feed",
                        company_board_id=None,
                        status="success",
                        jobs=[],
                        raw_count=0,
                    ),
                    now=t0 + timedelta(days=step + 1),
                )
                assert summary.expired_count == 0

            db_job = await session.scalar(select(Job).where(Job.id == out.job_id))
            assert db_job is not None
            assert db_job.is_active is True
            assert db_job.missed_runs_count == 0
            assert db_job.closed_at is None
            await session.commit()
    finally:
        await engine.dispose()
