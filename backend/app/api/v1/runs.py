"""Search runs endpoints: cancellation and SSE event streaming."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.api.deps import AppEngine, AppSettings, DbSession
from app.api.v1.sse import build_task_events_stream, parse_last_event_id
from app.db.sqlite_queue import request_cancel_run
from app.db.task_events import (
    STREAM_TYPE_SEARCH_RUN,
    TERMINAL_EVENT_TYPE,
    append_task_event,
)
from app.models import CompanyBoard, SearchRun
from app.services.catalog import load_ats_catalog
from app.services.cost_estimator import (
    RunCostEstimateRequest,
    RunCostEstimateResponse,
    estimate_run_cost,
)

router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("/estimate", response_model=RunCostEstimateResponse)
async def estimate_run(
    session: DbSession,
    settings: AppSettings,
    payload: Annotated[RunCostEstimateRequest | None, Body()] = None,
) -> RunCostEstimateResponse:
    req = payload or RunCostEstimateRequest()
    stmt = select(func.count(CompanyBoard.id)).where(CompanyBoard.is_active.is_(True))
    if req.board_ids:
        stmt = stmt.where(CompanyBoard.id.in_(req.board_ids))
    active_count = int((await session.execute(stmt)).scalar_one() or 0)

    if active_count == 0 and req.include_catalog_boards and not req.board_ids:
        active_count = len(load_ats_catalog().boards)

    return estimate_run_cost(
        settings,
        active_boards_count=active_count,
        max_jobs_to_evaluate=req.max_jobs_to_evaluate,
        max_briefings=req.max_briefings,
        estimated_jobs_per_board=req.estimated_jobs_per_board,
    )


class SearchRunCancelResponse(BaseModel):
    id: str
    status: str
    current_stage: str
    attempts: int
    max_attempts: int
    worker_id: str | None = None
    metrics_json: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None = None


@router.post("/{run_id}/cancel", response_model=SearchRunCancelResponse)
async def cancel_run(
    run_id: str,
    session: DbSession,
    engine: AppEngine,
) -> SearchRunCancelResponse:
    exists = (
        await session.execute(select(SearchRun.id).where(SearchRun.id == run_id))
    ).scalar_one_or_none()
    await session.rollback()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Search run not found")

    new_status = await request_cancel_run(engine, run_id)
    if new_status is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Search run cannot be cancelled in its current state",
        )

    if new_status == "cancelled":
        await append_task_event(
            engine,
            STREAM_TYPE_SEARCH_RUN,
            run_id,
            TERMINAL_EVENT_TYPE,
            {"status": "cancelled"},
        )

    session.expire_all()
    run = (
        await session.execute(select(SearchRun).where(SearchRun.id == run_id))
    ).scalar_one()
    return SearchRunCancelResponse(
        id=run.id,
        status=run.status,
        current_stage=run.current_stage,
        attempts=run.attempts,
        max_attempts=run.max_attempts,
        worker_id=run.worker_id,
        metrics_json=run.metrics_json or {},
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


@router.get("/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    session: DbSession,
    engine: AppEngine,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse:
    cursor = parse_last_event_id(last_event_id)
    exists = (
        await session.execute(select(SearchRun.id).where(SearchRun.id == run_id))
    ).scalar_one_or_none()
    await session.rollback()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Search run not found")

    async def _get_status() -> str | None:
        async with engine.begin() as conn:
            res = await conn.execute(
                text("SELECT status FROM search_runs WHERE id = :id"),
                {"id": run_id},
            )
            row = res.first()
            return str(row[0]) if row else None

    poll_interval = float(getattr(request.app.state, "sse_poll_interval", 0.5))
    return build_task_events_stream(
        request,
        engine,
        stream_type=STREAM_TYPE_SEARCH_RUN,
        stream_id=run_id,
        last_event_id=cursor,
        get_status_fn=_get_status,
        poll_interval_seconds=poll_interval,
    )
