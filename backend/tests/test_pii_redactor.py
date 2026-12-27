"""Tests for best-effort PIIRedactor (Issue #8, SDD v1.3 §4.1)."""

from __future__ import annotations

from app.security import PII_REDACTION_DISCLAIMER, PIIRedactor, redact_pii


def test_redact_pii_replaces_contact_docs_urls_and_header_name() -> None:
    raw = (
        "Maria Clara Silva\n"
        "E-mail: maria.clara@example.com | Tel: +55 (11) 98765-4321\n"
        "CPF: 123.456.789-00 | RG: 12.345.678-9 | CNPJ: 12.345.678/0001-90\n"
        "Endereço: Rua das Flores, 123 - São Paulo, CEP 01234-567\n"
        "LinkedIn: https://www.linkedin.com/in/mariaclara\n"
        "GitHub: github.com/mariaclara\n"
        "Senior Backend Engineer with 6 years of Python, FastAPI, and SQLite.\n"
        "Expected salary: R$ 18.000,00 / month.\n"
    )

    result = redact_pii(raw)

    assert result.disclaimer == PII_REDACTION_DISCLAIMER
    assert "[REDACTED_NAME]" in result.redacted_text
    assert "Maria Clara Silva" not in result.redacted_text
    assert "maria.clara@example.com" not in result.redacted_text
    assert "[REDACTED_EMAIL]" in result.redacted_text
    assert "98765-4321" not in result.redacted_text
    assert "[REDACTED_PHONE]" in result.redacted_text
    assert "123.456.789-00" not in result.redacted_text
    assert "[REDACTED_CPF]" in result.redacted_text
    assert "12.345.678-9" not in result.redacted_text
    assert "[REDACTED_RG]" in result.redacted_text
    assert "12.345.678/0001-90" not in result.redacted_text
    assert "[REDACTED_CNPJ]" in result.redacted_text
    assert "Rua das Flores" not in result.redacted_text
    assert "01234-567" not in result.redacted_text
    assert "[REDACTED_ADDRESS]" in result.redacted_text
    assert "linkedin.com/in/mariaclara" not in result.redacted_text
    assert "github.com/mariaclara" not in result.redacted_text
    assert "[REDACTED_URL]" in result.redacted_text

    # Technical skills, experience, and salary remain intact
    assert "Senior Backend Engineer" in result.redacted_text
    assert "6 years of Python, FastAPI, and SQLite" in result.redacted_text
    assert "R$ 18.000,00" in result.redacted_text

    assert result.redactions["email"] == 1
    assert result.redactions["phone"] == 1
    assert result.redactions["cpf"] == 1
    assert result.redactions["rg"] == 1
    assert result.redactions["cnpj"] == 1
    assert result.redactions["url"] == 2
    assert result.redactions["name"] == 1


def test_redact_pii_preserves_section_headings_and_international_phone() -> None:
    raw = (
        "Senior Software Engineer\n"
        "Phone: +1 (555) 234-5678\n"
        "Experience: 2020-2024 building distributed systems in Go and Kubernetes.\n"
    )
    redactor = PIIRedactor()
    result = redactor.redact(raw)

    assert "Senior Software Engineer" in result.redacted_text
    assert "[REDACTED_NAME]" not in result.redacted_text
    assert "[REDACTED_PHONE]" in result.redacted_text
    assert "555" not in result.redacted_text
    assert "2020-2024" in result.redacted_text
    assert "Kubernetes" in result.redacted_text


def test_redact_pii_empty_input() -> None:
    result = redact_pii("")
    assert result.redacted_text == ""
    assert result.redactions == {}
    assert result.disclaimer == PII_REDACTION_DISCLAIMER
