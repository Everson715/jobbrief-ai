"""Opt-in Tier 2 Indeed collector (Issue #18)."""

from __future__ import annotations

import html
import re
from urllib.parse import urljoin

from app.collectors.base import (
    BoardConfig,
    CollectedJob,
    clean_description,
    humanize_token,
    infer_remote_type,
    infer_seniority,
)
from app.collectors.tier2_optin.base import (
    BaseTier2Collector,
    extract_json_ld_job_postings,
    postings_to_collected_jobs,
)

_INDEED_CARD_RE = re.compile(
    r'<a[^>]+data-jk=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


class IndeedCollector(BaseTier2Collector):
    """Opt-in collector for Indeed job listings via isolated Playwright."""

    source_id = "indeed"

    def parse_html_jobs(self, html_text: str, board: BoardConfig) -> list[CollectedJob]:
        postings = extract_json_ld_job_postings(html_text)
        if postings:
            return postings_to_collected_jobs(postings, source_id=self.source_id, board=board)

        jobs: list[CollectedJob] = []
        base_url = board.board_url or "https://www.indeed.com"
        company_name = board.company_name or humanize_token(board.ats_token)

        for match in _INDEED_CARD_RE.finditer(html_text):
            job_key = match.group(1).strip()
            title = html.unescape(_TAG_STRIP_RE.sub(" ", match.group(2))).strip()
            if not job_key or not title:
                continue
            job_url = urljoin(base_url, f"/viewjob?jk={job_key}")
            description_md, suspected_injection, signals = clean_description(
                html_text,
                source=job_url,
                is_html=True,
            )
            jobs.append(
                CollectedJob(
                    source_id=self.source_id,
                    external_id=job_key,
                    title=title,
                    company_name=company_name,
                    company_domain=board.company_domain,
                    company_board_id=None,
                    remote_type=infer_remote_type(title),
                    seniority=infer_seniority(title),
                    description_md=description_md or title,
                    canonical_url=job_url,
                    source_url=job_url,
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={"tier": 2, "extraction": "html_fallback"},
                )
            )
        return jobs
