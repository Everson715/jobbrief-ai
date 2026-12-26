"""Tests for CompanyResolver canonical_domain resolution and deterministic merge (Issue #21)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.db.session import create_app_engine, create_session_factory
from app.models import Company, CompanyBoard, CompanyBriefing, Job
from app.services.company_resolver import (
    CompanyResolver,
    extract_canonical_domain,
    normalize_company_slug,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _migrate_head(db_path: Path) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "app" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")


class TestDomainAndSlugHelpers:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("https://www.Acme.com/careers?ref=1", "acme.com"),
            ("nubank.com.br", "nubank.com.br"),
            ("https://boards.greenhouse.io/acme", None),
            ("https://acme.gupy.io/", None),
            ("https://jobs.lever.co/acme", None),
            ("https://www.linkedin.com/company/acme", None),
            ("https://br.indeed.com/cmp/Acme", None),
            ("   ", None),
            (None, None),
        ],
    )
    def test_extract_canonical_domain_rejects_ats_and_normalizes(
        self, raw: str | None, expected: str | None
    ) -> None:
        assert extract_canonical_domain(raw) == expected

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("Café & Tecnologia Ltda.", "cafe-tecnologia"),
            ("Acme Corporation Inc.", "acme"),
            ("Nubank S.A.", "nubank"),
            ("Beta Cloud LLC", "beta-cloud"),
            ("   ", "unknown-company"),
        ],
    )
    def test_normalize_company_slug(self, name: str, expected: str) -> None:
        assert normalize_company_slug(name) == expected


@pytest.mark.asyncio
async def test_resolve_or_create_domain_promotion_and_auto_merge(tmp_path: Path) -> None:
    db_path = tmp_path / "resolver.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    resolver = CompanyResolver()

    try:
        async with session_factory() as session:
            # 1. Created without domain (ATS URL is rejected by extract_canonical_domain)
            c1 = await resolver.resolve_or_create(
                session,
                name="Acme Tecnologia Ltda.",
                domain="https://acme.gupy.io/",
                industry="Fintech",
            )
            assert c1.canonical_domain is None
            assert c1.slug == "acme-tecnologia"

            # 2. Same company later resolved with real domain -> promotes c1 in place
            c2 = await resolver.resolve_or_create(
                session,
                name="Acme Tecnologia",
                domain="https://www.acmetec.com.br/sobre",
                size_band="201-500",
            )
            assert c2.id == c1.id
            assert c2.canonical_domain == "acmetec.com.br"
            assert c2.industry == "Fintech"
            assert c2.size_band == "201-500"
            assert "Acme Tecnologia" in c2.aliases_json

            # 3. Idempotent lookup by canonical_domain
            c3 = await resolver.resolve_or_create(
                session,
                name="Acme Tech",
                domain="acmetec.com.br",
            )
            assert c3.id == c1.id
            assert "Acme Tech" in c3.aliases_json
            await session.commit()

        # 4. Pre-existing domainless + domain company with same slug -> auto-merges
        async with session_factory() as session:
            domain_co = Company(
                slug="zeta",
                name="Zeta",
                canonical_domain="zeta.dev",
                aliases_json=[],
            )
            no_domain_co = Company(
                slug="zeta",
                name="Zeta Labs",
                canonical_domain=None,
                aliases_json=["Zeta Brasil"],
            )
            session.add_all([domain_co, no_domain_co])
            await session.flush()

            session.add(
                Job(
                    company_id=no_domain_co.id,
                    dedup_fingerprint="fp-zeta-1",
                    title="Backend Engineer",
                )
            )
            await session.commit()
            domain_co_id = domain_co.id
            no_domain_co_id = no_domain_co.id

        async with session_factory() as session:
            resolved = await resolver.resolve_or_create(
                session,
                name="Zeta Inc.",
                domain="https://zeta.dev",
            )
            await session.commit()
            assert resolved.id == domain_co_id
            assert await session.get(Company, no_domain_co_id) is None
            jobs = (
                await session.scalars(select(Job).where(Job.company_id == domain_co_id))
            ).all()
            assert len(jobs) == 1
            assert "Zeta Labs" in resolved.aliases_json
            assert "Zeta Brasil" in resolved.aliases_json
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_resolve_without_domain_reuses_unique_and_avoids_ambiguous_slug(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "ambiguous.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    resolver = CompanyResolver()

    try:
        async with session_factory() as session:
            only_one = await resolver.resolve_or_create(
                session, name="Nova Cloud", domain="novacloud.io"
            )
            reused = await resolver.resolve_or_create(
                session, name="Nova Cloud Inc.", domain=None
            )
            assert reused.id == only_one.id

            # Two distinct domains sharing slug 'spark' -> do not guess when domain is None
            await resolver.resolve_or_create(session, name="Spark", domain="spark.us")
            await resolver.resolve_or_create(session, name="Spark", domain="spark.com.br")
            ambiguous = await resolver.resolve_or_create(session, name="Spark", domain=None)
            await session.commit()

            assert ambiguous.canonical_domain is None
            sparks = (
                await session.scalars(select(Company).where(Company.slug == "spark"))
            ).all()
            assert len(sparks) == 3
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_merge_companies_repoints_entities_and_reconciles_briefings(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "merge.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)
    resolver = CompanyResolver()
    now = datetime(2026, 12, 26, 19, 0, tzinfo=UTC)

    try:
        async with session_factory() as session:
            target = Company(
                slug="target-co",
                name="Target Co",
                canonical_domain=None,
                aliases_json=["Target"],
            )
            source = Company(
                slug="source-co",
                name="Source Co",
                canonical_domain="target.io",
                aliases_json=["Source Alias"],
                industry="Cloud",
                size_band="51-200",
            )
            session.add_all([target, source])
            await session.flush()

            board = CompanyBoard(
                company_id=source.id,
                ats_type="ashby",
                ats_token="target",
                board_url="https://jobs.ashbyhq.com/target",
            )
            job = Job(
                company_id=source.id,
                dedup_fingerprint="fp-merge-1",
                title="SRE",
            )

            # Expired briefing even with rate 1.0 must lose to non-expired briefings
            b_expired = CompanyBriefing(
                company_id=target.id,
                briefing_status="verified",
                is_superseded=False,
                citation_verification_rate=1.0,
                model_used="gemini-2.5-pro",
                prompt_version="v1",
                generated_at=now - timedelta(days=20),
                expires_at=now - timedelta(days=1),
            )
            b_low = CompanyBriefing(
                company_id=target.id,
                briefing_status="partial_warning",
                is_superseded=False,
                citation_verification_rate=0.72,
                model_used="gemini-2.5-pro",
                prompt_version="v1",
                generated_at=now - timedelta(hours=2),
                expires_at=now + timedelta(days=14),
            )
            b_winner = CompanyBriefing(
                company_id=source.id,
                briefing_status="verified",
                is_superseded=False,
                citation_verification_rate=0.95,
                model_used="gemini-2.5-pro",
                prompt_version="v1",
                generated_at=now - timedelta(hours=1),
                expires_at=now + timedelta(days=14),
            )
            session.add_all([board, job, b_expired, b_low, b_winner])
            await session.commit()

            target_id = target.id
            source_id = source.id
            winner_id = b_winner.id
            low_id = b_low.id
            expired_id = b_expired.id

        async with session_factory() as session:
            result = await resolver.merge_companies(
                session, source_id=source_id, target_id=target_id, now=now
            )
            await session.commit()

            assert result.jobs_repointed == 1
            assert result.boards_repointed == 1
            assert result.briefings_repointed == 1
            assert result.active_briefing_id == winner_id
            assert set(result.superseded_briefing_ids) == {low_id, expired_id}
            assert result.merged_aliases == ["Target", "Source Co", "Source Alias"]

        async with session_factory() as session:
            assert await session.get(Company, source_id) is None
            merged = await session.get(Company, target_id)
            assert merged is not None
            assert merged.canonical_domain == "target.io"
            assert merged.industry == "Cloud"
            assert merged.size_band == "51-200"

            jobs = (
                await session.scalars(select(Job).where(Job.company_id == target_id))
            ).all()
            boards = (
                await session.scalars(
                    select(CompanyBoard).where(CompanyBoard.company_id == target_id)
                )
            ).all()
            assert len(jobs) == 1
            assert len(boards) == 1

            b_win_row = await session.get(CompanyBriefing, winner_id)
            b_low_row = await session.get(CompanyBriefing, low_id)
            b_exp_row = await session.get(CompanyBriefing, expired_id)
            assert b_win_row is not None
            assert b_win_row.is_superseded is False
            assert b_win_row.needs_refresh_on_next_view is True
            assert b_low_row is not None and b_low_row.is_superseded is True
            assert b_exp_row is not None and b_exp_row.is_superseded is True

            with pytest.raises(ValueError, match="distinct"):
                await resolver.merge_companies(
                    session, source_id=target_id, target_id=target_id
                )
            with pytest.raises(LookupError):
                await resolver.merge_companies(
                    session, source_id="missing", target_id=target_id
                )
    finally:
        await engine.dispose()
