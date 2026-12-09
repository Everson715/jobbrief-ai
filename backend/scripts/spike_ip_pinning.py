#!/usr/bin/env python3
"""Runnable CLI spike validating SafeHttpClient IP pinning & DNS rebinding defense (Issue #1)."""

from __future__ import annotations

import asyncio

import httpcore

from app.security.safe_http import SafeHttpClient, SSRFBlockedError


class _LocalTestServer:
    """Minimal asyncio HTTP/1.1 server on 127.0.0.1 for local IP-pinning verification."""

    def __init__(self) -> None:
        self.received_hosts: list[str] = []
        self.server: asyncio.Server | None = None
        self.port: int = 0

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            for line in raw.decode("latin-1").splitlines():
                if line.lower().startswith("host:"):
                    self.received_hosts.append(line.split(":", 1)[1].strip())
            body = b"<html><body>OK pinned</body></html>"
            resp = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/html; charset=utf-8\r\n"
                + f"Content-Length: {len(body)}\r\n".encode()
                + b"Connection: close\r\n\r\n"
                + body
            )
            writer.write(resp)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def __aenter__(self) -> _LocalTestServer:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *args: object) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()


class _SpyBackend(httpcore.AsyncNetworkBackend):
    """Maps a synthetic validated public IP to the local test server while recording dialed IPs."""

    def __init__(self, expected_public_ip: str, local_port: int, dialed_log: list[str]) -> None:
        self._expected_public_ip = expected_public_ip
        self._local_port = local_port
        self._dialed_log = dialed_log
        self._inner = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: object = None,
    ) -> httpcore.AsyncNetworkStream:
        self._dialed_log.append(host)
        if host != self._expected_public_ip:
            raise AssertionError(f"Expected pinned IP {self._expected_public_ip}, got {host}")
        return await self._inner.connect_tcp(
            host="127.0.0.1",
            port=self._local_port,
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
        raise AssertionError("Unix sockets must never be used")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


async def main() -> None:
    async with _LocalTestServer() as srv:
        # Simulate DNS rebinding: 1st call returns public IP, 2nd call would return 127.0.0.1!
        dns_calls = 0
        dialed_ips: list[str] = []

        async def rebinding_resolver(host: str, port: int) -> list[str]:
            nonlocal dns_calls
            dns_calls += 1
            return ["93.184.216.34"] if dns_calls == 1 else ["127.0.0.1"]

        client = SafeHttpClient(
            dns_resolver=rebinding_resolver,
            backend_factory=lambda: _SpyBackend("93.184.216.34", srv.port, dialed_ips),
        )

        resp = await client.get(f"http://rebind.example:{srv.port}/jobs/123")
        assert resp.status_code == 200
        assert dns_calls == 1, "DNS must be resolved only once per hop (zero TOCTOU)"
        assert dialed_ips == ["93.184.216.34"], "TCP must dial the pinned validated IP"
        assert srv.received_hosts == [f"rebind.example:{srv.port}"], "Host header must be preserved"
        print(f"OK: DNS calls={dns_calls}, dialed IP={dialed_ips[0]}, Host={srv.received_hosts[0]}")

        # Verify direct metadata SSRF is blocked before dialing
        try:
            await client.get("http://169.254.169.254/latest/meta-data/")
            raise AssertionError("Should have blocked AWS IMDS")
        except SSRFBlockedError as exc:
            print(f"OK: Blocked IMDS SSRF -> {exc}")


if __name__ == "__main__":
    asyncio.run(main())
