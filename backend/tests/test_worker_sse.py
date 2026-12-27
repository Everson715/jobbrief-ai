"""Tests for isolated Worker P0/P1 queues, semaphores, retention, and SSE streaming (Issue #9)."""

from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport
from sqlalchemy import select

from app.config import Settings
from app.db.session import create_app_engine, create_session_factory
from app.db.sqlite_queue import request_cancel
from app.db.task_events import (
    STREAM_TYPE_IMPORT_TASK,
    STREAM_TYPE_SEARCH_RUN,
    TERMINAL_EVENT_TYPE,
    append_task_event,
    cleanup_expired_task_events,
    fetch_task_events_after,
)
from app.main import create_app
from app.models import CandidateProfile, ImportTask, SearchRun, utc_now
from app.worker import JobBriefWorker, WorkerConcurrency

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _migrate_head(db_path: Path) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")


def _parse_sse_frames(raw_text: str) -> list[dict[str, object]]:
    frames: list[dict[str, object]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        frame: dict[str, object] = {}
        for line in block.splitlines():
            if line.startswith("id:"):
                frame["id"] = int(line.split(":", 1)[1].strip())
            elif line.startswith("event:"):
                frame["event"] = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                frame["data"] = json.loads(line.split(":", 1)[1].strip())
        frames.append(frame)
    return frames


@pytest.mark.asyncio
async def test_worker_p0_never_blocked_by_slow_p1_run(tmp_path: Path) -> None:
    db_path = tmp_path / "p0_p1.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    p1_started = asyncio.Event()
    p1_allow_finish = asyncio.Event()
    p0_completed_before_p1 = 0

    try:
        async with session_factory() as session:
            profile = CandidateProfile(
                version=1,
                name="Worker Test",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            session.add(profile)
            await session.flush()

            run = SearchRun(
                profile_id=profile.id,
                profile_version=1,
                status="queued",
                current_stage="queued",
            )
            t1 = ImportTask(input_type="url", input_url="https://a.io/1", status="queued")
            t2 = ImportTask(input_type="url", input_url="https://a.io/2", status="queued")
            session.add_all([run, t1, t2])
            await session.commit()
            run_id, t1_id, t2_id = run.id, t1.id, t2.id

        async def _slow_run_handler(_run, ctx) -> None:
            await ctx.advance_stage("collecting")
            p1_started.set()
            await p1_allow_finish.wait()

        async def _fast_import_handler(_task, ctx) -> None:
            nonlocal p0_completed_before_p1
            await ctx.advance_stage("extracting")
            await asyncio.sleep(0.02)
            if not p1_allow_finish.is_set():
                p0_completed_before_p1 += 1

        worker = JobBriefWorker(
            engine=engine,
            settings=Settings(database_path=db_path),
            poll_interval_seconds=0.02,
            heartbeat_interval_seconds=0.1,
            reclaim_interval_seconds=60.0,
            import_handler=_fast_import_handler,
            run_handler=_slow_run_handler,
        )

        worker_task = asyncio.create_task(worker.run())
        try:
            await asyncio.wait_for(p1_started.wait(), timeout=3.0)

            # Wait for both P0 tasks to finish while P1 is still blocked
            for _ in range(100):
                async with session_factory() as session:
                    rows = (
                        await session.execute(
                            select(ImportTask).where(ImportTask.id.in_([t1_id, t2_id]))
                        )
                    ).scalars().all()
                    if all(r.status == "completed" for r in rows):
                        break
                await asyncio.sleep(0.02)

            assert p0_completed_before_p1 == 2
            p1_allow_finish.set()

            for _ in range(100):
                async with session_factory() as session:
                    run_row = (
                        await session.execute(select(SearchRun).where(SearchRun.id == run_id))
                    ).scalar_one()
                    if run_row.status == "completed":
                        break
                await asyncio.sleep(0.02)
            assert run_row.status == "completed"
        finally:
            worker.request_stop()
            await asyncio.wait_for(worker_task, timeout=3.0)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_worker_concurrency_semaphores_and_domain_throttle() -> None:
    conc = WorkerConcurrency(
        max_concurrent_llm_calls=2,
        max_concurrent_collectors=3,
        max_per_domain=1,
        min_domain_interval_seconds=0.02,
    )

    active_llm = 0
    max_llm = 0

    async def _llm_job() -> None:
        nonlocal active_llm, max_llm
        async with conc.llm_semaphore:
            active_llm += 1
            max_llm = max(max_llm, active_llm)
            await asyncio.sleep(0.03)
            active_llm -= 1

    await asyncio.gather(*(_llm_job() for _ in range(6)))
    assert max_llm == 2

    active_domain = 0
    max_domain = 0

    async def _domain_job() -> None:
        nonlocal active_domain, max_domain
        async with conc.domain_slot("example.com"):
            active_domain += 1
            max_domain = max(max_domain, active_domain)
            await asyncio.sleep(0.01)
            active_domain -= 1

    await asyncio.gather(*(_domain_job() for _ in range(4)))
    assert max_domain == 1


@pytest.mark.asyncio
async def test_worker_lease_recovery_dead_letter_and_cancellation(tmp_path: Path) -> None:
    db_path = tmp_path / "lease_cancel.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    now = utc_now()

    try:
        async with session_factory() as session:
            profile = CandidateProfile(
                version=1,
                name="Lease Test",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            session.add(profile)
            await session.flush()

            expired_requeue = ImportTask(
                input_type="text",
                status="running",
                current_stage="matching",
                attempts=1,
                max_attempts=3,
                worker_id="dead-worker",
                heartbeat_at=now - timedelta(seconds=120),
            )
            expired_dead = ImportTask(
                input_type="text",
                status="running",
                current_stage="matching",
                attempts=3,
                max_attempts=3,
                worker_id="dead-worker",
                heartbeat_at=now - timedelta(seconds=120),
            )
            expired_run_dead = SearchRun(
                profile_id=profile.id,
                profile_version=1,
                status="running",
                current_stage="collecting",
                attempts=3,
                max_attempts=3,
                worker_id="dead-worker",
                heartbeat_at=now - timedelta(seconds=120),
            )
            running_cancel = ImportTask(
                input_type="url",
                input_url="https://acme.io/job",
                status="queued",
                current_stage="queued",
            )
            session.add_all([expired_requeue, expired_dead, expired_run_dead, running_cancel])
            await session.commit()
            req_id = expired_requeue.id
            dead_id = expired_dead.id
            run_dead_id = expired_run_dead.id
            cancel_id = running_cancel.id

        started = asyncio.Event()

        async def _cancellable_handler(task, ctx) -> None:
            if task.id == cancel_id:
                started.set()
                for _ in range(50):
                    if await ctx.is_cancelled():
                        return
                    await asyncio.sleep(0.02)
            await ctx.advance_stage("done")

        worker = JobBriefWorker(
            engine=engine,
            settings=Settings(database_path=db_path),
            poll_interval_seconds=0.02,
            heartbeat_interval_seconds=0.1,
            import_handler=_cancellable_handler,
        )

        # Startup maintenance reclaims expired leases & emits stream_closed for dead items
        await worker.run_startup_maintenance()

        async with session_factory() as session:
            req_row = (
                await session.execute(select(ImportTask).where(ImportTask.id == req_id))
            ).scalar_one()
            dead_row = (
                await session.execute(select(ImportTask).where(ImportTask.id == dead_id))
            ).scalar_one()
            run_dead_row = (
                await session.execute(select(SearchRun).where(SearchRun.id == run_dead_id))
            ).scalar_one()
            assert req_row.status == "queued"
            assert dead_row.status == "dead"
            assert run_dead_row.status == "dead"

        dead_events = await fetch_task_events_after(
            engine, STREAM_TYPE_IMPORT_TASK, dead_id
        )
        assert dead_events[-1].event_type == TERMINAL_EVENT_TYPE
        assert dead_events[-1].payload["status"] == "dead"

        run_dead_events = await fetch_task_events_after(
            engine, STREAM_TYPE_SEARCH_RUN, run_dead_id
        )
        assert run_dead_events[-1].event_type == TERMINAL_EVENT_TYPE

        # Now run worker and cancel the running task gracefully
        worker_task = asyncio.create_task(worker.run())
        try:
            await asyncio.wait_for(started.wait(), timeout=3.0)
            new_st = await request_cancel(engine, cancel_id)
            assert new_st == "cancelling"

            for _ in range(100):
                async with session_factory() as session:
                    c_row = (
                        await session.execute(
                            select(ImportTask).where(ImportTask.id == cancel_id)
                        )
                    ).scalar_one()
                    if c_row.status == "cancelled":
                        break
                await asyncio.sleep(0.02)
            assert c_row.status == "cancelled"

            c_events = await fetch_task_events_after(
                engine, STREAM_TYPE_IMPORT_TASK, cancel_id
            )
            assert c_events[-1].event_type == TERMINAL_EVENT_TYPE
            assert c_events[-1].payload["status"] == "cancelled"
        finally:
            worker.request_stop()
            await asyncio.wait_for(worker_task, timeout=3.0)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_task_events_7_day_retention_cleanup(tmp_path: Path) -> None:
    db_path = tmp_path / "retention.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    now = utc_now()
    old_ts = now - timedelta(days=8)
    recent_ts = now - timedelta(days=2)

    try:
        async with session_factory() as session:
            closed_task = ImportTask(input_type="text", status="completed")
            active_task = ImportTask(input_type="text", status="running")
            session.add_all([closed_task, active_task])
            await session.commit()
            closed_id, active_id = closed_task.id, active_task.id

        await append_task_event(
            engine, STREAM_TYPE_IMPORT_TASK, closed_id, "stage_changed", {"s": 1}, now=old_ts
        )
        await append_task_event(
            engine, STREAM_TYPE_IMPORT_TASK, closed_id, TERMINAL_EVENT_TYPE, {}, now=old_ts
        )
        await append_task_event(
            engine, STREAM_TYPE_IMPORT_TASK, active_id, "stage_changed", {"s": 1}, now=old_ts
        )
        # Recent event on another closed stream should also be kept
        await append_task_event(
            engine, STREAM_TYPE_IMPORT_TASK, "other-closed", TERMINAL_EVENT_TYPE, {}, now=recent_ts
        )

        deleted = await cleanup_expired_task_events(engine, retention_days=7, now=now)
        assert deleted == 2

        assert (
            await fetch_task_events_after(engine, STREAM_TYPE_IMPORT_TASK, closed_id)
        ) == []
        assert (
            len(await fetch_task_events_after(engine, STREAM_TYPE_IMPORT_TASK, active_id))
            == 1
        )
        assert (
            len(await fetch_task_events_after(engine, STREAM_TYPE_IMPORT_TASK, "other-closed"))
            == 1
        )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_sse_endpoints_live_reconnect_terminal_and_security(tmp_path: Path) -> None:
    db_path = tmp_path / "sse.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    settings = Settings(database_path=db_path)
    app = create_app(settings=settings, engine=engine)
    app.state.sse_poll_interval = 0.02

    try:
        async with session_factory() as session:
            profile = CandidateProfile(
                version=1,
                name="SSE Test",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            session.add(profile)
            await session.flush()

            live_task = ImportTask(
                input_type="url",
                input_url="https://acme.io/live",
                status="queued",
            )
            queued_cancel_task = ImportTask(
                input_type="text",
                status="queued",
            )
            terminal_run = SearchRun(
                profile_id=profile.id,
                profile_version=1,
                status="completed",
                current_stage="completed",
            )
            live_run = SearchRun(
                profile_id=profile.id,
                profile_version=1,
                status="queued",
                current_stage="queued",
            )
            session.add_all([live_task, queued_cancel_task, terminal_run, live_run])
            await session.commit()
            live_task_id = live_task.id
            queued_cancel_id = queued_cancel_task.id
            terminal_run_id = terminal_run.id
            live_run_id = live_run.id

        async with httpx.AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client:
            # 404 & 400 & 403 checks
            assert (await client.get("/api/v1/tasks/nonexistent/events")).status_code == 404
            assert (await client.get("/api/v1/runs/nonexistent/events")).status_code == 404
            assert (
                await client.get(
                    f"/api/v1/tasks/{live_task_id}/events",
                    headers={"Last-Event-ID": "not-an-int"},
                )
            ).status_code == 400
            assert (
                await client.get(
                    f"/api/v1/tasks/{live_task_id}/events",
                    headers={"Host": "evil.local:8000"},
                )
            ).status_code == 403

            # Cancelling a queued task emits stream_closed immediately
            c_res = await client.post(f"/api/v1/tasks/{queued_cancel_id}/cancel", json={})
            assert c_res.status_code == 200
            assert c_res.json()["status"] == "cancelled"

            async with client.stream("GET", f"/api/v1/tasks/{queued_cancel_id}/events") as resp:
                assert resp.status_code == 200
                body = (await resp.aread()).decode("utf-8")
            frames = _parse_sse_frames(body)
            assert frames[-1]["event"] == "stream_closed"
            assert frames[-1]["data"] == {"status": "cancelled"}

            # Already-terminal run without events yields synthetic stream_closed and closes
            async with client.stream("GET", f"/api/v1/runs/{terminal_run_id}/events") as resp:
                assert resp.status_code == 200
                body = (await resp.aread()).decode("utf-8")
            frames = _parse_sse_frames(body)
            assert len(frames) == 1
            assert frames[0]["event"] == "stream_closed"
            assert frames[0]["data"] == {"status": "completed"}

            # Live worker stream for both task & run + Last-Event-ID reconnect
            async def _stub_import_handler(_task, ctx) -> None:
                await ctx.advance_stage("processing")

            worker = JobBriefWorker(
                engine=engine,
                settings=settings,
                poll_interval_seconds=0.02,
                heartbeat_interval_seconds=0.1,
                import_handler=_stub_import_handler,
            )
            worker_task = asyncio.create_task(worker.run())
            try:
                async with client.stream("GET", f"/api/v1/tasks/{live_task_id}/events") as resp:
                    assert resp.status_code == 200
                    task_body = (await resp.aread()).decode("utf-8")
                task_frames = _parse_sse_frames(task_body)
                event_names = [f["event"] for f in task_frames]
                assert "task_started" in event_names
                assert "stage_changed" in event_names
                assert event_names[-1] == "stream_closed"

                # Reconnect with Last-Event-ID = first event's id -> skips first event
                first_id = int(task_frames[0]["id"])  # type: ignore[arg-type]
                async with client.stream(
                    "GET",
                    f"/api/v1/tasks/{live_task_id}/events",
                    headers={"Last-Event-ID": str(first_id)},
                ) as resp:
                    reconnect_body = (await resp.aread()).decode("utf-8")
                reconnect_frames = _parse_sse_frames(reconnect_body)
                assert len(reconnect_frames) == len(task_frames) - 1
                assert all(int(f["id"]) > first_id for f in reconnect_frames)  # type: ignore[arg-type]

                # Live run SSE stream
                async with client.stream("GET", f"/api/v1/runs/{live_run_id}/events") as resp:
                    assert resp.status_code == 200
                    run_body = (await resp.aread()).decode("utf-8")
                run_frames = _parse_sse_frames(run_body)
                assert run_frames[-1]["event"] == "stream_closed"
                assert run_frames[-1]["data"] == {"status": "completed"}
            finally:
                worker.request_stop()
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.wait_for(worker_task, timeout=3.0)
    finally:
        await engine.dispose()
