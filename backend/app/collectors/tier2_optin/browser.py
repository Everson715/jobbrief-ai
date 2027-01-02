"""Isolated Playwright runner with sanitized env and context.route() SSRF guard (Issue #18)."""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from app.collectors.base import CollectorError
from app.security.safe_http import (
    ALLOWED_SCHEMES,
    BOT_USER_AGENT,
    DnsResolver,
    SSRFBlockedError,
    default_dns_resolver,
    validate_ip_address,
)

SAFE_ENV_KEYS: frozenset[str] = frozenset(
    {
        "PATH",
        "HOME",
        "LANG",
        "LC_ALL",
        "TZ",
        "TMPDIR",
        "TEMP",
        "TMP",
        "XDG_CACHE_HOME",
        "XDG_RUNTIME_DIR",
        "PLAYWRIGHT_BROWSERS_PATH",
    }
)

_BLOCKED_HTTP_STATUSES = frozenset({401, 403, 429, 999})
_AUTH_WALL_PATH_MARKERS = (
    "/login",
    "/signin",
    "/sign-in",
    "/auth",
    "/checkpoint",
    "/uas/login",
)
_ANTI_BOT_MARKERS = (
    "cf-challenge",
    "verify you are human",
    "turnstile",
    "hcaptcha",
    "g-recaptcha",
    "recaptcha",
    "captcha",
    "access denied",
)


class BrowserFetchResult(BaseModel):
    """HTML fetch result produced by PlaywrightIsolatedFetcher or an offline stub."""

    url: str
    status_code: int = 200
    html: str
    blocked_requests: list[str] = Field(default_factory=list)


def build_sanitized_browser_env(
    source_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build a minimal environment dict stripped of API keys, .env tokens, and DB secrets."""
    env = source_env if source_env is not None else os.environ
    return {k: v for k, v in env.items() if k in SAFE_ENV_KEYS}


async def validate_browser_request_url(
    url: str,
    *,
    dns_resolver: DnsResolver = default_dns_resolver,
) -> str:
    """Validate URL scheme and every resolved IP address against SSRF rules."""
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise SSRFBlockedError(f"Disallowed browser URL scheme: {scheme!r}")

    host = parsed.hostname
    if not host:
        raise SSRFBlockedError(f"Browser URL missing hostname: {url!r}")

    port = parsed.port or (443 if scheme == "https" else 80)
    try:
        ipaddress.ip_address(host)
        validate_ip_address(host)
        return url
    except ValueError:
        pass

    resolved_ips = await dns_resolver(host, port)
    for ip in resolved_ips:
        validate_ip_address(ip)
    return url


def is_anti_bot_or_login_wall(
    status_code: int,
    final_url: str,
    html_text: str,
) -> str | None:
    """Detect HTTP 401/403/429/999, login redirects, or CAPTCHA challenges (never bypass)."""
    if status_code in _BLOCKED_HTTP_STATUSES:
        return f"http_status_{status_code}"

    path = urlsplit(final_url).path.lower()
    if any(marker in path for marker in _AUTH_WALL_PATH_MARKERS):
        return "login_wall_redirect"

    lowered = html_text.lower()
    for marker in _ANTI_BOT_MARKERS:
        if marker in lowered:
            return f"anti_bot_marker:{marker}"

    return None


class PlaywrightIsolatedFetcher:
    """Ephemeral BrowserContext fetcher with sanitized env and context.route() SSRF guard."""

    def __init__(
        self,
        *,
        dns_resolver: DnsResolver = default_dns_resolver,
        timeout_ms: int = 15_000,
        user_agent: str = BOT_USER_AGENT,
    ) -> None:
        self._dns_resolver = dns_resolver
        self._timeout_ms = timeout_ms
        self._user_agent = user_agent

    async def fetch_html(self, url: str) -> BrowserFetchResult:
        await validate_browser_request_url(url, dns_resolver=self._dns_resolver)

        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise CollectorError(
                "playwright_not_installed: install playwright and chromium for Tier 2 opt-in"
            ) from exc

        blocked_requests: list[str] = []
        browser = None
        context = None

        async with async_playwright() as p:
            try:
                browser = await p.chromium.launch(
                    headless=True,
                    env=build_sanitized_browser_env(),
                )
                context = await browser.new_context(
                    accept_downloads=False,
                    user_agent=self._user_agent,
                    java_script_enabled=True,
                )

                async def _ssrf_route_handler(route: object) -> None:
                    req = getattr(route, "request", None)
                    req_url = str(getattr(req, "url", "") or "")
                    try:
                        await validate_browser_request_url(
                            req_url, dns_resolver=self._dns_resolver
                        )
                    except SSRFBlockedError:
                        blocked_requests.append(req_url)
                        await route.abort("blockedbyclient")  # type: ignore[attr-defined]
                        return
                    await route.continue_()  # type: ignore[attr-defined]

                await context.route("**/*", _ssrf_route_handler)
                page = await context.new_page()
                response = await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=self._timeout_ms,
                )
                status_code = response.status if response is not None else 200
                final_url = page.url or url
                html_text = await page.content()
                return BrowserFetchResult(
                    url=final_url,
                    status_code=status_code,
                    html=html_text,
                    blocked_requests=blocked_requests,
                )
            finally:
                if context is not None:
                    await context.close()
                if browser is not None:
                    await browser.close()
