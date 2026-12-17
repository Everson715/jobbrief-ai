"""Pydantic schemas for Company Briefing synthesis and verification outputs (SDD §4.5, Issue #5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.services.citation_verifier import (
    BriefingFact,
    BriefingStatus,
    FactVerificationOutcome,
)

SectionConfidence = Literal["high", "medium", "low"]

BriefingSectionKey = Literal[
    "overview_and_product",
    "business_and_stage",
    "engineering_and_stack",
    "work_model_and_culture",
    "risks_and_unknowns",
]

BriefingOutputStatus = BriefingStatus | Literal["failed"]

SourceFetchStatus = Literal[
    "fetched",
    "provided_inline",
    "http_error",
    "robots_disallowed",
    "ssrf_blocked",
    "fetch_error",
    "empty_content",
]


class SourceDocumentStatus(BaseModel):
    """Audit entry for each Base Layer document attempted during briefing generation."""

    url: str
    status: SourceFetchStatus
    http_status: int | None = None
    chars_extracted: int = 0
    was_truncated: bool = False
    suspected_injection: bool = False
    injection_signals: list[str] = Field(default_factory=list)
    detail: str = ""


class BriefingSectionDraft(BaseModel):
    """LLM draft section separating factual claims (with verbatim quotes) from inferences."""

    key: BriefingSectionKey
    title: str
    confidence_level: SectionConfidence
    facts: list[BriefingFact] = Field(
        default_factory=list,
        description=(
            "Objective factual claims backed by exact verbatim quotes from the provided "
            "<untrusted_external_content> blocks."
        ),
    )
    inferences: list[str] = Field(
        default_factory=list,
        description=(
            "Analytical interpretations explicitly framed as inferences (must NOT invent "
            "unquoted numbers, dates, funding amounts, or headcount)."
        ),
    )
    open_questions: list[str] = Field(
        default_factory=list,
        description="Questions worth asking in an interview due to missing public evidence.",
    )


class CompanyBriefingLLMOutput(BaseModel):
    """Strict structured output schema returned by the zero-tool LLM for company synthesis."""

    company_name: str
    executive_summary: str
    sections: list[BriefingSectionDraft] = Field(default_factory=list)


class VerifiedBriefingSection(BaseModel):
    """Post-verification briefing section containing strictly verified facts plus inferences."""

    key: BriefingSectionKey
    title: str
    confidence_level: SectionConfidence
    verified_facts: list[BriefingFact] = Field(default_factory=list)
    inferences: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class CompanyBriefingResult(BaseModel):
    """Verified company dossier returned by BriefingEngine (SDD §4.5 & §6 COMPANY_BRIEFINGS)."""

    company_name: str
    canonical_domain: str | None = None
    briefing_status: BriefingOutputStatus
    executive_summary: str = ""
    warning_banner: str | None = None
    sections: list[VerifiedBriefingSection] = Field(default_factory=list)
    raw_source_urls: list[str] = Field(default_factory=list)
    sources_audit: list[SourceDocumentStatus] = Field(default_factory=list)
    total_claims: int = 0
    verified_claims: int = 0
    citation_verification_rate: float = 0.0
    strict_retry_triggered: bool = False
    rejected_facts: list[FactVerificationOutcome] = Field(default_factory=list)
    suspected_injection: bool = False
    injection_signals: list[str] = Field(default_factory=list)
    model_used: str = ""
    prompt_version: str = ""
