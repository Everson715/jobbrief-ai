"""Secret redaction utilities for LLMClient logs and exception messages (decisions.md P0).

Ensures API keys, Authorization headers, x-goog-api-key / x-api-key headers, and ?key= query
parameters never leak into application logs, error_message columns, or stack traces.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable

REDACTED = "[REDACTED]"

_HEADER_SECRET_RE = re.compile(
    r"(?i)(\b(?:authorization|x-goog-api-key|x-api-key|api-key)\s*[:=]\s*['\"]?)"
    r"(?:bearer\s+)?([^\s,'\"&;}\]]+)"
)

_QUERY_KEY_RE = re.compile(
    r"(?i)([?&](?:key|api_key|apikey|token|access_token)=)([^&\s'\"}\]]+)"
)

_BEARER_RE = re.compile(r"(?i)(\bbearer\s+)([A-Za-z0-9._\-+/=]{8,})")

# Common provider API key formats (Google AIza..., OpenAI/Anthropic sk-...)
_PROVIDER_KEY_RE = re.compile(
    r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-(?:ant-|proj-)?[0-9A-Za-z\-_]{16,})\b"
)


def sanitize_secrets(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Scrub known secret literals, auth headers, query keys, and provider key patterns."""
    if not text:
        return text

    cleaned = text
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            cleaned = cleaned.replace(secret, REDACTED)

    cleaned = _HEADER_SECRET_RE.sub(rf"\1{REDACTED}", cleaned)
    cleaned = _QUERY_KEY_RE.sub(rf"\1{REDACTED}", cleaned)
    cleaned = _BEARER_RE.sub(rf"\1{REDACTED}", cleaned)
    cleaned = _PROVIDER_KEY_RE.sub(REDACTED, cleaned)
    return cleaned


class SecretRedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from log messages, args, and formatted exceptions."""

    def __init__(self, extra_secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._extra_secrets = tuple(s for s in extra_secrets if s)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = sanitize_secrets(rendered, self._extra_secrets)
        record.args = ()

        if record.exc_info:
            formatter = logging.Formatter()
            raw_tb = formatter.formatException(record.exc_info)
            record.exc_text = sanitize_secrets(raw_tb, self._extra_secrets)
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = sanitize_secrets(record.exc_text, self._extra_secrets)

        return True
