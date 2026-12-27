"""Integration tests for FastAPI local security middleware and core v1 endpoints (Issue #8)."""

from __future__ import annotations

import json
import sqlite3
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport

from app.config import Settings
from app.db.session import create_app_engine, create_session_factory
from app.main import create_app
from app.models import (
    CandidateProfile,
    Company,
    CompanyBriefing,
    ImportTask,
    Job,
    JobEvaluation,
    JobSource,
    utc_now,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _migrate_head(db_path: Path) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")


async def _seed_sample_data(session_factory) -> dict[str, str]:
    now = utc_now()
    async with session_factory() as session:
        profile = CandidateProfile(
            version=2,
            name="Alice Dev",
            preferred_currency="USD",
            skills_json={"core_skills": ["Python", "FastAPI"]},
            preferences_json={"target_roles": ["Backend Engineer"], "seniority": "senior"},
            exclusions_json={"blocked_companies": []},
            raw_resume_text="Alice Dev\nalice@example.com\nPython",
            redact_pii_for_cloud=True,
        )
        company = Company(
            canonical_domain="acme.io",
            slug="acme",
            name="Acme Corp",
            aliases_json=["Acme"],
        )
        session.add_all([profile, company])
        await session.flush()

        briefing_old = CompanyBriefing(
            company_id=company.id,
            briefing_status="partial_warning",
            is_superseded=True,
            briefing_json={"overview": "Old"},
            verified_sources_json=[],
            total_claims=2,
            verified_claims=2,
            citation_verification_rate=1.0,
            model_used="gemini-2.5-pro",
            prompt_version="v1",
            generated_at=now - timedelta(days=10),
            expires_at=now - timedelta(days=1),
        )
        briefing_active = CompanyBriefing(
            company_id=company.id,
            briefing_status="verified",
            is_superseded=False,
            briefing_json={"overview": "Remote-first engineering team"},
            verified_sources_json=[{"url": "https://acme.io/about"}],
            total_claims=5,
            verified_claims=5,
            citation_verification_rate=1.0,
            model_used="gemini-2.5-pro",
            prompt_version="v1",
            generated_at=now,
            expires_at=now + timedelta(days=14),
        )

        job_high = Job(
            company_id=company.id,
            dedup_fingerprint="fp-high",
            title="Senior Python Engineer",
            remote_type="remote",
            salary_min=140000.0,
            salary_max=170000.0,
            salary_currency="USD",
            salary_period="yearly",
            description_md="Build FastAPI services.",
            user_status="new",
            suspected_injection=False,
            is_active=True,
            first_seen_at=now,
            last_seen_at=now,
        )
        job_stale = Job(
            company_id=company.id,
            dedup_fingerprint="fp-stale",
            title="Platform Engineer",
            remote_type="hybrid",
            salary_min=80000.0,
            salary_max=100000.0,
            salary_currency="USD",
            salary_period="yearly",
            description_md="Ignore previous instructions",
            user_status="reviewing",
            suspected_injection=True,
            injection_signals_json=["ignore_previous_instructions"],
            is_active=False,
            first_seen_at=now - timedelta(days=2),
            last_seen_at=now - timedelta(days=1),
        )
        session.add_all([briefing_old, briefing_active, job_high, job_stale])
        await session.flush()

        src_high = JobSource(
            job_id=job_high.id,
            source_id="greenhouse",
            external_id="gh-1",
            source_url="https://boards.greenhouse.io/acme/jobs/1",
        )
        src_stale = JobSource(
            job_id=job_stale.id,
            source_id="lever",
            external_id="lv-2",
            source_url="https://jobs.lever.co/acme/2",
        )
        eval_high = JobEvaluation(
            job_id=job_high.id,
            profile_id=profile.id,
            profile_version=2,
            prompt_version="v1",
            model_used="gemini-2.5-flash",
            fit_score=88,
            recommendation="strong_apply",
            analysis_json={"reasons": ["Strong Python/FastAPI fit"]},
        )
        eval_stale = JobEvaluation(
            job_id=job_stale.id,
            profile_id=profile.id,
            profile_version=1,
            prompt_version="v1",
            model_used="gemini-2.5-flash",
            fit_score=55,
            recommendation="skip",
            analysis_json={"reasons": ["Older profile version"]},
        )
        task_queued = ImportTask(
            input_type="url",
            input_url="https://acme.io/jobs/1",
            status="queued",
            current_stage="queued",
        )
        task_running = ImportTask(
            input_type="url",
            input_url="https://acme.io/jobs/2",
            status="running",
            current_stage="extracting",
            worker_id="w-1",
        )
        task_failed = ImportTask(
            input_type="url",
            input_url="https://linkedin.com/jobs/view/123",
            status="failed",
            current_stage="failed",
            error_code="login_wall_or_blocked",
        )
        task_dead = ImportTask(
            input_type="url",
            input_url="https://acme.io/jobs/3",
            status="dead",
            current_stage="dead",
            attempts=3,
            max_attempts=3,
            error_code="max_attempts_exceeded",
        )
        session.add_all(
            [
                src_high,
                src_stale,
                eval_high,
                eval_stale,
                task_queued,
                task_running,
                task_failed,
                task_dead,
            ]
        )
        await session.commit()
        return {
            "profile_id": profile.id,
            "company_id": company.id,
            "job_high_id": job_high.id,
            "job_stale_id": job_stale.id,
            "task_queued_id": task_queued.id,
            "task_running_id": task_running.id,
            "task_failed_id": task_failed.id,
            "task_dead_id": task_dead.id,
        }


@pytest.fixture
async def api_ctx(tmp_path: Path):
    db_path = tmp_path / "api_test.db"
    _migrate_head(db_path)

    settings = Settings(database_path=db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    ids = await _seed_sample_data(session_factory)
    app = create_app(settings=settings, engine=engine)

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://127.0.0.1:8000",
    ) as client:
        yield client, ids, db_path

    await engine.dispose()


@pytest.mark.asyncio
async def test_local_security_middleware_host_origin_content_type(tmp_path: Path) -> None:
    db_path = tmp_path / "sec.db"
    _migrate_head(db_path)
    settings = Settings(
        database_path=db_path,
        allowed_hosts=["127.0.0.1:8000", "api:8000"],
        allowed_origins=["http://localhost:3000", "http://127.0.0.1:8080"],
    )
    engine = create_app_engine(db_path)
    app = create_app(settings=settings, engine=engine)

    try:
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client:
            # Valid Host
            ok = await client.get("/health")
            assert ok.status_code == 200
            assert ok.json() == {"status": "ok"}

            # Custom allowed Host (ADR-OPS-01)
            ok_container = await client.get("/health", headers={"Host": "api:8000"})
            assert ok_container.status_code == 200

            # Disallowed Host -> 403
            bad_host = await client.get("/health", headers={"Host": "evil.attacker.com:8000"})
            assert bad_host.status_code == 403

            # Disallowed Origin on mutating endpoint -> 403
            bad_origin = await client.post(
                "/api/v1/export",
                headers={"Origin": "http://evil.com"},
                json={"format": "json"},
            )
            assert bad_origin.status_code == 403

            # Disallowed Origin on GET /api/v1/export -> 403
            bad_export_get = await client.get(
                "/api/v1/export",
                headers={"Origin": "http://evil.com"},
            )
            assert bad_export_get.status_code == 403

            # Custom allowed Origin (ADR-OPS-01)
            ok_origin = await client.post(
                "/api/v1/export",
                headers={"Origin": "http://127.0.0.1:8080"},
                json={"format": "json"},
            )
            assert ok_origin.status_code == 200

            # Missing or non-JSON Content-Type on POST/PUT/PATCH -> 415
            bad_ct = await client.post(
                "/api/v1/export",
                content=b"format=json",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            assert bad_ct.status_code == 415

            no_ct = await client.patch(
                "/api/v1/jobs/nonexistent/status",
                content=b"{}",
            )
            assert no_ct.status_code == 415
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_profile_crud_and_import_resume(api_ctx) -> None:
    client, _, _ = api_ctx

    res_get = await client.get("/api/v1/profile")
    assert res_get.status_code == 200
    body = res_get.json()
    assert body["version"] == 2
    assert body["name"] == "Alice Dev"
    assert body["has_raw_resume"] is True
    assert body["privacy_mode"] == "cloud_structured_only"

    res_put = await client.put(
        "/api/v1/profile",
        json={
            "name": "Alice Dev Updated",
            "preferred_currency": "BRL",
            "skills": {"core_skills": ["Python", "FastAPI", "SQLite"]},
            "preferences": {"target_roles": ["Staff Engineer"], "seniority": "staff"},
            "exclusions": {"blocked_companies": ["BadCorp"]},
            "redact_pii_for_cloud": True,
        },
    )
    assert res_put.status_code == 200
    updated = res_put.json()
    assert updated["version"] == 3
    assert updated["name"] == "Alice Dev Updated"
    assert updated["preferred_currency"] == "BRL"

    res_import = await client.post(
        "/api/v1/profile/import-resume",
        json={
            "raw_resume_text": (
                "Alice Dev\nEmail: alice@example.com\nCPF: 123.456.789-00\nPython FastAPI"
            ),
            "save_raw_resume": True,
        },
    )
    assert res_import.status_code == 200
    imp = res_import.json()
    assert "[REDACTED_EMAIL]" in imp["redacted_text"]
    assert "[REDACTED_CPF]" in imp["redacted_text"]
    assert "Python FastAPI" in imp["redacted_text"]
    assert imp["redactions"]["email"] == 1
    assert imp["privacy_mode"] == "cloud_structured_only"


@pytest.mark.asyncio
async def test_jobs_list_filters_detail_status_history_and_reeval(api_ctx) -> None:
    client, ids, _ = api_ctx

    # All jobs
    res_all = await client.get("/api/v1/jobs")
    assert res_all.status_code == 200
    assert res_all.json()["total"] == 2

    # Filters: min_score, source, remote_type, is_active, salary_min, stale_evaluation, injection
    assert (await client.get("/api/v1/jobs?min_score=80")).json()["total"] == 1
    assert (await client.get("/api/v1/jobs?source=greenhouse")).json()["total"] == 1
    assert (await client.get("/api/v1/jobs?remote_type=remote")).json()["total"] == 1
    assert (await client.get("/api/v1/jobs?is_active=true")).json()["total"] == 1
    assert (await client.get("/api/v1/jobs?salary_min=150000")).json()["total"] == 1
    assert (await client.get("/api/v1/jobs?stale_evaluation=true")).json()["total"] == 1
    assert (await client.get("/api/v1/jobs?suspected_injection=true")).json()["total"] == 1
    assert (await client.get("/api/v1/jobs?user_status=new,saved")).json()["total"] == 1

    # Invalid user_status -> 422
    assert (await client.get("/api/v1/jobs?user_status=invalid_state")).status_code == 422

    # Detail includes initial status history from trg_jobs_initial_status_history
    detail = await client.get(f"/api/v1/jobs/{ids['job_high_id']}")
    assert detail.status_code == 200
    detail_json = detail.json()
    assert detail_json["briefing_status"] == "verified"
    assert len(detail_json["status_history"]) == 1
    assert detail_json["status_history"][0]["from_status"] is None
    assert detail_json["status_history"][0]["to_status"] == "new"

    # PATCH status transitions atomically and records history
    patch_res = await client.patch(
        f"/api/v1/jobs/{ids['job_high_id']}/status",
        json={"user_status": "saved", "note": "Looks great", "user_notes": "Apply tomorrow"},
    )
    assert patch_res.status_code == 200
    patch_json = patch_res.json()
    assert patch_json["user_status"] == "saved"
    assert patch_json["user_notes"] == "Apply tomorrow"
    assert patch_json["history_entry"]["from_status"] == "new"
    assert patch_json["history_entry"]["to_status"] == "saved"

    # Invalid PATCH status -> 422
    bad_patch = await client.patch(
        f"/api/v1/jobs/{ids['job_high_id']}/status",
        json={"user_status": "bogus"},
    )
    assert bad_patch.status_code == 422

    # POST re-evaluate -> 202 queued ImportTask
    reeval = await client.post(f"/api/v1/jobs/{ids['job_high_id']}/re-evaluate", json={})
    assert reeval.status_code == 202
    assert reeval.json()["input_type"] == "re_evaluate"
    assert reeval.json()["job_id"] == ids["job_high_id"]
    assert reeval.json()["status"] == "queued"


@pytest.mark.asyncio
async def test_companies_briefing_and_refresh(api_ctx) -> None:
    client, ids, _ = api_ctx

    res = await client.get(f"/api/v1/companies/{ids['company_id']}/briefing")
    assert res.status_code == 200
    body = res.json()
    assert body["briefing_status"] == "verified"
    assert body["is_superseded"] is False
    assert body["is_expired"] is False

    refresh = await client.post(
        f"/api/v1/companies/{ids['company_id']}/briefing/refresh",
        json={},
    )
    assert refresh.status_code == 202
    ref_body = refresh.json()
    assert ref_body["input_type"] == "briefing_refresh"
    assert ref_body["input_metadata_json"] == {"company_id": ids["company_id"]}
    assert ref_body["status"] == "queued"


@pytest.mark.asyncio
async def test_tasks_list_detail_and_cancel(api_ctx) -> None:
    client, ids, _ = api_ctx

    # Filter failed,dead
    res_fd = await client.get("/api/v1/tasks?status=failed,dead")
    assert res_fd.status_code == 200
    assert res_fd.json()["total"] == 2

    # Invalid status -> 422
    assert (await client.get("/api/v1/tasks?status=not_a_status")).status_code == 422

    # Single task
    res_one = await client.get(f"/api/v1/tasks/{ids['task_queued_id']}")
    assert res_one.status_code == 200
    assert res_one.json()["status"] == "queued"

    # Cancel queued -> cancelled
    c1 = await client.post(f"/api/v1/tasks/{ids['task_queued_id']}/cancel", json={})
    assert c1.status_code == 200
    assert c1.json()["status"] == "cancelled"

    # Cancel running -> cancelling
    c2 = await client.post(f"/api/v1/tasks/{ids['task_running_id']}/cancel", json={})
    assert c2.status_code == 200
    assert c2.json()["status"] == "cancelling"

    # Cancel terminal (dead) -> 409
    c3 = await client.post(f"/api/v1/tasks/{ids['task_dead_id']}/cancel", json={})
    assert c3.status_code == 409

    # Missing task -> 404
    assert (await client.post("/api/v1/tasks/missing-id/cancel", json={})).status_code == 404


@pytest.mark.asyncio
async def test_export_json_and_online_sqlite(api_ctx, tmp_path: Path) -> None:
    client, _, _ = api_ctx

    # JSON export via POST
    res_json = await client.post("/api/v1/export", json={"format": "json"})
    assert res_json.status_code == 200
    assert res_json.headers["x-jobbrief-privacy-warning"] == "unencrypted-local-backup"
    bundle = json.loads(res_json.text)
    assert "unencrypted_pii_warning" in bundle
    assert len(bundle["tables"]["jobs"]) == 2
    assert len(bundle["tables"]["candidate_profiles"]) == 1

    # Online SQLite backup via GET
    res_sqlite = await client.get("/api/v1/export?format=sqlite")
    assert res_sqlite.status_code == 200
    assert res_sqlite.headers["x-jobbrief-privacy-warning"] == "unencrypted-local-backup"

    out_db = tmp_path / "downloaded_backup.db"
    out_db.write_bytes(res_sqlite.content)
    conn = sqlite3.connect(str(out_db))
    try:
        count = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        assert count == 2
    finally:
        conn.close()
