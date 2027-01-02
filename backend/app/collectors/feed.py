"""Tier 1 RSS 2.0, Atom 1.0, and JSON Feed 1.1 job collector (Issue #23)."""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

from app.collectors.base import (
    BaseJobCollector,
    BoardConfig,
    CollectedJob,
    CollectorError,
    CollectorHttpError,
    CollectorParseError,
    clean_description,
    humanize_token,
    infer_remote_type,
    infer_seniority,
    parse_timestamp,
)

_ATOM_NS = "http://www.w3.org/2005/Atom"
_CONTENT_NS = "http://purl.org/rss/1.0/modules/content/"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_DTD_OR_ENTITY_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _stable_feed_id(title: str, url: str | None) -> str:
    raw = f"{title.strip()}|{(url or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _parse_feed_date(value: Any) -> datetime | None:
    if not value:
        return None
    iso = parse_timestamp(value)
    if iso is not None:
        return iso
    if isinstance(value, str):
        try:
            dt = parsedate_to_datetime(value.strip())
        except (TypeError, ValueError, IndexError):
            return None
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    return None


def _child_text(elem: ET.Element, *names: str) -> str | None:
    wanted = {n.lower() for n in names}
    for child in elem:
        if _local_name(child.tag) in wanted:
            text = "".join(child.itertext()).strip()
            if text:
                return text
    return None


class FeedCollector(BaseJobCollector):
    """Collector for RSS 2.0, Atom 1.0, and JSON Feed 1.1 job feeds."""

    source_id = "feed"
    tier = 1
    respect_robots = True

    def build_board_api_url(self, board: BoardConfig) -> str:
        candidate = (
            board.board_url
            or str(board.extra.get("feed_url") or "").strip()
            or (
                board.ats_token.strip()
                if board.ats_token.strip().startswith(("http://", "https://"))
                else ""
            )
        )
        if not candidate:
            raise CollectorError("FeedCollector requires board_url, extra.feed_url, or HTTP URL")
        parsed = urlsplit(candidate)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise CollectorError(f"Invalid feed URL: {candidate!r}")
        return candidate

    async def fetch_payload(self, url: str) -> tuple[int, Any]:
        resp = await self._http_client.get(
            url,
            respect_robots=self._respect_robots,
            headers={
                "Accept": (
                    "application/feed+json, application/rss+xml, "
                    "application/atom+xml, application/xml, application/json, text/xml;q=0.9"
                )
            },
        )
        if resp.status_code != 200:
            raise CollectorHttpError(
                resp.status_code,
                f"HTTP {resp.status_code} fetching {url!r}",
            )
        return resp.status_code, resp.content

    def parse_jobs(self, payload: Any, board: BoardConfig) -> list[CollectedJob]:
        if isinstance(payload, dict):
            return self._parse_json_feed(payload, board)

        if isinstance(payload, bytes):
            raw_text = payload.decode("utf-8", errors="replace")
        elif isinstance(payload, str):
            raw_text = payload
        else:
            raise CollectorParseError("Feed payload must be bytes, string, or JSON dict")

        stripped = raw_text.lstrip()
        if not stripped:
            raise CollectorParseError("Feed payload is empty")

        if stripped.startswith("{"):
            try:
                parsed_json = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise CollectorParseError(f"Invalid JSON Feed: {exc}") from exc
            if not isinstance(parsed_json, dict):
                raise CollectorParseError("JSON Feed root must be an object")
            return self._parse_json_feed(parsed_json, board)

        if _DTD_OR_ENTITY_RE.search(stripped):
            raise CollectorParseError("XML DTD/ENTITY declarations are disallowed")

        try:
            root = ET.fromstring(stripped)
        except ET.ParseError as exc:
            raise CollectorParseError(f"Invalid XML feed: {exc}") from exc

        root_name = _local_name(root.tag)
        if root_name == "rss" or root.find("channel") is not None:
            return self._parse_rss(root, board)
        if root_name == "feed":
            return self._parse_atom(root, board)
        raise CollectorParseError(f"Unsupported XML feed root element: {root.tag!r}")

    def _parse_rss(self, root: ET.Element, board: BoardConfig) -> list[CollectedJob]:
        channel = root.find("channel")
        if channel is None:
            raise CollectorParseError("RSS feed missing <channel> element")

        channel_title = _child_text(channel, "title")
        default_company = board.company_name or channel_title or humanize_token(board.ats_token)
        jobs: list[CollectedJob] = []

        for item in channel.findall("item"):
            title = _child_text(item, "title")
            if not title:
                continue
            job_url = _child_text(item, "link")
            guid = _child_text(item, "guid")
            external_id = guid or _stable_feed_id(title, job_url)
            source_ref = job_url or f"feed:{board.ats_token}:{external_id}"

            raw_body = (
                item.findtext(f"{{{_CONTENT_NS}}}encoded")
                or _child_text(item, "encoded", "description", "summary")
                or ""
            )
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=source_ref,
            )

            location_raw = _child_text(item, "region", "location")
            department = _child_text(item, "category")
            author = (
                item.findtext(f"{{{_DC_NS}}}creator")
                or _child_text(item, "creator", "author")
            )
            company_name = (
                board.company_name
                or (author.strip() if author and author.strip() else None)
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
                    remote_type=infer_remote_type(f"{location_raw or ''} {title}"),
                    seniority=infer_seniority(title),
                    description_md=description_md or title,
                    canonical_url=job_url,
                    source_url=job_url,
                    department=department,
                    posted_at=_parse_feed_date(_child_text(item, "pubdate", "published")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={"feed_format": "rss"},
                )
            )

        return jobs

    def _parse_atom(self, root: ET.Element, board: BoardConfig) -> list[CollectedJob]:
        feed_title = _child_text(root, "title")
        default_company = board.company_name or feed_title or humanize_token(board.ats_token)
        jobs: list[CollectedJob] = []

        entries = [child for child in root if _local_name(child.tag) == "entry"]
        for entry in entries:
            title = _child_text(entry, "title")
            if not title:
                continue

            job_url: str | None = None
            for link_el in entry:
                if _local_name(link_el.tag) != "link":
                    continue
                href = str(link_el.attrib.get("href") or "").strip()
                if not href:
                    continue
                rel = str(link_el.attrib.get("rel") or "alternate").strip().lower()
                if rel == "alternate":
                    job_url = href
                    break
                if job_url is None:
                    job_url = href

            entry_id = _child_text(entry, "id")
            external_id = entry_id or _stable_feed_id(title, job_url)
            source_ref = job_url or f"feed:{board.ats_token}:{external_id}"

            raw_body = _child_text(entry, "content", "summary") or ""
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=source_ref,
            )

            department: str | None = None
            for child in entry:
                if _local_name(child.tag) == "category":
                    term = str(child.attrib.get("term") or child.attrib.get("label") or "").strip()
                    if term:
                        department = term
                        break

            author_name: str | None = None
            for child in entry:
                if _local_name(child.tag) == "author":
                    author_name = _child_text(child, "name")
                    if author_name:
                        break

            company_name = board.company_name or author_name or default_company
            location_raw = _child_text(entry, "region", "location")

            jobs.append(
                CollectedJob(
                    source_id=self.source_id,
                    external_id=external_id,
                    title=title,
                    company_name=company_name,
                    company_domain=board.company_domain,
                    company_board_id=board.company_board_id,
                    location_raw=location_raw,
                    remote_type=infer_remote_type(f"{location_raw or ''} {title}"),
                    seniority=infer_seniority(title),
                    description_md=description_md or title,
                    canonical_url=job_url,
                    source_url=job_url,
                    department=department,
                    posted_at=_parse_feed_date(_child_text(entry, "published", "updated")),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={"feed_format": "atom"},
                )
            )

        return jobs

    def _parse_json_feed(self, payload: dict[str, Any], board: BoardConfig) -> list[CollectedJob]:
        items = payload.get("items")
        if not isinstance(items, list):
            raise CollectorParseError("JSON Feed must contain an 'items' list")

        feed_title = str(payload.get("title") or "").strip() or None
        default_company = board.company_name or feed_title or humanize_token(board.ats_token)
        jobs: list[CollectedJob] = []

        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue

            job_url = str(item.get("url") or item.get("external_url") or "").strip() or None
            raw_id = item.get("id")
            external_id = (
                str(raw_id).strip()
                if raw_id is not None and str(raw_id).strip()
                else _stable_feed_id(title, job_url)
            )
            source_ref = job_url or f"feed:{board.ats_token}:{external_id}"

            raw_html = item.get("content_html")
            raw_body = str(
                raw_html or item.get("content_text") or item.get("summary") or ""
            )
            description_md, suspected_injection, signals = clean_description(
                raw_body,
                source=source_ref,
                is_html=bool(raw_html),
            )

            tags = item.get("tags")
            department = (
                str(tags[0]).strip()
                if isinstance(tags, list) and tags and str(tags[0]).strip()
                else None
            )

            author_name: str | None = None
            authors = item.get("authors")
            if isinstance(authors, list) and authors and isinstance(authors[0], dict):
                author_name = str(authors[0].get("name") or "").strip() or None

            company_name = board.company_name or author_name or default_company

            jobs.append(
                CollectedJob(
                    source_id=self.source_id,
                    external_id=external_id,
                    title=title,
                    company_name=company_name,
                    company_domain=board.company_domain,
                    company_board_id=board.company_board_id,
                    remote_type=infer_remote_type(title),
                    seniority=infer_seniority(title),
                    description_md=description_md or title,
                    canonical_url=job_url,
                    source_url=job_url,
                    department=department,
                    posted_at=_parse_feed_date(
                        item.get("date_published") or item.get("date_modified")
                    ),
                    suspected_injection=suspected_injection,
                    injection_signals=signals,
                    raw_metadata={"feed_format": "json_feed"},
                )
            )

        return jobs
