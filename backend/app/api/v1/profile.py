"""Profile endpoints: GET /profile, PUT /profile, POST /profile/import-resume."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AppSettings, DbSession
from app.api.v1.schemas import (
    ImportResumeRequest,
    ImportResumeResponse,
    PrivacyMode,
    ProfileResponse,
    ProfileUpdateRequest,
)
from app.config import Settings
from app.models import CandidateProfile
from app.schemas.profile import (
    CandidateExclusions,
    CandidatePreferences,
    CandidateSkills,
)
from app.security import redact_pii

router = APIRouter(prefix="/profile", tags=["profile"])


def _privacy_mode(settings: Settings) -> PrivacyMode:
    return "ollama_local" if settings.llm_provider == "ollama" else "cloud_structured_only"


def _to_profile_response(profile: CandidateProfile, settings: Settings) -> ProfileResponse:
    return ProfileResponse(
        id=profile.id,
        version=profile.version,
        name=profile.name,
        preferred_currency=profile.preferred_currency,
        skills=CandidateSkills.model_validate(profile.skills_json or {}),
        preferences=CandidatePreferences.model_validate(profile.preferences_json or {}),
        exclusions=CandidateExclusions.model_validate(profile.exclusions_json or {}),
        has_raw_resume=bool(profile.raw_resume_text),
        redact_pii_for_cloud=profile.redact_pii_for_cloud,
        privacy_mode=_privacy_mode(settings),
        updated_at=profile.updated_at,
    )


async def _get_latest_profile(session: AsyncSession) -> CandidateProfile | None:
    result = await session.execute(
        select(CandidateProfile).order_by(CandidateProfile.updated_at.desc()).limit(1)
    )
    return result.scalar_one_or_none()


@router.get("", response_model=ProfileResponse)
async def get_profile(
    session: DbSession,
    settings: AppSettings,
) -> ProfileResponse:
    profile = await _get_latest_profile(session)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Candidate profile not found",
        )
    return _to_profile_response(profile, settings)


@router.put("", response_model=ProfileResponse)
async def upsert_profile(
    payload: ProfileUpdateRequest,
    session: DbSession,
    settings: AppSettings,
) -> ProfileResponse:
    profile = await _get_latest_profile(session)
    if profile is None:
        profile = CandidateProfile(
            version=1,
            name=payload.name,
            preferred_currency=payload.preferred_currency,
            skills_json=payload.skills.model_dump(mode="json"),
            preferences_json=payload.preferences.model_dump(mode="json"),
            exclusions_json=payload.exclusions.model_dump(mode="json"),
            raw_resume_text=payload.raw_resume_text,
            redact_pii_for_cloud=payload.redact_pii_for_cloud,
        )
        session.add(profile)
    else:
        profile.version += 1
        profile.name = payload.name
        profile.preferred_currency = payload.preferred_currency
        profile.skills_json = payload.skills.model_dump(mode="json")
        profile.preferences_json = payload.preferences.model_dump(mode="json")
        profile.exclusions_json = payload.exclusions.model_dump(mode="json")
        profile.redact_pii_for_cloud = payload.redact_pii_for_cloud
        if payload.raw_resume_text is not None:
            profile.raw_resume_text = payload.raw_resume_text

    await session.commit()
    await session.refresh(profile)
    return _to_profile_response(profile, settings)


@router.post("/import-resume", response_model=ImportResumeResponse)
async def import_resume(
    payload: ImportResumeRequest,
    session: DbSession,
    settings: AppSettings,
) -> ImportResumeResponse:
    redacted = redact_pii(payload.raw_resume_text)
    if payload.save_raw_resume:
        profile = await _get_latest_profile(session)
        if profile is not None:
            profile.raw_resume_text = payload.raw_resume_text
            await session.commit()

    return ImportResumeResponse(
        redacted_text=redacted.redacted_text,
        redactions=redacted.redactions,
        disclaimer=redacted.disclaimer,
        privacy_mode=_privacy_mode(settings),
    )
