"""SQLite WAL atomic queue claim, heartbeat/lease recovery, and dead-letter spike (Issue #3).

Validates SDD v1.3 §3.2 and docs/decisions.md P1:
- Async SQLAlchemy 2.0 + aiosqlite configured with WAL mode, foreign_keys=ON, busy_timeout=5000,
  and explicit BEGIN IMMEDIATE transactions (disabling Python sqlite3 implicit DEFERRED BEGIN
  that causes immediate SQLITE_BUSY lock-upgrade errors).
- Atomic claim via UPDATE ... WHERE id = (SELECT ...) RETURNING * incrementing attempts.
- Crash recovery via lease expiration (default 90s): crashes count toward attempts; tasks at
  attempts >= max_attempts transition to terminal status 'dead'.
- Graceful cancellation for import_tasks ('queued' -> 'cancelled', 'running' -> 'cancelling').
- Online backup compatibility via sqlite3.backup() under WAL mode (SDD-OPS R2).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

DEFAULT_BUSY_TIMEOUT_MS = 5000
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 15
DEFAULT_LEASE_TIMEOUT_SECONDS = 90
DEFAULT_MAX_ATTEMPTS = 3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS import_tasks (
    id TEXT PRIMARY KEY,
    input_type TEXT NOT NULL DEFAULT 'text',
    status TEXT NOT NULL DEFAULT 'queued',
    current_stage TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    worker_id TEXT,
    error_code TEXT,
    error_message TEXT,
    heartbeat_at TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_import_tasks_queue
    ON import_tasks(status, created_at);
"""


@dataclass(frozen=True)
class ClaimedTask:
    id: str
    status: str
    current_stage: str
    attempts: int
    max_attempts: int
    worker_id: str
    heartbeat_at: str


@dataclass(frozen=True)
class ClaimedRun:
    id: str
    status: str
    current_stage: str
    attempts: int
    max_attempts: int
    worker_id: str
    heartbeat_at: str


@dataclass(frozen=True)
class ReclaimResult:
    requeued_ids: list[str]
    dead_ids: list[str]


def _utc_iso(dt: datetime | None = None) -> str:
    val = dt or datetime.now(UTC)
    if val.tzinfo is None:
        val = val.replace(tzinfo=UTC)
    return val.astimezone(UTC).isoformat()


def create_sqlite_engine(
    db_path: str | Path,
    *,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> AsyncEngine:
    """Create an async SQLite engine with WAL, busy_timeout, and explicit BEGIN IMMEDIATE."""
    path = Path(db_path)
    timeout_sec = max(busy_timeout_ms / 1000.0, 0.05)

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{path}",
        connect_args={
            "timeout": timeout_sec,
            # Disable sqlite3 module's implicit DEFERRED BEGIN so SQLAlchemy's begin event
            # controls transaction start explicitly with BEGIN IMMEDIATE.
            "isolation_level": None,
        },
        pool_pre_ping=False,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()

    @event.listens_for(engine.sync_engine, "begin")
    def _emit_begin_immediate(conn) -> None:
        # Acquire RESERVED write lock immediately so SQLite honors busy_timeout cleanly
        # instead of throwing immediate SQLITE_BUSY on DEFERRED -> RESERVED upgrade.
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


async def init_queue_schema(engine: AsyncEngine) -> None:
    """Initialize the import_tasks table and queue index."""
    async with engine.begin() as conn:
        for stmt in SCHEMA_SQL.strip().split(";"):
            stmt_clean = stmt.strip()
            if stmt_clean:
                await conn.exec_driver_sql(stmt_clean)


async def enqueue_task(
    engine: AsyncEngine,
    task_id: str,
    *,
    input_type: str = "text",
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    created_at: datetime | None = None,
) -> None:
    """Insert a new queued import task in a short transaction."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO import_tasks (
                    id, input_type, status, current_stage, attempts, max_attempts, created_at
                )
                VALUES (:id, :input_type, 'queued', 'queued', 0, :max_attempts, :created_at)
                """
            ),
            {
                "id": task_id,
                "input_type": input_type,
                "max_attempts": max_attempts,
                "created_at": _utc_iso(created_at),
            },
        )


async def claim_next_task(
    engine: AsyncEngine,
    worker_id: str,
    *,
    now: datetime | None = None,
) -> ClaimedTask | None:
    """Atomically claim the oldest eligible queued task using BEGIN IMMEDIATE + RETURNING."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        result = await conn.execute(
            text(
                """
                UPDATE import_tasks
                SET status = 'running',
                    worker_id = :worker_id,
                    heartbeat_at = :now,
                    attempts = attempts + 1
                WHERE id = (
                    SELECT id FROM import_tasks
                    WHERE status = 'queued' AND attempts < max_attempts
                    ORDER BY created_at ASC, id ASC
                    LIMIT 1
                )
                RETURNING id, status, current_stage, attempts, max_attempts, worker_id, heartbeat_at
                """
            ),
            {"worker_id": worker_id, "now": now_iso},
        )
        row = result.mappings().first()
        if row is None:
            return None
        return ClaimedTask(
            id=row["id"],
            status=row["status"],
            current_stage=row["current_stage"],
            attempts=row["attempts"],
            max_attempts=row["max_attempts"],
            worker_id=row["worker_id"],
            heartbeat_at=row["heartbeat_at"],
        )


async def update_heartbeat(
    engine: AsyncEngine,
    task_id: str,
    worker_id: str,
    *,
    current_stage: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Refresh task heartbeat (and optionally advance current_stage) if owned by worker_id."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        if current_stage is not None:
            res = await conn.execute(
                text(
                    """
                    UPDATE import_tasks
                    SET heartbeat_at = :now, current_stage = :stage
                    WHERE id = :id
                      AND worker_id = :worker_id
                      AND status IN ('running', 'cancelling')
                    """
                ),
                {"now": now_iso, "stage": current_stage, "id": task_id, "worker_id": worker_id},
            )
        else:
            res = await conn.execute(
                text(
                    """
                    UPDATE import_tasks
                    SET heartbeat_at = :now
                    WHERE id = :id
                      AND worker_id = :worker_id
                      AND status IN ('running', 'cancelling')
                    """
                ),
                {"now": now_iso, "id": task_id, "worker_id": worker_id},
            )
        return (res.rowcount or 0) > 0


async def request_cancel(
    engine: AsyncEngine,
    task_id: str,
    *,
    now: datetime | None = None,
) -> str | None:
    """Cancel a queued task immediately or mark a running task as 'cancelling'."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                UPDATE import_tasks
                SET status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE 'cancelling' END,
                    finished_at = CASE WHEN status = 'queued' THEN :now ELSE finished_at END
                WHERE id = :id AND status IN ('queued', 'running')
                RETURNING status
                """
            ),
            {"id": task_id, "now": now_iso},
        )
        row = res.first()
        return row[0] if row else None


async def finish_task(
    engine: AsyncEngine,
    task_id: str,
    worker_id: str,
    *,
    status: str = "completed",
    error_code: str | None = None,
    error_message: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Mark a claimed task as completed, failed, or cancelled."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                UPDATE import_tasks
                SET status = :status,
                    current_stage = :status,
                    error_code = :error_code,
                    error_message = COALESCE(:error_message, error_message),
                    finished_at = :now
                WHERE id = :id AND worker_id = :worker_id AND status IN ('running', 'cancelling')
                """
            ),
            {
                "status": status,
                "error_code": error_code,
                "error_message": error_message,
                "now": now_iso,
                "id": task_id,
                "worker_id": worker_id,
            },
        )
        return (res.rowcount or 0) > 0


async def is_task_cancelling(engine: AsyncEngine, task_id: str) -> bool:
    """Return True if an import_task has been marked cancelling or cancelled."""
    async with engine.begin() as conn:
        res = await conn.execute(
            text("SELECT status FROM import_tasks WHERE id = :id"),
            {"id": task_id},
        )
        row = res.first()
        return bool(row and row[0] in ("cancelling", "cancelled"))


async def claim_next_run(
    engine: AsyncEngine,
    worker_id: str,
    *,
    now: datetime | None = None,
) -> ClaimedRun | None:
    """Atomically claim the oldest eligible queued search_run using BEGIN IMMEDIATE."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        result = await conn.execute(
            text(
                """
                UPDATE search_runs
                SET status = 'running',
                    worker_id = :worker_id,
                    heartbeat_at = :now,
                    attempts = attempts + 1
                WHERE id = (
                    SELECT id FROM search_runs
                    WHERE status = 'queued' AND attempts < max_attempts
                    ORDER BY started_at ASC, id ASC
                    LIMIT 1
                )
                RETURNING id, status, current_stage, attempts, max_attempts, worker_id, heartbeat_at
                """
            ),
            {"worker_id": worker_id, "now": now_iso},
        )
        row = result.mappings().first()
        if row is None:
            return None
        return ClaimedRun(
            id=row["id"],
            status=row["status"],
            current_stage=row["current_stage"],
            attempts=row["attempts"],
            max_attempts=row["max_attempts"],
            worker_id=row["worker_id"],
            heartbeat_at=row["heartbeat_at"],
        )


async def update_run_heartbeat(
    engine: AsyncEngine,
    run_id: str,
    worker_id: str,
    *,
    current_stage: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Refresh search_run heartbeat (and optionally current_stage) if owned by worker_id."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        if current_stage is not None:
            res = await conn.execute(
                text(
                    """
                    UPDATE search_runs
                    SET heartbeat_at = :now, current_stage = :stage
                    WHERE id = :id
                      AND worker_id = :worker_id
                      AND status IN ('running', 'cancelling')
                    """
                ),
                {"now": now_iso, "stage": current_stage, "id": run_id, "worker_id": worker_id},
            )
        else:
            res = await conn.execute(
                text(
                    """
                    UPDATE search_runs
                    SET heartbeat_at = :now
                    WHERE id = :id
                      AND worker_id = :worker_id
                      AND status IN ('running', 'cancelling')
                    """
                ),
                {"now": now_iso, "id": run_id, "worker_id": worker_id},
            )
        return (res.rowcount or 0) > 0


async def request_cancel_run(
    engine: AsyncEngine,
    run_id: str,
    *,
    now: datetime | None = None,
) -> str | None:
    """Cancel a queued search_run immediately or mark a running search_run as 'cancelling'."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                UPDATE search_runs
                SET status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE 'cancelling' END,
                    finished_at = CASE WHEN status = 'queued' THEN :now ELSE finished_at END
                WHERE id = :id AND status IN ('queued', 'running')
                RETURNING status
                """
            ),
            {"id": run_id, "now": now_iso},
        )
        row = res.first()
        return row[0] if row else None


async def is_run_cancelling(engine: AsyncEngine, run_id: str) -> bool:
    """Return True if a search_run has been marked cancelling or cancelled."""
    async with engine.begin() as conn:
        res = await conn.execute(
            text("SELECT status FROM search_runs WHERE id = :id"),
            {"id": run_id},
        )
        row = res.first()
        return bool(row and row[0] in ("cancelling", "cancelled"))


async def finish_run(
    engine: AsyncEngine,
    run_id: str,
    worker_id: str,
    *,
    status: str = "completed",
    now: datetime | None = None,
) -> bool:
    """Mark a claimed search_run as completed, failed, or cancelled."""
    now_iso = _utc_iso(now)
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                UPDATE search_runs
                SET status = :status,
                    current_stage = :status,
                    finished_at = :now
                WHERE id = :id AND worker_id = :worker_id AND status IN ('running', 'cancelling')
                """
            ),
            {
                "status": status,
                "now": now_iso,
                "id": run_id,
                "worker_id": worker_id,
            },
        )
        return (res.rowcount or 0) > 0


async def reclaim_expired_run_leases(
    engine: AsyncEngine,
    *,
    lease_timeout_seconds: int = DEFAULT_LEASE_TIMEOUT_SECONDS,
    now: datetime | None = None,
) -> ReclaimResult:
    """Recover search_runs with expired heartbeats; crashes count toward attempts -> 'dead'."""
    ref_time = now or datetime.now(UTC)
    if ref_time.tzinfo is None:
        ref_time = ref_time.replace(tzinfo=UTC)
    cutoff_iso = _utc_iso(ref_time - timedelta(seconds=lease_timeout_seconds))
    now_iso = _utc_iso(ref_time)

    async with engine.begin() as conn:
        req_res = await conn.execute(
            text(
                """
                UPDATE search_runs
                SET status = 'queued',
                    worker_id = NULL,
                    heartbeat_at = NULL
                WHERE status IN ('running', 'cancelling')
                  AND heartbeat_at < :cutoff
                  AND attempts < max_attempts
                RETURNING id
                """
            ),
            {"cutoff": cutoff_iso},
        )
        requeued_ids = [r[0] for r in req_res.fetchall()]

        dead_res = await conn.execute(
            text(
                """
                UPDATE search_runs
                SET status = 'dead',
                    worker_id = NULL,
                    finished_at = :now
                WHERE status IN ('running', 'cancelling')
                  AND heartbeat_at < :cutoff
                  AND attempts >= max_attempts
                RETURNING id
                """
            ),
            {"cutoff": cutoff_iso, "now": now_iso},
        )
        dead_ids = [r[0] for r in dead_res.fetchall()]

    return ReclaimResult(requeued_ids=requeued_ids, dead_ids=dead_ids)


async def reclaim_expired_leases(
    engine: AsyncEngine,
    *,
    lease_timeout_seconds: int = DEFAULT_LEASE_TIMEOUT_SECONDS,
    now: datetime | None = None,
) -> ReclaimResult:
    """Recover tasks with expired heartbeats; crashes count toward attempts -> 'dead' at limit."""
    ref_time = now or datetime.now(UTC)
    if ref_time.tzinfo is None:
        ref_time = ref_time.replace(tzinfo=UTC)
    cutoff_iso = _utc_iso(ref_time - timedelta(seconds=lease_timeout_seconds))
    now_iso = _utc_iso(ref_time)

    async with engine.begin() as conn:
        # 1. Requeue expired tasks that still have remaining attempts (preserving current_stage)
        req_res = await conn.execute(
            text(
                """
                UPDATE import_tasks
                SET status = 'queued',
                    worker_id = NULL,
                    heartbeat_at = NULL
                WHERE status IN ('running', 'cancelling')
                  AND heartbeat_at < :cutoff
                  AND attempts < max_attempts
                RETURNING id
                """
            ),
            {"cutoff": cutoff_iso},
        )
        requeued_ids = [r[0] for r in req_res.fetchall()]

        # 2. Move exhausted tasks (attempts >= max_attempts) to terminal 'dead' state
        dead_res = await conn.execute(
            text(
                """
                UPDATE import_tasks
                SET status = 'dead',
                    worker_id = NULL,
                    error_code = 'max_attempts_exceeded',
                    finished_at = :now
                WHERE status IN ('running', 'cancelling')
                  AND heartbeat_at < :cutoff
                  AND attempts >= max_attempts
                RETURNING id
                """
            ),
            {"cutoff": cutoff_iso, "now": now_iso},
        )
        dead_ids = [r[0] for r in dead_res.fetchall()]

    return ReclaimResult(requeued_ids=requeued_ids, dead_ids=dead_ids)


def run_online_backup(src_db_path: str | Path, dst_db_path: str | Path) -> None:
    """Perform a consistent online SQLite backup while WAL writers are active."""
    src = sqlite3.connect(str(src_db_path), timeout=5.0)
    dst = sqlite3.connect(str(dst_db_path))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
