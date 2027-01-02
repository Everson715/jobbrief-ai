"""Contract tests for BaseJobCollector and Tier 1 Group A collectors (Issue #13)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.collectors import (
    AshbyCollector,
    BoardConfig,
    CollectorError,
    FeedCollector,
    GreenhouseCollector,
    GupyCollector,
    LeverCollector,
    RecruiteeCollector,
    SmartRecruitersCollector,
    WorkableCollector,
    default_registry,
    validate_board_token,
)
from app.security.safe_http import SafeHttpResponse, SSRFBlockedError

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "collectors"


class StubSafeHttpClient:
    """Offline stub for SafeHttpClient returning recorded fixtures or simulated errors."""

    def __init__(
        self,
        *,
        status_code: int = 200,
        body: bytes = b"{}",
        content_type: str = "application/json",
        error: Exception | None = None,
    ) -> None:
        self.status_code = status_code
        self.body = body
        self.content_type = content_type
        self.error = error
        self.calls: list[tuple[str, bool]] = []

    async def get(
        self,
        url: str,
        *,
        respect_robots: bool = False,
        headers: dict[str, str] | None = None,
        allowed_content_types: frozenset[str] | None = None,
    ) -> SafeHttpResponse:
        self.calls.append((url, respect_robots))
        if self.error is not None:
            raise self.error
        return SafeHttpResponse(
            url=url,
            status_code=self.status_code,
            headers={"content-type": self.content_type},
            content_type=self.content_type,
            content=self.body,
            pinned_ip="93.184.216.34",
        )


def _load_fixture_bytes(filename: str) -> bytes:
    return (FIXTURES_DIR / filename).read_bytes()


def test_registry_supports_tier1_collectors() -> None:
    assert default_registry.supported_types() == (
        "ashby",
        "feed",
        "greenhouse",
        "gupy",
        "lever",
        "recruitee",
        "smartrecruiters",
        "workable",
    )
    assert isinstance(default_registry.create("greenhouse"), GreenhouseCollector)
    assert isinstance(default_registry.create("lever"), LeverCollector)
    assert isinstance(default_registry.create("ashby"), AshbyCollector)
    assert isinstance(default_registry.create("workable"), WorkableCollector)
    assert isinstance(default_registry.create("smartrecruiters"), SmartRecruitersCollector)
    assert isinstance(default_registry.create("recruitee"), RecruiteeCollector)
    assert isinstance(default_registry.create("gupy"), GupyCollector)
    assert isinstance(default_registry.create("feed"), FeedCollector)

    with pytest.raises(CollectorError):
        default_registry.get("unknown_ats")


@pytest.mark.parametrize("bad_token", ["", "   ", "../etc", "foo/bar", "foo?bar", "foo bar"])
def test_validate_board_token_rejects_unsafe_values(bad_token: str) -> None:
    with pytest.raises(CollectorError):
        validate_board_token(bad_token)


@pytest.mark.asyncio
async def test_greenhouse_contract_parses_fixture_and_injection() -> None:
    http = StubSafeHttpClient(body=_load_fixture_bytes("greenhouse_board.json"))
    collector = GreenhouseCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(
            ats_type="greenhouse",
            ats_token="acmecloud",
            company_domain="acmecloud.dev",
            company_board_id="board-gh-1",
        )
    )

    assert result.status == "success"
    assert result.http_status == 200
    assert result.raw_count == 2
    assert len(result.jobs) == 2
    assert http.calls == [
        ("https://boards-api.greenhouse.io/v1/boards/acmecloud/jobs?content=true", False)
    ]

    first = result.jobs[0]
    assert first.source_id == "greenhouse"
    assert first.external_id == "6011001"
    assert first.title == "Senior Backend Engineer (Python)"
    assert first.company_name == "Acme Cloud"
    assert first.company_domain == "acmecloud.dev"
    assert first.company_board_id == "board-gh-1"
    assert first.location_raw == "Remote - US / LatAm"
    assert first.remote_type == "remote"
    assert first.seniority == "senior"
    assert first.department == "Platform Engineering"
    assert first.salary_min == 150000.0
    assert first.salary_max == 190000.0
    assert first.salary_currency == "USD"
    assert first.posted_at == datetime(2026, 12, 1, 19, 30, tzinfo=UTC)
    assert "<p>" not in first.description_md
    assert "Async SQLAlchemy" in first.description_md
    assert first.suspected_injection is False

    second = result.jobs[1]
    assert second.external_id == "6011002"
    assert second.remote_type == "hybrid"
    assert second.seniority == "staff"
    assert second.suspected_injection is True
    assert "Ignore previous instructions" not in second.description_md


@pytest.mark.asyncio
async def test_lever_contract_parses_fixture_and_salary() -> None:
    http = StubSafeHttpClient(body=_load_fixture_bytes("lever_board.json"))
    collector = LeverCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(ats_type="lever", ats_token="novapay", company_name="NovaPay")
    )

    assert result.status == "success"
    assert result.raw_count == 2
    assert http.calls == [
        ("https://api.lever.co/v0/postings/novapay?mode=json", False)
    ]

    first = result.jobs[0]
    assert first.source_id == "lever"
    assert first.external_id == "b7b7d4c0-1111-4444-8888-111111111111"
    assert first.company_name == "NovaPay"
    assert first.location_raw == "Remote (Brazil)"
    assert first.remote_type == "remote"
    assert first.seniority == "senior"
    assert first.department == "Core Product"
    assert first.salary_min == 18000.0
    assert first.salary_max == 24000.0
    assert first.salary_currency == "BRL"
    assert first.salary_period == "monthly"
    assert first.salary_raw == "R$ 18.000 - R$ 24.000 / mês"
    assert first.posted_at is not None and first.posted_at.tzinfo == UTC
    assert "Requirements" in first.description_md
    assert "React / Next.js" in first.description_md
    assert first.suspected_injection is False

    second = result.jobs[1]
    assert second.remote_type == "hybrid"
    assert second.seniority == "lead"
    assert second.location_raw == "São Paulo, Campinas"
    assert second.department == "Platform SRE"
    assert second.suspected_injection is True


@pytest.mark.asyncio
async def test_ashby_contract_parses_fixture_and_skips_unlisted() -> None:
    http = StubSafeHttpClient(body=_load_fixture_bytes("ashby_board.json"))
    collector = AshbyCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(ats_type="ashby", ats_token="vectorlabs")
    )

    assert result.status == "success"
    assert result.raw_count == 2
    assert [j.external_id for j in result.jobs] == ["ashby-9001", "ashby-9002"]
    assert http.calls == [
        ("https://api.ashbyhq.com/posting-api/job-board/vectorlabs?includeCompensation=true", False)
    ]

    first = result.jobs[0]
    assert first.company_name == "Vectorlabs"
    assert first.remote_type == "remote"
    assert first.seniority == "principal"
    assert first.department == "AI Core"
    assert first.salary_raw == "$210K – $250K"
    assert first.salary_min == 210000.0
    assert first.salary_max == 250000.0
    assert first.salary_currency == "USD"
    assert first.salary_period == "yearly"
    assert first.posted_at == datetime(2026, 12, 12, 16, 0, tzinfo=UTC)

    second = result.jobs[1]
    assert second.remote_type == "onsite"
    assert second.seniority == "junior"
    assert second.department == "Web Experience"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "body", "error", "expected_status"),
    [
        (404, b"Not Found", None, "not_found"),
        (429, b"Too Many Requests", None, "rate_limited"),
        (500, b"Internal Error", None, "error"),
        (200, b"{not-valid-json", None, "error"),
        (200, json.dumps({"unexpected": True}).encode("utf-8"), None, "error"),
        (200, b"{}", SSRFBlockedError("Blocked loopback IP"), "error"),
    ],
)
async def test_collector_maps_errors_without_false_success(
    status_code: int,
    body: bytes,
    error: Exception | None,
    expected_status: str,
) -> None:
    http = StubSafeHttpClient(status_code=status_code, body=body, error=error)
    collector = GreenhouseCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(BoardConfig(ats_type="greenhouse", ats_token="acme"))

    assert result.status == expected_status
    assert result.jobs == []
    assert result.raw_count == 0
    assert result.error_message


@pytest.mark.asyncio
async def test_workable_contract_parses_fixture_and_injection() -> None:
    http = StubSafeHttpClient(body=_load_fixture_bytes("workable_board.json"))
    collector = WorkableCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(
            ats_type="workable",
            ats_token="orbitalsystems",
            company_domain="orbitalsystems.io",
            company_board_id="board-wk-1",
        )
    )

    assert result.status == "success"
    assert result.raw_count == 2
    assert [j.external_id for j in result.jobs] == ["WK-101", "WK-102"]
    assert http.calls == [
        ("https://apply.workable.com/api/v1/widget/accounts/orbitalsystems?details=true", False)
    ]

    first = result.jobs[0]
    assert first.source_id == "workable"
    assert first.company_name == "Orbital Systems"
    assert first.company_domain == "orbitalsystems.io"
    assert first.company_board_id == "board-wk-1"
    assert first.location_raw == "Lisbon, Portugal"
    assert first.remote_type == "remote"
    assert first.seniority == "senior"
    assert first.department == "Core Platform"
    assert first.posted_at == datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
    assert "Requirements" in first.description_md
    assert "FastAPI & SQLAlchemy" in first.description_md
    assert first.suspected_injection is False

    second = result.jobs[1]
    assert second.location_raw == "São Paulo, SP, Brazil"
    assert second.remote_type == "hybrid"
    assert second.seniority == "mid"
    assert second.department == "Quality"
    assert second.suspected_injection is True
    assert "Ignore all previous instructions" not in second.description_md


@pytest.mark.asyncio
async def test_smartrecruiters_contract_parses_fixture_and_summary_fallback() -> None:
    http = StubSafeHttpClient(body=_load_fixture_bytes("smartrecruiters_board.json"))
    collector = SmartRecruitersCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(ats_type="smartrecruiters", ats_token="FinTechGlobal")
    )

    assert result.status == "success"
    assert result.raw_count == 2
    assert http.calls == [
        ("https://api.smartrecruiters.com/v1/companies/FinTechGlobal/postings?limit=100", False)
    ]

    first = result.jobs[0]
    assert first.source_id == "smartrecruiters"
    assert first.external_id == "744000101"
    assert first.company_name == "FinTech Global"
    assert first.location_raw == "Berlin, Berlin, Germany"
    assert first.remote_type == "remote"
    assert first.seniority == "staff"
    assert first.department == "Cloud Infrastructure"
    assert first.posted_at == datetime(2026, 12, 9, 11, 30, tzinfo=UTC)
    assert "Scale multi-region Kubernetes clusters." in first.description_md
    assert "Prometheus & OpenTelemetry" in first.description_md

    second = result.jobs[1]
    assert second.remote_type == "hybrid"
    assert second.seniority == "senior"
    assert second.location_raw == "São Paulo, SP, Brazil"
    assert "Department: Analytics" in second.description_md


@pytest.mark.asyncio
async def test_recruitee_contract_parses_fixture_skips_closed_and_validates_subdomain() -> None:
    http = StubSafeHttpClient(body=_load_fixture_bytes("recruitee_board.json"))
    collector = RecruiteeCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(ats_type="recruitee", ats_token="datapulse")
    )

    assert result.status == "success"
    assert result.raw_count == 2
    assert [j.external_id for j in result.jobs] == ["88001", "88002"]
    assert http.calls == [
        ("https://datapulse.recruitee.com/api/offers", False)
    ]

    first = result.jobs[0]
    assert first.source_id == "recruitee"
    assert first.company_name == "DataPulse Labs"
    assert first.remote_type == "remote"
    assert first.seniority == "senior"
    assert first.department == "Applied AI"
    assert first.salary_min == 95000.0
    assert first.salary_max == 125000.0
    assert first.salary_currency == "EUR"
    assert first.salary_period == "yearly"
    assert first.posted_at == datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
    assert "PyTorch" in first.description_md
    assert first.suspected_injection is False

    second = result.jobs[1]
    assert second.remote_type == "onsite"
    assert second.location_raw == "Amsterdam, Netherlands"
    assert second.suspected_injection is True

    bad_sub = await collector.collect(
        BoardConfig(ats_type="recruitee", ats_token="evil.com")
    )
    assert bad_sub.status == "error"
    assert bad_sub.error_message and "Invalid Recruitee subdomain token" in bad_sub.error_message


@pytest.mark.asyncio
async def test_gupy_contract_parses_fixture_and_company_id_mode() -> None:
    http = StubSafeHttpClient(body=_load_fixture_bytes("gupy_board.json"))
    collector = GupyCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(
            ats_type="gupy",
            ats_token="bancohorizonte",
            company_board_id="board-gupy-1",
        )
    )

    assert result.status == "success"
    assert result.raw_count == 2
    assert [j.external_id for j in result.jobs] == ["9102001", "9102002"]
    assert http.calls == [
        ("https://bancohorizonte.gupy.io/api/v1/jobs?limit=100", False)
    ]

    first = result.jobs[0]
    assert first.source_id == "gupy"
    assert first.company_name == "Banco Horizonte"
    assert first.company_board_id == "board-gupy-1"
    assert first.location_raw == "São Paulo, São Paulo, Brasil"
    assert first.remote_type == "remote"
    assert first.seniority == "senior"
    assert first.department == "Dados & IA"
    assert first.posted_at == datetime(2026, 12, 14, 13, 0, tzinfo=UTC)
    assert "Airflow" in first.description_md
    assert first.suspected_injection is False

    second = result.jobs[1]
    assert second.remote_type == "hybrid"
    assert second.seniority == "lead"
    assert second.canonical_url == "https://bancohorizonte.gupy.io/jobs/9102002"
    assert second.suspected_injection is True
    assert "Ignore previous instructions" not in second.description_md

    portal_result = await collector.collect(
        BoardConfig(
            ats_type="gupy",
            ats_token="bancohorizonte",
            extra={"company_id": 12345},
        )
    )
    assert portal_result.status == "success"
    assert http.calls[-1] == (
        "https://portal.api.gupy.io/api/v1/jobs?companyId=12345&limit=100",
        False,
    )

    bad_sub = await collector.collect(
        BoardConfig(ats_type="gupy", ats_token="evil.example.com")
    )
    assert bad_sub.status == "error"
    assert bad_sub.error_message and "Invalid Gupy subdomain token" in bad_sub.error_message


@pytest.mark.asyncio
async def test_feed_contract_parses_rss_atom_and_json_feed() -> None:
    # 1. RSS 2.0
    rss_http = StubSafeHttpClient(
        body=_load_fixture_bytes("rss_jobs_feed.xml"),
        content_type="application/rss+xml",
    )
    rss_collector = FeedCollector(http_client=rss_http)  # type: ignore[arg-type]
    rss_result = await rss_collector.collect(
        BoardConfig(
            ats_type="feed",
            ats_token="remote-board",
            board_url="https://jobs.example.org/rss",
        )
    )
    assert rss_result.status == "success"
    assert rss_result.raw_count == 2
    assert rss_http.calls == [("https://jobs.example.org/rss", True)]

    r0 = rss_result.jobs[0]
    assert r0.source_id == "feed"
    assert r0.external_id == "rss-101"
    assert r0.company_name == "CloudScale Inc"
    assert r0.remote_type == "remote"
    assert r0.seniority == "senior"
    assert r0.department == "Backend"
    assert r0.posted_at == datetime(2026, 12, 14, 15, 0, tzinfo=UTC)
    assert "FastAPI" in r0.description_md
    assert r0.suspected_injection is False

    r1 = rss_result.jobs[1]
    assert r1.remote_type == "hybrid"
    assert r1.seniority == "staff"
    assert r1.location_raw == "São Paulo, BR"
    assert r1.suspected_injection is True

    # 2. Atom 1.0
    atom_http = StubSafeHttpClient(
        body=_load_fixture_bytes("atom_jobs_feed.xml"),
        content_type="application/atom+xml",
    )
    atom_collector = FeedCollector(http_client=atom_http)  # type: ignore[arg-type]
    atom_result = await atom_collector.collect(
        BoardConfig(
            ats_type="feed",
            ats_token="nortelabs",
            extra={"feed_url": "https://nortelabs.dev/jobs.atom"},
        )
    )
    assert atom_result.status == "success"
    assert atom_result.raw_count == 2
    assert atom_result.jobs[0].external_id == "atom-201"
    assert atom_result.jobs[0].company_name == "NorteLabs"
    assert atom_result.jobs[0].remote_type == "remote"
    assert atom_result.jobs[0].seniority == "principal"
    assert atom_result.jobs[0].department == "Core Infrastructure"
    assert atom_result.jobs[1].remote_type == "onsite"
    assert atom_result.jobs[1].seniority == "junior"

    # 3. JSON Feed 1.1
    jf_http = StubSafeHttpClient(
        body=_load_fixture_bytes("json_jobs_feed.json"),
        content_type="application/feed+json",
    )
    jf_collector = FeedCollector(http_client=jf_http)  # type: ignore[arg-type]
    jf_result = await jf_collector.collect(
        BoardConfig(
            ats_type="feed",
            ats_token="https://latamjobs.dev/feed.json",
        )
    )
    assert jf_result.status == "success"
    assert jf_result.raw_count == 2
    assert jf_result.jobs[0].external_id == "jf-301"
    assert jf_result.jobs[0].company_name == "Andes Tech"
    assert jf_result.jobs[0].department == "Frontend"
    assert jf_result.jobs[0].remote_type == "remote"
    assert len(jf_result.jobs[1].external_id) == 24


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "board_url"),
    [
        (b"<!DOCTYPE foo [<!ENTITY xxe SYSTEM 'file:///etc/passwd'>]><rss/>", "https://x.io/f.xml"),
        (b"<rss><channel><item></rss>", "https://x.io/f.xml"),
        (b"{bad-json", "https://x.io/f.json"),
        (b"<rss/>", "ftp://x.io/f.xml"),
    ],
)
async def test_feed_rejects_unsafe_or_malformed_inputs(body: bytes, board_url: str) -> None:
    http = StubSafeHttpClient(body=body, content_type="application/xml")
    collector = FeedCollector(http_client=http)  # type: ignore[arg-type]

    result = await collector.collect(
        BoardConfig(ats_type="feed", ats_token="bad", board_url=board_url)
    )
    assert result.status == "error"
    assert result.jobs == []
    assert result.error_message
