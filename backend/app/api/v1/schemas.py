"""Pydantic request/response schemas for JobBrief AI API v1."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from app.schemas.profile import (
    CandidateExclusions,
    CandidatePreferences,
    CandidateSkills,
)

PrivacyMode = Literal["ollama_local", "cloud_structured_only"]
ExportFormat = Literal["json", "sqlite"]


# --- Profile ---


class ProfileResponse(BaseModel):
    id: str
    version: int
    name: str
    preferred_currency: str
    skills: CandidateSkills
    preferences: CandidatePreferences
    exclusions: CandidateExclusions
    has_raw_resume: bool
    redact_pii_for_cloud: bool
    privacy_mode: PrivacyMode
    updated_at: datetime


class ProfileUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    preferred_currency: str = Field(default="BRL", min_length=1, max_length=10)
    skills: CandidateSkills = Field(default_factory=CandidateSkills)
    preferences: CandidatePreferences = Field(default_factory=CandidatePreferences)
    exclusions: CandidateExclusions = Field(default_factory=CandidateExclusions)
    raw_resume_text: str | None = None
    redact_pii_for_cloud: bool = True


class ImportResumeRequest(BaseModel):
    raw_resume_text: str = Field(min_length=1)
    save_raw_resume: bool = True


class ImportResumeResponse(BaseModel):
    redacted_text: str
    redactions: dict[str, int]
    disclaimer: str
    privacy_mode: PrivacyMode


# --- Companies & Briefings ---


class CompanySummary(BaseModel):
    id: str
    name: str
    slug: str
    canonical_domain: str | None = None


class CompanyBriefingResponse(BaseModel):
    id: str
    company_id: str
    briefing_status: str
    is_superseded: bool
    needs_refresh_on_next_view: bool
    briefing_json: dict[str, Any]
    verified_sources_json: list[dict[str, Any]]
    total_claims: int
    verified_claims: int
    citation_verification_rate: float
    suspected_injection: bool
    model_used: str
    prompt_version: str
    generated_at: datetime
    expires_at: datetime
    is_expired: bool


# --- Jobs ---


class JobEvaluationSummary(BaseModel):
    id: str
    fit_score: int
    recommendation: str
    profile_version: int
    prompt_version: str
    model_used: str
    analysis_json: dict[str, Any]
    evaluated_at: datetime
    is_stale: bool


class JobSourceResponse(BaseModel):
    id: str
    source_id: str
    external_id: str
    source_url: str | None = None
    collected_at: datetime


class JobStatusHistoryResponse(BaseModel):
    id: str
    from_status: str | None = None
    to_status: str
    note: str | None = None
    changed_at: datetime


class JobListItem(BaseModel):
    id: str
    title: str
    location_raw: str | None = None
    remote_type: str
    seniority: str | None = None
    salary_raw: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    canonical_url: str | None = None
    user_status: str
    suspected_injection: bool
    is_active: bool
    posted_at: datetime | None = None
    first_seen_at: datetime
    last_seen_at: datetime
    company: CompanySummary
    evaluation: JobEvaluationSummary | None = None
    briefing_status: str | None = None


class JobListResponse(BaseModel):
    items: list[JobListItem]
    total: int
    limit: int
    offset: int


class JobDetailResponse(JobListItem):
    description_md: str
    user_notes: str | None = None
    injection_signals_json: list[str]
    missed_runs_count: int
    closed_at: datetime | None = None
    sources: list[JobSourceResponse]
    status_history: list[JobStatusHistoryResponse]
    briefing: CompanyBriefingResponse | None = None


class JobStatusUpdateRequest(BaseModel):
    user_status: str
    note: str | None = None
    user_notes: str | None = None


class JobStatusUpdateResponse(BaseModel):
    job_id: str
    user_status: str
    user_notes: str | None = None
    history_entry: JobStatusHistoryResponse


class BatchReevaluateRequest(BaseModel):
    job_ids: list[str] | None = None
    only_active: bool = True
    min_previous_score: int | None = Field(default=None, ge=0, le=100)
    limit: int = Field(default=20, ge=1, le=100)


class BatchReevaluateResponse(BaseModel):
    profile_version: int
    enqueued_count: int
    skipped_already_queued: int
    task_ids: list[str]
    job_ids: list[str]


# --- Tasks ---


class TaskResponse(BaseModel):
    id: str
    input_type: str
    input_url: str | None = None
    input_metadata_json: dict[str, Any]
    job_id: str | None = None
    status: str
    current_stage: str
    attempts: int
    max_attempts: int
    error_code: str | None = None
    error_message: str | None = None
    worker_id: str | None = None
    heartbeat_at: datetime | None = None
    created_at: datetime
    finished_at: datetime | None = None


class TaskListResponse(BaseModel):
    items: list[TaskResponse]
    total: int
    limit: int
    offset: int


# --- Export ---


class ExportRequest(BaseModel):
    format: ExportFormat = "json"


# --- Job Imports ---


class ImportUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    company_name: str | None = Field(default=None, max_length=255)
    company_domain: str | None = Field(default=None, max_length=255)

    @field_validator("url")
    @classmethod
    def _validate_http_url(cls, value: str) -> str:
        cleaned = value.strip()
        parsed = urlsplit(cleaned)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("URL must use http or https scheme with a valid hostname")
        return cleaned


class ImportTextRequest(BaseModel):
    text: str = Field(min_length=10)
    title: str | None = Field(default=None, max_length=500)
    company_name: str | None = Field(default=None, max_length=255)
    company_domain: str | None = Field(default=None, max_length=255)
    source_url: str | None = Field(default=None, max_length=2048)
