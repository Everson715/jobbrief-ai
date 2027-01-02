"""Tier 1 Ashby public job board collector (Issue #13)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from app.collectors.base import (
    BaseJobCollector,
    BoardConfig,
    CollectedJob,
    CollectorParseError,
    RemoteType,
    clean_description,
    humanize_token,
    infer_remote_type,
    infer_seniority,
    parse_timestamp,
    validate_board_token,
)

_ASHBY_WORKPLACE_MAP: dict[str, RemoteType] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "onsite": "onsite",
    "on-site": "onsite",
}

_ASHBY_INTERVAL_MAP: dict[str, str] = {
    "1 year": "yearly",
    "year": "yearly",
    "yearly": "yearly",
    "annual": "yearly",
    "1 month": "monthly",
    "month": "monthly",
    "monthly": "monthly",
    "1 hour": "hourly",
    "hour": "hourly",
    "hourly": "hourly",
}


def _extract_ashby_compensation(
    item: dict[str, Any],
) -> tuple[str | None, float | None, float | None, str | None, str | None]:
    comp = item.get("compensation")
    if not isinstance(comp, dict):
        return None, None, None, None, None

    salary_raw = str(comp.get("compensationTierSummary") or "").strip() or None
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    period: str | None = None

    components = comp.get("summaryComponents")
    if isinstance(components, list):
        for entry in components:
            if not isinstance(entry, dict):
                continue
            comp_type = str(entry.get("compensationType") or "").strip().lower()
            if comp_type == "salary" or (salary_min is None and salary_max is None):
                if entry.get("minValue") is not None:
                    salary_min = float(entry["minValue"])
                if entry.get("maxValue") is not None:
                    salary_max = float(entry["maxValue"])
                raw_curr = str(entry.get("currencyCode") or "").strip().upper()
                currency = raw_curr or None
                raw_interval = str(entry.get("interval") or "").strip().lower()
                period = _ASHBY_INTERVAL_MAP.get(raw_interval, raw_interval or None)
                if comp_type == "salary":
                    break

    return salary_raw, salary_min, salary_max, currency, period


class AshbyCollector(BaseJobCollector):
    """Collector for Ashby public Posting API."""

    source_id = "ashby"
    tier = 1
    respect_robots = False

    def build_board_api_url(self, board: BoardConfig) -> str:
        token = quote(validate_board_token(board.ats_token), safe="")
        return f"https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true"

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise CollectorParseError("Ashby payload must be a dict containing a 'jobs' list")

        jobs: list[CollectedJob] = []
        company_name = board.company_name or humanize_token(board.ats_token)

        for item in payload["jobs"]:
            if not isinstance(item, dict):
                continue
            if item.get("isListed") is False:
                continue

            raw_id = item.get("id")
            title = str(item.get("title") or "").strip()
            if raw_id is None or not str(raw_id).strip() or not title:
                continue

            external_id = str(raw_id).strip()
            job_url = str(item.get("jobUrl") or item.get("applyUrl") or "").strip() or None
            source_ref = job_url or f"ashby:{board.ats_token}:{external_id}"

            location_raw = str(item.get("location") or "").strip() or None
            department = (
                str(item.get("department") or item.get("team") or "").strip() or None
            )

            workplace_raw = str(item.get("workplaceType") or "").strip().lower()
            remote_type = _ASHBY_WORKPLACE_MAP.get(workplace_raw)
            if remote_type is None:
                if item.get("isRemote") is True:
                    remote_type = "remote"
                else:
                    remote_type = infer_remote_type(f"{location_raw or ''} {title}")

            raw_body = str(item.get("descriptionHtml") or item.get("descriptionPlain") or "")
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=source_ref,
                is_html=bool(item.get("descriptionHtml")),
            )

            salary_raw, salary_min, salary_max, salary_currency, salary_period = (
                _extract_ashby_compensation(item)
            )

            jobs.append(
                CollectedJob(
                    source_id=self.source_id,
                    external_id=external_id,
                    title=title,
                    company_name=company_name,
                    company_domain=board.company_domain,
                    company_board_id=board.company_board_id,
                    location_raw=location_raw,
                    remote_type=remote_type,
                    seniority=infer_seniority(title),
                    salary_raw=salary_raw,
                    salary_min=salary_min,
                    salary_max=salary_max,
                    salary_currency=salary_currency,
                    salary_period=salary_period,
                    description_md=description_md or title,
                    canonical_url=job_url,
                    source_url=job_url,
                    department=department,
                    posted_at=parse_timestamp(item.get("publishedAt")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={
                        "employment_type": item.get("employmentType"),
                        "workplace_type": item.get("workplaceType"),
                    },
                )
            )

        return jobs
