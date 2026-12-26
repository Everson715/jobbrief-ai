"""Initial JobBrief AI SQLite WAL schema (Issue #7).

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-26 18:55:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "candidate_profiles",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("preferred_currency", sa.String(length=10), nullable=False),
        sa.Column("skills_json", sa.JSON(), nullable=False),
        sa.Column("preferences_json", sa.JSON(), nullable=False),
        sa.Column("exclusions_json", sa.JSON(), nullable=False),
        sa.Column("raw_resume_text", sa.Text(), nullable=True),
        sa.Column("redact_pii_for_cloud", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_candidate_profiles"),
    )

    op.create_table(
        "companies",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("canonical_domain", sa.String(length=255), nullable=True),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("aliases_json", sa.JSON(), nullable=False),
        sa.Column("industry", sa.String(length=120), nullable=True),
        sa.Column("size_band", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_companies"),
        sa.UniqueConstraint("canonical_domain", name="uq_companies_canonical_domain"),
    )
    op.create_index(
        "uq_companies_slug_no_domain",
        "companies",
        ["slug"],
        unique=True,
        sqlite_where=sa.text("canonical_domain IS NULL"),
    )

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("value_json", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key", name="pk_app_settings"),
    )

    op.create_table(
        "task_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("stream_type", sa.String(length=32), nullable=False),
        sa.Column("stream_id", sa.String(length=36), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_task_events"),
    )
    op.create_index(
        "idx_task_events_stream",
        "task_events",
        ["stream_type", "stream_id", "id"],
        unique=False,
    )

    op.create_table(
        "company_boards",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("ats_type", sa.String(length=64), nullable=False),
        sa.Column("ats_token", sa.String(length=255), nullable=False),
        sa.Column("board_url", sa.String(length=1024), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("tier2_opt_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tier2_tos_version", sa.String(length=64), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_company_boards_company_id_companies",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_company_boards"),
        sa.UniqueConstraint("ats_type", "ats_token", name="uq_company_boards_ats"),
    )

    op.create_table(
        "company_briefings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("briefing_status", sa.String(length=64), nullable=False),
        sa.Column("is_superseded", sa.Boolean(), nullable=False),
        sa.Column("needs_refresh_on_next_view", sa.Boolean(), nullable=False),
        sa.Column("briefing_json", sa.JSON(), nullable=False),
        sa.Column("verified_sources_json", sa.JSON(), nullable=False),
        sa.Column("total_claims", sa.Integer(), nullable=False),
        sa.Column("verified_claims", sa.Integer(), nullable=False),
        sa.Column("citation_verification_rate", sa.Float(), nullable=False),
        sa.Column("suspected_injection", sa.Boolean(), nullable=False),
        sa.Column("model_used", sa.String(length=120), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_company_briefings_company_id_companies",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_company_briefings"),
    )
    op.create_index(
        "idx_company_briefings_active",
        "company_briefings",
        ["company_id", "is_superseded", "expires_at"],
        unique=False,
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("company_board_id", sa.String(length=36), nullable=True),
        sa.Column("dedup_fingerprint", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("location_raw", sa.String(length=255), nullable=True),
        sa.Column("remote_type", sa.String(length=32), nullable=False),
        sa.Column("seniority", sa.String(length=64), nullable=True),
        sa.Column("salary_raw", sa.String(length=255), nullable=True),
        sa.Column("salary_min", sa.Float(), nullable=True),
        sa.Column("salary_max", sa.Float(), nullable=True),
        sa.Column("salary_currency", sa.String(length=10), nullable=True),
        sa.Column("salary_period", sa.String(length=32), nullable=True),
        sa.Column("description_md", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.String(length=2048), nullable=True),
        sa.Column("user_status", sa.String(length=32), nullable=False),
        sa.Column("user_notes", sa.Text(), nullable=True),
        sa.Column("suspected_injection", sa.Boolean(), nullable=False),
        sa.Column("injection_signals_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("missed_runs_count", sa.Integer(), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "user_status IN ('new', 'reviewing', 'saved', 'applied', 'interview', "
            "'offer', 'dismissed')",
            name="ck_jobs_user_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["company_board_id"],
            ["company_boards.id"],
            name="fk_jobs_company_board_id_company_boards",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_jobs_company_id_companies",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
    )
    op.create_index(
        "idx_jobs_active_status",
        "jobs",
        ["is_active", "user_status"],
        unique=False,
    )
    op.create_index(
        "idx_jobs_dedup",
        "jobs",
        ["company_id", "dedup_fingerprint"],
        unique=False,
    )

    op.create_table(
        "search_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("profile_id", sa.String(length=36), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("trigger_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("current_stage", sa.String(length=64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("search_plan_json", sa.JSON(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("total_tokens_in", sa.Integer(), nullable=False),
        sa.Column("total_tokens_out", sa.Integer(), nullable=False),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["candidate_profiles.id"],
            name="fk_search_runs_profile_id_candidate_profiles",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_search_runs"),
    )
    op.create_index(
        "idx_search_runs_queue",
        "search_runs",
        ["status", "started_at"],
        unique=False,
    )

    op.create_table(
        "import_tasks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "input_type",
            sa.String(length=32),
            server_default=sa.text("'text'"),
            nullable=False,
        ),
        sa.Column("input_url", sa.String(length=2048), nullable=True),
        sa.Column("input_text", sa.Text(), nullable=True),
        sa.Column(
            "input_metadata_json",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("job_id", sa.String(length=36), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column(
            "current_stage",
            sa.String(length=64),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default=sa.text("3"), nullable=False),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_import_tasks_job_id_jobs",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_import_tasks"),
    )
    op.create_index(
        "idx_import_tasks_queue",
        "import_tasks",
        ["status", "created_at"],
        unique=False,
    )

    op.create_table(
        "job_evaluations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("profile_id", sa.String(length=36), nullable=False),
        sa.Column("profile_version", sa.Integer(), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("model_used", sa.String(length=120), nullable=False),
        sa.Column("fit_score", sa.Integer(), nullable=False),
        sa.Column("recommendation", sa.String(length=64), nullable=False),
        sa.Column("analysis_json", sa.JSON(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_job_evaluations_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"],
            ["candidate_profiles.id"],
            name="fk_job_evaluations_profile_id_candidate_profiles",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_evaluations"),
        sa.UniqueConstraint(
            "job_id",
            "profile_version",
            "prompt_version",
            "model_used",
            name="uq_job_evaluations_idempotency",
        ),
    )

    op.create_table(
        "job_sources",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("source_url", sa.String(length=2048), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_job_sources_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_sources"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_job_sources_source_external"),
    )
    op.create_index("idx_job_sources_job_id", "job_sources", ["job_id"], unique=False)

    op.create_table(
        "job_status_history",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_job_status_history_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_job_status_history"),
    )
    op.create_index(
        "idx_job_status_history_job_id",
        "job_status_history",
        ["job_id", "changed_at"],
        unique=False,
    )

    op.create_table(
        "run_jobs",
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("outcome", sa.String(length=64), nullable=False),
        sa.Column("embedding_score", sa.Float(), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_run_jobs_job_id_jobs",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["search_runs.id"],
            name="fk_run_jobs_run_id_search_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("run_id", "job_id", "source_id", name="pk_run_jobs"),
    )

    op.create_table(
        "run_source_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("company_board_id", sa.String(length=36), nullable=True),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("stage", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("raw_count", sa.Integer(), nullable=False),
        sa.Column("new_count", sa.Integer(), nullable=False),
        sa.Column("duplicate_count", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["company_board_id"],
            ["company_boards.id"],
            name="fk_run_source_logs_company_board_id_company_boards",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["search_runs.id"],
            name="fk_run_source_logs_run_id_search_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_run_source_logs"),
    )

    op.create_table(
        "search_query_history",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=False),
        sa.Column("jobs_found", sa.Integer(), nullable=False),
        sa.Column("high_fit_count", sa.Integer(), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["search_runs.id"],
            name="fk_search_query_history_run_id_search_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_search_query_history"),
    )

    op.execute(
        """
        CREATE TRIGGER trg_jobs_initial_status_history
        AFTER INSERT ON jobs
        BEGIN
            INSERT INTO job_status_history (id, job_id, from_status, to_status, note, changed_at)
            VALUES (
                lower(hex(randomblob(16))),
                NEW.id,
                NULL,
                NEW.user_status,
                NULL,
                COALESCE(NEW.first_seen_at, CURRENT_TIMESTAMP)
            );
        END;
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_jobs_initial_status_history")

    op.drop_table("search_query_history")
    op.drop_table("run_source_logs")
    op.drop_table("run_jobs")
    op.drop_index("idx_job_status_history_job_id", table_name="job_status_history")
    op.drop_table("job_status_history")
    op.drop_index("idx_job_sources_job_id", table_name="job_sources")
    op.drop_table("job_sources")
    op.drop_table("job_evaluations")
    op.drop_index("idx_import_tasks_queue", table_name="import_tasks")
    op.drop_table("import_tasks")
    op.drop_index("idx_search_runs_queue", table_name="search_runs")
    op.drop_table("search_runs")
    op.drop_index("idx_jobs_dedup", table_name="jobs")
    op.drop_index("idx_jobs_active_status", table_name="jobs")
    op.drop_table("jobs")
    op.drop_index("idx_company_briefings_active", table_name="company_briefings")
    op.drop_table("company_briefings")
    op.drop_table("company_boards")
    op.drop_index("idx_task_events_stream", table_name="task_events")
    op.drop_table("task_events")
    op.drop_table("app_settings")
    op.drop_index("uq_companies_slug_no_domain", table_name="companies")
    op.drop_table("companies")
    op.drop_table("candidate_profiles")
