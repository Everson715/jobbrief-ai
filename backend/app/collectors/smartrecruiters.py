"""Tier 1 SmartRecruiters public postings collector (Issue #22)."""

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


def _extract_sr_location(item: dict[str, Any]) -> tuple[str | None, RemoteType]:
    loc = item.get("location")
    if not isinstance(loc, dict):
        return None, "unknown"

    full = str(loc.get("fullLocation") or "").strip()
    if full:
        location_raw: str | None = full
    else:
        parts = [
            str(loc.get(field) or "").strip()
            for field in ("city", "region", "country")
        ]
        location_raw = ", ".join(p for p in parts if p) or None

    if loc.get("hybrid") is True:
        return location_raw, "hybrid"
    if loc.get("remote") is True:
        return location_raw, "remote"
    return location_raw, "unknown"


def _extract_sr_body(
    item: dict[str, Any],
    *,
    title: str,
    department: str | None,
    location_raw: str | None,
) -> str:
    job_ad = item.get("jobAd")
    if isinstance(job_ad, dict) and isinstance(job_ad.get("sections"), dict):
        blocks: list[str] = []
        for section in job_ad["sections"].values():
            if not isinstance(section, dict):
                continue
            sec_title = str(section.get("title") or "").strip()
            sec_text = str(section.get("text") or "").strip()
            if sec_title and sec_text:
                blocks.append(f"<h3>{html.escape(sec_title)}</h3>\n{sec_text}")
            elif sec_text:
                blocks.append(sec_text)
        if blocks:
            return "\n\n".join(blocks)

    fn_label = str((item.get("function") or {}).get("label") or "").strip()
    emp_label = str((item.get("typeOfEmployment") or {}).get("label") or "").strip()
    summary_parts = [
        title,
        f"Department: {department}" if department else "",
        f"Function: {fn_label}" if fn_label else "",
        f"Employment: {emp_label}" if emp_label else "",
        f"Location: {location_raw}" if location_raw else "",
    ]
    return "\n".join(p for p in summary_parts if p)


class SmartRecruitersCollector(BaseJobCollector):
    """Collector for SmartRecruiters public Posting API v1."""

    source_id = "smartrecruiters"
    tier = 1
    respect_robots = False

    def build_board_api_url(self, board: BoardConfig) -> str:
        token = quote(validate_board_token(board.ats_token), safe="")
        return f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100"

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if not isinstance(payload, dict) or not isinstance(payload.get("content"), list):
            raise CollectorParseError(
                "SmartRecruiters payload must be a dict containing a 'content' list"
            )

        token = validate_board_token(board.ats_token)
        default_company = board.company_name or humanize_token(board.ats_token)
        jobs: list[CollectedJob] = []

        for item in payload["content"]:
            if not isinstance(item, dict):
                continue

            raw_id = item.get("id") or item.get("uuid")
            title = str(item.get("name") or "").strip()
            if raw_id is None or not str(raw_id).strip() or not title:
                continue

            external_id = str(raw_id).strip()
            fallback_url = (
                f"https://jobs.smartrecruiters.com/{quote(token, safe='')}"
                f"/{quote(external_id, safe='')}"
            )
            job_url = str(item.get("jobAdUrl") or "").strip() or fallback_url

            comp = item.get("company")
            company_name = (
                board.company_name
                or (str(comp.get("name") or "").strip() if isinstance(comp, dict) else "")
                or default_company
            )

            location_raw, remote_type = _extract_sr_location(item)
            if remote_type == "unknown":
                remote_type = infer_remote_type(f"{location_raw or ''} {title}")

            dept_obj = item.get("department")
            department = (
                str(dept_obj.get("label") or "").strip() or None
                if isinstance(dept_obj, dict)
                else None
            )

            exp_obj = item.get("experienceLevel")
            exp_label = (
                str(exp_obj.get("label") or "").strip()
                if isinstance(exp_obj, dict)
                else None
            )
            seniority = infer_seniority(title) or infer_seniority(exp_label)

            raw_body = _extract_sr_body(
                item,
                title=title,
                department=department,
                location_raw=location_raw,
            )
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=job_url,
            )

            emp_obj = item.get("typeOfEmployment")
            emp_type = (
                str(emp_obj.get("label") or "").strip() or None
                if isinstance(emp_obj, dict)
                else None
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
                    seniority=seniority,
                    description_md=description_md or title,
                    canonical_url=job_url,
                    source_url=job_url,
                    department=department,
                    posted_at=parse_timestamp(item.get("releasedDate")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={
                        "ref_number": item.get("refNumber"),
                        "employment_type": emp_type,
                    },
                )
            )

        return jobs
