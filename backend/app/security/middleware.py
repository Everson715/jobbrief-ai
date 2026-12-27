"""Pure ASGI local security middleware (SDD v1.3 §5.3, decisions.md P0 & ADR-OPS-01).

Enforces:
1. Host header allowlist on every HTTP request (anti-DNS-rebinding).
2. Origin header allowlist on mutating methods and /api/v1/export (anti-CSRF).
3. Content-Type: application/json on POST/PUT/PATCH requests (blocks simple cross-origin forms).

Implemented as a pure ASGI middleware (NOT BaseHTTPMiddleware) so SSE streaming
endpoints remain unbuffered and compatible.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from starlette.types import ASGIApp, Receive, Scope, Send

_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_BODY_JSON_METHODS = frozenset({"POST", "PUT", "PATCH"})
_EXPORT_PATH = "/api/v1/export"


class LocalSecurityMiddleware:
    """Pure ASGI middleware enforcing Host, Origin, and Content-Type checks."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        allowed_hosts: Sequence[str],
        allowed_origins: Sequence[str],
    ) -> None:
        self.app = app
        self.allowed_hosts = frozenset(h.strip().lower() for h in allowed_hosts if h.strip())
        self.allowed_origins = frozenset(o.strip().lower() for o in allowed_origins if o.strip())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = self._parse_headers(scope.get("headers", ()))
        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))

        host = headers.get("host")
        if not host or host.lower() not in self.allowed_hosts:
            await self._send_json_error(send, status_code=403, detail="Invalid Host header")
            return

        if method in _MUTATING_METHODS or path == _EXPORT_PATH:
            origin = headers.get("origin")
            if origin is not None and origin.lower() not in self.allowed_origins:
                await self._send_json_error(send, status_code=403, detail="Invalid Origin header")
                return

        if method in _BODY_JSON_METHODS:
            content_type = headers.get("content-type", "")
            media_type = content_type.split(";", 1)[0].strip().lower()
            if media_type != "application/json":
                await self._send_json_error(
                    send,
                    status_code=415,
                    detail="Content-Type must be application/json",
                )
                return

        await self.app(scope, receive, send)

    @staticmethod
    def _parse_headers(raw_headers: Sequence[tuple[bytes, bytes]]) -> dict[str, str]:
        parsed: dict[str, str] = {}
        for key, value in raw_headers:
            k = key.decode("latin-1").lower()
            v = value.decode("latin-1").strip()
            parsed[k] = v
        return parsed

    @staticmethod
    async def _send_json_error(send: Send, *, status_code: int, detail: str) -> None:
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": body,
            }
        )
