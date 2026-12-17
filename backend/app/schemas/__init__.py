"""Pydantic schemas for API payloads, candidate profiles, and LLM structured outputs."""

from app.schemas.briefing import (
    BriefingOutputStatus,
    BriefingSectionDraft,
    BriefingSectionKey,
    CompanyBriefingLLMOutput,
    CompanyBriefingResult,
    SectionConfidence,
    SourceDocumentStatus,
    SourceFetchStatus,
    VerifiedBriefingSection,
)
from app.schemas.matching import (
    JobEvaluationResult,
    JobInput,
    JobMatchLLMOutput,
    RecommendationTier,
    RemoteType,
)
from app.schemas.profile import (
    CandidateExclusions,
    CandidatePreferences,
    CandidateSkills,
    ContractType,
    LocalCandidateProfile,
    SeniorityLevel,
    StructuredCandidateProfile,
    WorkMode,
)

__all__ = [
    "BriefingOutputStatus",
    "BriefingSectionDraft",
    "BriefingSectionKey",
    "CandidateExclusions",
    "CandidatePreferences",
    "CandidateSkills",
    "CompanyBriefingLLMOutput",
    "CompanyBriefingResult",
    "ContractType",
    "JobEvaluationResult",
    "JobInput",
    "JobMatchLLMOutput",
    "LocalCandidateProfile",
    "RecommendationTier",
    "RemoteType",
    "SectionConfidence",
    "SeniorityLevel",
    "SourceDocumentStatus",
    "SourceFetchStatus",
    "StructuredCandidateProfile",
    "VerifiedBriefingSection",
    "WorkMode",
]
