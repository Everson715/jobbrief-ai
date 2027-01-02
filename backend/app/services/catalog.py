"""Curated multi-board Tier 1 catalog loader and idempotent DB seeder (Issue #14)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CompanyBoard
from app.services.company_resolver import CompanyResolver

CatalogRegion = Literal["global", "br_latam"]

DEFAULT_CATALOG_PATH = Path(__file__).resolve().parents[3] / "data" / "ats_catalog.json"


class CatalogBoardEntry(BaseModel):
    """Single curated board entry in data/ats_catalog.json."""

    company_name: str
    canonical_domain: str | None = None
    ats_type: str
    ats_token: str
    board_url: str
    region: CatalogRegion = "global"
    tags: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class ATSCatalog(BaseModel):
    """Validated seed catalog of Tier 1 company boards."""

    version: str = "1.0"
    updated_at: str = ""
    boards: list[CatalogBoardEntry] = Field(default_factory=list)


def load_ats_catalog(path: Path | None = None) -> ATSCatalog:
    """Load and validate the seed ATS catalog from disk."""
    target = path or DEFAULT_CATALOG_PATH
    raw = json.loads(target.read_text(encoding="utf-8"))
    return ATSCatalog.model_validate(raw)


async def seed_boards_from_catalog(
    session: AsyncSession,
    catalog: ATSCatalog | None = None,
    *,
    regions: Sequence[str] | None = None,
    resolver: CompanyResolver | None = None,
) -> int:
    """Idempotently seed Company and CompanyBoard rows from the catalog; returns inserted count."""
    loaded = catalog or load_ats_catalog()
    allowed_regions = {r.strip().lower() for r in regions} if regions else None
    company_resolver = resolver or CompanyResolver()
    inserted = 0

    for entry in loaded.boards:
        if allowed_regions is not None and entry.region.lower() not in allowed_regions:
            continue

        existing_board = await session.scalar(
            select(CompanyBoard).where(
                CompanyBoard.ats_type == entry.ats_type,
                CompanyBoard.ats_token == entry.ats_token,
            )
        )
        if existing_board is not None:
            continue

        company = await company_resolver.resolve_or_create(
            session,
            name=entry.company_name,
            domain=entry.canonical_domain,
        )
        session.add(
            CompanyBoard(
                company_id=company.id,
                ats_type=entry.ats_type,
                ats_token=entry.ats_token,
                board_url=entry.board_url,
                is_active=True,
            )
        )
        await session.flush()
        inserted += 1

    return inserted
