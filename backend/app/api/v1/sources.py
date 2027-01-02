"""Sources (CompanyBoard) CRUD, seed catalog, and Tier 2 opt-in endpoints (Issue #17)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.deps import DbSession
from app.api.v1.schemas import CompanySummary
from app.models import CompanyBoard, utc_now
from app.services.catalog import seed_boards_from_catalog
from app.services.company_resolver import CompanyResolver

router = APIRouter(prefix="/sources", tags=["sources"])

TIER2_ATS_TYPES: frozenset[str] = frozenset({"wellfound", "indeed", "glassdoor"})
TIER2_TOS_VERSION = "tier2-tos-v1"


class SourceBoardResponse(BaseModel):
    id: str
    ats_type: str
    ats_token: str
    board_url: str
    is_active: bool
    is_tier2: bool
    tier2_opt_in_at: datetime | None = None
    tier2_tos_version: str | None = None
    last_success_at: datetime | None = None
    created_at: datetime
    company: CompanySummary


class SourceListResponse(BaseModel):
    items: list[SourceBoardResponse]
    total: int
    limit: int
    offset: int


class SourceCreateRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=255)
    company_domain: str | None = None
    ats_type: str = Field(min_length=1, max_length=64)
    ats_token: str = Field(min_length=1, max_length=255)
    board_url: str = Field(min_length=1, max_length=1024)
    is_active: bool = True
    accept_tier2_tos: bool = False


class SourceUpdateRequest(BaseModel):
    is_active: bool | None = None
    board_url: str | None = Field(default=None, min_length=1, max_length=1024)
    accept_tier2_tos: bool | None = None


class SeedCatalogRequest(BaseModel):
    regions: list[str] | None = None


class SeedCatalogResponse(BaseModel):
    inserted_count: int
    total_boards: int


def _validate_http_url(url: str) -> str:
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid board_url {url!r}: must be an http/https URL with hostname",
        )
    return cleaned


def _to_source_response(board: CompanyBoard) -> SourceBoardResponse:
    return SourceBoardResponse(
        id=board.id,
        ats_type=board.ats_type,
        ats_token=board.ats_token,
        board_url=board.board_url,
        is_active=board.is_active,
        is_tier2=board.ats_type.lower() in TIER2_ATS_TYPES,
        tier2_opt_in_at=board.tier2_opt_in_at,
        tier2_tos_version=board.tier2_tos_version,
        last_success_at=board.last_success_at,
        created_at=board.created_at,
        company=CompanySummary(
            id=board.company.id,
            name=board.company.name,
            slug=board.company.slug,
            canonical_domain=board.company.canonical_domain,
        ),
    )


@router.get("", response_model=SourceListResponse)
async def list_sources(
    session: DbSession,
    ats_type: Annotated[str | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SourceListResponse:
    stmt = select(CompanyBoard).options(selectinload(CompanyBoard.company))
    count_stmt = select(func.count(CompanyBoard.id))

    if ats_type:
        normalized_type = ats_type.strip().lower()
        stmt = stmt.where(CompanyBoard.ats_type == normalized_type)
        count_stmt = count_stmt.where(CompanyBoard.ats_type == normalized_type)
    if is_active is not None:
        stmt = stmt.where(CompanyBoard.is_active.is_(is_active))
        count_stmt = count_stmt.where(CompanyBoard.is_active.is_(is_active))

    total = int((await session.execute(count_stmt)).scalar_one() or 0)
    rows = (
        await session.scalars(
            stmt.order_by(CompanyBoard.created_at.desc()).offset(offset).limit(limit)
        )
    ).all()

    return SourceListResponse(
        items=[_to_source_response(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=SourceBoardResponse, status_code=status.HTTP_201_CREATED)
async def create_source(
    payload: SourceCreateRequest,
    session: DbSession,
) -> SourceBoardResponse:
    ats_type = payload.ats_type.strip().lower()
    ats_token = payload.ats_token.strip()
    board_url = _validate_http_url(payload.board_url)

    is_tier2 = ats_type in TIER2_ATS_TYPES
    if is_tier2 and not payload.accept_tier2_tos:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Tier 2 source {ats_type!r} requires explicit ToS opt-in "
                "(accept_tier2_tos=true)"
            ),
        )

    existing = await session.scalar(
        select(CompanyBoard).where(
            CompanyBoard.ats_type == ats_type,
            CompanyBoard.ats_token == ats_token,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Source {ats_type}:{ats_token} already exists",
        )

    company = await CompanyResolver().resolve_or_create(
        session,
        name=payload.company_name,
        domain=payload.company_domain,
    )
    now = utc_now()
    board = CompanyBoard(
        company_id=company.id,
        ats_type=ats_type,
        ats_token=ats_token,
        board_url=board_url,
        is_active=payload.is_active,
        tier2_opt_in_at=now if is_tier2 else None,
        tier2_tos_version=TIER2_TOS_VERSION if is_tier2 else None,
    )
    session.add(board)
    await session.commit()

    loaded = await session.scalar(
        select(CompanyBoard)
        .where(CompanyBoard.id == board.id)
        .options(selectinload(CompanyBoard.company))
    )
    assert loaded is not None
    return _to_source_response(loaded)


@router.post("/seed-catalog", response_model=SeedCatalogResponse)
async def seed_catalog_sources(
    session: DbSession,
    payload: Annotated[SeedCatalogRequest | None, Body()] = None,
) -> SeedCatalogResponse:
    req = payload or SeedCatalogRequest()
    inserted = await seed_boards_from_catalog(session, regions=req.regions)
    await session.commit()
    total = int((await session.scalar(select(func.count(CompanyBoard.id)))) or 0)
    return SeedCatalogResponse(inserted_count=inserted, total_boards=total)


@router.patch("/{source_id}", response_model=SourceBoardResponse)
async def update_source(
    source_id: str,
    payload: SourceUpdateRequest,
    session: DbSession,
) -> SourceBoardResponse:
    board = await session.scalar(
        select(CompanyBoard)
        .where(CompanyBoard.id == source_id)
        .options(selectinload(CompanyBoard.company))
    )
    if board is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")

    is_tier2 = board.ats_type.lower() in TIER2_ATS_TYPES
    if payload.accept_tier2_tos is True and board.tier2_opt_in_at is None:
        board.tier2_opt_in_at = utc_now()
        board.tier2_tos_version = TIER2_TOS_VERSION
    elif payload.accept_tier2_tos is False and is_tier2:
        board.is_active = False

    if payload.is_active is not None:
        if payload.is_active and is_tier2 and board.tier2_opt_in_at is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Tier 2 source requires accept_tier2_tos=true before activation",
            )
        board.is_active = payload.is_active

    if payload.board_url is not None:
        board.board_url = _validate_http_url(payload.board_url)

    await session.commit()
    await session.refresh(board)
    return _to_source_response(board)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(
    source_id: str,
    session: DbSession,
) -> Response:
    board = await session.scalar(select(CompanyBoard).where(CompanyBoard.id == source_id))
    if board is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    await session.delete(board)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
