"""Two-level job deduplication, run_jobs logging, and board lifecycle (Issue #24)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.collectors.base import CollectedJob, CollectionResult
from app.models import CompanyBoard, Job, JobSource, RunJob, RunSourceLog, utc_now
from app.services.company_resolver import CompanyResolver

DedupLevel = Literal["none", "source_exact", "fingerprint_exact", "trigram_jaccard"]
JobOutcome = Literal["new", "duplicate"]

_NON_ALNUM_SPACE_RE = re.compile(r"[^a-z0-9]+")


def normalize_dedup_text(value: str | None) -> str:
    """Normalize text for deterministic deduplication (NFKD ASCII fold, lowercase, single space)."""
    if not value:
        return ""
    folded = unicodedata.normalize("NFKD", value)
    ascii_only = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return _NON_ALNUM_SPACE_RE.sub(" ", ascii_only.lower()).strip()


def character_trigrams(text: str) -> set[str]:
    """Compute padded character 3-grams over normalized text."""
    normalized = normalize_dedup_text(text)
    if not normalized:
        return set()
    if len(normalized) < 3:
        return {normalized}
    padded = f"  {normalized}  "
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def trigram_jaccard(a: str, b: str) -> float:
    """Compute Jaccard similarity between character trigrams of two strings."""
    ta = character_trigrams(a)
    tb = character_trigrams(b)
    if not ta or not tb:
        return 0.0
    union = ta | tb
    if not union:
        return 0.0
    return len(ta & tb) / len(union)


def compute_normalized_fingerprint(
    company_slug: str,
    title: str,
    location_raw: str | None = None,
) -> str:
    """Compute a deterministic SHA-256 fingerprint over normalized company, title, and location."""
    raw = (
        f"{company_slug.strip().lower()}|"
        f"{normalize_dedup_text(title)}|"
        f"{normalize_dedup_text(location_raw)}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class JobIngestOutcome:
    """Outcome of ingesting a single CollectedJob."""

    job_id: str
    company_id: str
    outcome: JobOutcome
    dedup_level: DedupLevel


@dataclass(frozen=True)
class BoardIngestSummary:
    """Summary of ingesting a CollectionResult and updating board lifecycle."""

    source_id: str
    company_board_id: str | None
    status: str
    raw_count: int
    new_count: int
    duplicate_count: int
    expired_count: int
    seen_job_ids: list[str]
    source_log_id: str | None = None


async def _record_run_job(
    session: AsyncSession,
    *,
    run_id: str,
    job_id: str,
    source_id: str,
    outcome: JobOutcome,
    now: datetime,
) -> None:
    existing = await session.scalar(
        select(RunJob).where(
            RunJob.run_id == run_id,
            RunJob.job_id == job_id,
            RunJob.source_id == source_id,
        )
    )
    if existing is None:
        session.add(
            RunJob(
                run_id=run_id,
                job_id=job_id,
                source_id=source_id,
                outcome=outcome,
                recorded_at=now,
            )
        )


def _touch_and_enrich_job(job: Job, collected: CollectedJob, now: datetime) -> None:
    job.last_seen_at = now
    job.missed_runs_count = 0
    if not job.is_active:
        job.is_active = True
        job.closed_at = None

    if job.company_board_id is None and collected.company_board_id is not None:
        job.company_board_id = collected.company_board_id
    if job.location_raw is None and collected.location_raw is not None:
        job.location_raw = collected.location_raw
    if job.remote_type == "unknown" and collected.remote_type != "unknown":
        job.remote_type = collected.remote_type
    if job.seniority is None and collected.seniority is not None:
        job.seniority = collected.seniority
    if job.salary_raw is None and collected.salary_raw is not None:
        job.salary_raw = collected.salary_raw
    if job.salary_min is None and collected.salary_min is not None:
        job.salary_min = collected.salary_min
    if job.salary_max is None and collected.salary_max is not None:
        job.salary_max = collected.salary_max
    if job.salary_currency is None and collected.salary_currency is not None:
        job.salary_currency = collected.salary_currency
    if job.salary_period is None and collected.salary_period is not None:
        job.salary_period = collected.salary_period
    if job.canonical_url is None and collected.canonical_url is not None:
        job.canonical_url = collected.canonical_url
    if job.posted_at is None and collected.posted_at is not None:
        job.posted_at = collected.posted_at

    if collected.suspected_injection:
        job.suspected_injection = True
    if collected.injection_signals:
        existing_signals = list(job.injection_signals_json or [])
        merged = list(dict.fromkeys([*existing_signals, *collected.injection_signals]))
        job.injection_signals_json = merged


async def ingest_collected_job(
    session: AsyncSession,
    collected: CollectedJob,
    *,
    run_id: str | None = None,
    now: datetime | None = None,
    trigram_threshold: float = 0.85,
    resolver: CompanyResolver | None = None,
) -> JobIngestOutcome:
    """Ingest one CollectedJob using 2-level deduplication and record run_jobs."""
    ts = now or utc_now()
    company_resolver = resolver or CompanyResolver()
    company = await company_resolver.resolve_or_create(
        session,
        name=collected.company_name,
        domain=collected.company_domain,
    )

    # Level 1: Exact match by (source_id, external_id)
    existing_source = await session.scalar(
        select(JobSource).where(
            JobSource.source_id == collected.source_id,
            JobSource.external_id == collected.external_id,
        )
    )
    if existing_source is not None:
        existing_job = await session.scalar(
            select(Job).where(Job.id == existing_source.job_id)
        )
        if existing_job is not None:
            _touch_and_enrich_job(existing_job, collected, ts)
            if run_id is not None:
                await _record_run_job(
                    session,
                    run_id=run_id,
                    job_id=existing_job.id,
                    source_id=collected.source_id,
                    outcome="duplicate",
                    now=ts,
                )
            await session.flush()
            return JobIngestOutcome(
                job_id=existing_job.id,
                company_id=existing_job.company_id,
                outcome="duplicate",
                dedup_level="source_exact",
            )

    # Level 2a: Cross-source exact fingerprint (company_id, dedup_fingerprint)
    fingerprint = compute_normalized_fingerprint(
        company.slug,
        collected.title,
        collected.location_raw,
    )
    matched_job = await session.scalar(
        select(Job).where(
            Job.company_id == company.id,
            Job.dedup_fingerprint == fingerprint,
        )
    )
    dedup_level: DedupLevel = "fingerprint_exact" if matched_job is not None else "none"

    # Level 2b: Cross-source trigram Jaccard >= threshold within same company
    if matched_job is None:
        candidates = (
            await session.scalars(select(Job).where(Job.company_id == company.id))
        ).all()
        best_score = 0.0
        best_candidate: Job | None = None
        for candidate in candidates:
            if (
                candidate.remote_type != "unknown"
                and collected.remote_type != "unknown"
                and candidate.remote_type != collected.remote_type
            ):
                continue
            score = trigram_jaccard(candidate.title, collected.title)
            if score >= trigram_threshold and score > best_score:
                best_score = score
                best_candidate = candidate

        if best_candidate is not None:
            matched_job = best_candidate
            dedup_level = "trigram_jaccard"

    if matched_job is not None:
        _touch_and_enrich_job(matched_job, collected, ts)
        session.add(
            JobSource(
                job_id=matched_job.id,
                source_id=collected.source_id,
                external_id=collected.external_id,
                source_url=collected.source_url or collected.canonical_url,
                collected_at=ts,
            )
        )
        if run_id is not None:
            await _record_run_job(
                session,
                run_id=run_id,
                job_id=matched_job.id,
                source_id=collected.source_id,
                outcome="duplicate",
                now=ts,
            )
        await session.flush()
        return JobIngestOutcome(
            job_id=matched_job.id,
            company_id=matched_job.company_id,
            outcome="duplicate",
            dedup_level=dedup_level,
        )

    # New canonical job
    new_job = Job(
        company_id=company.id,
        company_board_id=collected.company_board_id,
        dedup_fingerprint=fingerprint,
        title=collected.title,
        location_raw=collected.location_raw,
        remote_type=collected.remote_type,
        seniority=collected.seniority,
        salary_raw=collected.salary_raw,
        salary_min=collected.salary_min,
        salary_max=collected.salary_max,
        salary_currency=collected.salary_currency,
        salary_period=collected.salary_period,
        description_md=collected.description_md,
        canonical_url=collected.canonical_url or collected.source_url,
        user_status="new",
        suspected_injection=collected.suspected_injection,
        injection_signals_json=list(collected.injection_signals),
        is_active=True,
        missed_runs_count=0,
        posted_at=collected.posted_at,
        first_seen_at=ts,
        last_seen_at=ts,
    )
    session.add(new_job)
    await session.flush()

    session.add(
        JobSource(
            job_id=new_job.id,
            source_id=collected.source_id,
            external_id=collected.external_id,
            source_url=collected.source_url or collected.canonical_url,
            collected_at=ts,
        )
    )
    if run_id is not None:
        await _record_run_job(
            session,
            run_id=run_id,
            job_id=new_job.id,
            source_id=collected.source_id,
            outcome="new",
            now=ts,
        )
    await session.flush()

    return JobIngestOutcome(
        job_id=new_job.id,
        company_id=company.id,
        outcome="new",
        dedup_level="none",
    )


async def apply_board_lifecycle(
    session: AsyncSession,
    *,
    company_board_id: str | None,
    collection_status: str,
    seen_job_ids: Collection[str],
    now: datetime | None = None,
    max_missed_runs: int = 2,
) -> int:
    """Increment missed_runs_count on board success and close jobs absent >= max_missed_runs."""
    if company_board_id is None or collection_status != "success":
        return 0

    ts = now or utc_now()
    board = await session.scalar(
        select(CompanyBoard).where(CompanyBoard.id == company_board_id)
    )
    if board is not None:
        board.last_success_at = ts

    seen_set = set(seen_job_ids)
    active_board_jobs = (
        await session.scalars(
            select(Job).where(
                Job.company_board_id == company_board_id,
                Job.is_active.is_(True),
            )
        )
    ).all()

    expired_count = 0
    for job in active_board_jobs:
        if job.id in seen_set:
            continue
        job.missed_runs_count += 1
        if job.missed_runs_count >= max_missed_runs:
            job.is_active = False
            job.closed_at = ts
            expired_count += 1

    await session.flush()
    return expired_count


async def ingest_collection_result(
    session: AsyncSession,
    result: CollectionResult,
    *,
    run_id: str | None = None,
    now: datetime | None = None,
    trigram_threshold: float = 0.85,
    max_missed_runs: int = 2,
    resolver: CompanyResolver | None = None,
) -> BoardIngestSummary:
    """Ingest a full CollectionResult, update board lifecycle, and log RunSourceLog."""
    ts = now or utc_now()
    new_count = 0
    duplicate_count = 0
    seen_job_ids: list[str] = []
    expired_count = 0

    if result.status == "success":
        company_resolver = resolver or CompanyResolver()
        for collected in result.jobs:
            outcome = await ingest_collected_job(
                session,
                collected,
                run_id=run_id,
                now=ts,
                trigram_threshold=trigram_threshold,
                resolver=company_resolver,
            )
            seen_job_ids.append(outcome.job_id)
            if outcome.outcome == "new":
                new_count += 1
            else:
                duplicate_count += 1

        expired_count = await apply_board_lifecycle(
            session,
            company_board_id=result.company_board_id,
            collection_status=result.status,
            seen_job_ids=seen_job_ids,
            now=ts,
            max_missed_runs=max_missed_runs,
        )

    source_log_id: str | None = None
    if run_id is not None:
        log_row = RunSourceLog(
            run_id=run_id,
            company_board_id=result.company_board_id,
            source_id=result.source_id,
            stage="collecting",
            status=result.status,
            raw_count=result.raw_count,
            new_count=new_count,
            duplicate_count=duplicate_count,
            error_message=result.error_message,
            started_at=ts,
            duration_ms=result.duration_ms,
        )
        session.add(log_row)
        await session.flush()
        source_log_id = log_row.id

    return BoardIngestSummary(
        source_id=result.source_id,
        company_board_id=result.company_board_id,
        status=result.status,
        raw_count=result.raw_count,
        new_count=new_count,
        duplicate_count=duplicate_count,
        expired_count=expired_count,
        seen_job_ids=seen_job_ids,
        source_log_id=source_log_id,
    )


class JobNormalizerService:
    """Object-oriented facade around deduplication, ingestion, and lifecycle functions."""

    def __init__(
        self,
        *,
        trigram_threshold: float = 0.85,
        max_missed_runs: int = 2,
        resolver: CompanyResolver | None = None,
    ) -> None:
        self.trigram_threshold = trigram_threshold
        self.max_missed_runs = max_missed_runs
        self.resolver = resolver or CompanyResolver()

    async def ingest_job(
        self,
        session: AsyncSession,
        collected: CollectedJob,
        *,
        run_id: str | None = None,
        now: datetime | None = None,
    ) -> JobIngestOutcome:
        return await ingest_collected_job(
            session,
            collected,
            run_id=run_id,
            now=now,
            trigram_threshold=self.trigram_threshold,
            resolver=self.resolver,
        )

    async def ingest_result(
        self,
        session: AsyncSession,
        result: CollectionResult,
        *,
        run_id: str | None = None,
        now: datetime | None = None,
    ) -> BoardIngestSummary:
        return await ingest_collection_result(
            session,
            result,
            run_id=run_id,
            now=now,
            trigram_threshold=self.trigram_threshold,
            max_missed_runs=self.max_missed_runs,
            resolver=self.resolver,
        )
