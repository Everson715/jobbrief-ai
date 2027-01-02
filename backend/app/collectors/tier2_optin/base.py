"""Base class and JSON-LD helpers for opt-in Tier 2 collectors (Issue #18)."""

from __future__ import annotations

import hashlib
import json
import re
import time
from abc import abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

from app.collectors.base import (
    BaseJobCollector,
    BoardConfig,
    CollectedJob,
    CollectionResult,
    CollectorError,
    CollectorParseError,
    clean_description,
    humanize_token,
    infer_remote_type,
    infer_seniority,
    parse_timestamp,
)
from app.collectors.tier2_optin.browser import (
    BrowserFetchResult,
    PlaywrightIsolatedFetcher,
    is_anti_bot_or_login_wall,
)
from app.security.safe_http import SafeHttpClient, SSRFBlockedError

PageFetcher = Callable[[str], Awaitable[BrowserFetchResult]]

_JSON_LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


def _collect_job_postings(node: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(node, list):
        for item in node:
            _collect_job_postings(item, out)
        return
    if isinstance(node, dict):
        raw_type = node.get("@type")
        types = raw_type if isinstance(raw_type, list) else [raw_type]
        if any(str(t).lower() == "jobposting" for t in types if t):
            out.append(node)
        if "@graph" in node:
            _collect_job_postings(node["@graph"], out)


def extract_json_ld_job_postings(html_text: str) -> list[dict[str, Any]]:
    """Extract all schema.org JobPosting dicts from HTML <script type='application/ld+json'>."""
    postings: list[dict[str, Any]] = []
    for match in _JSON_LD_RE.finditer(html_text):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        _collect_job_postings(parsed, postings)
    return postings


def stable_tier2_id(source_id: str, title: str, url: str | None) -> str:
    raw = f"{source_id}|{title.strip()}|{(url or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def postings_to_collected_jobs(
    postings: list[dict[str, Any]],
    *,
    source_id: str,
    board: BoardConfig,
) -> list[CollectedJob]:
    """Convert schema.org JobPosting dicts into sanitized Tier 2 CollectedJob items."""
    jobs: list[CollectedJob] = []
    default_company = board.company_name or humanize_token(board.ats_token)

    for post in postings:
        title = str(post.get("title") or "").strip()
        if not title:
            continue

        job_url = str(post.get("url") or "").strip() or board.board_url
        raw_id = post.get("identifier")
        if isinstance(raw_id, dict):
            raw_id = raw_id.get("value")
        external_id = (
            str(raw_id).strip()
            if raw_id is not None and str(raw_id).strip()
            else stable_tier2_id(source_id, title, job_url)
        )

        org = post.get("hiringOrganization")
        company_name = default_company
        if isinstance(org, dict) and org.get("name"):
            company_name = str(org["name"]).strip()

        loc = post.get("jobLocation")
        if isinstance(loc, list) and loc:
            loc = loc[0]
        location_raw: str | None = None
        if isinstance(loc, dict):
            addr = loc.get("address")
            if isinstance(addr, dict):
                parts = [
                    str(addr.get(k) or "").strip()
                    for k in ("addressLocality", "addressRegion", "addressCountry")
                ]
                location_raw = ", ".join(p for p in parts if p) or None
            elif loc.get("name"):
                location_raw = str(loc["name"]).strip() or None

        loc_type = str(post.get("jobLocationType") or "")
        remote_type = infer_remote_type(f"{loc_type} {location_raw or ''} {title}")

        raw_desc = str(post.get("description") or title)
        description_md, suspected_injection, signals = clean_description(
            raw_desc,
            source=job_url or f"{source_id}:{external_id}",
        )

        jobs.append(
            CollectedJob(
                source_id=source_id,
                external_id=external_id,
                title=title,
                company_name=company_name,
                company_domain=board.company_domain,
                company_board_id=None,  # Tier 2 jobs never auto-expire via missed_runs_count
                location_raw=location_raw,
                remote_type=remote_type,
                seniority=infer_seniority(title),
                description_md=description_md or title,
                canonical_url=job_url,
                source_url=job_url,
                posted_at=parse_timestamp(post.get("datePosted")),
                suspected_injection=suspected_injection,
                injection_signals=signals,
                raw_metadata={"tier": 2, "extraction": "json_ld"},
            )
        )
    return jobs


class BaseTier2Collector(BaseJobCollector):
    """Base class for opt-in Playwright Tier 2 collectors."""

    tier = 2
    respect_robots = True

    def __init__(
        self,
        *,
        page_fetcher: PageFetcher | None = None,
        http_client: SafeHttpClient | None = None,
    ) -> None:
        super().__init__(http_client=http_client, respect_robots=True)
        self._page_fetcher: PageFetcher = page_fetcher or PlaywrightIsolatedFetcher().fetch_html

    def build_board_api_url(self, board: BoardConfig) -> str:
        candidate = (board.board_url or "").strip()
        if not candidate:
            raise CollectorError(f"{self.source_id} collector requires board_url")
        parsed = urlsplit(candidate)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise CollectorError(f"Invalid Tier 2 board_url: {candidate!r}")
        return candidate

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, str):
            raise CollectorParseError("Tier 2 collector expects HTML string payload")
        return self.parse_html_jobs(payload, board)

    @abstractmethod
    def parse_html_jobs(self, html_text: str, board: BoardConfig) -> list[CollectedJob]:
        """Parse rendered HTML into normalized CollectedJob items."""

    async def collect(self, board: BoardConfig) -> CollectionResult:
        started = time.monotonic()
        has_opt_in = bool(board.extra.get("tier2_opt_in_at")) or (
            board.extra.get("tier2_opt_in_confirmed") is True
        )
        if not has_opt_in:
            return self._error_result(
                board,
                started,
                "error",
                "tier2_opt_in_required: explicit ToS opt-in is required before running Tier 2",
            )

        try:
            target_url = self.build_board_api_url(board)
            fetch_res = await self._page_fetcher(target_url)
        except SSRFBlockedError as exc:
            return self._error_result(board, started, "error", f"ssrf_blocked: {exc}")
        except CollectorError as exc:
            return self._error_result(board, started, "error", str(exc))

        blocked_reason = is_anti_bot_or_login_wall(
            fetch_res.status_code, fetch_res.url, fetch_res.html
        )
        if blocked_reason is not None:
            return self._error_result(
                board,
                started,
                "error",
                f"login_wall_or_blocked: {blocked_reason}; use /jobs/import-text",
                http_status=fetch_res.status_code,
            )

        try:
            jobs = self.parse_html_jobs(fetch_res.html, board)
            # Enforce company_board_id=None for all Tier 2 jobs (SDD §4.4 #4)
            normalized_jobs = [
                j.model_copy(update={"company_board_id": None}) for j in jobs
            ]
        except (CollectorParseError, CollectorError) as exc:
            return self._error_result(board, started, "error", str(exc))

        return CollectionResult(
            source_id=self.source_id,
            ats_token=board.ats_token,
            company_board_id=board.company_board_id,
            status="success",
            jobs=normalized_jobs,
            raw_count=len(normalized_jobs),
            http_status=fetch_res.status_code,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
