"""SQLAlchemy 2.0 ORM models for JobBrief AI (SDD v1.3 §6 & decisions.md P1/P2/P4)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import JOB_USER_STATUSES, Base, new_uuid, utc_now

_JOB_STATUS_SQL = ", ".join(f"'{s}'" for s in JOB_USER_STATUSES)


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    preferred_currency: Mapped[str] = mapped_column(String(10), nullable=False, default="BRL")
    skills_json: Mapped[dict[str, Any] | list[Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    preferences_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    exclusions_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    raw_resume_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    redact_pii_for_cloud: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    search_runs: Mapped[list[SearchRun]] = relationship(back_populates="profile")
    job_evaluations: Mapped[list[JobEvaluation]] = relationship(back_populates="profile")


class Company(Base):
    __tablename__ = "companies"
    __table_args__ = (
        Index(
            "uq_companies_slug_no_domain",
            "slug",
            unique=True,
            sqlite_where=text("canonical_domain IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    canonical_domain: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    slug: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    aliases_json: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    size_band: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    boards: Mapped[list[CompanyBoard]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    briefings: Mapped[list[CompanyBriefing]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )
    jobs: Mapped[list[Job]] = relationship(
        back_populates="company", cascade="all, delete-orphan"
    )


class CompanyBoard(Base):
    __tablename__ = "company_boards"
    __table_args__ = (
        UniqueConstraint("ats_type", "ats_token", name="uq_company_boards_ats"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    company_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    ats_type: Mapped[str] = mapped_column(String(64), nullable=False)
    ats_token: Mapped[str] = mapped_column(String(255), nullable=False)
    board_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    tier2_opt_in_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    tier2_tos_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    company: Mapped[Company] = relationship(back_populates="boards")
    jobs: Mapped[list[Job]] = relationship(back_populates="board")


class CompanyBriefing(Base):
    __tablename__ = "company_briefings"
    __table_args__ = (
        Index("idx_company_briefings_active", "company_id", "is_superseded", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    company_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    briefing_status: Mapped[str] = mapped_column(String(64), nullable=False)
    is_superseded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    needs_refresh_on_next_view: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    briefing_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    verified_sources_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    total_claims: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verified_claims: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    citation_verification_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    suspected_injection: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model_used: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    company: Mapped[Company] = relationship(back_populates="briefings")


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(f"user_status IN ({_JOB_STATUS_SQL})", name="user_status_valid"),
        Index("idx_jobs_dedup", "company_id", "dedup_fingerprint"),
        Index("idx_jobs_active_status", "is_active", "user_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    company_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    company_board_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("company_boards.id", ondelete="SET NULL"), nullable=True
    )
    dedup_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    location_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    remote_type: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    seniority: Mapped[str | None] = mapped_column(String(64), nullable=True)
    salary_raw: Mapped[str | None] = mapped_column(String(255), nullable=True)
    salary_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    salary_period: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    canonical_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    user_status: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    user_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    suspected_injection: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    injection_signals_json: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    missed_runs_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    company: Mapped[Company] = relationship(back_populates="jobs")
    board: Mapped[CompanyBoard | None] = relationship(back_populates="jobs")
    sources: Mapped[list[JobSource]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    evaluations: Mapped[list[JobEvaluation]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    status_history: Mapped[list[JobStatusHistory]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_job_sources_source_external"),
        Index("idx_job_sources_job_id", "job_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    job: Mapped[Job] = relationship(back_populates="sources")


class JobEvaluation(Base):
    __tablename__ = "job_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "job_id",
            "profile_version",
            "prompt_version",
            "model_used",
            name="uq_job_evaluations_idempotency",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False
    )
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    model_used: Mapped[str] = mapped_column(String(120), nullable=False)
    fit_score: Mapped[int] = mapped_column(Integer, nullable=False)
    recommendation: Mapped[str] = mapped_column(String(64), nullable=False)
    analysis_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    job: Mapped[Job] = relationship(back_populates="evaluations")
    profile: Mapped[CandidateProfile] = relationship(back_populates="job_evaluations")


class JobStatusHistory(Base):
    __tablename__ = "job_status_history"
    __table_args__ = (Index("idx_job_status_history_job_id", "job_id", "changed_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    job: Mapped[Job] = relationship(back_populates="status_history")


class ImportTask(Base):
    __tablename__ = "import_tasks"
    __table_args__ = (Index("idx_import_tasks_queue", "status", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    input_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="text", server_default=text("'text'")
    )
    input_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    input_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    input_metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued", server_default=text("'queued'")
    )
    current_stage: Mapped[str] = mapped_column(
        String(64), nullable=False, default="queued", server_default=text("'queued'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3, server_default=text("3")
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SearchRun(Base):
    __tablename__ = "search_runs"
    __table_args__ = (Index("idx_search_runs_queue", "status", "started_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("candidate_profiles.id", ondelete="CASCADE"), nullable=False
    )
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger_type: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    current_stage: Mapped[str] = mapped_column(String(64), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    search_plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    total_tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    profile: Mapped[CandidateProfile] = relationship(back_populates="search_runs")
    source_logs: Mapped[list[RunSourceLog]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class TaskEvent(Base):
    __tablename__ = "task_events"
    __table_args__ = (Index("idx_task_events_stream", "stream_type", "stream_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    stream_type: Mapped[str] = mapped_column(String(32), nullable=False)
    stream_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class RunSourceLog(Base):
    __tablename__ = "run_source_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("search_runs.id", ondelete="CASCADE"), nullable=False
    )
    company_board_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("company_boards.id", ondelete="SET NULL"), nullable=True
    )
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    run: Mapped[SearchRun] = relationship(back_populates="source_logs")


class RunJob(Base):
    __tablename__ = "run_jobs"

    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("search_runs.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    outcome: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class SearchQueryHistory(Base):
    __tablename__ = "search_query_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("search_runs.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    jobs_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    high_fit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[dict[str, Any] | list[Any] | str | int | float | bool | None] = (
        mapped_column(JSON, nullable=True)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )
