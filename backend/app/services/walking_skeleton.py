"""End-to-end synchronous/async pipeline for the Phase 1.1 Walking Skeleton (Issue #5).

Orchestrates:
    import-text -> JobMatcher -> BriefingEngine (+ SafeHttpClient + CitationVerifier + Entailment)
and produces a single JSON-serializable `WalkingSkeletonReport` with complete token and USD cost
telemetry (including critical-fact entailment passes).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.llm.client import LLMClient, LLMUsage, ModelTier, TaskCostTracker
from app.schemas.briefing import CompanyBriefingResult
from app.schemas.matching import JobEvaluationResult, JobInput
from app.schemas.profile import (
    CandidateExclusions,
    CandidatePreferences,
    CandidateSkills,
    LocalCandidateProfile,
    StructuredCandidateProfile,
)
from app.security.safe_http import SafeHttpClient
from app.services.briefing_engine import BriefingEngine
from app.services.citation_verifier import CitationVerifier
from app.services.matcher import JobMatcher


class CostTelemetryReport(BaseModel):
    """Aggregated token and USD cost telemetry across matching, briefing, and entailment calls."""

    provider: str = ""
    total_calls: int = 0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    estimated_cost_usd: float = 0.0
    entailment_calls: int = 0
    entailment_cost_usd: float = 0.0
    calls: list[LLMUsage] = Field(default_factory=list)

    @classmethod
    def from_tracker(cls, tracker: TaskCostTracker, provider: str = "") -> CostTelemetryReport:
        resolved_provider = provider or (tracker.calls[0].provider if tracker.calls else "")
        return cls(
            provider=resolved_provider,
            total_calls=len(tracker.calls),
            total_tokens_in=tracker.total_tokens_in,
            total_tokens_out=tracker.total_tokens_out,
            estimated_cost_usd=tracker.estimated_cost_usd,
            entailment_calls=tracker.entailment_calls_count,
            entailment_cost_usd=tracker.entailment_cost_usd,
            calls=list(tracker.calls),
        )


class WalkingSkeletonReport(BaseModel):
    """Unified output emitted by `scripts/walking_skeleton.py` (Issue #5 acceptance contract)."""

    evaluation: JobEvaluationResult
    briefing: CompanyBriefingResult
    telemetry: CostTelemetryReport


def build_default_structured_profile() -> StructuredCandidateProfile:
    """Default PII-free structured profile used when `--profile-file` is omitted in CLI runs."""
    return StructuredCandidateProfile(
        version=1,
        skills=CandidateSkills(
            core_skills=["Python", "FastAPI", "SQLite", "PostgreSQL", "Docker", "Linux"],
            secondary_skills=["Terraform", "AWS", "Kubernetes", "Prometheus", "Next.js"],
            learning_interests=["LLM Engineering", "AIOps", "Distributed Systems"],
            languages=["Portuguese (Native)", "English (Advanced)"],
        ),
        preferences=CandidatePreferences(
            target_roles=[
                "Senior Backend Engineer",
                "Platform / Cloud Engineer",
                "AI / LLM Engineer",
            ],
            seniority="senior",
            years_experience=5,
            work_modes=["remote", "hybrid"],
            timezones_or_regions=["Brazil", "LatAm", "UTC-3"],
            contract_types=["CLT", "PJ", "Contractor", "Full-Time"],
            preferred_currency="BRL",
            domains_of_interest=[
                "Cloud Infrastructure",
                "Developer Tools",
                "Applied AI",
                "Fintech",
            ],
            cultural_signals=["async-first", "engineering autonomy", "written documentation"],
        ),
        exclusions=CandidateExclusions(
            blocked_companies=[],
            deal_breaker_terms=["100% onsite relocation required without sponsorship"],
            excluded_stacks=["COBOL", "PHP 5"],
        ),
    )


async def run_walking_skeleton(
    *,
    llm_client: LLMClient,
    job: JobInput,
    profile: StructuredCandidateProfile | LocalCandidateProfile | None = None,
    http_client: SafeHttpClient | None = None,
    verifier: CitationVerifier | None = None,
    fetch_live_site: bool = True,
    extra_company_documents: dict[str, str | tuple[str, bool]] | None = None,
    briefing_tier: ModelTier = "reasoning",
) -> WalkingSkeletonReport:
    """Execute `import-text` -> `JobMatcher` -> `BriefingEngine` sharing one `TaskCostTracker`."""
    effective_profile = profile if profile is not None else build_default_structured_profile()
    tracker = TaskCostTracker()

    matcher = JobMatcher(llm_client)
    evaluation = await matcher.evaluate(effective_profile, job, tracker=tracker)

    resolved_company_name = job.company_name.strip() or evaluation.inferred_company.strip()
    briefing_engine = BriefingEngine(
        llm_client,
        http_client=http_client,
        verifier=verifier,
        synthesis_tier=briefing_tier,
    )
    briefing = await briefing_engine.generate_briefing(
        company_name=resolved_company_name,
        company_domain=job.company_domain,
        job_text=job.raw_description,
        job_source_url=job.source_url,
        job_is_html=job.is_html,
        extra_documents=extra_company_documents,
        fetch_live_site=fetch_live_site,
        tracker=tracker,
    )

    telemetry = CostTelemetryReport.from_tracker(
        tracker, provider=getattr(llm_client, "provider_name", "")
    )
    return WalkingSkeletonReport(
        evaluation=evaluation,
        briefing=briefing,
        telemetry=telemetry,
    )
