"""Tests for post-v1 features: resume tailoring, interview prep, and alerts (#19)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from app.config import Settings
from app.db.session import create_session_factory
from app.main import create_app
from app.models import CandidateProfile, Company, CompanyBriefing, Job, JobEvaluation
from app.services.notifications import NotificationConfig, dispatch_discord_webhook


def _migrate_head(db_path: Path) -> None:
    alembic_cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")


@pytest.mark.asyncio
async def test_tailor_resume_interview_prep_and_alerts_preview(tmp_path: Path) -> None:
    db_path = tmp_path / "post_v1.db"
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
        now = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

        async with session_factory() as session:
            prof = CandidateProfile(
                version=1,
                name="Secret Name",
                skills_json={
                    "core_skills": ["Python", "FastAPI", "SQLite"],
                    "secondary_skills": ["Docker", "TypeScript"],
                },
                preferences_json={"work_modes": ["remote"]},
                exclusions_json={},
                raw_resume_text="CONFIDENTIAL RAW RESUME",
            )
            comp = Company(canonical_domain="acme.dev", slug="acme", name="Acme Cloud")
            session.add_all([prof, comp])
            await session.flush()

            job_high = Job(
                id="job-high",
                company_id=comp.id,
                dedup_fingerprint="fp-high",
                title="Senior Python Backend Engineer",
                remote_type="remote",
                description_md="Build distributed APIs in Python, FastAPI, Docker, and Kafka.",
                canonical_url="https://acme.dev/jobs/1",
                is_active=True,
            )
            job_low = Job(
                id="job-low",
                company_id=comp.id,
                dedup_fingerprint="fp-low",
                title="Junior PHP Developer",
                remote_type="onsite",
                description_md="PHP 5 maintenance.",
                is_active=True,
            )
            session.add_all([job_high, job_low])
            await session.flush()

            session.add_all(
                [
                    JobEvaluation(
                        job_id=job_high.id,
                        profile_id=prof.id,
                        profile_version=1,
                        prompt_version="matcher-v1.0",
                        model_used="gemini-2.5-flash",
                        fit_score=91,
                        recommendation="strong_apply",
                        analysis_json={
                            "match_reasons": ["Python and FastAPI backend"],
                            "skill_gaps": ["Kafka"],
                            "red_flags": ["On-call rotation unspecified"],
                        },
                        evaluated_at=now,
                    ),
                    JobEvaluation(
                        job_id=job_low.id,
                        profile_id=prof.id,
                        profile_version=1,
                        prompt_version="matcher-v1.0",
                        model_used="gemini-2.5-flash",
                        fit_score=30,
                        recommendation="skip",
                        analysis_json={},
                        evaluated_at=now,
                    ),
                    CompanyBriefing(
                        company_id=comp.id,
                        briefing_status="verified",
                        briefing_json={
                            "funding": {"confidence_level": "high", "summary": "$20M Series A"},
                            "engineering_culture": {"confidence_level": "low", "summary": ""},
                        },
                        verified_sources_json=[],
                        total_claims=4,
                        verified_claims=4,
                        citation_verification_rate=1.0,
                        model_used="gemini-2.5-pro",
                        prompt_version="briefing-v1.0",
                        generated_at=now,
                        expires_at=now + timedelta(days=14),
                    ),
                ]
            )
            await session.commit()

        # 1. Tailor resume (PII-free)
        r_tailor = await client.get("/api/v1/jobs/job-high/tailor-resume")
        assert r_tailor.status_code == 200
        t_data = r_tailor.json()
        assert "Python" in t_data["highlighted_skills"]
        assert "FastAPI" in t_data["highlighted_skills"]
        assert "Kafka" in t_data["keywords_to_add"]
        assert "CONFIDENTIAL RAW RESUME" not in str(t_data)

        # 2. Interview prep
        r_prep = await client.get("/api/v1/jobs/job-high/interview-prep")
        assert r_prep.status_code == 200
        p_data = r_prep.json()
        assert p_data["verified_briefing_facts_used"] == 4
        assert any("Kafka" in topic for topic in p_data["technical_topics"])
        assert len(p_data["questions_for_company"]) >= 1
        assert p_data["red_flag_checks"] == ["On-call rotation unspecified"]

        # 3. Alerts preview (only fit >= 85)
        r_alerts = await client.get("/api/v1/runs/alerts/preview?min_fit_score=85")
        assert r_alerts.status_code == 200
        a_data = r_alerts.json()
        assert a_data["count"] == 1
        assert a_data["items"][0]["job_id"] == "job-high"
        assert "Senior Python Backend Engineer" in a_data["markdown"]

        # 4. Unknown job -> 404
        r_404 = await client.get("/api/v1/jobs/does-not-exist/interview-prep")
        assert r_404.status_code == 404


@pytest.mark.asyncio
async def test_notification_webhook_ssrf_guard_and_dispatch() -> None:
    with pytest.raises(ValidationError):
        NotificationConfig(
            enabled=True,
            discord_webhook_url="http://127.0.0.1:8000/api/webhooks/1/2",
        )

    sent: list[tuple[str, dict]] = []

    async def _stub_post(url: str, payload: dict) -> int:
        sent.append((url, payload))
        return 204

    ok = await dispatch_discord_webhook(
        "https://discord.com/api/webhooks/12345/abcdef",
        "High-fit alert",
        poster=_stub_post,
    )
    assert ok is True
    assert len(sent) == 1
    assert sent[0][1]["content"] == "High-fit alert"
