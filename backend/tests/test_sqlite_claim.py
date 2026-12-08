"""Tests for SQLite WAL atomic claim, busy_timeout, crash recovery, and online backup (Issue #3)."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db.sqlite_queue import (
    claim_next_task,
    create_sqlite_engine,
    enqueue_task,
    finish_task,
    init_queue_schema,
    reclaim_expired_leases,
    request_cancel,
    run_online_backup,
    update_heartbeat,
)


@pytest.mark.asyncio
async def test_wal_pragmas_enabled(tmp_path: Path) -> None:
    db_path = tmp_path / "pragmas.db"
    engine = create_sqlite_engine(db_path, busy_timeout_ms=5000)
    try:
        await init_queue_schema(engine)
        async with engine.connect() as conn:
            journal_mode = (await conn.exec_driver_sql("PRAGMA journal_mode")).scalar_one()
            busy_timeout = (await conn.exec_driver_sql("PRAGMA busy_timeout")).scalar_one()
            foreign_keys = (await conn.exec_driver_sql("PRAGMA foreign_keys")).scalar_one()

        assert journal_mode.lower() == "wal"
        assert busy_timeout == 5000
        assert foreign_keys == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_two_concurrent_workers_zero_double_claim(tmp_path: Path) -> None:
    """Two independent AsyncEngine workers competing on 50 tasks must produce zero double-claims."""
    db_path = tmp_path / "concurrent.db"
    setup_engine = create_sqlite_engine(db_path, busy_timeout_ms=5000)
    await init_queue_schema(setup_engine)

    total_tasks = 50
    base_time = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)
    for i in range(total_tasks):
        await enqueue_task(
            setup_engine,
            f"task-{i:03d}",
            created_at=base_time + timedelta(milliseconds=i),
        )
    await setup_engine.dispose()

    claimed_records: list[tuple[str, str, int]] = []

    async def run_worker(worker_id: str) -> None:
        engine = create_sqlite_engine(db_path, busy_timeout_ms=5000)
        try:
            while True:
                task = await claim_next_task(engine, worker_id)
                if task is None:
                    break
                claimed_records.append((worker_id, task.id, task.attempts))
                # Short non-DB pause outside transaction to interleave both workers heavily
                await asyncio.sleep(0.002)
                ok = await finish_task(engine, task.id, worker_id, status="completed")
                assert ok
        finally:
            await engine.dispose()

    await asyncio.gather(run_worker("worker-1"), run_worker("worker-2"))

    claimed_ids = [tid for _, tid, _ in claimed_records]
    assert len(claimed_ids) == total_tasks
    assert len(set(claimed_ids)) == total_tasks
    assert all(attempts == 1 for _, _, attempts in claimed_records)

    # Confirm both workers actually participated in claiming tasks
    w1_count = sum(1 for w, _, _ in claimed_records if w == "worker-1")
    w2_count = sum(1 for w, _, _ in claimed_records if w == "worker-2")
    assert w1_count > 0
    assert w2_count > 0

    # Confirm all rows ended in 'completed'
    verify_engine = create_sqlite_engine(db_path)
    try:
        async with verify_engine.connect() as conn:
            completed = (
                await conn.execute(
                    text("SELECT COUNT(*) FROM import_tasks WHERE status = 'completed'")
                )
            ).scalar_one()
        assert completed == total_tasks
    finally:
        await verify_engine.dispose()


@pytest.mark.asyncio
async def test_held_transaction_honors_busy_timeout(tmp_path: Path) -> None:
    """Holding a write transaction tests that BEGIN IMMEDIATE waits up to busy_timeout cleanly."""
    db_path = tmp_path / "busy_timeout.db"
    engine_holder = create_sqlite_engine(db_path, busy_timeout_ms=5000)
    engine_waiter = create_sqlite_engine(db_path, busy_timeout_ms=5000)
    engine_short = create_sqlite_engine(db_path, busy_timeout_ms=100)

    try:
        await init_queue_schema(engine_holder)
        await enqueue_task(engine_holder, "task-wait-1")
        await enqueue_task(engine_holder, "task-wait-2")

        lock_acquired = asyncio.Event()

        async def hold_write_lock(duration_sec: float) -> None:
            async with engine_holder.begin() as conn:
                # BEGIN IMMEDIATE already acquired RESERVED lock; perform a write to lock WAL writer
                await conn.execute(
                    text("UPDATE import_tasks SET input_type = 'url' WHERE id = 'task-wait-2'")
                )
                lock_acquired.set()
                await asyncio.sleep(duration_sec)

        # 1. Positive case: holder holds lock 0.55s; waiter has busy_timeout=5000ms -> succeeds!
        holder_task = asyncio.create_task(hold_write_lock(0.55))
        await lock_acquired.wait()

        t0 = time.monotonic()
        claimed = await claim_next_task(engine_waiter, "worker-waiter")
        elapsed = time.monotonic() - t0
        await holder_task

        assert claimed is not None
        assert claimed.id == "task-wait-1"
        assert elapsed >= 0.45  # Actually waited for the held transaction instead of failing fast

        # 2. Negative control: holder holds lock 0.45s; short-timeout engine (100ms) raises locked
        lock_acquired.clear()
        holder_task_2 = asyncio.create_task(hold_write_lock(0.45))
        await lock_acquired.wait()

        with pytest.raises(OperationalError, match="locked"):
            await claim_next_task(engine_short, "worker-short")

        await holder_task_2
    finally:
        await engine_holder.dispose()
        await engine_waiter.dispose()
        await engine_short.dispose()


@pytest.mark.asyncio
async def test_crash_recovery_counts_attempts_and_marks_dead(tmp_path: Path) -> None:
    """Expired leases count as attempts, preserve current_stage, and become 'dead' at max."""
    db_path = tmp_path / "recovery.db"
    engine = create_sqlite_engine(db_path)
    try:
        await init_queue_schema(engine)
        t0 = datetime(2026, 12, 8, 20, 0, tzinfo=UTC)
        await enqueue_task(engine, "task-flaky", max_attempts=2, created_at=t0)
        await enqueue_task(
            engine, "task-healthy", max_attempts=2, created_at=t0 + timedelta(seconds=1)
        )

        # Worker-1 claims task-flaky (attempt 1/2), advances stage, then crashes
        flaky = await claim_next_task(engine, "worker-1", now=t0)
        assert flaky is not None
        assert flaky.id == "task-flaky"
        assert flaky.attempts == 1
        await update_heartbeat(
            engine,
            "task-flaky",
            "worker-1",
            current_stage="matching",
            now=t0 + timedelta(seconds=5),
        )

        # Worker-2 claims task-healthy and stays alive with fresh heartbeat
        healthy = await claim_next_task(engine, "worker-2", now=t0 + timedelta(seconds=10))
        assert healthy is not None
        assert healthy.id == "task-healthy"
        await update_heartbeat(
            engine, "task-healthy", "worker-2", now=t0 + timedelta(seconds=100)
        )

        # At t0 + 110s: task-flaky heartbeat (t0+5s) is 105s old (>90s), task-healthy is 10s old
        res1 = await reclaim_expired_leases(
            engine, lease_timeout_seconds=90, now=t0 + timedelta(seconds=110)
        )
        assert res1.requeued_ids == ["task-flaky"]
        assert res1.dead_ids == []

        # Worker-3 picks up requeued task-flaky (attempt 2/2) with stage preserved, then crashes too
        flaky_retry = await claim_next_task(engine, "worker-3", now=t0 + timedelta(seconds=115))
        assert flaky_retry is not None
        assert flaky_retry.id == "task-flaky"
        assert flaky_retry.attempts == 2
        assert flaky_retry.current_stage == "matching"

        # Refresh healthy worker so it doesn't expire
        await update_heartbeat(engine, "task-healthy", "worker-2", now=t0 + timedelta(seconds=210))

        # At t0 + 220s: task-flaky expires again at attempts == max_attempts (2/2) -> 'dead'
        res2 = await reclaim_expired_leases(
            engine, lease_timeout_seconds=90, now=t0 + timedelta(seconds=220)
        )
        assert res2.requeued_ids == []
        assert res2.dead_ids == ["task-flaky"]

        # Confirm dead task is never claimed again (no infinite loop)
        assert await claim_next_task(engine, "worker-4", now=t0 + timedelta(seconds=225)) is None

        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT status, error_code, attempts "
                        "FROM import_tasks WHERE id = 'task-flaky'"
                    )
                )
            ).mappings().one()
        assert row["status"] == "dead"
        assert row["error_code"] == "max_attempts_exceeded"
        assert row["attempts"] == 2
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_import_task_cancellation_states(tmp_path: Path) -> None:
    """Queued tasks cancel immediately; running tasks transition to 'cancelling' -> 'cancelled'."""
    db_path = tmp_path / "cancel.db"
    engine = create_sqlite_engine(db_path)
    try:
        await init_queue_schema(engine)
        await enqueue_task(engine, "task-queued")
        await enqueue_task(engine, "task-running")

        # Cancel queued task before claim
        assert await request_cancel(engine, "task-queued") == "cancelled"

        # Next claim skips cancelled task and gets task-running
        claimed = await claim_next_task(engine, "worker-1")
        assert claimed is not None
        assert claimed.id == "task-running"

        # Cancel running task -> 'cancelling', then worker finishes cleanly as 'cancelled'
        assert await request_cancel(engine, "task-running") == "cancelling"
        assert await finish_task(engine, "task-running", "worker-1", status="cancelled")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_online_backup_during_wal_activity(tmp_path: Path) -> None:
    """sqlite3.backup() produces a consistent snapshot while WAL writers are active (SDD-OPS R2)."""
    db_path = tmp_path / "live.db"
    backup_path = tmp_path / "backup.db"
    engine = create_sqlite_engine(db_path)
    try:
        await init_queue_schema(engine)
        for i in range(15):
            await enqueue_task(engine, f"job-{i:02d}")

        # Run online backup in worker thread while async engine also writes concurrently
        async def extra_writes() -> None:
            for i in range(15, 25):
                await enqueue_task(engine, f"job-{i:02d}")
                await asyncio.sleep(0.002)

        await asyncio.gather(
            asyncio.to_thread(run_online_backup, db_path, backup_path),
            extra_writes(),
        )

        # Backup DB must be valid and contain at least the 15 rows written before backup started
        conn = sqlite3.connect(str(backup_path))
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            count = conn.execute("SELECT COUNT(*) FROM import_tasks").fetchone()[0]
        finally:
            conn.close()

        assert integrity == "ok"
        assert count >= 15
    finally:
        await engine.dispose()
