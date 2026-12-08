"""Tests for SafeHttpClient IP pinning, SSRF blocking, DNS rebinding, and robots.txt (Issue #1)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpcore
import pytest

from app.security.safe_http import (
    BOT_USER_AGENT,
    DisallowedContentTypeError,
    PayloadTooLargeError,
    RobotsDisallowedError,
    SafeHttpClient,
    SSRFBlockedError,
    TooManyRedirectsError,
    validate_ip_address,
)

# ---------------------------------------------------------------------------
# Minimal local asyncio HTTP server + spy backend for real socket-level tests
# ---------------------------------------------------------------------------


class LocalHttpTestServer:
    """Asyncio HTTP/1.1 test server bound to 127.0.0.1 with programmable route handler."""

    def __init__(
        self,
        handler: Callable[[str, dict[str, str]], tuple[int, dict[str, str], bytes]],
    ) -> None:
        self._handler = handler
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.server: asyncio.Server | None = None
        self.port: int = 0

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            lines = raw.decode("latin-1").split("\r\n")
            request_line = lines[0]
            path = request_line.split(" ")[1]
            headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            self.requests.append((path, headers))

            status, resp_headers, body = self._handler(path, headers)
            reason = {200: "OK", 302: "Found", 404: "Not Found"}.get(status, "OK")
            header_lines = [f"HTTP/1.1 {status} {reason}"]
            has_cl = any(k.lower() == "content-length" for k in resp_headers)
            for k, v in resp_headers.items():
                header_lines.append(f"{k}: {v}")
            if not has_cl and not resp_headers.get("X-Omit-Content-Length"):
                header_lines.append(f"Content-Length: {len(body)}")
            header_lines.append("Connection: close")
            head = ("\r\n".join(header_lines) + "\r\n\r\n").encode("latin-1")
            writer.write(head + body)
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    async def __aenter__(self) -> LocalHttpTestServer:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *args: object) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()


class SpyPinnedBackend(httpcore.AsyncNetworkBackend):
    """Records exact host/IP passed to connect_tcp and routes synthetic public IPs locally."""

    def __init__(
        self,
        synthetic_ip_to_port: dict[str, int],
        dialed_hosts: list[tuple[str, int]],
    ) -> None:
        self._map = synthetic_ip_to_port
        self._dialed = dialed_hosts
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: object = None,
    ) -> httpcore.AsyncNetworkStream:
        self._dialed.append((host, port))
        if host not in self._map:
            raise AssertionError(f"Unexpected TCP dial target: {host}:{port}")
        return await self._inner.connect_tcp(
            host="127.0.0.1",
            port=self._map[host],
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
        raise AssertionError("Unix sockets must never be dialed")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


# ---------------------------------------------------------------------------
# 1. IP & Scheme validation unit tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "blocked_ip",
    [
        "127.0.0.1",
        "127.255.255.254",
        "10.0.0.1",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.1.1",
        "169.254.169.254",  # AWS/GCP/Azure IMDS
        "100.64.0.1",  # CGNAT
        "0.0.0.0",
        "224.0.0.1",  # Multicast
        "::1",
        "::",
        "::ffff:127.0.0.1",  # IPv4-mapped IPv6 loopback
        "::ffff:169.254.169.254",  # IPv4-mapped IPv6 IMDS
        "::ffff:10.0.0.5",  # IPv4-mapped IPv6 RFC1918
        "fc00::1",  # ULA
        "fd00:ec2::254",  # AWS IPv6 IMDS
        "fe80::1",  # Link-local
        "ff02::1",  # Multicast
    ],
)
def test_validate_ip_address_blocks_private_and_metadata(blocked_ip: str) -> None:
    with pytest.raises(SSRFBlockedError):
        validate_ip_address(blocked_ip)


@pytest.mark.parametrize(
    "public_ip",
    [
        "93.184.216.34",
        "1.1.1.1",
        "8.8.8.8",
        "2606:2800:220:1:248:1893:25c8:1946",
    ],
)
def test_validate_ip_address_allows_global_public_ips(public_ip: str) -> None:
    assert validate_ip_address(public_ip) == public_ip


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/file.txt",
        "gopher://127.0.0.1:6379/_INFO",
        "http://127.0.0.1:8000/api/v1/export",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]:8000/",
    ],
)
async def test_client_blocks_disallowed_schemes_and_private_literals(bad_url: str) -> None:
    dialed: list[tuple[str, int]] = []
    client = SafeHttpClient(
        backend_factory=lambda: SpyPinnedBackend({}, dialed),
    )
    with pytest.raises(SSRFBlockedError):
        await client.get(bad_url)
    assert dialed == []


@pytest.mark.asyncio
async def test_client_rejects_mixed_public_and_private_dns_answer() -> None:
    dialed: list[tuple[str, int]] = []

    async def mixed_resolver(host: str, port: int) -> list[str]:
        return ["93.184.216.34", "127.0.0.1"]

    client = SafeHttpClient(
        dns_resolver=mixed_resolver,
        backend_factory=lambda: SpyPinnedBackend({"93.184.216.34": 80}, dialed),
    )
    with pytest.raises(SSRFBlockedError):
        await client.get("http://mixed.example/jobs")
    assert dialed == []


# ---------------------------------------------------------------------------
# 2. Real TCP socket tests: DNS rebinding, redirects, size cap, Content-Type, robots.txt
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dns_rebinding_attack_pinned_to_first_validated_ip() -> None:
    """Even if DNS flips to 127.0.0.1 after validation, connect_tcp dials strictly the pinned IP."""

    def handler(path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        return 200, {"Content-Type": "text/html; charset=utf-8"}, b"<h1>Job Posting</h1>"

    async with LocalHttpTestServer(handler) as srv:
        dns_calls = 0
        dialed: list[tuple[str, int]] = []

        async def rebinding_resolver(host: str, port: int) -> list[str]:
            nonlocal dns_calls
            dns_calls += 1
            # 1st lookup returns validated public IP; any 2nd lookup would return 127.0.0.1!
            return ["93.184.216.34"] if dns_calls == 1 else ["127.0.0.1"]

        client = SafeHttpClient(
            dns_resolver=rebinding_resolver,
            backend_factory=lambda: SpyPinnedBackend({"93.184.216.34": srv.port}, dialed),
        )

        resp = await client.get(f"http://rebind.attacker.test:{srv.port}/jobs/42")

        assert resp.status_code == 200
        assert resp.pinned_ip == "93.184.216.34"
        assert "Job Posting" in resp.text
        assert dns_calls == 1  # Zero second DNS lookup (no TOCTOU window)
        assert dialed == [("93.184.216.34", srv.port)]  # Never dialed hostname or 127.0.0.1
        assert srv.requests[0][1]["host"] == f"rebind.attacker.test:{srv.port}"
        assert srv.requests[0][1]["user-agent"] == BOT_USER_AGENT


@pytest.mark.asyncio
async def test_redirect_to_private_or_metadata_ip_is_blocked() -> None:
    def handler(path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        if path == "/redir-localhost":
            return 302, {"Location": "http://127.0.0.1:8000/api/v1/export"}, b""
        if path == "/redir-imds":
            return 302, {"Location": "http://169.254.169.254/latest/meta-data/"}, b""
        if path == "/redir-rebind-host":
            return 302, {"Location": "http://internal.evil.test/secret"}, b""
        return 404, {"Content-Type": "text/plain"}, b"not found"

    async with LocalHttpTestServer(handler) as srv:
        dialed: list[tuple[str, int]] = []

        async def resolver(host: str, port: int) -> list[str]:
            if host == "public.example":
                return ["93.184.216.34"]
            if host == "internal.evil.test":
                return ["10.0.0.42"]
            raise AssertionError(f"Unexpected DNS lookup: {host}")

        client = SafeHttpClient(
            dns_resolver=resolver,
            backend_factory=lambda: SpyPinnedBackend({"93.184.216.34": srv.port}, dialed),
        )

        for path in ("/redir-localhost", "/redir-imds", "/redir-rebind-host"):
            with pytest.raises(SSRFBlockedError):
                await client.get(f"http://public.example:{srv.port}{path}")

        # Only the initial public IP was ever dialed; blocked redirect targets were never dialed
        assert all(ip == "93.184.216.34" for ip, _ in dialed)


@pytest.mark.asyncio
async def test_redirect_chain_enforces_max_redirects() -> None:
    def handler(path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        if path == "/hop1":
            return 302, {"Location": "/hop2"}, b""
        if path == "/hop2":
            return 302, {"Location": "/hop3"}, b""
        if path == "/hop3":
            return 302, {"Location": "/hop4"}, b""
        if path == "/hop4":
            return 302, {"Location": "/final"}, b""
        return 200, {"Content-Type": "application/json"}, b'{"ok": true}'

    async with LocalHttpTestServer(handler) as srv:
        dialed: list[tuple[str, int]] = []

        async def resolver(host: str, port: int) -> list[str]:
            return ["93.184.216.34"]

        client = SafeHttpClient(
            max_redirects=3,
            dns_resolver=resolver,
            backend_factory=lambda: SpyPinnedBackend({"93.184.216.34": srv.port}, dialed),
        )

        # Starting at /hop2 -> /hop3 -> /hop4 -> /final is 3 redirects (allowed)
        ok_resp = await client.get(f"http://public.example:{srv.port}/hop2")
        assert ok_resp.status_code == 200
        assert len(ok_resp.redirect_chain) == 3

        # Starting at /hop1 requires 4 redirects -> exceeds max_redirects=3
        with pytest.raises(TooManyRedirectsError):
            await client.get(f"http://public.example:{srv.port}/hop1")


@pytest.mark.asyncio
async def test_payload_size_cap_and_content_type_allowlist() -> None:
    big_body = b"A" * 2048

    def handler(path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        if path == "/big-cl":
            return 200, {"Content-Type": "text/plain"}, big_body
        if path == "/big-stream":
            return (
                200,
                {"Content-Type": "text/plain", "X-Omit-Content-Length": "1"},
                big_body,
            )
        if path == "/binary":
            return 200, {"Content-Type": "application/octet-stream"}, b"\x00\x01\x02"
        return 200, {"Content-Type": "application/json"}, b'{"ok": true}'

    async with LocalHttpTestServer(handler) as srv:
        dialed: list[tuple[str, int]] = []

        async def resolver(host: str, port: int) -> list[str]:
            return ["93.184.216.34"]

        client = SafeHttpClient(
            max_bytes=1024,
            dns_resolver=resolver,
            backend_factory=lambda: SpyPinnedBackend({"93.184.216.34": srv.port}, dialed),
        )

        with pytest.raises(PayloadTooLargeError):
            await client.get(f"http://public.example:{srv.port}/big-cl")

        with pytest.raises(PayloadTooLargeError):
            await client.get(f"http://public.example:{srv.port}/big-stream")

        with pytest.raises(DisallowedContentTypeError):
            await client.get(f"http://public.example:{srv.port}/binary")

        ok = await client.get(f"http://public.example:{srv.port}/ok")
        assert ok.status_code == 200


@pytest.mark.asyncio
async def test_robots_txt_enforced_only_when_respect_robots_is_true() -> None:
    robots_body = (
        b"User-agent: JobBriefAI-LocalBot\n"
        b"Disallow: /private/\n"
        b"Allow: /about\n"
    )

    def handler(path: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
        if path == "/robots.txt":
            return 200, {"Content-Type": "text/plain"}, robots_body
        if path == "/private/secret":
            return 200, {"Content-Type": "text/html"}, b"<p>Private</p>"
        return 200, {"Content-Type": "text/html"}, b"<p>About Us</p>"

    async with LocalHttpTestServer(handler) as srv:
        dialed: list[tuple[str, int]] = []

        async def resolver(host: str, port: int) -> list[str]:
            return ["93.184.216.34"]

        client = SafeHttpClient(
            dns_resolver=resolver,
            backend_factory=lambda: SpyPinnedBackend({"93.184.216.34": srv.port}, dialed),
        )

        # Automated briefing crawl (respect_robots=True): /private/ blocked, /about allowed
        with pytest.raises(RobotsDisallowedError):
            await client.get(
                f"http://company.example:{srv.port}/private/secret",
                respect_robots=True,
            )

        about_resp = await client.get(
            f"http://company.example:{srv.port}/about",
            respect_robots=True,
        )
        assert about_resp.status_code == 200
        assert "About Us" in about_resp.text

        # User-triggered import-url (respect_robots=False): direct single-URL fetch succeeds
        direct_resp = await client.get(
            f"http://company.example:{srv.port}/private/secret",
            respect_robots=False,
        )
        assert direct_resp.status_code == 200
