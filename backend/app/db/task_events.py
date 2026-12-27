"""Append-only task_events helpers and 7-day retention cleanup (SDD v1.3 §3.1 & decisions.md P2)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

STREAM_TYPE_IMPORT_TASK = "import_task"
STREAM_TYPE_SEARCH_RUN = "search_run"
TERMINAL_EVENT_TYPE = "stream_closed"
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "dead"})
DEFAULT_EVENT_RETENTION_DAYS = 7


@dataclass(frozen=True)
class TaskEventRecord:
    """Single event row read from task_events."""

    id: int
    stream_type: str
    stream_id: str
    event_type: str
    payload: dict[str, Any]
    created_at: str


def _utc_iso(dt: datetime | None = None) -> str:
    val = dt or datetime.now(UTC)
    if val.tzinfo is None:
        val = val.replace(tzinfo=UTC)
    return val.astimezone(UTC).isoformat()


async def append_task_event(
    engine: AsyncEngine,
    stream_type: str,
    stream_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    *,
    now: datetime | None = None,
) -> int:
    """Append an event to task_events in a short BEGIN IMMEDIATE transaction and return its id."""
    now_iso = _utc_iso(now)
    payload_str = json.dumps(payload or {}, ensure_ascii=False)
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                INSERT INTO task_events (
                    stream_type, stream_id, event_type, payload_json, created_at
                )
                VALUES (:stream_type, :stream_id, :event_type, :payload_json, :created_at)
                RETURNING id
                """
            ),
            {
                "stream_type": stream_type,
                "stream_id": stream_id,
                "event_type": event_type,
                "payload_json": payload_str,
                "created_at": now_iso,
            },
        )
        return int(res.scalar_one())


async def fetch_task_events_after(
    engine: AsyncEngine,
    stream_type: str,
    stream_id: str,
    *,
    after_id: int = 0,
    limit: int = 100,
) -> list[TaskEventRecord]:
    """Read task_events for a stream with id > after_id ordered ascending."""
    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                SELECT id, stream_type, stream_id, event_type, payload_json, created_at
                FROM task_events
                WHERE stream_type = :stream_type
                  AND stream_id = :stream_id
                  AND id > :after_id
                ORDER BY id ASC
                LIMIT :limit
                """
            ),
            {
                "stream_type": stream_type,
                "stream_id": stream_id,
                "after_id": after_id,
                "limit": limit,
            },
        )
        rows = res.mappings().all()

    events: list[TaskEventRecord] = []
    for row in rows:
        raw_payload = row["payload_json"]
        if isinstance(raw_payload, str):
            try:
                parsed_payload = json.loads(raw_payload)
            except json.JSONDecodeError:
                parsed_payload = {}
        elif isinstance(raw_payload, dict):
            parsed_payload = raw_payload
        else:
            parsed_payload = {}

        events.append(
            TaskEventRecord(
                id=int(row["id"]),
                stream_type=str(row["stream_type"]),
                stream_id=str(row["stream_id"]),
                event_type=str(row["event_type"]),
                payload=parsed_payload,
                created_at=str(row["created_at"]),
            )
        )
    return events


async def cleanup_expired_task_events(
    engine: AsyncEngine,
    *,
    retention_days: int = DEFAULT_EVENT_RETENTION_DAYS,
    now: datetime | None = None,
) -> int:
    """Delete task_events older than retention_days belonging to closed/terminal streams.

    Never deletes events for streams whose parent task/run is still active
    ('queued', 'running', or 'cancelling').
    """
    ref_time = now or datetime.now(UTC)
    if ref_time.tzinfo is None:
        ref_time = ref_time.replace(tzinfo=UTC)
    cutoff_iso = _utc_iso(ref_time - timedelta(days=retention_days))

    async with engine.begin() as conn:
        res = await conn.execute(
            text(
                """
                DELETE FROM task_events
                WHERE created_at < :cutoff
                  AND (
                    EXISTS (
                        SELECT 1 FROM task_events AS closed
                        WHERE closed.stream_type = task_events.stream_type
                          AND closed.stream_id = task_events.stream_id
                          AND closed.event_type = :terminal_event
                    )
                    OR (
                        task_events.stream_type = :st_import
                        AND NOT EXISTS (
                            SELECT 1 FROM import_tasks AS it
                            WHERE it.id = task_events.stream_id
                              AND it.status IN ('queued', 'running', 'cancelling')
                        )
                    )
                    OR (
                        task_events.stream_type = :st_run
                        AND NOT EXISTS (
                            SELECT 1 FROM search_runs AS sr
                            WHERE sr.id = task_events.stream_id
                              AND sr.status IN ('queued', 'running', 'cancelling')
                        )
                    )
                  )
                """
            ),
            {
                "cutoff": cutoff_iso,
                "terminal_event": TERMINAL_EVENT_TYPE,
                "st_import": STREAM_TYPE_IMPORT_TASK,
                "st_run": STREAM_TYPE_SEARCH_RUN,
            },
        )
        return int(res.rowcount or 0)
