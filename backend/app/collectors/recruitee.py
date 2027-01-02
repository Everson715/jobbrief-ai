"""Tier 1 Recruitee public offers collector (Issue #22)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from app.collectors.base import (
    BaseJobCollector,
    BoardConfig,
    CollectedJob,
    CollectorError,
    CollectorParseError,
    RemoteType,
    clean_description,
    humanize_token,
    infer_remote_type,
    infer_seniority,
    parse_timestamp,
    validate_board_token,
)

_SUBDOMAIN_LABEL_RE = re.compile(r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")


def _validate_recruitee_subdomain(token: str) -> str:
    cleaned = validate_board_token(token)
    if not _SUBDOMAIN_LABEL_RE.match(cleaned):
        raise CollectorError(f"Invalid Recruitee subdomain token: {token!r}")
    return cleaned.lower()


def _extract_recruitee_location(item: dict[str, Any]) -> str | None:
    loc = str(item.get("location") or "").strip()
    if loc:
        return loc
    parts = [
        str(item.get(field) or "").strip()
        for field in ("city", "state_name", "country")
    ]
    return ", ".join(p for p in parts if p) or None


def _extract_recruitee_salary(
    item: dict[str, Any],
) -> tuple[str | None, float | None, float | None, str | None, str | None]:
    sal = item.get("salary")
    if not isinstance(sal, dict):
        return None, None, None, None, None

    salary_min = float(sal["min"]) if sal.get("min") is not None else None
    salary_max = float(sal["max"]) if sal.get("max") is not None else None
    currency = str(sal.get("currency") or "").strip().upper() or None
    period = str(sal.get("period") or "").strip().lower() or None

    if salary_min is None and salary_max is None:
        return None, None, None, currency, period

    if salary_min is not None and salary_max is not None:
        salary_raw = f"{currency or ''} {salary_min:g}-{salary_max:g} {period or ''}".strip()
    else:
        single = salary_min if salary_min is not None else salary_max
        salary_raw = f"{currency or ''} {single:g} {period or ''}".strip()

    return salary_raw, salary_min, salary_max, currency, period


class RecruiteeCollector(BaseJobCollector):
    """Collector for Recruitee public Offers API."""

    source_id = "recruitee"
    tier = 1
    respect_robots = False

    def build_board_api_url(self, board: BoardConfig) -> str:
        token = _validate_recruitee_subdomain(board.ats_token)
        return f"https://{token}.recruitee.com/api/offers"

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, dict) or not isinstance(payload.get("offers"), list):
            raise CollectorParseError(
                "Recruitee payload must be a dict containing an 'offers' list"
            )

        token = _validate_recruitee_subdomain(board.ats_token)
        default_company = board.company_name or humanize_token(board.ats_token)
        jobs: list[CollectedJob] = []

        for item in payload["offers"]:
            if not isinstance(item, dict):
                continue

            status = str(item.get("status") or "").strip().lower()
            if status and status != "published":
                continue

            raw_id = item.get("id") or item.get("slug")
            title = str(item.get("title") or "").strip()
            if raw_id is None or not str(raw_id).strip() or not title:
                continue

            external_id = str(raw_id).strip()
            slug = str(item.get("slug") or "").strip()
            job_url = (
                str(item.get("careers_url") or item.get("careers_apply_url") or "").strip()
                or (f"https://{token}.recruitee.com/o/{quote(slug, safe='')}" if slug else None)
            )
            source_ref = job_url or f"recruitee:{token}:{external_id}"

            location_raw = _extract_recruitee_location(item)
            remote_type: RemoteType
            if item.get("hybrid") is True:
                remote_type = "hybrid"
            elif item.get("remote") is True:
                remote_type = "remote"
            elif item.get("on_site") is True:
                remote_type = "onsite"
            else:
                remote_type = infer_remote_type(f"{location_raw or ''} {title}")

            desc = str(item.get("description") or "").strip()
            reqs = str(item.get("requirements") or "").strip()
            raw_body = (
                f"{desc}\n\n<h3>Requirements</h3>\n{reqs}" if desc and reqs else desc or reqs
            )

            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=source_ref,
            )

            salary_raw, salary_min, salary_max, salary_currency, salary_period = (
                _extract_recruitee_salary(item)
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
                    department=str(item.get("department") or "").strip() or None,
                    posted_at=parse_timestamp(item.get("published_at") or item.get("created_at")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={
                        "slug": slug or None,
                        "employment_type_code": item.get("employment_type_code"),
                    },
                )
            )

        return jobs
