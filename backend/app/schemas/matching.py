"""Pydantic schemas for JobMatcher inputs, LLM structured outputs, and evaluations (Issue #5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RecommendationTier = Literal["strong_apply", "apply", "stretch", "skip"]
RemoteType = Literal["remote", "hybrid", "onsite", "unspecified"]


class JobInput(BaseModel):
    """Raw job input supplied via CLI/import-text or URL extraction."""

    raw_description: str = Field(min_length=1)
    title: str = ""
    company_name: str = ""
    company_domain: str | None = None
    location_raw: str = ""
    source_url: str = "job_posting://input-text"
    is_html: bool = False


class JobMatchLLMOutput(BaseModel):
    """Strict structured output schema returned by the zero-tool LLM during job matching."""

    inferred_title: str = Field(description="Normalized job title inferred from the posting.")
    inferred_company: str = Field(
        default="",
        description="Company name mentioned in the posting, or empty string if unknown.",
    )
    inferred_remote_type: RemoteType = Field(
        default="unspecified",
        description="Work modality explicitly stated in the posting.",
    )
    fit_score: int = Field(
        ge=0,
        le=100,
        description="Overall 0-100 alignment score against the candidate structured profile.",
    )
    recommendation: RecommendationTier = Field(
        description=(
            "Actionable tier: strong_apply (85-100), apply (70-84), "
            "stretch (50-69), skip (<50 or deal-breaker)."
        )
    )
    match_reasons: list[str] = Field(
        default_factory=list,
        description="Concrete alignments between job requirements and candidate profile.",
    )
    skill_gaps: list[str] = Field(
        default_factory=list,
        description="Required or preferred skills/experience missing from the candidate profile.",
    )
    red_flags: list[str] = Field(
        default_factory=list,
        description=(
            "Deal-breakers, exclusions triggered, vague scope, or "
            "compensation/modality mismatches."
        ),
    )
    application_tips: list[str] = Field(
        default_factory=list,
        description="Tactical advice on what projects or strengths to highlight if applying.",
    )
    summary: str = Field(
        description="Concise 2-3 sentence synthesis of why this role fits or does not fit."
    )


class JobEvaluationResult(BaseModel):
    """Complete job evaluation combining LLM structured analysis and injection flags."""

    profile_version: int
    prompt_version: str
    model_used: str
    fit_score: int = Field(ge=0, le=100)
    recommendation: RecommendationTier
    inferred_title: str
    inferred_company: str
    inferred_remote_type: RemoteType
    match_reasons: list[str] = Field(default_factory=list)
    skill_gaps: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    application_tips: list[str] = Field(default_factory=list)
    summary: str
    suspected_injection: bool = False
    injection_signals: list[str] = Field(default_factory=list)
    sanitized_description_md: str = ""
