"""Server-Sent Events (SSE) tailing helpers over SQLite task_events (SDD v1.3 §3.1)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.task_events import (
    TERMINAL_EVENT_TYPE,
    TERMINAL_STATUSES,
    fetch_task_events_after,
)


def format_sse_event(
    event_id: int | None,
    event_type: str,
    data: dict[str, Any],
) -> str:
    """Format a single SSE frame with optional id, event name, and JSON data."""
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_type}")
    lines.append(f"data: {json.dumps(data, ensure_ascii=False)}")
    return "\n".join(lines) + "\n\n"


def parse_last_event_id(header_value: str | None) -> int:
    """Parse Last-Event-ID header into a non-negative integer cursor."""
    if header_value is None or not header_value.strip():
        return 0
    try:
        parsed = int(header_value.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Last-Event-ID header",
        ) from exc
    if parsed < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Last-Event-ID header",
        )
    return parsed


def build_task_events_stream(
    request: Request,
    engine: AsyncEngine,
    *,
    stream_type: str,
    stream_id: str,
    last_event_id: int,
    get_status_fn: Callable[[], Awaitable[str | None]],
    poll_interval_seconds: float = 0.5,
) -> StreamingResponse:
    """Create a StreamingResponse tailing task_events until stream_closed or terminal status."""

    async def _event_generator() -> AsyncIterator[str]:
        cursor = last_event_id
        while True:
            if await request.is_disconnected():
                return

            events = await fetch_task_events_after(
                engine,
                stream_type,
                stream_id,
                after_id=cursor,
            )
            for ev in events:
                cursor = ev.id
                yield format_sse_event(ev.id, ev.event_type, ev.payload)
                if ev.event_type == TERMINAL_EVENT_TYPE:
                    return

            if not events:
                current_status = await get_status_fn()
                if current_status is None:
                    return
                if current_status in TERMINAL_STATUSES:
                    # Final drain in case stream_closed was written concurrently.
                    tail_events = await fetch_task_events_after(
                        engine,
                        stream_type,
                        stream_id,
                        after_id=cursor,
                    )
                    for ev in tail_events:
                        cursor = ev.id
                        yield format_sse_event(ev.id, ev.event_type, ev.payload)
                        if ev.event_type == TERMINAL_EVENT_TYPE:
                            return
                    yield format_sse_event(
                        None,
                        TERMINAL_EVENT_TYPE,
                        {"status": current_status},
                    )
                    return

            await asyncio.sleep(poll_interval_seconds)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
