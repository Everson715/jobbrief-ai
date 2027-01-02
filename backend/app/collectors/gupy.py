"""Tier 1 Gupy public job board collector (BR/LatAm, Issue #23)."""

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

_GUPY_WORKPLACE_MAP: dict[str, RemoteType] = {
    "remote": "remote",
    "remoto": "remote",
    "hybrid": "hybrid",
    "hibrido": "hybrid",
    "híbrido": "hybrid",
    "on-site": "onsite",
    "onsite": "onsite",
    "presencial": "onsite",
}


def _validate_gupy_subdomain(token: str) -> str:
    cleaned = validate_board_token(token)
    if not _SUBDOMAIN_LABEL_RE.match(cleaned):
        raise CollectorError(f"Invalid Gupy subdomain token: {token!r}")
    return cleaned.lower()


def _extract_gupy_location(item: dict[str, Any]) -> str | None:
    parts = [
        str(item.get(field) or "").strip()
        for field in ("city", "state", "country")
    ]
    return ", ".join(p for p in parts if p) or None


class GupyCollector(BaseJobCollector):
    """Collector for Gupy public career portal API v1."""

    source_id = "gupy"
    tier = 1
    respect_robots = False

    def build_board_api_url(self, board: BoardConfig) -> str:
        company_id = board.extra.get("company_id")
        if company_id is not None and str(company_id).strip():
            cid = str(company_id).strip()
            if not cid.isdigit():
                raise CollectorError(f"Invalid Gupy company_id: {company_id!r}")
            return (
                "https://portal.api.gupy.io/api/v1/jobs"
                f"?companyId={quote(cid, safe='')}&limit=100"
            )

        token = _validate_gupy_subdomain(board.ats_token)
        return f"https://{token}.gupy.io/api/v1/jobs?limit=100"

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise CollectorParseError("Gupy payload must be a dict containing a 'data' list")

        company_id = board.extra.get("company_id")
        subdomain_token: str | None = None
        if not (company_id is not None and str(company_id).strip()):
            subdomain_token = _validate_gupy_subdomain(board.ats_token)

        default_company = board.company_name or humanize_token(board.ats_token)
        jobs: list[CollectedJob] = []

        for item in payload["data"]:
            if not isinstance(item, dict):
                continue

            raw_id = item.get("id")
            title = str(item.get("name") or item.get("title") or "").strip()
            if raw_id is None or not str(raw_id).strip() or not title:
                continue

            external_id = str(raw_id).strip()
            fallback_url = (
                f"https://{subdomain_token}.gupy.io/jobs/{quote(external_id, safe='')}"
                if subdomain_token
                else None
            )
            job_url = str(item.get("jobUrl") or item.get("url") or "").strip() or fallback_url
            source_ref = job_url or f"gupy:{board.ats_token}:{external_id}"

            location_raw = _extract_gupy_location(item)
            workplace_raw = str(item.get("workplaceType") or "").strip().lower()
            remote_type = _GUPY_WORKPLACE_MAP.get(workplace_raw)
            if remote_type is None:
                if item.get("isRemoteWork") is True:
                    remote_type = "remote"
                else:
                    remote_type = infer_remote_type(f"{location_raw or ''} {title}")

            raw_body = str(item.get("description") or "")
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=source_ref,
            )

            company_name = (
                board.company_name
                or str(item.get("careerPageName") or item.get("companyName") or "").strip()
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
                    description_md=description_md or title,
                    canonical_url=job_url,
                    source_url=job_url,
                    department=str(item.get("departmentName") or "").strip() or None,
                    posted_at=parse_timestamp(item.get("publishedDate") or item.get("createdAt")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={
                        "vacancy_type": item.get("type"),
                        "disabilities": item.get("disabilities"),
                    },
                )
            )

        return jobs
