"""Multi-currency salary parser, annualizer, and FX filter policy (Issue #14)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

SalaryFilterStatus = Literal["pass", "below_min", "unverified_currency", "no_filter"]

_PERIOD_MULTIPLIERS: dict[str, float] = {
    "yearly": 1.0,
    "annual": 1.0,
    "year": 1.0,
    "monthly": 12.0,
    "month": 12.0,
    "weekly": 52.0,
    "week": 52.0,
    "daily": 260.0,
    "day": 260.0,
    "hourly": 2080.0,
    "hour": 2080.0,
}

_CURRENCY_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bBRL\b|R\$", re.IGNORECASE), "BRL"),
    (re.compile(r"\bCAD\b|CA\$", re.IGNORECASE), "CAD"),
    (re.compile(r"\bAUD\b|A\$", re.IGNORECASE), "AUD"),
    (re.compile(r"\bEUR\b|€", re.IGNORECASE), "EUR"),
    (re.compile(r"\bGBP\b|£", re.IGNORECASE), "GBP"),
    (re.compile(r"\bUSD\b|US\$|\$", re.IGNORECASE), "USD"),
)

_PERIOD_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:hour|hourly|hr|hora|por\s+hora)\b|/\s*h\b", re.I), "hourly"),
    (re.compile(r"\b(?:day|daily|dia|di[áa]ria)\b", re.I), "daily"),
    (re.compile(r"\b(?:week|weekly|semana|semanal)\b", re.I), "weekly"),
    (re.compile(r"\b(?:month|monthly|m[êe]s|mensal)\b|/\s*m[êe]s\b", re.I), "monthly"),
    (
        re.compile(r"\b(?:year|yearly|annual|annually|yr|ano|anual)\b|/\s*(?:yr|ano)\b", re.I),
        "yearly",
    ),
)

_AMOUNT_RE = re.compile(r"(\d[\d.,]*)\s*([kKmM])?")


class ParsedSalary(BaseModel):
    """Structured salary components parsed from a free-text salary string."""

    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: str | None = None


class SalaryFilterResult(BaseModel):
    """Result of evaluating a job's salary against a candidate's preferred currency & minimum."""

    status: SalaryFilterStatus
    comparable_min_annual: float | None = None
    comparable_max_annual: float | None = None
    target_currency: str
    fx_rates_updated_at: str
    converted_from_currency: str | None = None
    reason: str


def _parse_number_token(num_str: str, suffix: str | None) -> float | None:
    cleaned = num_str.strip()
    if not cleaned:
        return None

    # Handle PT-BR ("18.000" or "18.000,50") vs EN ("18,000" or "18,000.50")
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "." in cleaned:
        parts = cleaned.split(".")
        if len(parts[-1]) == 3 and all(p.isdigit() for p in parts):
            cleaned = "".join(parts)
    elif "," in cleaned:
        parts = cleaned.split(",")
        if len(parts[-1]) == 3 and all(p.isdigit() for p in parts):
            cleaned = "".join(parts)
        else:
            cleaned = cleaned.replace(",", ".")

    try:
        value = float(cleaned)
    except ValueError:
        return None

    if suffix:
        low = suffix.lower()
        if low == "k":
            value *= 1_000.0
        elif low == "m":
            value *= 1_000_000.0
    return value


def parse_salary_text(raw: str | None) -> ParsedSalary:
    """Parse free-form salary text into min, max, currency, and period."""
    if not raw or not raw.strip():
        return ParsedSalary()

    currency: str | None = None
    for pattern, code in _CURRENCY_PATTERNS:
        if pattern.search(raw):
            currency = code
            break
    if currency is None:
        iso_match = re.search(r"\b([A-Z]{3})\b", raw)
        if iso_match:
            currency = iso_match.group(1).upper()

    period: str | None = None
    for pattern, bucket in _PERIOD_PATTERNS:
        if pattern.search(raw):
            period = bucket
            break

    numbers: list[float] = []
    for match in _AMOUNT_RE.finditer(raw):
        parsed = _parse_number_token(match.group(1), match.group(2))
        if parsed is not None:
            numbers.append(parsed)

    salary_min = numbers[0] if numbers else None
    salary_max = numbers[1] if len(numbers) >= 2 else None
    if salary_min is not None and salary_max is not None and salary_max < salary_min:
        salary_min, salary_max = salary_max, salary_min

    return ParsedSalary(
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency=currency,
        salary_period=period,
    )


def annualize_salary(amount: float, period: str | None) -> float:
    """Normalize a salary amount to its annual equivalent."""
    key = (period or "yearly").strip().lower()
    multiplier = _PERIOD_MULTIPLIERS.get(key, 1.0)
    return amount * multiplier


def convert_currency(
    amount: float,
    from_currency: str,
    to_currency: str,
    *,
    fx_rates_to_usd: dict[str, float],
) -> float | None:
    """Convert an amount between two currencies using USD pivot rates."""
    src = from_currency.strip().upper()
    dst = to_currency.strip().upper()
    if src == dst:
        return amount

    src_rate = fx_rates_to_usd.get(src)
    dst_rate = fx_rates_to_usd.get(dst)
    if src_rate is None or dst_rate is None or src_rate <= 0 or dst_rate <= 0:
        return None

    amount_usd = amount * src_rate
    return round(amount_usd / dst_rate, 2)


def evaluate_salary_filter(
    *,
    job_salary_min: float | None,
    job_salary_max: float | None,
    job_salary_currency: str | None,
    job_salary_period: str | None,
    job_salary_raw: str | None = None,
    profile_min_salary: float | None,
    preferred_currency: str,
    profile_salary_period: str = "yearly",
    fx_rates_to_usd: dict[str, float],
    fx_rates_updated_at: str,
) -> SalaryFilterResult:
    """Evaluate a job salary against profile_min_salary with multi-currency FX conversion.

    Never discards a job when salary or FX rate is missing/unmapped: returns
    `status="unverified_currency"` for human review.
    """
    target = preferred_currency.strip().upper() or "USD"
    if profile_min_salary is None:
        return SalaryFilterResult(
            status="no_filter",
            target_currency=target,
            fx_rates_updated_at=fx_rates_updated_at,
            reason="Profile has no minimum salary filter configured",
        )

    s_min = job_salary_min
    s_max = job_salary_max
    s_curr = job_salary_currency.strip().upper() if job_salary_currency else None
    s_period = job_salary_period

    if (s_min is None and s_max is None) or s_curr is None:
        parsed = parse_salary_text(job_salary_raw)
        if s_min is None:
            s_min = parsed.salary_min
        if s_max is None:
            s_max = parsed.salary_max
        if s_curr is None:
            s_curr = parsed.salary_currency
        if s_period is None:
            s_period = parsed.salary_period

    if (s_min is None and s_max is None) or s_curr is None:
        return SalaryFilterResult(
            status="unverified_currency",
            target_currency=target,
            fx_rates_updated_at=fx_rates_updated_at,
            reason="Job salary or currency is missing; keeping for human review",
        )

    annual_min_src = annualize_salary(s_min, s_period) if s_min is not None else None
    annual_max_src = annualize_salary(s_max, s_period) if s_max is not None else None

    comp_min: float | None = None
    comp_max: float | None = None
    if annual_min_src is not None:
        comp_min = convert_currency(
            annual_min_src, s_curr, target, fx_rates_to_usd=fx_rates_to_usd
        )
        if comp_min is None:
            return SalaryFilterResult(
                status="unverified_currency",
                target_currency=target,
                fx_rates_updated_at=fx_rates_updated_at,
                converted_from_currency=s_curr,
                reason=f"Unmapped FX currency {s_curr!r}; keeping for human review",
            )

    if annual_max_src is not None:
        comp_max = convert_currency(
            annual_max_src, s_curr, target, fx_rates_to_usd=fx_rates_to_usd
        )
        if comp_max is None:
            return SalaryFilterResult(
                status="unverified_currency",
                target_currency=target,
                fx_rates_updated_at=fx_rates_updated_at,
                converted_from_currency=s_curr,
                reason=f"Unmapped FX currency {s_curr!r}; keeping for human review",
            )

    comparable_top = comp_max if comp_max is not None else comp_min
    assert comparable_top is not None
    target_min_annual = annualize_salary(profile_min_salary, profile_salary_period)
    converted_from = s_curr if s_curr != target else None

    if comparable_top >= target_min_annual:
        return SalaryFilterResult(
            status="pass",
            comparable_min_annual=comp_min,
            comparable_max_annual=comp_max,
            target_currency=target,
            fx_rates_updated_at=fx_rates_updated_at,
            converted_from_currency=converted_from,
            reason=(
                f"Annualized salary {comparable_top:.0f} {target}"
                f" >= {target_min_annual:.0f} {target}"
            ),
        )

    return SalaryFilterResult(
        status="below_min",
        comparable_min_annual=comp_min,
        comparable_max_annual=comp_max,
        target_currency=target,
        fx_rates_updated_at=fx_rates_updated_at,
        converted_from_currency=converted_from,
        reason=(
            f"Annualized salary {comparable_top:.0f} {target}"
            f" < {target_min_annual:.0f} {target}"
        ),
    )
