"""Async SQLite session factory and job status transition helpers."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import get_settings
from app.db.sqlite_queue import DEFAULT_BUSY_TIMEOUT_MS, create_sqlite_engine
from app.models import JOB_USER_STATUSES, Job, JobStatusHistory, utc_now


def create_app_engine(
    db_path: str | Path | None = None,
    *,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
) -> AsyncEngine:
    """Create the application AsyncEngine with WAL, busy_timeout, and BEGIN IMMEDIATE."""
    resolved = Path(db_path) if db_path is not None else get_settings().database_path
    if str(resolved) != ":memory:":
        resolved.parent.mkdir(parents=True, exist_ok=True)
    return create_sqlite_engine(resolved, busy_timeout_ms=busy_timeout_ms)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create an async session factory for short SQLite transactions."""
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def transition_job_status(
    session: AsyncSession,
    job: Job,
    to_status: str,
    *,
    note: str | None = None,
) -> JobStatusHistory:
    """Atomically update jobs.user_status and append a JobStatusHistory record."""
    if to_status not in JOB_USER_STATUSES:
        raise ValueError(
            f"Invalid job status {to_status!r}; expected one of {JOB_USER_STATUSES}"
        )

    from_status = job.user_status
    job.user_status = to_status

    entry = JobStatusHistory(
        job_id=job.id,
        from_status=from_status,
        to_status=to_status,
        note=note,
        changed_at=utc_now(),
    )
    session.add(entry)
    await session.flush()
    return entry
