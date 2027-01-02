"""Opt-in Tier 2 Wellfound collector (Issue #18)."""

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
    stable_tier2_id,
)

_WELLFOUND_LINK_RE = re.compile(
    r'<a[^>]+href=["\']([^"\']*/jobs/[^"\']+)["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")


class WellfoundCollector(BaseTier2Collector):
    """Opt-in collector for Wellfound job listings via isolated Playwright."""

    source_id = "wellfound"

    def parse_html_jobs(self, html_text: str, board: BoardConfig) -> list[CollectedJob]:
        postings = extract_json_ld_job_postings(html_text)
        if postings:
            return postings_to_collected_jobs(postings, source_id=self.source_id, board=board)

        jobs: list[CollectedJob] = []
        base_url = board.board_url or "https://wellfound.com/jobs"
        company_name = board.company_name or humanize_token(board.ats_token)

        for match in _WELLFOUND_LINK_RE.finditer(html_text):
            href = match.group(1).strip()
            title = html.unescape(_TAG_STRIP_RE.sub(" ", match.group(2))).strip()
            if not title:
                continue
            job_url = urljoin(base_url, href)
            ext_id = stable_tier2_id(self.source_id, title, job_url)
            description_md, suspected_injection, signals = clean_description(
                html_text,
                source=job_url,
                is_html=True,
            )
            jobs.append(
                CollectedJob(
                    source_id=self.source_id,
                    external_id=ext_id,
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
