"""Jobs endpoints: listing with filters, detail, status transitions, and re-evaluation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import DbSession
from app.api.v1.schemas import (
    BatchReevaluateRequest,
    BatchReevaluateResponse,
    CompanyBriefingResponse,
    CompanySummary,
    ImportTextRequest,
    ImportUrlRequest,
    JobDetailResponse,
    JobEvaluationSummary,
    JobListItem,
    JobListResponse,
    JobSourceResponse,
    JobStatusHistoryResponse,
    JobStatusUpdateRequest,
    JobStatusUpdateResponse,
    TaskResponse,
)
from app.db.session import transition_job_status
from app.models import (
    JOB_USER_STATUSES,
    CandidateProfile,
    CompanyBriefing,
    ImportTask,
    Job,
    JobEvaluation,
    JobSource,
    utc_now,
)
from app.services.career_prep import (
    InterviewPrepResult,
    ResumeTailoringResult,
    generate_interview_prep,
    generate_resume_tailoring,
)

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _latest_evaluation(
    evaluations: list[JobEvaluation],
    current_profile_version: int | None,
) -> JobEvaluationSummary | None:
    if not evaluations:
        return None
    latest = max(evaluations, key=lambda ev: _ensure_utc(ev.evaluated_at))
    is_stale = (
        current_profile_version is not None
        and latest.profile_version < current_profile_version
    )
    return JobEvaluationSummary(
        id=latest.id,
        fit_score=latest.fit_score,
        recommendation=latest.recommendation,
        profile_version=latest.profile_version,
        prompt_version=latest.prompt_version,
        model_used=latest.model_used,
        analysis_json=latest.analysis_json or {},
        evaluated_at=latest.evaluated_at,
        is_stale=is_stale,
    )


def _to_briefing_response(briefing: CompanyBriefing) -> CompanyBriefingResponse:
    is_expired = _ensure_utc(briefing.expires_at) < utc_now()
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
        is_expired=is_expired,
    )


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


@router.get("", response_model=JobListResponse)
async def list_jobs(
    session: DbSession,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    source: Annotated[str | None, Query()] = None,
    remote_type: Annotated[str | None, Query()] = None,
    user_status: Annotated[str | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    salary_min: Annotated[float | None, Query(ge=0)] = None,
    stale_evaluation: Annotated[bool | None, Query()] = None,
    suspected_injection: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListResponse:
    stmt = select(Job).options(
        selectinload(Job.company),
        selectinload(Job.evaluations),
    )

    if user_status is not None:
        statuses = [s.strip() for s in user_status.split(",") if s.strip()]
        invalid = [s for s in statuses if s not in JOB_USER_STATUSES]
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid user_status values: {invalid}",
            )
        if statuses:
            stmt = stmt.where(Job.user_status.in_(statuses))

    if source is not None:
        stmt = stmt.where(Job.sources.any(JobSource.source_id == source))
    if remote_type is not None:
        stmt = stmt.where(Job.remote_type == remote_type)
    if is_active is not None:
        stmt = stmt.where(Job.is_active.is_(is_active))
    if salary_min is not None:
        stmt = stmt.where(
            or_(Job.salary_max >= salary_min, Job.salary_min >= salary_min)
        )
    if suspected_injection is not None:
        stmt = stmt.where(Job.suspected_injection.is_(suspected_injection))

    stmt = stmt.order_by(Job.last_seen_at.desc())

    profile_version = (
        await session.execute(
            select(CandidateProfile.version)
            .order_by(CandidateProfile.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    jobs = list((await session.execute(stmt)).scalars().all())

    filtered: list[tuple[Job, JobEvaluationSummary | None]] = []
    for job in jobs:
        ev = _latest_evaluation(job.evaluations, profile_version)
        if min_score is not None and (ev is None or ev.fit_score < min_score):
            continue
        if stale_evaluation is not None and (ev is None or ev.is_stale != stale_evaluation):
            continue
        filtered.append((job, ev))

    total = len(filtered)
    page = filtered[offset : offset + limit]

    company_ids = {job.company_id for job, _ in page}
    briefing_by_company: dict[str, str] = {}
    if company_ids:
        briefings = (
            await session.execute(
                select(CompanyBriefing)
                .where(
                    CompanyBriefing.company_id.in_(company_ids),
                    CompanyBriefing.is_superseded.is_(False),
                )
                .order_by(CompanyBriefing.generated_at.desc())
            )
        ).scalars().all()
        for b in briefings:
            briefing_by_company.setdefault(b.company_id, b.briefing_status)

    items = [
        JobListItem(
            id=job.id,
            title=job.title,
            location_raw=job.location_raw,
            remote_type=job.remote_type,
            seniority=job.seniority,
            salary_raw=job.salary_raw,
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            salary_currency=job.salary_currency,
            salary_period=job.salary_period,
            canonical_url=job.canonical_url,
            user_status=job.user_status,
            suspected_injection=job.suspected_injection,
            is_active=job.is_active,
            posted_at=job.posted_at,
            first_seen_at=job.first_seen_at,
            last_seen_at=job.last_seen_at,
            company=CompanySummary(
                id=job.company.id,
                name=job.company.name,
                slug=job.company.slug,
                canonical_domain=job.company.canonical_domain,
            ),
            evaluation=ev,
            briefing_status=briefing_by_company.get(job.company_id),
        )
        for job, ev in page
    ]

    return JobListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/{job_id}", response_model=JobDetailResponse)
async def get_job_detail(
    job_id: str,
    session: DbSession,
) -> JobDetailResponse:
    job = (
        await session.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(
                selectinload(Job.company),
                selectinload(Job.sources),
                selectinload(Job.evaluations),
                selectinload(Job.status_history),
            )
        )
    ).scalar_one_or_none()

    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    profile_version = (
        await session.execute(
            select(CandidateProfile.version)
            .order_by(CandidateProfile.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    ev = _latest_evaluation(job.evaluations, profile_version)

    active_briefing = (
        await session.execute(
            select(CompanyBriefing)
            .where(
                CompanyBriefing.company_id == job.company_id,
                CompanyBriefing.is_superseded.is_(False),
            )
            .order_by(CompanyBriefing.generated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    history_sorted = sorted(job.status_history, key=lambda h: _ensure_utc(h.changed_at))

    return JobDetailResponse(
        id=job.id,
        title=job.title,
        location_raw=job.location_raw,
        remote_type=job.remote_type,
        seniority=job.seniority,
        salary_raw=job.salary_raw,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_currency=job.salary_currency,
        salary_period=job.salary_period,
        canonical_url=job.canonical_url,
        user_status=job.user_status,
        suspected_injection=job.suspected_injection,
        is_active=job.is_active,
        posted_at=job.posted_at,
        first_seen_at=job.first_seen_at,
        last_seen_at=job.last_seen_at,
        company=CompanySummary(
            id=job.company.id,
            name=job.company.name,
            slug=job.company.slug,
            canonical_domain=job.company.canonical_domain,
        ),
        evaluation=ev,
        briefing_status=active_briefing.briefing_status if active_briefing else None,
        description_md=job.description_md,
        user_notes=job.user_notes,
        injection_signals_json=job.injection_signals_json or [],
        missed_runs_count=job.missed_runs_count,
        closed_at=job.closed_at,
        sources=[
            JobSourceResponse(
                id=s.id,
                source_id=s.source_id,
                external_id=s.external_id,
                source_url=s.source_url,
                collected_at=s.collected_at,
            )
            for s in job.sources
        ],
        status_history=[
            JobStatusHistoryResponse(
                id=h.id,
                from_status=h.from_status,
                to_status=h.to_status,
                note=h.note,
                changed_at=h.changed_at,
            )
            for h in history_sorted
        ],
        briefing=_to_briefing_response(active_briefing) if active_briefing else None,
    )


@router.get("/{job_id}/tailor-resume", response_model=ResumeTailoringResult)
async def tailor_resume_for_job(
    job_id: str,
    session: DbSession,
) -> ResumeTailoringResult:
    job = (
        await session.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.company), selectinload(Job.evaluations))
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    profile = (
        await session.execute(
            select(CandidateProfile).order_by(CandidateProfile.updated_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found",
        )

    latest_eval = (
        max(job.evaluations, key=lambda ev: _ensure_utc(ev.evaluated_at))
        if job.evaluations
        else None
    )
    return generate_resume_tailoring(
        job=job,
        company_name=job.company.name,
        profile=profile,
        evaluation=latest_eval,
    )


@router.get("/{job_id}/interview-prep", response_model=InterviewPrepResult)
async def interview_prep_for_job(
    job_id: str,
    session: DbSession,
) -> InterviewPrepResult:
    job = (
        await session.execute(
            select(Job)
            .where(Job.id == job_id)
            .options(selectinload(Job.company), selectinload(Job.evaluations))
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    latest_eval = (
        max(job.evaluations, key=lambda ev: _ensure_utc(ev.evaluated_at))
        if job.evaluations
        else None
    )
    active_briefing = (
        await session.execute(
            select(CompanyBriefing)
            .where(
                CompanyBriefing.company_id == job.company_id,
                CompanyBriefing.is_superseded.is_(False),
            )
            .order_by(CompanyBriefing.generated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    return generate_interview_prep(
        job=job,
        company_name=job.company.name,
        evaluation=latest_eval,
        briefing=active_briefing,
    )


@router.patch("/{job_id}/status", response_model=JobStatusUpdateResponse)
async def update_job_status(
    job_id: str,
    payload: JobStatusUpdateRequest,
    session: DbSession,
) -> JobStatusUpdateResponse:
    if payload.user_status not in JOB_USER_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid user_status {payload.user_status!r}",
        )

    job = (await session.execute(select(Job).where(Job.id == job_id))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    entry = await transition_job_status(
        session,
        job,
        payload.user_status,
        note=payload.note,
    )
    if payload.user_notes is not None:
        job.user_notes = payload.user_notes

    await session.commit()
    await session.refresh(entry)

    return JobStatusUpdateResponse(
        job_id=job.id,
        user_status=job.user_status,
        user_notes=job.user_notes,
        history_entry=JobStatusHistoryResponse(
            id=entry.id,
            from_status=entry.from_status,
            to_status=entry.to_status,
            note=entry.note,
            changed_at=entry.changed_at,
        ),
    )


@router.post(
    "/re-evaluate-stale",
    response_model=BatchReevaluateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def re_evaluate_stale_jobs(
    session: DbSession,
    payload: Annotated[BatchReevaluateRequest | None, Body()] = None,
) -> BatchReevaluateResponse:
    req = payload or BatchReevaluateRequest()
    profile_version = (
        await session.execute(
            select(CandidateProfile.version)
            .order_by(CandidateProfile.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if profile_version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found",
        )

    stmt = select(Job).options(selectinload(Job.evaluations))
    if req.only_active:
        stmt = stmt.where(Job.is_active.is_(True))
    if req.job_ids:
        stmt = stmt.where(Job.id.in_(req.job_ids))
    stmt = stmt.order_by(Job.last_seen_at.desc())

    jobs = list((await session.execute(stmt)).scalars().all())
    explicit_ids = bool(req.job_ids)
    candidates: list[Job] = []
    for job in jobs:
        ev = _latest_evaluation(job.evaluations, profile_version)
        if ev is None:
            if not explicit_ids:
                continue
        else:
            if not ev.is_stale:
                continue
            if req.min_previous_score is not None and ev.fit_score < req.min_previous_score:
                continue
        candidates.append(job)

    already_queued_ids = set(
        (
            await session.scalars(
                select(ImportTask.job_id).where(
                    ImportTask.input_type == "re_evaluate",
                    ImportTask.status.in_(("queued", "running")),
                    ImportTask.job_id.is_not(None),
                )
            )
        ).all()
    )

    task_ids: list[str] = []
    enqueued_job_ids: list[str] = []
    skipped = 0
    for job in candidates:
        if len(enqueued_job_ids) >= req.limit:
            break
        if job.id in already_queued_ids:
            skipped += 1
            continue
        task = ImportTask(
            input_type="re_evaluate",
            job_id=job.id,
            status="queued",
            current_stage="queued",
        )
        session.add(task)
        await session.flush()
        task_ids.append(task.id)
        enqueued_job_ids.append(job.id)
        already_queued_ids.add(job.id)

    await session.commit()
    return BatchReevaluateResponse(
        profile_version=profile_version,
        enqueued_count=len(enqueued_job_ids),
        skipped_already_queued=skipped,
        task_ids=task_ids,
        job_ids=enqueued_job_ids,
    )


@router.post(
    "/{job_id}/re-evaluate",
    response_model=TaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def re_evaluate_job(
    job_id: str,
    session: DbSession,
) -> TaskResponse:
    job = (await session.execute(select(Job).where(Job.id == job_id))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    profile = (
        await session.execute(
            select(CandidateProfile.id)
            .order_by(CandidateProfile.updated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found",
        )

    task = ImportTask(
        input_type="re_evaluate",
        job_id=job.id,
        status="queued",
        current_stage="queued",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return _to_task_response(task)


@router.post(
    "/import-url",
    response_model=TaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def import_job_by_url(
    payload: ImportUrlRequest,
    session: DbSession,
) -> TaskResponse:
    metadata: dict[str, str] = {}
    if payload.company_name:
        metadata["company_name"] = payload.company_name
    if payload.company_domain:
        metadata["company_domain"] = payload.company_domain

    task = ImportTask(
        input_type="url",
        input_url=payload.url,
        input_metadata_json=metadata,
        status="queued",
        current_stage="queued",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return _to_task_response(task)


@router.post(
    "/import-text",
    response_model=TaskResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def import_job_by_text(
    payload: ImportTextRequest,
    session: DbSession,
) -> TaskResponse:
    metadata: dict[str, str] = {}
    if payload.title:
        metadata["title"] = payload.title
    if payload.company_name:
        metadata["company_name"] = payload.company_name
    if payload.company_domain:
        metadata["company_domain"] = payload.company_domain

    task = ImportTask(
        input_type="text",
        input_url=payload.source_url,
        input_text=payload.text,
        input_metadata_json=metadata,
        status="queued",
        current_stage="queued",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return _to_task_response(task)
