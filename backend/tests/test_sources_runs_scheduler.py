"""Tests for /sources CRUD, /runs API, and recurring scheduler (#17)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config

from app.config import Settings
from app.db.session import create_session_factory
from app.main import create_app
from app.models import CandidateProfile, RunSourceLog, SearchRun
from app.services.scheduler import (
    ScheduleConfig,
    maybe_enqueue_scheduled_run,
    save_schedule_config,
)


def _migrate_head(db_path: Path) -> None:
    alembic_cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")


@pytest.mark.asyncio
async def test_sources_crud_seed_and_tier2_opt_in(tmp_path: Path) -> None:
    db_path = tmp_path / "sources.db"
    _migrate_head(db_path)
    app = create_app(Settings(database_path=db_path))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        # 1. Seed Tier 1 catalog idempotently
        r_seed = await client.post("/api/v1/sources/seed-catalog", json={"regions": ["br_latam"]})
        assert r_seed.status_code == 200
        assert r_seed.json()["inserted_count"] > 0

        r_list = await client.get("/api/v1/sources")
        assert r_list.status_code == 200
        assert r_list.json()["total"] == r_seed.json()["total_boards"]

        # 2. Tier 2 requires explicit accept_tier2_tos=true
        r_t2_fail = await client.post(
            "/api/v1/sources",
            json={
                "company_name": "Indeed Global",
                "ats_type": "indeed",
                "ats_token": "indeed-br",
                "board_url": "https://br.indeed.com/jobs?q=python",
                "accept_tier2_tos": False,
            },
        )
        assert r_t2_fail.status_code == 422

        r_t2_ok = await client.post(
            "/api/v1/sources",
            json={
                "company_name": "Indeed Global",
                "ats_type": "indeed",
                "ats_token": "indeed-br",
                "board_url": "https://br.indeed.com/jobs?q=python",
                "accept_tier2_tos": True,
            },
        )
        assert r_t2_ok.status_code == 201
        t2_data = r_t2_ok.json()
        assert t2_data["is_tier2"] is True
        assert t2_data["tier2_opt_in_at"] is not None

        # 3. Duplicate (ats_type, ats_token) -> 409
        r_dup = await client.post(
            "/api/v1/sources",
            json={
                "company_name": "Indeed Global",
                "ats_type": "indeed",
                "ats_token": "indeed-br",
                "board_url": "https://br.indeed.com/jobs?q=python",
                "accept_tier2_tos": True,
            },
        )
        assert r_dup.status_code == 409

        # 4. PATCH toggle is_active and DELETE
        src_id = t2_data["id"]
        r_patch = await client.patch(f"/api/v1/sources/{src_id}", json={"is_active": False})
        assert r_patch.status_code == 200
        assert r_patch.json()["is_active"] is False

        r_del = await client.delete(f"/api/v1/sources/{src_id}")
        assert r_del.status_code == 204


@pytest.mark.asyncio
async def test_runs_api_create_list_cancel_and_schedule(tmp_path: Path) -> None:
    db_path = tmp_path / "runs.db"
    _migrate_head(db_path)
    app = create_app(Settings(database_path=db_path))

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        # 1. Creating run without profile -> 404
        r_no_prof = await client.post("/api/v1/runs", json={})
        assert r_no_prof.status_code == 404

        # 2. Seed profile
        session_factory = create_session_factory(app.state.engine)
        async with session_factory() as session:
            prof = CandidateProfile(
                version=1,
                name="Dev",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            session.add(prof)
            await session.commit()

        # 3. Create manual run (202)
        r_create = await client.post("/api/v1/runs", json={"max_jobs_to_evaluate": 25})
        assert r_create.status_code == 202
        run_id = r_create.json()["id"]
        assert r_create.json()["trigger_type"] == "manual"
        assert r_create.json()["status"] == "queued"

        # Add a RunSourceLog to verify list_runs includes per-connector logs
        async with session_factory() as session:
            session.add(
                RunSourceLog(
                    run_id=run_id,
                    source_id="greenhouse",
                    stage="collecting",
                    status="success",
                    raw_count=12,
                    new_count=4,
                    duplicate_count=8,
                    duration_ms=340,
                )
            )
            await session.commit()

        r_list = await client.get("/api/v1/runs")
        assert r_list.status_code == 200
        assert r_list.json()["total"] == 1
        assert len(r_list.json()["items"][0]["source_logs"]) == 1

        # 4. Cancel queued run
        r_cancel = await client.post(f"/api/v1/runs/{run_id}/cancel", json={})
        assert r_cancel.status_code == 200
        assert r_cancel.json()["status"] == "cancelled"

        # 5. Schedule GET/PUT
        r_sched_get = await client.get("/api/v1/runs/schedule")
        assert r_sched_get.status_code == 200
        assert r_sched_get.json()["enabled"] is False

        r_sched_put = await client.put(
            "/api/v1/runs/schedule",
            json={"enabled": True, "interval_hours": 6},
        )
        assert r_sched_put.status_code == 200
        assert r_sched_put.json()["enabled"] is True
        assert r_sched_put.json()["next_run_at"] is not None

        # 6. Direct scheduler enqueue check: due -> enqueues scheduled run, skips overlap
        t_now = datetime.now(UTC) + timedelta(hours=7)
        async with session_factory() as session:
            await save_schedule_config(
                session,
                ScheduleConfig(
                    enabled=True,
                    interval_hours=6,
                    next_run_at=t_now - timedelta(minutes=5),
                ),
                now=t_now - timedelta(hours=6),
            )
            enqueued = await maybe_enqueue_scheduled_run(session, now=t_now)
            assert enqueued is not None
            assert isinstance(enqueued, SearchRun)
            assert enqueued.trigger_type == "scheduled"

            # Overlapping active run prevents duplicate enqueue
            overlap = await maybe_enqueue_scheduled_run(session, now=t_now + timedelta(hours=7))
            assert overlap is None
            await session.commit()
