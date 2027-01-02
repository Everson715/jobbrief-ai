"""Tests for seed catalog, SearchPlanner, multi-currency FX filter, and /runs/estimate (#14)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

from app.collectors import default_registry
from app.config import DEFAULT_FX_RATES_TO_USD, Settings
from app.db.session import create_app_engine, create_session_factory
from app.main import create_app
from app.models import CandidateProfile, CompanyBoard, SearchQueryHistory, SearchRun
from app.schemas.profile import (
    CandidateExclusions,
    CandidatePreferences,
    CandidateSkills,
    StructuredCandidateProfile,
)
from app.services.catalog import load_ats_catalog, seed_boards_from_catalog
from app.services.planner import SearchPlanner
from app.services.salary import evaluate_salary_filter, parse_salary_text


def _migrate_head(db_path: Path) -> None:
    alembic_cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(alembic_cfg, "head")


def test_load_ats_catalog_covers_global_and_br_latam() -> None:
    catalog = load_ats_catalog()
    assert len(catalog.boards) >= 15

    regions = {b.region for b in catalog.boards}
    assert regions == {"global", "br_latam"}

    supported = set(default_registry.supported_types())
    assert {b.ats_type for b in catalog.boards}.issubset(supported)


@pytest.mark.asyncio
async def test_seed_boards_from_catalog_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "catalog.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    try:
        catalog = load_ats_catalog()
        async with session_factory() as session:
            first_inserted = await seed_boards_from_catalog(session, catalog)
            await session.commit()
            assert first_inserted == len(catalog.boards)

            second_inserted = await seed_boards_from_catalog(session, catalog)
            await session.commit()
            assert second_inserted == 0

            total_boards = await session.scalar(select(func.count(CompanyBoard.id)))
            assert total_boards == len(catalog.boards)
    finally:
        await engine.dispose()


def test_parse_salary_text_and_multi_currency_fx_filter() -> None:
    parsed_brl = parse_salary_text("R$ 18.000 - R$ 24.000 / mês")
    assert parsed_brl.salary_currency == "BRL"
    assert parsed_brl.salary_min == 18000.0
    assert parsed_brl.salary_max == 24000.0
    assert parsed_brl.salary_period == "monthly"

    parsed_usd = parse_salary_text("$160k - $200k / year")
    assert parsed_usd.salary_currency == "USD"
    assert parsed_usd.salary_min == 160000.0
    assert parsed_usd.salary_max == 200000.0
    assert parsed_usd.salary_period == "yearly"

    # 1. Cross-currency USD job vs BRL profile (annual 240k BRL -> ~40.8k USD)
    usd_to_brl = evaluate_salary_filter(
        job_salary_min=150000.0,
        job_salary_max=180000.0,
        job_salary_currency="USD",
        job_salary_period="yearly",
        profile_min_salary=240000.0,
        preferred_currency="BRL",
        fx_rates_to_usd=DEFAULT_FX_RATES_TO_USD,
        fx_rates_updated_at="2026-12-08",
    )
    assert usd_to_brl.status == "pass"
    assert usd_to_brl.converted_from_currency == "USD"
    assert usd_to_brl.fx_rates_updated_at == "2026-12-08"

    # 2. Same-currency below_min
    below = evaluate_salary_filter(
        job_salary_min=8000.0,
        job_salary_max=10000.0,
        job_salary_currency="BRL",
        job_salary_period="monthly",
        profile_min_salary=240000.0,
        preferred_currency="BRL",
        fx_rates_to_usd=DEFAULT_FX_RATES_TO_USD,
        fx_rates_updated_at="2026-12-08",
    )
    assert below.status == "below_min"

    # 3. Unmapped currency -> unverified_currency (never discarded)
    unmapped = evaluate_salary_filter(
        job_salary_min=500000.0,
        job_salary_max=600000.0,
        job_salary_currency="JPY",
        job_salary_period="yearly",
        profile_min_salary=240000.0,
        preferred_currency="BRL",
        fx_rates_to_usd=DEFAULT_FX_RATES_TO_USD,
        fx_rates_updated_at="2026-12-08",
    )
    assert unmapped.status == "unverified_currency"

    # 4. Missing salary -> unverified_currency (never discarded)
    missing = evaluate_salary_filter(
        job_salary_min=None,
        job_salary_max=None,
        job_salary_currency=None,
        job_salary_period=None,
        profile_min_salary=240000.0,
        preferred_currency="BRL",
        fx_rates_to_usd=DEFAULT_FX_RATES_TO_USD,
        fx_rates_updated_at="2026-12-08",
    )
    assert missing.status == "unverified_currency"


@pytest.mark.asyncio
async def test_search_planner_filtering_and_query_history(tmp_path: Path) -> None:
    db_path = tmp_path / "planner.db"
    _migrate_head(db_path)
    engine = create_app_engine(db_path)
    session_factory = create_session_factory(engine)

    profile = StructuredCandidateProfile(
        version=2,
        skills=CandidateSkills(core_skills=["Python", "FastAPI"], secondary_skills=["SQLite"]),
        preferences=CandidatePreferences(
            target_roles=["Backend Engineer"],
            work_modes=["remote"],
        ),
        exclusions=CandidateExclusions(
            blocked_companies=["Palantir"],
            deal_breaker_terms=["Java 8"],
        ),
    )
    catalog = load_ats_catalog()
    planner = SearchPlanner()
    plan = planner.build_plan(profile, catalog.boards)

    assert plan.profile_version == 2
    assert "lever:palantir" not in plan.selected_board_tokens
    assert "greenhouse:stripe" in plan.selected_board_tokens
    assert any("site:boards.greenhouse.io" in q for q in plan.discovery_queries)

    ok, reason = planner.matches_local_filter(
        title="Senior Backend Engineer",
        company_name="Stripe",
        remote_type="remote",
        description_md="Python and FastAPI distributed services.",
        plan=plan,
    )
    assert ok is True
    assert reason == "title_keyword_match"

    blocked_ok, blocked_reason = planner.matches_local_filter(
        title="Backend Engineer",
        company_name="Palantir",
        remote_type="remote",
        description_md="Python",
        plan=plan,
    )
    assert blocked_ok is False
    assert blocked_reason.startswith("blocked_company:")

    try:
        async with session_factory() as session:
            prof_row = CandidateProfile(
                version=2,
                name="Dev",
                skills_json={},
                preferences_json={},
                exclusions_json={},
            )
            session.add(prof_row)
            await session.flush()

            run = SearchRun(profile_id=prof_row.id, profile_version=2, status="running")
            session.add(run)
            await session.flush()

            await planner.record_query_history(
                session,
                run_id=run.id,
                source_id="greenhouse",
                query_text=plan.discovery_queries[0],
                jobs_found=12,
                high_fit_count=4,
            )
            await session.commit()

            rows = (await session.scalars(select(SearchQueryHistory))).all()
            assert len(rows) == 1
            assert rows[0].jobs_found == 12
            assert rows[0].high_fit_count == 4
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_post_runs_estimate_endpoint_respects_caps_and_provider(tmp_path: Path) -> None:
    db_path = tmp_path / "estimate.db"
    _migrate_head(db_path)

    gemini_settings = Settings(
        database_path=db_path,
        llm_provider="gemini",
        max_jobs_to_evaluate_per_run=40,
        max_briefings_per_run=15,
    )
    app = create_app(gemini_settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
        ) as client,
    ):
        # Empty DB with include_catalog_boards=True uses catalog count
        resp_catalog = await client.post(
            "/api/v1/runs/estimate",
            json={"include_catalog_boards": True},
        )
        assert resp_catalog.status_code == 200
        data_cat = resp_catalog.json()
        assert data_cat["active_boards_count"] >= 15
        assert data_cat["estimated_jobs_to_evaluate"] <= 40
        assert data_cat["estimated_briefings"] <= 15
        assert data_cat["estimated_cost_usd"] > 0.0
        assert data_cat["fx_rates_updated_at"] == gemini_settings.fx_rates_updated_at

        # Seed DB boards and test Ollama zero cost
        session_factory = create_session_factory(app.state.engine)
        async with session_factory() as session:
            await seed_boards_from_catalog(session, regions=["br_latam"])
            await session.commit()

        resp_db = await client.post("/api/v1/runs/estimate", json={})
        assert resp_db.status_code == 200
        assert resp_db.json()["active_boards_count"] > 0

    ollama_settings = Settings(database_path=db_path, llm_provider="ollama")
    ollama_app = create_app(ollama_settings)
    async with (
        ollama_app.router.lifespan_context(ollama_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=ollama_app),
            base_url="http://127.0.0.1:8000",
        ) as ollama_client,
    ):
        resp_ollama = await ollama_client.post("/api/v1/runs/estimate", json={})
        assert resp_ollama.status_code == 200
        assert resp_ollama.json()["llm_provider"] == "ollama"
        assert resp_ollama.json()["estimated_cost_usd"] == 0.0
