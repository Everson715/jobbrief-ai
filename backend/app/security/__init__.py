"""Security primitives: SSRF-safe IP-pinned HTTP client, sanitizers, middleware, and PII."""

from app.security.middleware import LocalSecurityMiddleware
from app.security.pii_redactor import (
    PII_REDACTION_DISCLAIMER,
    PIIRedactionResult,
    PIIRedactor,
    redact_pii,
)
from app.security.sanitizer import (
    DEFAULT_MAX_CHARS,
    UNTRUSTED_TAG,
    SanitizedContent,
    detect_injection_signals,
    sanitize_external_content,
    sanitize_html_to_markdown,
    strip_zero_width,
    truncate_text,
    wrap_untrusted_content,
)

__all__ = [
    "DEFAULT_MAX_CHARS",
    "PII_REDACTION_DISCLAIMER",
    "UNTRUSTED_TAG",
    "LocalSecurityMiddleware",
    "PIIRedactionResult",
    "PIIRedactor",
    "SanitizedContent",
    "detect_injection_signals",
    "redact_pii",
    "sanitize_external_content",
    "sanitize_html_to_markdown",
    "strip_zero_width",
    "truncate_text",
    "wrap_untrusted_content",
]
