"""Tier 1 Workable public widget board collector (Issue #22)."""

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

_WORKABLE_WORKPLACE_MAP: dict[str, RemoteType] = {
    "remote": "remote",
    "hybrid": "hybrid",
    "onsite": "onsite",
    "on-site": "onsite",
}


def _extract_workable_location(item: dict[str, Any]) -> str | None:
    parts = [
        str(item.get(field) or "").strip()
        for field in ("city", "state", "country")
    ]
    joined = ", ".join(p for p in parts if p)
    if joined:
        return joined

    locations = item.get("locations")
    if isinstance(locations, list):
        for loc in locations:
            if not isinstance(loc, dict):
                continue
            loc_parts = [
                str(loc.get(field) or "").strip()
                for field in ("city", "region", "country")
            ]
            loc_joined = ", ".join(p for p in loc_parts if p)
            if loc_joined:
                return loc_joined
    return None


def _extract_workable_department(item: dict[str, Any]) -> str | None:
    dept = item.get("department")
    if isinstance(dept, str):
        return dept.strip() or None
    if isinstance(dept, list):
        for entry in dept:
            if isinstance(entry, str) and entry.strip():
                return entry.strip()
    return None


def _combine_workable_body(item: dict[str, Any]) -> str:
    sections: list[tuple[str, str]] = []
    for label, key in (
        ("Description", "description"),
        ("Requirements", "requirements"),
        ("Benefits", "benefits"),
    ):
        raw = str(item.get(key) or "").strip()
        if raw:
            sections.append((label, raw))

    if not sections:
        return ""
    if len(sections) == 1:
        return sections[0][1]

    blocks: list[str] = []
    for idx, (label, content) in enumerate(sections):
        if idx == 0 and label == "Description":
            blocks.append(content)
        else:
            blocks.append(f"<h3>{label}</h3>\n{content}")
    return "\n\n".join(blocks)


class WorkableCollector(BaseJobCollector):
    """Collector for Workable public widget API v1."""

    source_id = "workable"
    tier = 1
    respect_robots = False

    def build_board_api_url(self, board: BoardConfig) -> str:
        token = quote(validate_board_token(board.ats_token), safe="")
        return f"https://apply.workable.com/api/v1/widget/accounts/{token}?details=true"

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise CollectorParseError("Workable payload must be a dict containing a 'jobs' list")

        token = validate_board_token(board.ats_token)
        company_name = (
            board.company_name
            or str(payload.get("name") or "").strip()
            or humanize_token(board.ats_token)
        )
        jobs: list[CollectedJob] = []

        for item in payload["jobs"]:
            if not isinstance(item, dict):
                continue

            raw_id = item.get("shortcode") or item.get("id")
            title = str(item.get("title") or "").strip()
            if raw_id is None or not str(raw_id).strip() or not title:
                continue

            external_id = str(raw_id).strip()
            fallback_url = (
                f"https://apply.workable.com/{quote(token, safe='')}"
                f"/j/{quote(external_id, safe='')}/"
            )
            job_url = (
                str(item.get("url") or item.get("application_url") or "").strip()
                or fallback_url
            )
            location_raw = _extract_workable_location(item)

            workplace_raw = str(item.get("workplace_type") or "").strip().lower()
            remote_type = _WORKABLE_WORKPLACE_MAP.get(workplace_raw)
            if remote_type is None:
                if item.get("telecommuting") is True:
                    remote_type = "remote"
                else:
                    remote_type = infer_remote_type(f"{location_raw or ''} {title}")

            raw_body = _combine_workable_body(item)
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=job_url,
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
                    department=_extract_workable_department(item),
                    posted_at=parse_timestamp(item.get("published_on") or item.get("created_at")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={
                        "employment_type": item.get("employment_type"),
                        "code": item.get("code"),
                    },
                )
            )

        return jobs
