"""Best-effort PII redactor for resume import previews (SDD v1.3 §4.1).

Automatic redaction is heuristic and best-effort; it is NOT a guarantee of
absolute anonymization. Users must review the redacted preview before sending
any text to a cloud LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

PII_REDACTION_DISCLAIMER = (
    "Best-effort automatic redaction applied. It does NOT guarantee absolute "
    "anonymization — review the preview carefully before sending to a cloud LLM."
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_CPF_LABELED_RE = re.compile(r"(?i)\bCPF\s*[:\-]?\s*\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
_CPF_FMT_RE = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_CNPJ_RE = re.compile(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b")
_RG_RE = re.compile(r"(?i)\bR\.?G\.?\s*[:\-]\s*[\d.\-Xx]{5,15}\b")

_URL_RE = re.compile(
    r"(?:https?://[^\s<>()\"']+|"
    r"\b(?:www\.)?(?:linkedin\.com/in|github\.com|lattes\.cnpq\.br|x\.com|twitter\.com)"
    r"/[^\s<>()\"']+)",
    re.IGNORECASE,
)

_PHONE_RE = re.compile(
    r"(?:"
    r"(?:tel|telefone|phone|cel|celular|whatsapp|fone)\s*[:\-]?\s*\+?\d[\d\s().\-]{7,18}\d"
    r"|\+\d{1,3}[\s.\-]?\(?\d{1,4}\)?[\s.\-]?\d{3,5}[\s.\-]?\d{4}"
    r"|\(\d{2,3}\)\s*\d{4,5}[\s.\-]?\d{4}"
    r"|\b\d{3}[\s.\-]\d{3}[\s.\-]\d{4}\b"
    r"|\b9\d{4}-\d{4}\b"
    r")",
    re.IGNORECASE,
)

_ADDRESS_LINE_RE = re.compile(
    r"(?im)^(?:endere[çc]o|address|morada)\s*[:\-]\s*.+$"
)
_CEP_RE = re.compile(r"(?i)\bCEP\s*[:\-]?\s*\d{5}-?\d{3}\b|\b\d{5}-\d{3}\b")

_NON_NAME_HEADINGS = frozenset(
    {
        "resumo",
        "summary",
        "experience",
        "experiência",
        "experiencia",
        "skills",
        "habilidades",
        "competências",
        "competencias",
        "education",
        "educação",
        "educacao",
        "formação",
        "formacao",
        "engineer",
        "developer",
        "engenheiro",
        "desenvolvedor",
        "curriculum",
        "currículo",
        "curriculo",
        "vitae",
        "resume",
        "profile",
        "perfil",
        "sobre",
        "about",
        "objetivo",
        "objective",
        "projetos",
        "projects",
        "certificações",
        "certifications",
    }
)


@dataclass(frozen=True)
class PIIRedactionResult:
    """Result of best-effort PII redaction on raw resume text."""

    redacted_text: str
    redactions: dict[str, int] = field(default_factory=dict)
    disclaimer: str = PII_REDACTION_DISCLAIMER


class PIIRedactor:
    """Best-effort regex and heuristic PII redactor for PT/EN resumes."""

    def redact(self, text: str) -> PIIRedactionResult:
        if not text:
            return PIIRedactionResult(redacted_text="", redactions={})

        counts: dict[str, int] = {}
        current = text

        def _sub(pattern: re.Pattern[str], label: str, placeholder: str) -> None:
            nonlocal current
            current, n = pattern.subn(placeholder, current)
            if n > 0:
                counts[label] = counts.get(label, 0) + n

        # Order matters: emails and URLs before phone/numbers; labeled docs before generic digits.
        _sub(_EMAIL_RE, "email", "[REDACTED_EMAIL]")
        _sub(_URL_RE, "url", "[REDACTED_URL]")
        _sub(_CPF_LABELED_RE, "cpf", "[REDACTED_CPF]")
        _sub(_CPF_FMT_RE, "cpf", "[REDACTED_CPF]")
        _sub(_CNPJ_RE, "cnpj", "[REDACTED_CNPJ]")
        _sub(_RG_RE, "rg", "[REDACTED_RG]")
        _sub(_ADDRESS_LINE_RE, "address", "[REDACTED_ADDRESS]")
        _sub(_CEP_RE, "address", "[REDACTED_ADDRESS]")
        _sub(_PHONE_RE, "phone", "[REDACTED_PHONE]")

        current, name_redacted = self._redact_header_name(current)
        if name_redacted:
            counts["name"] = counts.get("name", 0) + 1

        return PIIRedactionResult(
            redacted_text=current,
            redactions=counts,
            disclaimer=PII_REDACTION_DISCLAIMER,
        )

    @staticmethod
    def _redact_header_name(text: str) -> tuple[str, bool]:
        lines = text.splitlines(keepends=True)
        for idx, line in enumerate(lines):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("[REDACTED_"):
                return text, False
            # 2 to 4 capitalized words, letters/accents/hyphens only, no digits or punctuation.
            words = stripped.split()
            if not (2 <= len(words) <= 4):
                return text, False
            if not all(re.fullmatch(r"[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿA-ZÀ-ÖØ-Þ'\-]+", w) for w in words):
                return text, False
            if any(w.lower() in _NON_NAME_HEADINGS for w in words):
                return text, False

            ending = line[len(line.rstrip("\r\n")) :]
            lines[idx] = f"[REDACTED_NAME]{ending}"
            return "".join(lines), True
        return text, False


def redact_pii(text: str) -> PIIRedactionResult:
    """Convenience helper to run best-effort PII redaction on resume text."""
    return PIIRedactor().redact(text)
