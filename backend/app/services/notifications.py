"""High-fit job alert digest and SSRF-safe webhook dispatch (Issue #19)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import CompanyBriefing, Job, JobEvaluation

ALLOWED_DISCORD_HOSTS: frozenset[str] = frozenset({"discord.com", "discordapp.com"})

WebhookPoster = Callable[[str, dict[str, Any]], Awaitable[int]]


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class NotificationConfig(BaseModel):
    """Notification channel configuration with SSRF-safe Discord webhook validation."""

    enabled: bool = False
    min_fit_score: int = Field(default=85, ge=0, le=100)
    discord_webhook_url: str | None = None
    telegram_chat_id: str | None = None

    @field_validator("discord_webhook_url")
    @classmethod
    def _validate_discord_webhook(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        parsed = urlsplit(cleaned)
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme.lower() != "https"
            or host not in ALLOWED_DISCORD_HOSTS
            or not parsed.path.startswith("/api/webhooks/")
        ):
            raise ValueError(
                "discord_webhook_url must use https://discord.com/api/webhooks/..."
            )
        return cleaned


class AlertDigestItem(BaseModel):
    """Single high-fit job summary included in an alert digest."""

    job_id: str
    title: str
    company_name: str
    fit_score: int
    recommendation: str
    briefing_status: str | None = None
    canonical_url: str | None = None


class AlertDigestResponse(BaseModel):
    """Previewable digest payload for Telegram/Discord notifications."""

    min_fit_score: int
    count: int
    items: list[AlertDigestItem]
    markdown: str


def format_digest_markdown(
    items: list[AlertDigestItem],
    *,
    min_fit_score: int,
) -> str:
    """Format high-fit alert items into a concise Markdown digest."""
    if not items:
        return f"Nenhuma vaga ativa com fit >= {min_fit_score} encontrada."

    lines = [f"**JobBrief AI — {len(items)} vaga(s) com fit >= {min_fit_score}**", ""]
    for item in items:
        brief = item.briefing_status or "sem_briefing"
        link_part = f" — {item.canonical_url}" if item.canonical_url else ""
        lines.append(
            f"- **[Fit {item.fit_score}] {item.title}** ({item.company_name} · "
            f"{item.recommendation} · briefing: {brief}){link_part}"
        )
    return "\n".join(lines)


async def build_high_fit_digest(
    session: AsyncSession,
    *,
    min_fit_score: int = 85,
    limit: int = 10,
) -> AlertDigestResponse:
    """Build a digest of active jobs whose latest evaluation meets min_fit_score."""
    jobs = (
        await session.scalars(
            select(Job)
            .where(Job.is_active.is_(True))
            .options(selectinload(Job.company), selectinload(Job.evaluations))
        )
    ).all()

    matched: list[tuple[Job, JobEvaluation]] = []
    for job in jobs:
        if not job.evaluations:
            continue
        latest = max(job.evaluations, key=lambda ev: _ensure_utc(ev.evaluated_at))
        if latest.fit_score >= min_fit_score:
            matched.append((job, latest))

    matched.sort(key=lambda pair: (-pair[1].fit_score, pair[0].title))
    top = matched[: max(1, limit)]

    company_ids = {job.company_id for job, _ in top}
    briefing_by_company: dict[str, str] = {}
    if company_ids:
        briefings = (
            await session.scalars(
                select(CompanyBriefing)
                .where(
                    CompanyBriefing.company_id.in_(company_ids),
                    CompanyBriefing.is_superseded.is_(False),
                )
                .order_by(CompanyBriefing.generated_at.desc())
            )
        ).all()
        for b in briefings:
            briefing_by_company.setdefault(b.company_id, b.briefing_status)

    items = [
        AlertDigestItem(
            job_id=job.id,
            title=job.title,
            company_name=job.company.name,
            fit_score=ev.fit_score,
            recommendation=ev.recommendation,
            briefing_status=briefing_by_company.get(job.company_id),
            canonical_url=job.canonical_url,
        )
        for job, ev in top
    ]

    return AlertDigestResponse(
        min_fit_score=min_fit_score,
        count=len(items),
        items=items,
        markdown=format_digest_markdown(items, min_fit_score=min_fit_score),
    )


async def _default_poster(url: str, payload: dict[str, Any]) -> int:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(url, json=payload)
        return resp.status_code


async def dispatch_discord_webhook(
    webhook_url: str,
    content: str,
    *,
    poster: WebhookPoster | None = None,
) -> bool:
    """Validate Discord webhook URL against SSRF and send a bounded Markdown message."""
    cfg = NotificationConfig(enabled=True, discord_webhook_url=webhook_url)
    assert cfg.discord_webhook_url is not None
    send = poster or _default_poster
    status_code = await send(cfg.discord_webhook_url, {"content": content[:1900]})
    return 200 <= status_code < 300
