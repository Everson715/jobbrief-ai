"""Search runs endpoints: listing, enqueue, schedule, estimation, cancel, and SSE."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.orm import selectinload

from app.api.deps import AppEngine, AppSettings, DbSession
from app.api.v1.sse import build_task_events_stream, parse_last_event_id
from app.db.sqlite_queue import request_cancel_run
from app.db.task_events import (
    STREAM_TYPE_SEARCH_RUN,
    TERMINAL_EVENT_TYPE,
    append_task_event,
)
from app.models import CandidateProfile, CompanyBoard, SearchRun
from app.services.catalog import load_ats_catalog
from app.services.cost_estimator import (
    RunCostEstimateRequest,
    RunCostEstimateResponse,
    estimate_run_cost,
)
from app.services.notifications import AlertDigestResponse, build_high_fit_digest
from app.services.scheduler import (
    ScheduleConfig,
    get_schedule_config,
    save_schedule_config,
)

router = APIRouter(prefix="/runs", tags=["runs"])


class RunSourceLogResponse(BaseModel):
    id: str
    company_board_id: str | None = None
    source_id: str
    stage: str
    status: str
    raw_count: int
    new_count: int
    duplicate_count: int
    error_message: str | None = None
    started_at: datetime
    duration_ms: int


class SearchRunResponse(BaseModel):
    id: str
    profile_id: str
    profile_version: int
    trigger_type: str
    status: str
    current_stage: str
    attempts: int
    max_attempts: int
    worker_id: str | None = None
    total_tokens_in: int
    total_tokens_out: int
    estimated_cost_usd: float
    metrics_json: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None = None
    source_logs: list[RunSourceLogResponse] = []


class SearchRunListResponse(BaseModel):
    items: list[SearchRunResponse]
    total: int
    limit: int
    offset: int


class SearchRunCreateRequest(BaseModel):
    max_jobs_to_evaluate: int | None = None
    max_briefings: int | None = None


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


def _to_run_response(run: SearchRun) -> SearchRunResponse:
    return SearchRunResponse(
        id=run.id,
        profile_id=run.profile_id,
        profile_version=run.profile_version,
        trigger_type=run.trigger_type,
        status=run.status,
        current_stage=run.current_stage,
        attempts=run.attempts,
        max_attempts=run.max_attempts,
        worker_id=run.worker_id,
        total_tokens_in=run.total_tokens_in,
        total_tokens_out=run.total_tokens_out,
        estimated_cost_usd=run.estimated_cost_usd,
        metrics_json=run.metrics_json or {},
        started_at=run.started_at,
        finished_at=run.finished_at,
        source_logs=[
            RunSourceLogResponse(
                id=log.id,
                company_board_id=log.company_board_id,
                source_id=log.source_id,
                stage=log.stage,
                status=log.status,
                raw_count=log.raw_count,
                new_count=log.new_count,
                duplicate_count=log.duplicate_count,
                error_message=log.error_message,
                started_at=log.started_at,
                duration_ms=log.duration_ms,
            )
            for log in sorted(run.source_logs, key=lambda item: item.started_at)
        ],
    )


@router.get("", response_model=SearchRunListResponse)
async def list_runs(
    session: DbSession,
    run_status: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SearchRunListResponse:
    stmt = select(SearchRun).options(selectinload(SearchRun.source_logs))
    count_stmt = select(func.count(SearchRun.id))

    if run_status:
        statuses = [s.strip() for s in run_status.split(",") if s.strip()]
        if statuses:
            stmt = stmt.where(SearchRun.status.in_(statuses))
            count_stmt = count_stmt.where(SearchRun.status.in_(statuses))

    total = int((await session.execute(count_stmt)).scalar_one() or 0)
    rows = (
        await session.scalars(
            stmt.order_by(SearchRun.started_at.desc()).offset(offset).limit(limit)
        )
    ).all()

    return SearchRunListResponse(
        items=[_to_run_response(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=SearchRunResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_run(
    session: DbSession,
    payload: Annotated[SearchRunCreateRequest | None, Body()] = None,
) -> SearchRunResponse:
    profile = await session.scalar(
        select(CandidateProfile).order_by(CandidateProfile.updated_at.desc()).limit(1)
    )
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found",
        )

    req = payload or SearchRunCreateRequest()
    run = SearchRun(
        profile_id=profile.id,
        profile_version=profile.version,
        trigger_type="manual",
        status="queued",
        current_stage="queued",
        search_plan_json={
            "max_jobs_to_evaluate": req.max_jobs_to_evaluate,
            "max_briefings": req.max_briefings,
        },
    )
    session.add(run)
    await session.commit()

    loaded = await session.scalar(
        select(SearchRun)
        .where(SearchRun.id == run.id)
        .options(selectinload(SearchRun.source_logs))
    )
    assert loaded is not None
    return _to_run_response(loaded)


@router.get("/schedule", response_model=ScheduleConfig)
async def get_run_schedule(session: DbSession) -> ScheduleConfig:
    return await get_schedule_config(session)


@router.put("/schedule", response_model=ScheduleConfig)
async def update_run_schedule(
    payload: ScheduleConfig,
    session: DbSession,
) -> ScheduleConfig:
    updated = await save_schedule_config(session, payload)
    await session.commit()
    return updated


@router.get("/alerts/preview", response_model=AlertDigestResponse)
async def preview_high_fit_alerts(
    session: DbSession,
    min_fit_score: Annotated[int, Query(ge=0, le=100)] = 85,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> AlertDigestResponse:
    return await build_high_fit_digest(
        session,
        min_fit_score=min_fit_score,
        limit=limit,
    )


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
