"""Import pipeline orchestrating JobExtractor, CompanyResolver, and SQLite persistence."""

from __future__ import annotations

import hashlib
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import create_session_factory
from app.db.sqlite_queue import ClaimedTask
from app.models import Company, CompanyBoard, ImportTask, Job, JobSource, utc_now
from app.services.company_resolver import CompanyResolver
from app.services.job_extractor import ExtractedJob, JobExtractionError, JobExtractor
from app.worker import TaskCancelledError, WorkerContext


def compute_dedup_fingerprint(
    company_slug: str,
    title: str,
    location_raw: str | None = None,
) -> str:
    """Compute a deterministic SHA-256 deduplication fingerprint for a job posting."""
    normalized = (
        f"{company_slug.strip().lower()}|"
        f"{title.strip().lower()}|"
        f"{(location_raw or '').strip().lower()}"
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


async def persist_extracted_job(
    session: AsyncSession,
    extracted: ExtractedJob,
) -> tuple[Job, Company]:
    """Persist Company, optional CompanyBoard, Job, and JobSource idempotently."""
    now = utc_now()
    resolver = CompanyResolver()
    company = await resolver.resolve_or_create(
        session,
        name=extracted.company_name,
        domain=extracted.company_domain,
    )

    board_id: str | None = None
    if extracted.ats_match is not None:
        ats = extracted.ats_match
        board = await session.scalar(
            select(CompanyBoard).where(
                CompanyBoard.ats_type == ats.ats_type,
                CompanyBoard.ats_token == ats.ats_token,
            )
        )
        if board is None:
            board = CompanyBoard(
                company_id=company.id,
                ats_type=ats.ats_type,
                ats_token=ats.ats_token,
                board_url=ats.board_url,
                is_active=True,
                last_success_at=now,
            )
            session.add(board)
            await session.flush()
        else:
            board.last_success_at = now
        board_id = board.id

    existing_source = await session.scalar(
        select(JobSource).where(
            JobSource.source_id == extracted.source_id,
            JobSource.external_id == extracted.external_id,
        )
    )
    if existing_source is not None:
        existing_job = await session.scalar(select(Job).where(Job.id == existing_source.job_id))
        if existing_job is not None:
            existing_job.last_seen_at = now
            await session.flush()
            return existing_job, company

    fingerprint = compute_dedup_fingerprint(
        company.slug,
        extracted.title,
        extracted.location_raw,
    )
    existing_job = await session.scalar(
        select(Job).where(
            Job.company_id == company.id,
            Job.dedup_fingerprint == fingerprint,
        )
    )
    if existing_job is not None:
        existing_job.last_seen_at = now
        session.add(
            JobSource(
                job_id=existing_job.id,
                source_id=extracted.source_id,
                external_id=extracted.external_id,
                source_url=extracted.canonical_url,
                collected_at=now,
            )
        )
        await session.flush()
        return existing_job, company

    job = Job(
        company_id=company.id,
        company_board_id=board_id,
        dedup_fingerprint=fingerprint,
        title=extracted.title,
        location_raw=extracted.location_raw,
        remote_type=extracted.remote_type,
        seniority=extracted.seniority,
        salary_raw=extracted.salary_raw,
        description_md=extracted.description_md,
        canonical_url=extracted.canonical_url,
        user_status="new",
        suspected_injection=extracted.suspected_injection,
        injection_signals_json=list(extracted.injection_signals),
        is_active=True,
        first_seen_at=now,
        last_seen_at=now,
    )
    session.add(job)
    await session.flush()

    session.add(
        JobSource(
            job_id=job.id,
            source_id=extracted.source_id,
            external_id=extracted.external_id,
            source_url=extracted.canonical_url,
            collected_at=now,
        )
    )
    await session.flush()
    return job, company


async def process_import_task(
    claimed: ClaimedTask,
    ctx: WorkerContext,
    *,
    extractor: JobExtractor | None = None,
) -> None:
    """Execute an ImportTask outside any long-lived DB transaction."""
    session_factory = create_session_factory(ctx.engine)

    # 1. Read task inputs in a short transaction and close before any I/O.
    async with session_factory() as session:
        task_row = await session.scalar(select(ImportTask).where(ImportTask.id == claimed.id))
        if task_row is None:
            raise JobExtractionError("task_not_found", f"ImportTask {claimed.id} not found")
        input_type = task_row.input_type
        input_url = task_row.input_url
        input_text = task_row.input_text
        meta: dict[str, Any] = dict(task_row.input_metadata_json or {})

    if input_type not in {"url", "text"}:
        await ctx.advance_stage("processing", {"input_type": input_type})
        if await ctx.is_cancelled():
            raise TaskCancelledError("Task cancelled")
        return

    resolved_extractor = extractor or JobExtractor()

    # 2. Perform network/LLM extraction without holding any SQLite lock.
    if input_type == "url":
        if not input_url:
            raise JobExtractionError("missing_input_url", "ImportTask has no input_url")
        await ctx.advance_stage("extracting", {"url": input_url})
        host = urlsplit(input_url).hostname or "default"
        async with ctx.concurrency.domain_slot(host):
            extracted = await resolved_extractor.extract_from_url(
                input_url,
                company_name_hint=meta.get("company_name"),
                company_domain_hint=meta.get("company_domain"),
            )
    else:
        if not input_text:
            raise JobExtractionError("missing_input_text", "ImportTask has no input_text")
        await ctx.advance_stage("extracting")
        extracted = await resolved_extractor.extract_from_text(
            input_text,
            title=meta.get("title"),
            company_name=meta.get("company_name"),
            company_domain=meta.get("company_domain"),
            source_url=input_url,
        )

    if await ctx.is_cancelled():
        raise TaskCancelledError("Task cancelled")

    # 3. Persist extracted job in a short transaction.
    async with session_factory() as session:
        job, company = await persist_extracted_job(session, extracted)
        task_row = await session.scalar(select(ImportTask).where(ImportTask.id == claimed.id))
        if task_row is not None:
            task_row.job_id = job.id
        await session.commit()

    await ctx.emit(
        "job_imported",
        {
            "job_id": job.id,
            "company_id": company.id,
            "extraction_method": extracted.extraction_method,
            "suspected_injection": job.suspected_injection,
        },
    )
