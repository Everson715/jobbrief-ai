"""Tests for Top-N embeddings, prompt caching telemetry, and selective re-evaluation (#15)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.config import Settings
from app.db.session import create_app_engine, create_session_factory
from app.llm.client import GeminiLLMClient, RawLLMResult, TaskCostTracker
from app.main import create_app
from app.models import CandidateProfile, Company, Job, JobEvaluation, RunJob, SearchRun
from app.schemas.matching import JobMatchLLMOutput
from app.schemas.profile import (
    CandidatePreferences,
    CandidateSkills,
    StructuredCandidateProfile,
)
from app.services.embeddings import EmbeddingJobCandidate, EmbeddingRanker


def _migrate_head(db_path: Path) -> None:
    alembic_cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")


@pytest.mark.asyncio
async def test_embedding_ranker_selects_top_n_and_persists_scores(tmp_path: Path) -> None:
    db_path = tmp_path / "embeddings.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    profile = StructuredCandidateProfile(
        version=1,
        skills=CandidateSkills(
            core_skills=["Python", "FastAPI", "SQLAlchemy", "SQLite"],
            secondary_skills=["Docker", "OpenTelemetry"],
        ),
        preferences=CandidatePreferences(
            target_roles=["Senior Backend Engineer"],
            seniority="senior",
            work_modes=["remote"],
            domains_of_interest=["Fintech"],
        ),
    )

    candidates = [
        EmbeddingJobCandidate(
            job_id="job-py",
            title="Senior Backend Engineer (Python / FastAPI)",
            description_md=(
                "Build distributed Python FastAPI services with SQLAlchemy and SQLite in fintech."
            ),
            remote_type="remote",
        ),
        EmbeddingJobCandidate(
            job_id="job-data",
            title="Backend Python Platform Engineer",
            description_md="Scale Python APIs, Docker containers, and OpenTelemetry observability.",
            remote_type="remote",
        ),
        EmbeddingJobCandidate(
            job_id="job-chef",
            title="Pastry Chef & Bakery Supervisor",
            description_md="Prepare artisan sourdough bread and manage morning bakery shifts.",
            remote_type="onsite",
        ),
    ]

    ranker = EmbeddingRanker()
    ranked = await ranker.rank_jobs(profile, candidates, top_n=2, min_score=0.05)

    assert len(ranked) == 3
    assert ranked[0].job_id in {"job-py", "job-data"}
    assert ranked[-1].job_id == "job-chef"
    assert ranked[0].embedding_score > ranked[-1].embedding_score
    assert sum(1 for r in ranked if r.selected_for_llm) == 2
    assert ranked[-1].selected_for_llm is False

    try:
        async with session_factory() as session:
            prof_row = CandidateProfile(
                version=1,
                name="Dev",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            comp = Company(canonical_domain="acme.dev", slug="acme", name="Acme")
            session.add_all([prof_row, comp])
            await session.flush()

            run = SearchRun(profile_id=prof_row.id, profile_version=1, status="running")
            session.add(run)
            await session.flush()

            for cand in candidates:
                session.add(
                    Job(
                        id=cand.job_id,
                        company_id=comp.id,
                        dedup_fingerprint=f"fp-{cand.job_id}",
                        title=cand.title,
                        remote_type=cand.remote_type,
                        description_md=cand.description_md,
                    )
                )
            await session.flush()

            for cand in candidates:
                session.add(
                    RunJob(
                        run_id=run.id,
                        job_id=cand.job_id,
                        source_id="greenhouse",
                        outcome="new",
                    )
                )
            await session.flush()

            updated = await ranker.persist_run_embedding_scores(
                session, run_id=run.id, ranked=ranked
            )
            await session.commit()
            assert updated == 3

            rj_rows = (
                await session.scalars(select(RunJob).where(RunJob.run_id == run.id))
            ).all()
            by_id = {r.job_id: r for r in rj_rows}
            assert by_id["job-py"].embedding_score is not None
            assert by_id["job-py"].outcome == "new"
            assert by_id["job-chef"].outcome == "filtered_out_embedding"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_prompt_caching_telemetry_in_gemini_client() -> None:
    payload_json = JobMatchLLMOutput(
        inferred_title="Senior Backend Engineer",
        inferred_company="Acme",
        inferred_remote_type="remote",
        fit_score=88,
        recommendation="strong_apply",
        summary="Strong Python & FastAPI match.",
        match_reasons=["Python", "FastAPI"],
        skill_gaps=[],
        red_flags=[],
    ).model_dump_json()

    async def _fake_invoker(model, sys_p, user_p, schema, temp):
        return RawLLMResult(
            raw_text=payload_json,
            tokens_in=2000,
            tokens_out=250,
            cached_tokens=1500,
        )

    client = GeminiLLMClient(
        Settings(llm_provider="gemini"),
        raw_invoker=_fake_invoker,
    )
    tracker = TaskCostTracker()
    resp = await client.generate_structured(
        system_prompt="system",
        user_prompt="user",
        response_model=JobMatchLLMOutput,
        tier="fast",
        purpose="matching",
        tracker=tracker,
    )

    assert resp.usage.cached_tokens == 1500
    assert tracker.total_cached_tokens == 1500
    assert tracker.cache_hit_rate == 0.75
    summary = tracker.summary_dict()
    assert summary["total_cached_tokens"] == 1500
    assert summary["cache_hit_rate"] == 0.75


@pytest.mark.asyncio
async def test_re_evaluate_stale_endpoint_enqueues_only_stale_and_dedupes(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "reeval.db"
    _migrate_head(db_path)
    app = create_app(Settings(database_path=db_path))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        session_factory = create_session_factory(app.state.engine)
        now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)

        async with session_factory() as session:
            prof = CandidateProfile(
                version=3,
                name="Dev",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            comp = Company(canonical_domain="acme.dev", slug="acme", name="Acme")
            session.add_all([prof, comp])
            await session.flush()

            j_stale_high = Job(
                id="j-stale-high",
                company_id=comp.id,
                dedup_fingerprint="fp-1",
                title="Senior Python Engineer",
                is_active=True,
            )
            j_stale_low = Job(
                id="j-stale-low",
                company_id=comp.id,
                dedup_fingerprint="fp-2",
                title="Junior PHP Engineer",
                is_active=True,
            )
            j_fresh = Job(
                id="j-fresh",
                company_id=comp.id,
                dedup_fingerprint="fp-3",
                title="Staff FastAPI Engineer",
                is_active=True,
            )
            session.add_all([j_stale_high, j_stale_low, j_fresh])
            await session.flush()

            session.add_all(
                [
                    JobEvaluation(
                        job_id=j_stale_high.id,
                        profile_id=prof.id,
                        profile_version=2,
                        prompt_version="matcher-v1.0",
                        model_used="gemini-2.5-flash",
                        fit_score=85,
                        recommendation="strong_apply",
                        analysis_json={},
                        evaluated_at=now,
                    ),
                    JobEvaluation(
                        job_id=j_stale_low.id,
                        profile_id=prof.id,
                        profile_version=1,
                        prompt_version="matcher-v1.0",
                        model_used="gemini-2.5-flash",
                        fit_score=40,
                        recommendation="skip",
                        analysis_json={},
                        evaluated_at=now,
                    ),
                    JobEvaluation(
                        job_id=j_fresh.id,
                        profile_id=prof.id,
                        profile_version=3,
                        prompt_version="matcher-v1.0",
                        model_used="gemini-2.5-flash",
                        fit_score=90,
                        recommendation="strong_apply",
                        analysis_json={},
                        evaluated_at=now,
                    ),
                ]
            )
            await session.commit()

        # Filter min_previous_score=70 -> only j-stale-high
        r1 = await client.post(
            "/api/v1/jobs/re-evaluate-stale",
            json={"min_previous_score": 70},
        )
        assert r1.status_code == 202
        d1 = r1.json()
        assert d1["profile_version"] == 3
        assert d1["enqueued_count"] == 1
        assert d1["job_ids"] == ["j-stale-high"]
        assert d1["skipped_already_queued"] == 0

        # Calling again skips j-stale-high because it is already queued
        r2 = await client.post(
            "/api/v1/jobs/re-evaluate-stale",
            json={"min_previous_score": 70},
        )
        assert r2.status_code == 202
        d2 = r2.json()
        assert d2["enqueued_count"] == 0
        assert d2["skipped_already_queued"] == 1
