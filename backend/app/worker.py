"""Isolated async Worker process for JobBrief AI (SDD v1.3 §3.1-3.2, Issue #9).

Runs independent P0 (interactive import_tasks, 2 slots) and P1 (batch search_runs, 1 slot)
loops with atomic SQLite BEGIN IMMEDIATE claims, 15s heartbeats, 90s lease recovery,
concurrency semaphores (LLM, collector, per-domain), 7-day task_events retention, and
terminal stream_closed events for SSE consumers.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings, get_settings
from app.db.session import create_app_engine
from app.db.sqlite_queue import (
    DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    DEFAULT_LEASE_TIMEOUT_SECONDS,
    ClaimedRun,
    ClaimedTask,
    claim_next_run,
    claim_next_task,
    finish_run,
    finish_task,
    is_run_cancelling,
    is_task_cancelling,
    reclaim_expired_leases,
    reclaim_expired_run_leases,
    update_heartbeat,
    update_run_heartbeat,
)
from app.db.task_events import (
    DEFAULT_EVENT_RETENTION_DAYS,
    STREAM_TYPE_IMPORT_TASK,
    STREAM_TYPE_SEARCH_RUN,
    TERMINAL_EVENT_TYPE,
    append_task_event,
    cleanup_expired_task_events,
)

logger = logging.getLogger(__name__)


class TaskCancelledError(Exception):
    """Raised by handlers or detected by the worker when a task/run is cancelled."""


class WorkerConcurrency:
    """Shared concurrency semaphores and per-domain rate throttling for the worker."""

    def __init__(
        self,
        *,
        max_concurrent_llm_calls: int = 3,
        max_concurrent_collectors: int = 4,
        max_per_domain: int = 2,
        min_domain_interval_seconds: float = 0.0,
    ) -> None:
        self.llm_semaphore = asyncio.Semaphore(max_concurrent_llm_calls)
        self.collector_semaphore = asyncio.Semaphore(max_concurrent_collectors)
        self.max_per_domain = max(1, max_per_domain)
        self.min_domain_interval_seconds = max(0.0, min_domain_interval_seconds)
        self._domain_semaphores: dict[str, asyncio.Semaphore] = {}
        self._domain_locks: dict[str, asyncio.Lock] = {}
        self._domain_last_request: dict[str, float] = {}

    @contextlib.asynccontextmanager
    async def domain_slot(self, host: str) -> AsyncIterator[None]:
        normalized = host.strip().lower() or "default"
        sem = self._domain_semaphores.setdefault(
            normalized, asyncio.Semaphore(self.max_per_domain)
        )
        lock = self._domain_locks.setdefault(normalized, asyncio.Lock())

        async with sem:
            if self.min_domain_interval_seconds > 0:
                async with lock:
                    now = time.monotonic()
                    last = self._domain_last_request.get(normalized)
                    if last is not None:
                        wait_for = self.min_domain_interval_seconds - (now - last)
                        if wait_for > 0:
                            await asyncio.sleep(wait_for)
                    self._domain_last_request[normalized] = time.monotonic()
            yield


@dataclass
class WorkerContext:
    """Execution context passed to import_task and search_run handlers."""

    engine: AsyncEngine
    settings: Settings
    concurrency: WorkerConcurrency
    stream_type: str
    stream_id: str
    worker_id: str

    async def emit(self, event_type: str, payload: dict[str, Any] | None = None) -> int:
        return await append_task_event(
            self.engine,
            self.stream_type,
            self.stream_id,
            event_type,
            payload or {},
        )

    async def advance_stage(self, stage: str, payload: dict[str, Any] | None = None) -> None:
        if self.stream_type == STREAM_TYPE_IMPORT_TASK:
            await update_heartbeat(
                self.engine,
                self.stream_id,
                self.worker_id,
                current_stage=stage,
            )
        else:
            await update_run_heartbeat(
                self.engine,
                self.stream_id,
                self.worker_id,
                current_stage=stage,
            )
        event_payload = {"stage": stage, **(payload or {})}
        await self.emit("stage_changed", event_payload)

    async def is_cancelled(self) -> bool:
        if self.stream_type == STREAM_TYPE_IMPORT_TASK:
            return await is_task_cancelling(self.engine, self.stream_id)
        return await is_run_cancelling(self.engine, self.stream_id)


ImportTaskHandler = Callable[[ClaimedTask, WorkerContext], Awaitable[None]]
SearchRunHandler = Callable[[ClaimedRun, WorkerContext], Awaitable[None]]


async def _default_import_handler(task: ClaimedTask, ctx: WorkerContext) -> None:
    from app.services.import_pipeline import process_import_task

    await process_import_task(task, ctx)


async def _default_run_handler(run: ClaimedRun, ctx: WorkerContext) -> None:
    await ctx.advance_stage("planning")
    if await ctx.is_cancelled():
        raise TaskCancelledError("Search run cancelled")


@dataclass
class JobBriefWorker:
    """Isolated async worker executing P0 import_tasks and P1 search_runs."""

    engine: AsyncEngine
    settings: Settings = field(default_factory=get_settings)
    worker_prefix: str = field(
        default_factory=lambda: f"worker-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    )
    p0_slots: int = 2
    p1_slots: int = 1
    poll_interval_seconds: float = 0.5
    heartbeat_interval_seconds: float = float(DEFAULT_HEARTBEAT_INTERVAL_SECONDS)
    lease_timeout_seconds: int = DEFAULT_LEASE_TIMEOUT_SECONDS
    reclaim_interval_seconds: float = 60.0
    retention_interval_seconds: float = 86400.0
    retention_days: int = DEFAULT_EVENT_RETENTION_DAYS
    import_handler: ImportTaskHandler | None = None
    run_handler: SearchRunHandler | None = None
    concurrency: WorkerConcurrency | None = None

    def __post_init__(self) -> None:
        self._stop_event = asyncio.Event()
        if self.import_handler is None:
            self.import_handler = _default_import_handler
        if self.run_handler is None:
            self.run_handler = _default_run_handler
        if self.concurrency is None:
            self.concurrency = WorkerConcurrency(
                max_concurrent_llm_calls=self.settings.max_concurrent_llm_calls,
                max_concurrent_collectors=self.settings.max_concurrent_collectors,
            )

    def request_stop(self) -> None:
        self._stop_event.set()

    async def _sleep_or_stop(self, seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(0.01, seconds))

    async def run_startup_maintenance(self) -> None:
        """Reclaim expired leases and prune expired task_events at startup."""
        await self.reclaim_all_expired_leases()
        deleted = await cleanup_expired_task_events(
            self.engine, retention_days=self.retention_days
        )
        if deleted:
            logger.info("Cleaned up %d expired task_events rows", deleted)

    async def reclaim_all_expired_leases(self) -> tuple[int, int]:
        task_res = await reclaim_expired_leases(
            self.engine, lease_timeout_seconds=self.lease_timeout_seconds
        )
        for dead_id in task_res.dead_ids:
            await append_task_event(
                self.engine,
                STREAM_TYPE_IMPORT_TASK,
                dead_id,
                TERMINAL_EVENT_TYPE,
                {"status": "dead", "error_code": "max_attempts_exceeded"},
            )

        run_res = await reclaim_expired_run_leases(
            self.engine, lease_timeout_seconds=self.lease_timeout_seconds
        )
        for dead_id in run_res.dead_ids:
            await append_task_event(
                self.engine,
                STREAM_TYPE_SEARCH_RUN,
                dead_id,
                TERMINAL_EVENT_TYPE,
                {"status": "dead", "error_code": "max_attempts_exceeded"},
            )
        return (
            len(task_res.requeued_ids) + len(task_res.dead_ids),
            len(run_res.requeued_ids) + len(run_res.dead_ids),
        )

    async def run(self) -> None:
        """Run startup maintenance, then P0/P1 worker loops and periodic maintenance."""
        await self.run_startup_maintenance()

        tasks: list[asyncio.Task[None]] = []
        for idx in range(self.p0_slots):
            tasks.append(asyncio.create_task(self._p0_slot_loop(idx), name=f"p0-slot-{idx}"))
        for idx in range(self.p1_slots):
            tasks.append(asyncio.create_task(self._p1_slot_loop(idx), name=f"p1-slot-{idx}"))
        tasks.append(asyncio.create_task(self._maintenance_loop(), name="worker-maintenance"))

        try:
            await asyncio.gather(*tasks)
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _p0_slot_loop(self, slot_idx: int) -> None:
        slot_worker_id = f"{self.worker_prefix}:p0-{slot_idx}"
        while not self._stop_event.is_set():
            try:
                claimed = await claim_next_task(self.engine, slot_worker_id)
            except Exception:
                logger.exception("Error claiming P0 import_task in %s", slot_worker_id)
                await self._sleep_or_stop(self.poll_interval_seconds)
                continue

            if claimed is None:
                await self._sleep_or_stop(self.poll_interval_seconds)
                continue

            await self._execute_p0_task(claimed, slot_worker_id)

    async def _p1_slot_loop(self, slot_idx: int) -> None:
        slot_worker_id = f"{self.worker_prefix}:p1-{slot_idx}"
        while not self._stop_event.is_set():
            try:
                claimed = await claim_next_run(self.engine, slot_worker_id)
            except Exception:
                logger.exception("Error claiming P1 search_run in %s", slot_worker_id)
                await self._sleep_or_stop(self.poll_interval_seconds)
                continue

            if claimed is None:
                await self._sleep_or_stop(self.poll_interval_seconds)
                continue

            await self._execute_p1_run(claimed, slot_worker_id)

    async def _heartbeat_loop(
        self,
        *,
        stream_type: str,
        stream_id: str,
        worker_id: str,
        stop_hb: asyncio.Event,
    ) -> None:
        while not stop_hb.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    stop_hb.wait(), timeout=max(0.05, self.heartbeat_interval_seconds)
                )
            if stop_hb.is_set():
                break
            try:
                if stream_type == STREAM_TYPE_IMPORT_TASK:
                    await update_heartbeat(self.engine, stream_id, worker_id)
                else:
                    await update_run_heartbeat(self.engine, stream_id, worker_id)
            except Exception:
                logger.exception("Heartbeat failed for %s %s", stream_type, stream_id)

    async def _execute_p0_task(self, claimed: ClaimedTask, slot_worker_id: str) -> None:
        assert self.concurrency is not None
        ctx = WorkerContext(
            engine=self.engine,
            settings=self.settings,
            concurrency=self.concurrency,
            stream_type=STREAM_TYPE_IMPORT_TASK,
            stream_id=claimed.id,
            worker_id=slot_worker_id,
        )
        stop_hb = asyncio.Event()
        hb_task = asyncio.create_task(
            self._heartbeat_loop(
                stream_type=STREAM_TYPE_IMPORT_TASK,
                stream_id=claimed.id,
                worker_id=slot_worker_id,
                stop_hb=stop_hb,
            )
        )

        final_status = "completed"
        error_code: str | None = None
        error_message: str | None = None
        try:
            await ctx.emit("task_started", {"attempts": claimed.attempts})
            assert self.import_handler is not None
            await self.import_handler(claimed, ctx)
            if await ctx.is_cancelled():
                final_status = "cancelled"
        except TaskCancelledError:
            final_status = "cancelled"
        except Exception as exc:
            logger.exception("ImportTask %s failed", claimed.id)
            final_status = "failed"
            error_code = getattr(exc, "error_code", None) or type(exc).__name__
            error_message = str(exc)[:500]
        finally:
            stop_hb.set()
            hb_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await hb_task

        await finish_task(
            self.engine,
            claimed.id,
            slot_worker_id,
            status=final_status,
            error_code=error_code,
            error_message=error_message,
        )
        await append_task_event(
            self.engine,
            STREAM_TYPE_IMPORT_TASK,
            claimed.id,
            TERMINAL_EVENT_TYPE,
            {
                "status": final_status,
                **({"error_code": error_code} if error_code else {}),
            },
        )

    async def _execute_p1_run(self, claimed: ClaimedRun, slot_worker_id: str) -> None:
        assert self.concurrency is not None
        ctx = WorkerContext(
            engine=self.engine,
            settings=self.settings,
            concurrency=self.concurrency,
            stream_type=STREAM_TYPE_SEARCH_RUN,
            stream_id=claimed.id,
            worker_id=slot_worker_id,
        )
        stop_hb = asyncio.Event()
        hb_task = asyncio.create_task(
            self._heartbeat_loop(
                stream_type=STREAM_TYPE_SEARCH_RUN,
                stream_id=claimed.id,
                worker_id=slot_worker_id,
                stop_hb=stop_hb,
            )
        )

        final_status = "completed"
        error_code: str | None = None
        try:
            await ctx.emit("run_started", {"attempts": claimed.attempts})
            assert self.run_handler is not None
            await self.run_handler(claimed, ctx)
            if await ctx.is_cancelled():
                final_status = "cancelled"
        except TaskCancelledError:
            final_status = "cancelled"
        except Exception as exc:
            logger.exception("SearchRun %s failed", claimed.id)
            final_status = "failed"
            error_code = type(exc).__name__
        finally:
            stop_hb.set()
            hb_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await hb_task

        await finish_run(
            self.engine,
            claimed.id,
            slot_worker_id,
            status=final_status,
        )
        await append_task_event(
            self.engine,
            STREAM_TYPE_SEARCH_RUN,
            claimed.id,
            TERMINAL_EVENT_TYPE,
            {
                "status": final_status,
                **({"error_code": error_code} if error_code else {}),
            },
        )

    async def _maintenance_loop(self) -> None:
        last_retention = time.monotonic()
        while not self._stop_event.is_set():
            await self._sleep_or_stop(self.reclaim_interval_seconds)
            if self._stop_event.is_set():
                break
            try:
                await self.reclaim_all_expired_leases()
                now = time.monotonic()
                if now - last_retention >= self.retention_interval_seconds:
                    await cleanup_expired_task_events(
                        self.engine, retention_days=self.retention_days
                    )
                    last_retention = now
            except Exception:
                logger.exception("Error in worker periodic maintenance")


async def run_worker(settings: Settings | None = None) -> None:
    """Entrypoint to run the isolated worker until SIGINT/SIGTERM."""
    resolved = settings or get_settings()
    engine = create_app_engine(resolved.database_path)
    worker = JobBriefWorker(engine=engine, settings=resolved)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, worker.request_stop)

    try:
        await worker.run()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_worker())
