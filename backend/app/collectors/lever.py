"""Tier 1 Lever public postings collector (Issue #13)."""

from __future__ import annotations

import html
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

_LEVER_WORKPLACE_MAP: dict[str, RemoteType] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "onsite": "onsite",
    "on-site": "onsite",
}

_LEVER_INTERVAL_MAP: dict[str, str] = {
    "per-year-salary": "yearly",
    "per-month-salary": "monthly",
    "per-week-salary": "weekly",
    "per-day-wage": "daily",
    "per-hour-wage": "hourly",
}


def _combine_lever_body(item: dict[str, Any]) -> str:
    sections: list[str] = []

    main_desc = item.get("description") or item.get("descriptionPlain")
    if main_desc:
        sections.append(str(main_desc))

    lists = item.get("lists")
    if isinstance(lists, list):
        for section in lists:
            if not isinstance(section, dict):
                continue
            heading = str(section.get("text") or "").strip()
            content = str(section.get("content") or "").strip()
            if heading:
                sections.append(f"<h3>{html.escape(heading)}</h3>")
            if content:
                sections.append(content)

    additional = item.get("additional") or item.get("additionalPlain")
    if additional:
        sections.append(str(additional))

    return "\n\n".join(s for s in sections if s)


def _extract_lever_salary(
    item: dict[str, Any],
) -> tuple[str | None, float | None, float | None, str | None, str | None]:
    sr = item.get("salaryRange")
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    period: str | None = None

    if isinstance(sr, dict):
        if sr.get("min") is not None:
            salary_min = float(sr["min"])
        if sr.get("max") is not None:
            salary_max = float(sr["max"])
        raw_curr = str(sr.get("currency") or "").strip().upper()
        currency = raw_curr or None
        raw_interval = str(sr.get("interval") or "").strip().lower()
        period = _LEVER_INTERVAL_MAP.get(raw_interval, raw_interval or None)

    salary_raw = (
        str(item.get("salaryDescriptionPlain") or item.get("salaryDescription") or "").strip()
        or None
    )
    if not salary_raw and (salary_min is not None or salary_max is not None):
        if salary_min is not None and salary_max is not None:
            salary_raw = f"{currency or ''} {salary_min:g}-{salary_max:g} {period or ''}".strip()
        else:
            single = salary_min if salary_min is not None else salary_max
            salary_raw = f"{currency or ''} {single:g} {period or ''}".strip()

    return salary_raw, salary_min, salary_max, currency, period


class LeverCollector(BaseJobCollector):
    """Collector for Lever public Postings API v0."""

    source_id = "lever"
    tier = 1
    respect_robots = False

    def build_board_api_url(self, board: BoardConfig) -> str:
        token = quote(validate_board_token(board.ats_token), safe="")
        return f"https://api.lever.co/v0/postings/{token}?mode=json"

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, list):
            raise CollectorParseError("Lever payload must be a JSON list of postings")

        jobs: list[CollectedJob] = []
        company_name = board.company_name or humanize_token(board.ats_token)

        for item in payload:
            if not isinstance(item, dict):
                continue

            raw_id = item.get("id")
            title = str(item.get("text") or "").strip()
            if raw_id is None or not str(raw_id).strip() or not title:
                continue

            external_id = str(raw_id).strip()
            job_url = str(item.get("hostedUrl") or item.get("applyUrl") or "").strip() or None
            source_ref = job_url or f"lever:{board.ats_token}:{external_id}"

            cats = item.get("categories") if isinstance(item.get("categories"), dict) else {}
            location_raw = str(cats.get("location") or "").strip() or None
            if not location_raw and isinstance(cats.get("allLocations"), list):
                all_locs = [str(loc).strip() for loc in cats["allLocations"] if loc]
                location_raw = ", ".join(all_locs) or None

            department = (
                str(cats.get("department") or cats.get("team") or "").strip() or None
            )

            workplace_raw = str(item.get("workplaceType") or "").strip().lower()
            remote_type = _LEVER_WORKPLACE_MAP.get(workplace_raw) or infer_remote_type(
                f"{location_raw or ''} {title}"
            )

            raw_body = _combine_lever_body(item)
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=source_ref,
            )

            salary_raw, salary_min, salary_max, salary_currency, salary_period = (
                _extract_lever_salary(item)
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
                    posted_at=parse_timestamp(item.get("createdAt")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={
                        "commitment": cats.get("commitment"),
                        "workplace_type": item.get("workplaceType"),
                    },
                )
            )

        return jobs
