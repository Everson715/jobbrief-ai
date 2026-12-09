"""Candidate profile schemas enforcing strict separation of PII / raw_resume_text (RNF-04).

Cloud LLMs during matching, planning, and briefing MUST ONLY receive `StructuredCandidateProfile`,
never `LocalCandidateProfile` (which holds local-only PII like `name` and `raw_resume_text`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SeniorityLevel = Literal["junior", "mid", "senior", "staff", "lead", "principal"]
WorkMode = Literal["remote", "hybrid", "onsite"]
ContractType = Literal["CLT", "PJ", "Contractor", "Full-Time"]


class CandidateSkills(BaseModel):
    core_skills: list[str] = Field(default_factory=list)
    secondary_skills: list[str] = Field(default_factory=list)
    learning_interests: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)


class CandidatePreferences(BaseModel):
    target_roles: list[str] = Field(default_factory=list)
    seniority: SeniorityLevel = "senior"
    years_experience: int = Field(default=0, ge=0)
    work_modes: list[WorkMode] = Field(default_factory=lambda: ["remote"])
    timezones_or_regions: list[str] = Field(default_factory=list)
    contract_types: list[ContractType] = Field(default_factory=list)
    preferred_currency: str = "BRL"
    min_salary: float | None = None
    ideal_salary: float | None = None
    company_stages: list[str] = Field(default_factory=list)
    domains_of_interest: list[str] = Field(default_factory=list)
    cultural_signals: list[str] = Field(default_factory=list)


class CandidateExclusions(BaseModel):
    blocked_companies: list[str] = Field(default_factory=list)
    deal_breaker_terms: list[str] = Field(default_factory=list)
    excluded_stacks: list[str] = Field(default_factory=list)


class StructuredCandidateProfile(BaseModel):
    """PII-free structured profile safe to serialize into LLM prompts (matching/planning)."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=1, ge=1)
    skills: CandidateSkills = Field(default_factory=CandidateSkills)
    preferences: CandidatePreferences = Field(default_factory=CandidatePreferences)
    exclusions: CandidateExclusions = Field(default_factory=CandidateExclusions)

    def to_prompt_json(self) -> str:
        """Serialize strictly the structured fields (guaranteed free of raw_resume_text)."""
        return self.model_dump_json(indent=2)


class LocalCandidateProfile(BaseModel):
    """Full local-only candidate record stored in SQLite (contains PII and raw_resume_text)."""

    id: str = "default"
    version: int = Field(default=1, ge=1)
    name: str = ""
    email: str = ""
    phone: str = ""
    raw_resume_text: str = ""
    redact_pii_for_cloud: bool = True
    skills: CandidateSkills = Field(default_factory=CandidateSkills)
    preferences: CandidatePreferences = Field(default_factory=CandidatePreferences)
    exclusions: CandidateExclusions = Field(default_factory=CandidateExclusions)

    def to_structured_for_llm(self) -> StructuredCandidateProfile:
        """Project strictly into the PII-free structured profile (drops name/email/phone/raw CV)."""
        return StructuredCandidateProfile(
            version=self.version,
            skills=self.skills.model_copy(deep=True),
            preferences=self.preferences.model_copy(deep=True),
            exclusions=self.exclusions.model_copy(deep=True),
        )
