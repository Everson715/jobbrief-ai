"""Import tasks endpoints: list by status, detail lookup, and graceful cancellation."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import AppEngine, DbSession
from app.api.v1.schemas import TaskListResponse, TaskResponse
from app.db.sqlite_queue import request_cancel
from app.models import TASK_STATUSES, ImportTask

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _to_task_response(task: ImportTask) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        input_type=task.input_type,
        input_url=task.input_url,
        input_metadata_json=task.input_metadata_json or {},
        job_id=task.job_id,
        status=task.status,
        current_stage=task.current_stage,
        attempts=task.attempts,
        max_attempts=task.max_attempts,
        error_code=task.error_code,
        error_message=task.error_message,
        worker_id=task.worker_id,
        heartbeat_at=task.heartbeat_at,
        created_at=task.created_at,
        finished_at=task.finished_at,
    )


@router.get("", response_model=TaskListResponse)
async def list_tasks(
    session: DbSession,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TaskListResponse:
    stmt = select(ImportTask)
    count_stmt = select(func.count()).select_from(ImportTask)

    if status_filter is not None:
        statuses = [s.strip() for s in status_filter.split(",") if s.strip()]
        invalid = [s for s in statuses if s not in TASK_STATUSES]
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid task status values: {invalid}",
            )
        if statuses:
            stmt = stmt.where(ImportTask.status.in_(statuses))
            count_stmt = count_stmt.where(ImportTask.status.in_(statuses))

    total = int((await session.execute(count_stmt)).scalar_one())
    rows = (
        await session.execute(
            stmt.order_by(ImportTask.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()

    return TaskListResponse(
        items=[_to_task_response(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: str,
    session: DbSession,
) -> TaskResponse:
    task = (
        await session.execute(select(ImportTask).where(ImportTask.id == task_id))
    ).scalar_one_or_none()
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return _to_task_response(task)


@router.post("/{task_id}/cancel", response_model=TaskResponse)
async def cancel_task(
    task_id: str,
    session: DbSession,
    engine: AppEngine,
) -> TaskResponse:
    exists = (
        await session.execute(select(ImportTask.id).where(ImportTask.id == task_id))
    ).scalar_one_or_none()
    await session.rollback()
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    new_status = await request_cancel(engine, task_id)
    if new_status is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Task cannot be cancelled in its current state",
        )

    # Refresh in a clean query after request_cancel committed on the engine.
    session.expire_all()
    task = (
        await session.execute(select(ImportTask).where(ImportTask.id == task_id))
    ).scalar_one()
    return _to_task_response(task)
