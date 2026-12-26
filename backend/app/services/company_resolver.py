"""Deterministic company resolution by canonical_domain and safe company merge (Issue #21)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Company, CompanyBoard, CompanyBriefing, Job, utc_now
from app.services.briefing_engine import normalize_company_domain

BLOCKED_COMPANY_DOMAINS: frozenset[str] = frozenset(
    {
        "greenhouse.io",
        "lever.co",
        "ashbyhq.com",
        "workable.com",
        "smartrecruiters.com",
        "recruitee.com",
        "gupy.io",
        "linkedin.com",
        "indeed.com",
        "glassdoor.com",
        "wellfound.com",
        "breezy.hr",
        "bamboohr.com",
        "myworkdayjobs.com",
        "solides.com.br",
        "catho.com.br",
        "infojobs.com.br",
        "vagas.com.br",
    }
)

_LEGAL_SUFFIX_RE = re.compile(
    r"(?:\b|\s)(?:inc|llc|ltd|ltda|s\.?a|sa|corp|corporation|gmbh|plc|co|me|epp|eireli)\.?\s*$",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive SQLite datetimes to UTC for safe comparison."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def extract_canonical_domain(raw_domain: str | None) -> str | None:
    """Normalize a domain/URL and reject known ATS or job-board domains."""
    host = normalize_company_domain(raw_domain)
    if host is None:
        return None
    for blocked in BLOCKED_COMPANY_DOMAINS:
        if host == blocked or host.endswith(f".{blocked}"):
            return None
    return host


def normalize_company_slug(name: str) -> str:
    """Build a deterministic URL-safe slug, stripping accents and trailing legal suffixes."""
    cleaned = unicodedata.normalize("NFKD", name or "")
    cleaned = "".join(ch for ch in cleaned if not unicodedata.combining(ch))
    cleaned = cleaned.strip().lower()

    # Strip repeated trailing legal suffixes (e.g. "Acme Corp Inc." -> "Acme")
    for _ in range(3):
        updated = _LEGAL_SUFFIX_RE.sub("", cleaned).strip(" ,.-")
        if updated == cleaned:
            break
        cleaned = updated

    slug = _NON_ALNUM_RE.sub("-", cleaned).strip("-")
    return slug or "unknown-company"


def merge_aliases(
    existing: Sequence[str],
    additions: Sequence[str],
    *,
    primary_name: str,
) -> list[str]:
    """Merge company aliases deterministically, deduplicated case-insensitively."""
    primary_key = primary_name.strip().casefold()
    seen: set[str] = set()
    result: list[str] = []

    for candidate in [*existing, *additions]:
        cleaned = candidate.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key == primary_key or key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return result


@dataclass(frozen=True)
class MergeResult:
    """Summary of a deterministic company merge operation."""

    target_id: str
    source_id: str
    jobs_repointed: int
    boards_repointed: int
    briefings_repointed: int
    active_briefing_id: str | None
    superseded_briefing_ids: list[str]
    merged_aliases: list[str]


class CompanyResolver:
    """Resolves companies by canonical_domain / slug and performs deterministic merges."""

    def _enrich_company(
        self,
        company: Company,
        *,
        aliases: Sequence[str],
        industry: str | None,
        size_band: str | None,
    ) -> None:
        company.aliases_json = merge_aliases(
            company.aliases_json or [],
            aliases,
            primary_name=company.name,
        )
        if not company.industry and industry:
            company.industry = industry
        if not company.size_band and size_band:
            company.size_band = size_band

    async def resolve_or_create(
        self,
        session: AsyncSession,
        *,
        name: str,
        domain: str | None = None,
        aliases: Sequence[str] = (),
        industry: str | None = None,
        size_band: str | None = None,
    ) -> Company:
        """Resolve an existing Company by canonical_domain or slug, or create one."""
        canonical_domain = extract_canonical_domain(domain)
        display_name = name.strip() or canonical_domain or "Unknown Company"
        slug = normalize_company_slug(display_name)
        incoming_aliases = [display_name, *aliases]

        if canonical_domain is not None:
            by_domain = await session.scalar(
                select(Company).where(Company.canonical_domain == canonical_domain)
            )
            by_slug_no_domain = await session.scalar(
                select(Company).where(
                    Company.slug == slug,
                    Company.canonical_domain.is_(None),
                )
            )

            if by_domain is not None and by_slug_no_domain is not None:
                await self.merge_companies(
                    session,
                    source_id=by_slug_no_domain.id,
                    target_id=by_domain.id,
                )
                await session.refresh(by_domain)
                self._enrich_company(
                    by_domain,
                    aliases=incoming_aliases,
                    industry=industry,
                    size_band=size_band,
                )
                await session.flush()
                return by_domain

            if by_domain is not None:
                self._enrich_company(
                    by_domain,
                    aliases=incoming_aliases,
                    industry=industry,
                    size_band=size_band,
                )
                await session.flush()
                return by_domain

            if by_slug_no_domain is not None:
                by_slug_no_domain.canonical_domain = canonical_domain
                self._enrich_company(
                    by_slug_no_domain,
                    aliases=incoming_aliases,
                    industry=industry,
                    size_band=size_band,
                )
                await session.flush()
                return by_slug_no_domain

            company = Company(
                canonical_domain=canonical_domain,
                slug=slug,
                name=display_name,
                aliases_json=merge_aliases([], aliases, primary_name=display_name),
                industry=industry,
                size_band=size_band,
            )
            session.add(company)
            await session.flush()
            return company

        # Domainless resolution path
        by_slug_no_domain = await session.scalar(
            select(Company).where(
                Company.slug == slug,
                Company.canonical_domain.is_(None),
            )
        )
        if by_slug_no_domain is not None:
            self._enrich_company(
                by_slug_no_domain,
                aliases=incoming_aliases,
                industry=industry,
                size_band=size_band,
            )
            await session.flush()
            return by_slug_no_domain

        slug_matches = (
            await session.scalars(select(Company).where(Company.slug == slug))
        ).all()
        if len(slug_matches) == 1:
            unique_match = slug_matches[0]
            self._enrich_company(
                unique_match,
                aliases=incoming_aliases,
                industry=industry,
                size_band=size_band,
            )
            await session.flush()
            return unique_match

        company = Company(
            canonical_domain=None,
            slug=slug,
            name=display_name,
            aliases_json=merge_aliases([], aliases, primary_name=display_name),
            industry=industry,
            size_band=size_band,
        )
        session.add(company)
        await session.flush()
        return company

    async def merge_companies(
        self,
        session: AsyncSession,
        *,
        source_id: str,
        target_id: str,
        now: datetime | None = None,
    ) -> MergeResult:
        """Deterministically merge source_id into target_id and reconcile briefings."""
        if source_id == target_id:
            raise ValueError("source_id and target_id must be distinct")

        source = await session.get(Company, source_id)
        if source is None:
            raise LookupError(f"Source company {source_id!r} not found")
        target = await session.get(Company, target_id)
        if target is None:
            raise LookupError(f"Target company {target_id!r} not found")

        source_name = source.name
        source_aliases = list(source.aliases_json or [])
        source_domain = source.canonical_domain
        source_industry = source.industry
        source_size_band = source.size_band

        jobs_res = await session.execute(
            update(Job).where(Job.company_id == source_id).values(company_id=target_id)
        )
        boards_res = await session.execute(
            update(CompanyBoard)
            .where(CompanyBoard.company_id == source_id)
            .values(company_id=target_id)
        )
        briefings_res = await session.execute(
            update(CompanyBriefing)
            .where(CompanyBriefing.company_id == source_id)
            .values(company_id=target_id)
        )

        merged_aliases = merge_aliases(
            target.aliases_json or [],
            [source_name, *source_aliases],
            primary_name=target.name,
        )
        target.aliases_json = merged_aliases
        if not target.industry and source_industry:
            target.industry = source_industry
        if not target.size_band and source_size_band:
            target.size_band = source_size_band

        if target.canonical_domain is None and source_domain is not None:
            await session.execute(
                update(Company)
                .where(Company.id == source_id)
                .values(canonical_domain=None)
            )
            await session.flush()
            target.canonical_domain = source_domain

        await session.flush()

        ref_now = _as_utc(now or utc_now())
        briefings = (
            await session.scalars(
                select(CompanyBriefing).where(CompanyBriefing.company_id == target_id)
            )
        ).all()

        non_expired = [b for b in briefings if _as_utc(b.expires_at) > ref_now]
        winner: CompanyBriefing | None = None
        if non_expired:
            winner = max(
                non_expired,
                key=lambda b: (
                    b.citation_verification_rate,
                    _as_utc(b.generated_at),
                    b.id,
                ),
            )

        superseded_ids: list[str] = []
        for briefing in briefings:
            if winner is not None and briefing.id == winner.id:
                briefing.is_superseded = False
                briefing.needs_refresh_on_next_view = True
            else:
                briefing.is_superseded = True
                briefing.needs_refresh_on_next_view = False
                superseded_ids.append(briefing.id)

        # Delete source via SQL DELETE (avoiding ORM cascade on moved relationships).
        await session.execute(delete(Company).where(Company.id == source_id))
        await session.flush()

        return MergeResult(
            target_id=target_id,
            source_id=source_id,
            jobs_repointed=jobs_res.rowcount or 0,
            boards_repointed=boards_res.rowcount or 0,
            briefings_repointed=briefings_res.rowcount or 0,
            active_briefing_id=winner.id if winner is not None else None,
            superseded_briefing_ids=superseded_ids,
            merged_aliases=merged_aliases,
        )
