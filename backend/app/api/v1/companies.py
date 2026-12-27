"""Company briefing endpoints: active briefing lookup and P0 refresh enqueue."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import DbSession
from app.api.v1.schemas import CompanyBriefingResponse, TaskResponse
from app.models import Company, CompanyBriefing, ImportTask, utc_now

router = APIRouter(prefix="/companies", tags=["companies"])


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


@router.get("/{company_id}/briefing", response_model=CompanyBriefingResponse)
async def get_company_briefing(
    company_id: str,
    session: DbSession,
) -> CompanyBriefingResponse:
    company = (
        await session.execute(select(Company.id).where(Company.id == company_id))
    ).scalar_one_or_none()
    if company is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    briefing = (
        await session.execute(
            select(CompanyBriefing)
            .where(
                CompanyBriefing.company_id == company_id,
                CompanyBriefing.is_superseded.is_(False),
            )
            .order_by(CompanyBriefing.generated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if briefing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active company briefing not found",
        )

    return CompanyBriefingResponse(
        id=briefing.id,
        company_id=briefing.company_id,
        briefing_status=briefing.briefing_status,
        is_superseded=briefing.is_superseded,
        needs_refresh_on_next_view=briefing.needs_refresh_on_next_view,
        briefing_json=briefing.briefing_json or {},
        verified_sources_json=briefing.verified_sources_json or [],
        total_claims=briefing.total_claims,
        verified_claims=briefing.verified_claims,
        citation_verification_rate=briefing.citation_verification_rate,
        suspected_injection=briefing.suspected_injection,
        model_used=briefing.model_used,
        prompt_version=briefing.prompt_version,
        generated_at=briefing.generated_at,
        expires_at=briefing.expires_at,
        is_expired=_ensure_utc(briefing.expires_at) < utc_now(),
    )


@router.post(
    "/{company_id}/briefing/refresh",
    response_model=TaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def refresh_company_briefing(
    company_id: str,
    session: DbSession,
) -> TaskResponse:
    company = (
        await session.execute(select(Company.id).where(Company.id == company_id))
    ).scalar_one_or_none()
    if company is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    task = ImportTask(
        input_type="briefing_refresh",
        input_metadata_json={"company_id": company_id},
        status="queued",
        current_stage="queued",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)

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
