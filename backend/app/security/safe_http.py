"""SSRF-safe async HTTP client with real httpcore IP pinning and robots.txt support (Issue #1).

Implements SDD v1.3 §5.2 and docs/decisions.md:
- Accepts only http and https schemes.
- Resolves DNS upfront and validates every returned IP (unwrapping IPv4-mapped IPv6 addresses
  like ::ffff:127.0.0.1), rejecting loopback, RFC1918 private, link-local / cloud metadata
  (169.254.169.254, fd00:ec2::254), CGNAT (100.64.0.0/10), ULA (fc00::/7), unspecified,
  multicast, and reserved ranges.
- Pins the TCP socket connection directly to the validated IP via a custom httpcore
  AsyncNetworkBackend while preserving the original Host header and TLS SNI (anti-DNS-rebinding).
- Follows redirects manually (max 3 hops), repeating DNS validation and IP pinning on every hop.
- Enforces connect (5s) and read (10s) timeouts, 2 MB streaming response cap, and Content-Type
  allowlist.
- Respects robots.txt with identifiable User-Agent for automated crawling (respect_robots=True),
  while allowing single-URL user-triggered fetches (respect_robots=False).
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpcore
import httpx

BOT_USER_AGENT = "JobBriefAI-LocalBot/1.0 (+local-personal-research)"
BOT_NAME_FOR_ROBOTS = "JobBriefAI-LocalBot"

DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 10.0
DEFAULT_MAX_REDIRECTS = 3
DEFAULT_MAX_BYTES = 2 * 1024 * 1024  # 2 MB

ALLOWED_SCHEMES: frozenset[str] = frozenset({"http", "https"})

ALLOWED_CONTENT_TYPES: frozenset[str] = frozenset(
    {
        "text/html",
        "text/plain",
        "text/xml",
        "application/json",
        "application/xml",
        "application/xhtml+xml",
        "application/rss+xml",
        "application/atom+xml",
        "application/ld+json",
    }
)

_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})

# Explicit blocked CIDRs on top of Python ipaddress flags (covers cloud metadata & CGNAT)
_BLOCKED_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT
    ipaddress.ip_network("127.0.0.0/8"),  # Loopback
    ipaddress.ip_network("169.254.0.0/16"),  # Link-local + AWS/GCP/Azure IMDS (169.254.169.254)
    ipaddress.ip_network("172.16.0.0/12"),  # RFC1918 + Docker bridge
    ipaddress.ip_network("192.168.0.0/16"),  # RFC1918
    ipaddress.ip_network("224.0.0.0/4"),  # Multicast
    ipaddress.ip_network("240.0.0.0/4"),  # Reserved
    ipaddress.ip_network("::/128"),  # Unspecified
    ipaddress.ip_network("::1/128"),  # IPv6 loopback
    ipaddress.ip_network("fc00::/7"),  # ULA (includes fd00:ec2::254 AWS IPv6 IMDS)
    ipaddress.ip_network("fe80::/10"),  # Link-local
    ipaddress.ip_network("ff00::/8"),  # Multicast
)

DnsResolver = Callable[[str, int], Awaitable[list[str]]]
BackendFactory = Callable[[], httpcore.AsyncNetworkBackend]


class SafeHttpError(Exception):
    """Base error for SafeHttpClient rejections."""


class SSRFBlockedError(SafeHttpError):
    """Raised when a URL scheme, host, resolved IP, or redirect target violates SSRF policy."""


class TooManyRedirectsError(SafeHttpError):
    """Raised when redirect hops exceed max_redirects."""


class PayloadTooLargeError(SafeHttpError):
    """Raised when response exceeds max_bytes."""


class DisallowedContentTypeError(SafeHttpError):
    """Raised when response Content-Type is outside the allowlist."""


class RobotsDisallowedError(SafeHttpError):
    """Raised when robots.txt disallows automated crawling of the target URL."""


@dataclass(frozen=True)
class SafeHttpResponse:
    url: str
    status_code: int
    headers: dict[str, str]
    content_type: str
    content: bytes
    pinned_ip: str
    redirect_chain: tuple[str, ...] = ()

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


def validate_ip_address(ip_str: str) -> str:
    """Validate that an IP address is strictly globally routable (not private/loopback/metadata).

    Unwraps IPv4-mapped IPv6 addresses (e.g., ::ffff:127.0.0.1 -> 127.0.0.1) before checking.
    Returns the canonical validated IP string or raises SSRFBlockedError.
    """
    try:
        parsed = ipaddress.ip_address(ip_str.strip())
    except ValueError as exc:
        raise SSRFBlockedError(f"Invalid IP address: {ip_str!r}") from exc

    # Unwrap IPv4-mapped IPv6 (e.g. ::ffff:127.0.0.1 or ::ffff:169.254.169.254)
    effective: ipaddress.IPv4Address | ipaddress.IPv6Address = parsed
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        effective = parsed.ipv4_mapped

    for net in _BLOCKED_NETWORKS:
        if effective.version == net.version and effective in net:
            raise SSRFBlockedError(f"Blocked IP {ip_str!r} (matched restricted network {net})")

    if (
        effective.is_private
        or effective.is_loopback
        or effective.is_link_local
        or effective.is_multicast
        or effective.is_reserved
        or effective.is_unspecified
        or not effective.is_global
    ):
        raise SSRFBlockedError(f"Blocked non-global IP address: {ip_str!r}")

    return str(effective)


async def default_dns_resolver(host: str, port: int) -> list[str]:
    """Resolve host to a deduplicated list of IP address strings using asyncio getaddrinfo."""
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise SSRFBlockedError(f"DNS resolution failed for {host!r}: {exc}") from exc

    seen: list[str] = []
    for _family, _socktype, _proto, _canonname, sockaddr in infos:
        ip_str = sockaddr[0]
        if ip_str not in seen:
            seen.append(ip_str)
    if not seen:
        raise SSRFBlockedError(f"DNS resolution returned no addresses for {host!r}")
    return seen


class PinnedAsyncNetworkBackend(httpcore.AsyncNetworkBackend):
    """httpcore AsyncNetworkBackend that connects TCP strictly to a pre-validated IP address.

    Because httpcore passes the original hostname as `server_hostname` during `start_tls`
    and httpx sends the original `Host` header, TLS SNI + certificate verification and virtual
    hosting continue working normally while eliminating DNS rebinding (TOCTOU).
    """

    def __init__(
        self,
        pinned_ip: str,
        inner: httpcore.AsyncNetworkBackend | None = None,
    ) -> None:
        self.pinned_ip = pinned_ip
        self._inner = inner or httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: object = None,
    ) -> httpcore.AsyncNetworkStream:
        # Ignore `host` completely for TCP dialing — always connect to the already-validated IP!
        return await self._inner.connect_tcp(
            host=self.pinned_ip,
            port=port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,  # type: ignore[arg-type]
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: object = None,
    ) -> httpcore.AsyncNetworkStream:
        raise SSRFBlockedError("Unix domain sockets are disabled in SafeHttpClient")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PinnedHttpTransport(httpx.AsyncBaseTransport):
    """Single-hop httpx transport backed by an httpcore pool with PinnedAsyncNetworkBackend."""

    def __init__(
        self,
        pinned_ip: str,
        *,
        ssl_context: ssl.SSLContext | None = None,
        backend_factory: BackendFactory | None = None,
    ) -> None:
        inner = backend_factory() if backend_factory is not None else httpcore.AnyIOBackend()
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context or ssl.create_default_context(),
            max_connections=4,
            max_keepalive_connections=0,
            network_backend=PinnedAsyncNetworkBackend(pinned_ip=pinned_ip, inner=inner),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        req = httpcore.Request(
            method=request.method,
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        resp = await self._pool.handle_async_request(req)
        return httpx.Response(
            status_code=resp.status,
            headers=resp.headers,
            stream=_CoreAsyncByteStream(resp.stream),
            extensions=resp.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


class _CoreAsyncByteStream(httpx.AsyncByteStream):
    def __init__(self, core_stream: object) -> None:
        self._core_stream = core_stream

    async def __aiter__(self):
        async for chunk in self._core_stream:  # type: ignore[attr-defined]
            yield chunk

    async def aclose(self) -> None:
        await self._core_stream.aclose()  # type: ignore[attr-defined]


def _is_allowed_content_type(raw_ct: str) -> bool:
    if not raw_ct:
        return True  # Some minimal endpoints omit Content-Type on empty/text bodies
    mime = raw_ct.split(";", 1)[0].strip().lower()
    if mime in ALLOWED_CONTENT_TYPES:
        return True
    return mime.endswith("+json") or mime.endswith("+xml")


class SafeHttpClient:
    """SSRF-safe HTTP client with DNS validation, IP pinning, redirect checks, and robots.txt."""

    def __init__(
        self,
        *,
        user_agent: str = BOT_USER_AGENT,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        max_bytes: int = DEFAULT_MAX_BYTES,
        dns_resolver: DnsResolver | None = None,
        backend_factory: BackendFactory | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self.max_redirects = max_redirects
        self.max_bytes = max_bytes
        self._dns_resolver = dns_resolver or default_dns_resolver
        self._backend_factory = backend_factory
        self._ssl_context = ssl_context
        self._robots_cache: dict[str, RobotFileParser | None] = {}

    async def _validate_and_pin_url(self, url: str) -> tuple[str, str]:
        """Validate scheme/host, resolve DNS once, validate every IP, return (url, pinned_ip)."""
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme not in ALLOWED_SCHEMES:
            raise SSRFBlockedError(f"Disallowed URL scheme: {scheme!r}")

        host = parsed.hostname
        if not host:
            raise SSRFBlockedError(f"URL is missing a hostname: {url!r}")

        port = parsed.port or (443 if scheme == "https" else 80)

        # If hostname is already an IP literal, validate directly without DNS lookup
        try:
            ipaddress.ip_address(host)
            pinned = validate_ip_address(host)
            return url, pinned
        except ValueError:
            pass

        resolved_ips = await self._dns_resolver(host, port)
        # Defense-in-depth: validate EVERY resolved IP so mixed public/private DNS is rejected
        validated_ips = [validate_ip_address(ip) for ip in resolved_ips]
        return url, validated_ips[0]

    async def _check_robots_txt(self, url: str) -> None:
        parsed = urlsplit(url)
        origin = f"{parsed.scheme.lower()}://{parsed.netloc}"
        if origin not in self._robots_cache:
            robots_url = f"{origin}/robots.txt"
            try:
                resp = await self.get(
                    robots_url,
                    respect_robots=False,
                    allowed_content_types=frozenset({"text/plain", "text/html"}),
                )
                if 200 <= resp.status_code < 300:
                    rp = RobotFileParser()
                    rp.set_url(robots_url)
                    rp.parse(resp.text.splitlines())
                    self._robots_cache[origin] = rp
                else:
                    # Per RFC 9309, 4xx (e.g. 404) means no crawl restrictions
                    self._robots_cache[origin] = None
            except SSRFBlockedError:
                raise
            except SafeHttpError:
                self._robots_cache[origin] = None

        rp = self._robots_cache[origin]
        if rp is not None and not rp.can_fetch(BOT_NAME_FOR_ROBOTS, url):
            raise RobotsDisallowedError(
                f"robots.txt disallows {BOT_NAME_FOR_ROBOTS} for {url!r}"
            )

    async def get(
        self,
        url: str,
        *,
        respect_robots: bool = False,
        headers: dict[str, str] | None = None,
        allowed_content_types: frozenset[str] | None = None,
    ) -> SafeHttpResponse:
        """Perform an SSRF-safe GET request with IP pinning and manual redirect validation."""
        current_url = url
        redirect_chain: list[str] = []

        req_headers = {"User-Agent": self.user_agent}
        if headers:
            req_headers.update(headers)

        timeout = httpx.Timeout(
            connect=self.connect_timeout,
            read=self.read_timeout,
            write=self.connect_timeout,
            pool=self.connect_timeout,
        )

        for hop in range(self.max_redirects + 1):
            current_url, pinned_ip = await self._validate_and_pin_url(current_url)

            if respect_robots:
                await self._check_robots_txt(current_url)

            transport = _PinnedHttpTransport(
                pinned_ip=pinned_ip,
                ssl_context=self._ssl_context,
                backend_factory=self._backend_factory,
            )
            try:
                async with httpx.AsyncClient(
                    transport=transport,
                    follow_redirects=False,
                    timeout=timeout,
                ) as client, client.stream("GET", current_url, headers=req_headers) as response:
                    if response.status_code in _REDIRECT_STATUSES:
                        location = response.headers.get("location")
                        if not location:
                            raise SafeHttpError(
                                f"Redirect {response.status_code} missing Location header"
                            )
                        if hop >= self.max_redirects:
                            raise TooManyRedirectsError(
                                f"Exceeded max_redirects ({self.max_redirects}) at {current_url!r}"
                            )
                        redirect_chain.append(current_url)
                        current_url = urljoin(current_url, location)
                        continue

                    raw_ct = response.headers.get("content-type", "")
                    if allowed_content_types is not None:
                        mime = raw_ct.split(";", 1)[0].strip().lower()
                        if mime and mime not in allowed_content_types:
                            raise DisallowedContentTypeError(
                                f"Disallowed Content-Type {raw_ct!r} for {current_url!r}"
                            )
                    elif not _is_allowed_content_type(raw_ct):
                        raise DisallowedContentTypeError(
                            f"Disallowed Content-Type {raw_ct!r} for {current_url!r}"
                        )

                    content_length = response.headers.get("content-length")
                    if (
                        content_length
                        and content_length.isdigit()
                        and int(content_length) > self.max_bytes
                    ):
                        raise PayloadTooLargeError(
                            f"Content-Length {content_length} exceeds {self.max_bytes} bytes"
                        )

                    chunks: list[bytes] = []
                    total_bytes = 0
                    async for chunk in response.aiter_bytes():
                        total_bytes += len(chunk)
                        if total_bytes > self.max_bytes:
                            raise PayloadTooLargeError(
                                f"Streamed body exceeded {self.max_bytes} bytes"
                            )
                        chunks.append(chunk)

                    return SafeHttpResponse(
                        url=current_url,
                        status_code=response.status_code,
                        headers={k.lower(): v for k, v in response.headers.items()},
                        content_type=raw_ct,
                        content=b"".join(chunks),
                        pinned_ip=pinned_ip,
                        redirect_chain=tuple(redirect_chain),
                    )
            finally:
                await transport.aclose()

        raise TooManyRedirectsError(f"Exceeded max_redirects ({self.max_redirects})")
