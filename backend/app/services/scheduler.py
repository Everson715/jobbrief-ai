"""Recurring SearchRun scheduler persisted in AppSetting (Issue #17)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppSetting, CandidateProfile, SearchRun, utc_now

SCHEDULE_SETTING_KEY = "search_run_schedule"


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class ScheduleConfig(BaseModel):
    """Persisted recurring schedule configuration for automated SearchRuns."""

    enabled: bool = False
    interval_hours: int = Field(default=12, ge=1, le=168)
    max_jobs_to_evaluate: int | None = Field(default=None, ge=1)
    max_briefings: int | None = Field(default=None, ge=1)
    last_enqueued_at: datetime | None = None
    next_run_at: datetime | None = None


async def get_schedule_config(session: AsyncSession) -> ScheduleConfig:
    """Read the current ScheduleConfig from AppSetting, returning defaults if absent."""
    row = await session.scalar(
        select(AppSetting).where(AppSetting.key == SCHEDULE_SETTING_KEY)
    )
    if row is None or not isinstance(row.value_json, dict):
        return ScheduleConfig()
    return ScheduleConfig.model_validate(row.value_json)


async def save_schedule_config(
    session: AsyncSession,
    config: ScheduleConfig,
    *,
    now: datetime | None = None,
) -> ScheduleConfig:
    """Persist ScheduleConfig to AppSetting, initializing next_run_at when enabled."""
    ts = _ensure_utc(now or utc_now())
    normalized = config.model_copy()
    if normalized.enabled and normalized.next_run_at is None:
        normalized.next_run_at = ts + timedelta(hours=normalized.interval_hours)
    if not normalized.enabled:
        normalized.next_run_at = None

    payload = normalized.model_dump(mode="json")
    row = await session.scalar(
        select(AppSetting).where(AppSetting.key == SCHEDULE_SETTING_KEY)
    )
    if row is None:
        session.add(AppSetting(key=SCHEDULE_SETTING_KEY, value_json=payload, updated_at=ts))
    else:
        row.value_json = payload
        row.updated_at = ts
    await session.flush()
    return normalized


async def maybe_enqueue_scheduled_run(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> SearchRun | None:
    """Enqueue a scheduled SearchRun if enabled, due, and no active run is overlapping."""
    ts = _ensure_utc(now or utc_now())
    config = await get_schedule_config(session)
    if not config.enabled:
        return None
    if config.next_run_at is not None and _ensure_utc(config.next_run_at) > ts:
        return None

    active_run = await session.scalar(
        select(SearchRun.id)
        .where(SearchRun.status.in_(("queued", "running", "cancelling")))
        .limit(1)
    )
    if active_run is not None:
        return None

    profile = await session.scalar(
        select(CandidateProfile).order_by(CandidateProfile.updated_at.desc()).limit(1)
    )
    if profile is None:
        return None

    run = SearchRun(
        profile_id=profile.id,
        profile_version=profile.version,
        trigger_type="scheduled",
        status="queued",
        current_stage="queued",
        search_plan_json={
            "max_jobs_to_evaluate": config.max_jobs_to_evaluate,
            "max_briefings": config.max_briefings,
        },
        started_at=ts,
    )
    session.add(run)

    updated_config = config.model_copy(
        update={
            "last_enqueued_at": ts,
            "next_run_at": ts + timedelta(hours=config.interval_hours),
        }
    )
    await save_schedule_config(session, updated_config, now=ts)
    await session.flush()
    return run
