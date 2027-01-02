"""Base contract, models, helpers, and registry for JobBrief AI job collectors (Issue #13)."""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, Field

from app.security.safe_http import SafeHttpClient, SafeHttpError, SSRFBlockedError
from app.security.sanitizer import sanitize_external_content

RemoteType = Literal["remote", "hybrid", "onsite", "unknown"]
CollectorStatus = Literal["success", "error", "rate_limited", "not_found"]

_INVALID_TOKEN_CHARS_RE = re.compile(r"[/\\?#\s]|\.\.")

_REMOTE_RE = re.compile(
    r"\b(?:remote|remoto|telecommute|home\s+office|work\s+from\s+home|distributed)\b",
    re.IGNORECASE,
)
_HYBRID_RE = re.compile(r"\b(?:hybrid|h[íi]brido)\b", re.IGNORECASE)
_ONSITE_RE = re.compile(
    r"\b(?:on[\s-]?site|in[\s-]?office|presencial)\b",
    re.IGNORECASE,
)

_SENIORITY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:intern|internship|est[áa]gio|estagi[áa]rio)\b", re.I), "intern"),
    (re.compile(r"\b(?:principal)\b", re.I), "principal"),
    (re.compile(r"\b(?:staff)\b", re.I), "staff"),
    (re.compile(r"\b(?:lead|tech\s+lead|l[íi]der)\b", re.I), "lead"),
    (re.compile(r"\b(?:vp|vice\s+president|director|diretor|head\s+of)\b", re.I), "director"),
    (re.compile(r"\b(?:manager|gerente|engineering\s+manager)\b", re.I), "manager"),
    (re.compile(r"\b(?:senior|sr\.?|s[êe]nior)\b", re.I), "senior"),
    (re.compile(r"\b(?:mid[\s-]?level|pleno)\b", re.I), "mid"),
    (re.compile(r"\b(?:junior|jr\.?|j[úu]nior|entry[\s-]?level)\b", re.I), "junior"),
)


class CollectorError(Exception):
    """Base error raised by job collectors."""


class CollectorHttpError(CollectorError):
    """Raised when a collector receives an unexpected HTTP status code."""

    def __init__(self, status_code: int | None, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class CollectorParseError(CollectorError):
    """Raised when an external ATS payload cannot be parsed as expected."""


class BoardConfig(BaseModel):
    """Configuration for a single company board to collect from."""

    ats_type: str
    ats_token: str
    board_url: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    company_board_id: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class CollectedJob(BaseModel):
    """Normalized job item returned by any Tier 1/2 collector."""

    source_id: str
    external_id: str
    title: str
    company_name: str
    company_domain: str | None = None
    company_board_id: str | None = None
    location_raw: str | None = None
    remote_type: RemoteType = "unknown"
    seniority: str | None = None
    salary_raw: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None
    description_md: str
    canonical_url: str | None = None
    source_url: str | None = None
    department: str | None = None
    posted_at: datetime | None = None
    suspected_injection: bool = False
    injection_signals: list[str] = Field(default_factory=list)
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class CollectionResult(BaseModel):
    """Structured outcome of collecting a single board."""

    source_id: str
    ats_token: str
    company_board_id: str | None = None
    status: CollectorStatus
    jobs: list[CollectedJob] = Field(default_factory=list)
    raw_count: int = 0
    http_status: int | None = None
    error_message: str | None = None
    duration_ms: int = 0


def validate_board_token(token: str) -> str:
    """Validate and normalize an ATS board token, rejecting path traversal or whitespace."""
    cleaned = token.strip()
    if not cleaned or _INVALID_TOKEN_CHARS_RE.search(cleaned):
        raise CollectorError(f"Invalid ATS board token: {token!r}")
    return cleaned


def humanize_token(token: str) -> str:
    """Convert an ATS board slug like 'acme-corp' into 'Acme Corp'."""
    return re.sub(r"[-_]+", " ", token.strip()).strip().title() or "Unknown Company"


def infer_remote_type(text: str | None) -> RemoteType:
    """Infer remote/hybrid/onsite classification from free-form location or title text."""
    if not text:
        return "unknown"
    if _HYBRID_RE.search(text):
        return "hybrid"
    if _REMOTE_RE.search(text):
        return "remote"
    if _ONSITE_RE.search(text):
        return "onsite"
    return "unknown"


def infer_seniority(title: str | None) -> str | None:
    """Infer normalized seniority bucket from a job title."""
    if not title:
        return None
    for pattern, level in _SENIORITY_PATTERNS:
        if pattern.search(title):
            return level
    return None


def parse_timestamp(value: Any) -> datetime | None:
    """Parse ISO-8601 strings, epoch milliseconds, or epoch seconds into UTC datetime."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, (int, float)):
        seconds = float(value) / 1000.0 if abs(float(value)) >= 1e12 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        if raw.isdigit():
            return parse_timestamp(int(raw))
        normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            return None
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def clean_description(
    raw_content: str,
    *,
    source: str,
    is_html: bool | None = None,
) -> tuple[str, bool, list[str]]:
    """Sanitize job description HTML/text and return (text, suspected_injection, signals)."""
    text = raw_content or ""
    use_html = ("<" in text and ">" in text) if is_html is None else is_html
    sanitized = sanitize_external_content(text, source=source, is_html=use_html)
    return sanitized.text, sanitized.suspected_injection, list(sanitized.signals)


class BaseJobCollector(ABC):
    """Abstract base class for structured ATS and feed job collectors."""

    source_id: ClassVar[str]
    tier: ClassVar[int] = 1
    respect_robots: ClassVar[bool] = False

    def __init__(
        self,
        *,
        http_client: SafeHttpClient | None = None,
        respect_robots: bool | None = None,
    ) -> None:
        self._http_client = http_client or SafeHttpClient()
        self._respect_robots = (
            self.respect_robots if respect_robots is None else respect_robots
        )

    @abstractmethod
    def build_board_api_url(self, board: BoardConfig) -> str:
        """Build the public API or feed URL for the configured board."""

    @abstractmethod
    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        """Parse the fetched payload into normalized CollectedJob records."""

    async def fetch_json(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, Any]:
        """Fetch a JSON document via SafeHttpClient and validate HTTP 200 + JSON decoding."""
        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)

        resp = await self._http_client.get(
            url,
            respect_robots=self._respect_robots,
            headers=req_headers,
        )
        if resp.status_code != 200:
            raise CollectorHttpError(
                resp.status_code,
                f"HTTP {resp.status_code} fetching {url!r}",
            )

        try:
            payload = json.loads(resp.content.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise CollectorParseError(f"Invalid JSON from {url!r}: {exc}") from exc

        return resp.status_code, payload

    async def fetch_payload(self, url: str) -> tuple[int, Any]:
        """Fetch raw payload for a board; defaults to JSON for ATS API collectors."""
        return await self.fetch_json(url)

    async def collect(self, board: BoardConfig) -> CollectionResult:
        """Collect all jobs from a board, mapping HTTP/SSRF/parse errors cleanly."""
        started = time.monotonic()
        try:
            api_url = self.build_board_api_url(board)
            status_code, payload = await self.fetch_payload(api_url)
            jobs = self.parse_jobs(payload, board)
            duration_ms = int((time.monotonic() - started) * 1000)
            return CollectionResult(
                source_id=self.source_id,
                ats_token=board.ats_token,
                company_board_id=board.company_board_id,
                status="success",
                jobs=jobs,
                raw_count=len(jobs),
                http_status=status_code,
                duration_ms=duration_ms,
            )
        except SSRFBlockedError as exc:
            return self._error_result(board, started, "error", f"ssrf_blocked: {exc}")
        except SafeHttpError as exc:
            return self._error_result(board, started, "error", str(exc))
        except CollectorHttpError as exc:
            if exc.status_code == 404:
                status: CollectorStatus = "not_found"
            elif exc.status_code == 429:
                status = "rate_limited"
            else:
                status = "error"
            return self._error_result(
                board, started, status, str(exc), http_status=exc.status_code
            )
        except (CollectorParseError, CollectorError) as exc:
            return self._error_result(board, started, "error", str(exc))

    def _error_result(
        self,
        board: BoardConfig,
        started: float,
        status: CollectorStatus,
        message: str,
        *,
        http_status: int | None = None,
    ) -> CollectionResult:
        return CollectionResult(
            source_id=self.source_id,
            ats_token=board.ats_token,
            company_board_id=board.company_board_id,
            status=status,
            jobs=[],
            raw_count=0,
            http_status=http_status,
            error_message=message,
            duration_ms=int((time.monotonic() - started) * 1000),
        )


class CollectorRegistry:
    """Registry mapping ats_type/source_id to BaseJobCollector subclasses."""

    def __init__(self) -> None:
        self._collectors: dict[str, type[BaseJobCollector]] = {}

    def register(self, collector_cls: type[BaseJobCollector]) -> type[BaseJobCollector]:
        key = collector_cls.source_id.strip().lower()
        self._collectors[key] = collector_cls
        return collector_cls

    def get(self, source_id: str) -> type[BaseJobCollector]:
        key = source_id.strip().lower()
        if key not in self._collectors:
            raise CollectorError(f"Unsupported collector source_id: {source_id!r}")
        return self._collectors[key]

    def create(
        self,
        source_id: str,
        *,
        http_client: SafeHttpClient | None = None,
    ) -> BaseJobCollector:
        collector_cls = self.get(source_id)
        return collector_cls(http_client=http_client)

    def supported_types(self) -> tuple[str, ...]:
        return tuple(sorted(self._collectors.keys()))
