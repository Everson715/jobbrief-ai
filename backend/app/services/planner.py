"""Deterministic Search Planner and query history logger (Issue #14, RF-03)."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CompanyBoard, SearchQueryHistory, utc_now
from app.schemas.profile import StructuredCandidateProfile
from app.services.catalog import CatalogBoardEntry

_DISCOVERY_SITES: tuple[str, ...] = (
    "site:boards.greenhouse.io",
    "site:jobs.ashbyhq.com",
    "site:jobs.lever.co",
    "site:gupy.io",
)


class SearchPlan(BaseModel):
    """PII-free local filtering & board discovery plan derived from StructuredCandidateProfile."""

    profile_version: int
    title_keywords: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    bonus_skills: list[str] = Field(default_factory=list)
    excluded_terms: list[str] = Field(default_factory=list)
    blocked_companies: list[str] = Field(default_factory=list)
    work_modes: list[str] = Field(default_factory=list)
    discovery_queries: list[str] = Field(default_factory=list)
    selected_board_tokens: list[str] = Field(default_factory=list)
    estimated_board_count: int = 0


def _dedupe_lower(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        cleaned = raw.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
    return out


class SearchPlanner:
    """Builds local filtering criteria and ATS discovery queries without PII."""

    def build_plan(
        self,
        profile: StructuredCandidateProfile,
        boards: Sequence[CompanyBoard | CatalogBoardEntry] = (),
    ) -> SearchPlan:
        title_keywords = _dedupe_lower(profile.preferences.target_roles)
        required_skills = _dedupe_lower(profile.skills.core_skills)
        bonus_skills = _dedupe_lower(
            [*profile.skills.secondary_skills, *profile.skills.learning_interests]
        )
        excluded_terms = _dedupe_lower(
            [*profile.exclusions.deal_breaker_terms, *profile.exclusions.excluded_stacks]
        )
        blocked_companies = _dedupe_lower(profile.exclusions.blocked_companies)
        work_modes = [m.lower() for m in profile.preferences.work_modes]

        blocked_keys = {c.casefold() for c in blocked_companies}
        selected_tokens: list[str] = []
        for board in boards:
            if isinstance(board, CompanyBoard) and not board.is_active:
                continue
            token = board.ats_token.strip()
            company_name = (
                board.company_name.strip().casefold()
                if isinstance(board, CatalogBoardEntry)
                else ""
            )
            if token.casefold() in blocked_keys or (company_name and company_name in blocked_keys):
                continue
            selected_tokens.append(f"{board.ats_type}:{token}")

        discovery_queries: list[str] = []
        roles_for_queries = title_keywords[:3] or ["Software Engineer"]
        top_skills = " ".join(f'"{s}"' for s in required_skills[:2])
        for role in roles_for_queries:
            for site in _DISCOVERY_SITES:
                query = f'{site} "{role}"'
                if top_skills:
                    query = f"{query} {top_skills}"
                discovery_queries.append(query)

        return SearchPlan(
            profile_version=profile.version,
            title_keywords=title_keywords,
            required_skills=required_skills,
            bonus_skills=bonus_skills,
            excluded_terms=excluded_terms,
            blocked_companies=blocked_companies,
            work_modes=work_modes,
            discovery_queries=discovery_queries,
            selected_board_tokens=selected_tokens,
            estimated_board_count=len(selected_tokens),
        )

    def matches_local_filter(
        self,
        *,
        title: str,
        company_name: str,
        remote_type: str,
        description_md: str,
        plan: SearchPlan,
    ) -> tuple[bool, str]:
        """Evaluate whether a collected job passes the local pre-LLM filter."""
        comp_low = company_name.strip().casefold()
        for blocked in plan.blocked_companies:
            if blocked.casefold() in comp_low:
                return False, f"blocked_company:{blocked}"

        haystack = f"{title}\n{description_md}".casefold()
        for term in plan.excluded_terms:
            if term.casefold() in haystack:
                return False, f"excluded_term:{term}"

        if (
            plan.work_modes
            and remote_type != "unknown"
            and remote_type.lower() not in plan.work_modes
        ):
            return False, f"work_mode_mismatch:{remote_type}"

        title_low = title.casefold()
        if plan.title_keywords and any(kw.casefold() in title_low for kw in plan.title_keywords):
            return True, "title_keyword_match"
        if plan.required_skills and any(sk.casefold() in haystack for sk in plan.required_skills):
            return True, "skill_match"

        if not plan.title_keywords and not plan.required_skills:
            return True, "no_keyword_filter"

        return False, "no_role_or_skill_match"

    async def record_query_history(
        self,
        session: AsyncSession,
        *,
        run_id: str,
        source_id: str,
        query_text: str,
        jobs_found: int,
        high_fit_count: int = 0,
    ) -> SearchQueryHistory:
        """Persist query efficacy telemetry in search_query_history."""
        row = SearchQueryHistory(
            run_id=run_id,
            source_id=source_id,
            query_text=query_text,
            jobs_found=jobs_found,
            high_fit_count=high_fit_count,
            executed_at=utc_now(),
        )
        session.add(row)
        await session.flush()
        return row
