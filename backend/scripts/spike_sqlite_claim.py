#!/usr/bin/env python3
"""Runnable CLI spike validating concurrent aiosqlite BEGIN IMMEDIATE claims (Issue #3)."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from app.db.sqlite_queue import (
    claim_next_task,
    create_sqlite_engine,
    enqueue_task,
    finish_task,
    init_queue_schema,
)


async def worker_loop(db_path: Path, worker_id: str, claimed_log: list[tuple[str, str]]) -> None:
    engine = create_sqlite_engine(db_path, busy_timeout_ms=5000)
    try:
        while True:
            task = await claim_next_task(engine, worker_id)
            if task is None:
                break
            claimed_log.append((worker_id, task.id))
            # Simulate short non-DB I/O outside any open transaction
            await asyncio.sleep(0.005)
            await finish_task(engine, task.id, worker_id, status="completed")
    finally:
        await engine.dispose()


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "spike_queue.db"
        setup_engine = create_sqlite_engine(db_path)
        await init_queue_schema(setup_engine)

        total_tasks = 40
        for i in range(total_tasks):
            await enqueue_task(setup_engine, f"task-{i:03d}")
        await setup_engine.dispose()

        claimed_log: list[tuple[str, str]] = []
        await asyncio.gather(
            worker_loop(db_path, "worker-A", claimed_log),
            worker_loop(db_path, "worker-B", claimed_log),
        )

        claimed_ids = [tid for _, tid in claimed_log]
        unique_ids = set(claimed_ids)
        count_a = sum(1 for w, _ in claimed_log if w == "worker-A")
        count_b = sum(1 for w, _ in claimed_log if w == "worker-B")

        print(f"Total enqueued: {total_tasks}")
        print(f"Total claimed:  {len(claimed_ids)} (unique: {len(unique_ids)})")
        print(f"Split:          worker-A={count_a}, worker-B={count_b}")
        assert len(claimed_ids) == total_tasks
        assert len(unique_ids) == total_tasks
        print("OK: zero double-claim under concurrent WAL workers!")


if __name__ == "__main__":
    asyncio.run(main())
