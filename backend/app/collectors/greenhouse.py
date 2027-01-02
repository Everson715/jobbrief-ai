"""Tier 1 Greenhouse public board collector (Issue #13)."""

from __future__ import annotations

import html
from typing import Any
from urllib.parse import quote

from app.collectors.base import (
    BaseJobCollector,
    BoardConfig,
    CollectedJob,
    CollectorParseError,
    clean_description,
    humanize_token,
    infer_remote_type,
    infer_seniority,
    parse_timestamp,
    validate_board_token,
)


def _extract_greenhouse_department(item: dict[str, Any]) -> str | None:
    departments = item.get("departments")
    if isinstance(departments, list):
        for dept in departments:
            if isinstance(dept, dict) and dept.get("name"):
                return str(dept["name"]).strip() or None
    return None


def _extract_greenhouse_metadata_text(item: dict[str, Any]) -> str:
    metadata = item.get("metadata")
    if not isinstance(metadata, list):
        return ""
    parts: list[str] = []
    for entry in metadata:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        value = entry.get("value")
        if name:
            parts.append(str(name))
        if isinstance(value, list):
            parts.extend(str(v) for v in value if v is not None)
        elif value is not None:
            parts.append(str(value))
    return " ".join(parts)


def _extract_greenhouse_pay(
    item: dict[str, Any],
) -> tuple[str | None, float | None, float | None, str | None, str | None]:
    ranges = item.get("pay_input_ranges")
    if not isinstance(ranges, list) or not ranges:
        return None, None, None, None, None

    first = ranges[0]
    if not isinstance(first, dict):
        return None, None, None, None, None

    currency = str(first.get("currency_type") or "").strip().upper() or None
    min_val: float | None = None
    max_val: float | None = None

    if first.get("min_cents") is not None:
        min_val = float(first["min_cents"]) / 100.0
    elif first.get("min") is not None:
        min_val = float(first["min"])

    if first.get("max_cents") is not None:
        max_val = float(first["max_cents"]) / 100.0
    elif first.get("max") is not None:
        max_val = float(first["max"])

    if min_val is None and max_val is None:
        return None, None, None, currency, None

    if min_val is not None and max_val is not None:
        raw = f"{currency or ''} {min_val:g}-{max_val:g}".strip()
    else:
        single = min_val if min_val is not None else max_val
        raw = f"{currency or ''} {single:g}".strip()
    return raw, min_val, max_val, currency, None


class GreenhouseCollector(BaseJobCollector):
    """Collector for Greenhouse public Job Board API v1."""

    source_id = "greenhouse"
    tier = 1
    respect_robots = False

    def build_board_api_url(self, board: BoardConfig) -> str:
        token = quote(validate_board_token(board.ats_token), safe="")
        return f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise CollectorParseError("Greenhouse payload must be a dict containing a 'jobs' list")

        jobs: list[CollectedJob] = []
        default_company = board.company_name or humanize_token(board.ats_token)

        for item in payload["jobs"]:
            if not isinstance(item, dict):
                continue

            raw_id = item.get("id")
            title = str(item.get("title") or "").strip()
            if raw_id is None or not str(raw_id).strip() or not title:
                continue

            external_id = str(raw_id).strip()
            job_url = str(item.get("absolute_url") or "").strip() or None
            source_ref = job_url or f"greenhouse:{board.ats_token}:{external_id}"

            loc_obj = item.get("location")
            location_raw = (
                str(loc_obj.get("name")).strip()
                if isinstance(loc_obj, dict) and loc_obj.get("name")
                else None
            )

            raw_content = html.unescape(str(item.get("content") or ""))
            description_md, suspected_injection, signals = clean_description(
                raw_content,
                source=source_ref,
                is_html="<" in raw_content and ">" in raw_content,
            )

            meta_text = _extract_greenhouse_metadata_text(item)
            remote_type = infer_remote_type(
                " ".join(p for p in (location_raw, title, meta_text) if p)
            )
            department = _extract_greenhouse_department(item)
            posted_at = parse_timestamp(item.get("first_published") or item.get("updated_at"))
            salary_raw, salary_min, salary_max, salary_currency, salary_period = (
                _extract_greenhouse_pay(item)
            )
            company_name = (
                board.company_name
                or str(item.get("company_name") or "").strip()
                or default_company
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
                    posted_at=posted_at,
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={
                        "internal_job_id": item.get("internal_job_id"),
                        "requisition_id": item.get("requisition_id"),
                    },
                )
            )

        return jobs
