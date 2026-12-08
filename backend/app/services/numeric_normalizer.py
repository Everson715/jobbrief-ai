"""Numeric, currency, range, date, and categorical token extraction & normalization (PT/EN).

Implements the deterministic normalization layer for CitationVerifier (SDD v1.3 §4.5 and
docs/decisions.md P3):
- Bidirectional localized numbers and scales ("1,000" <-> "1.000" <-> "1 mil" <-> "1k").
- Spelled-out numbers in English and Portuguese ("two hundred", "duzentos", "vinte milhões").
- Explicit currency handling with documented assumption: bare "$" without country prefix -> USD
  (never overriding R$, US$, CA$, A$, EUR, GBP).
- Numeric ranges ("50-100", "between 50 and 100", "de 50 a 100") preserved as RangeToken so a
  range cannot silently validate an unsupported single-point claim.
- PT/EN dates and standalone years.
- Funding rounds (Pre-Seed, Seed, Series A..H, IPO, Bootstrapped) and growth multipliers
  (2x, 3x, doubled/dobrou, tripled/triplicou) as exact categorical tokens.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field


@dataclass(frozen=True)
class NumberToken:
    value: float
    raw: str = ""

    def matches(self, other: NumberToken) -> bool:
        return math.isclose(self.value, other.value, rel_tol=1e-9, abs_tol=1e-9)


@dataclass(frozen=True)
class MoneyToken:
    value: float
    currency: str  # ISO 4217: USD, BRL, EUR, GBP, CAD, AUD
    raw: str = ""

    def matches(self, other: MoneyToken) -> bool:
        return self.currency == other.currency and math.isclose(
            self.value, other.value, rel_tol=1e-9, abs_tol=1e-9
        )


@dataclass(frozen=True)
class PercentToken:
    value: float
    raw: str = ""

    def matches(self, other: PercentToken) -> bool:
        return math.isclose(self.value, other.value, rel_tol=1e-9, abs_tol=1e-9)


@dataclass(frozen=True)
class RangeToken:
    low: float
    high: float
    currency: str | None = None
    is_percent: bool = False
    raw: str = ""

    def matches(self, other: RangeToken) -> bool:
        return (
            self.currency == other.currency
            and self.is_percent == other.is_percent
            and math.isclose(self.low, other.low, rel_tol=1e-9, abs_tol=1e-9)
            and math.isclose(self.high, other.high, rel_tol=1e-9, abs_tol=1e-9)
        )


@dataclass(frozen=True)
class DateToken:
    year: int
    month: int | None = None
    day: int | None = None
    raw: str = ""

    def is_supported_by(self, source: DateToken) -> bool:
        """A claim date is supported by a source date if it matches all specified fields.

        Example: source 2021-03 supports claim 2021-03 and claim 2021,
        but source 2021 does NOT support a more specific invented claim 2021-05.
        """
        if self.year != source.year:
            return False
        if self.month is not None and self.month != source.month:
            return False
        return not (self.day is not None and self.day != source.day)


@dataclass(frozen=True)
class FundingRoundToken:
    round_name: str  # e.g. "PRE_SEED", "SEED", "SERIES_B", "IPO", "BOOTSTRAPPED", "ANGEL"
    raw: str = ""


@dataclass(frozen=True)
class MultiplierToken:
    factor: float  # e.g. 2.0 for "2x" / "doubled" / "dobrou"
    raw: str = ""

    def matches(self, other: MultiplierToken) -> bool:
        return math.isclose(self.factor, other.factor, rel_tol=1e-9, abs_tol=1e-9)


@dataclass
class ExtractedFactsTokens:
    numbers: list[NumberToken] = field(default_factory=list)
    money: list[MoneyToken] = field(default_factory=list)
    percents: list[PercentToken] = field(default_factory=list)
    ranges: list[RangeToken] = field(default_factory=list)
    dates: list[DateToken] = field(default_factory=list)
    funding_rounds: list[FundingRoundToken] = field(default_factory=list)
    multipliers: list[MultiplierToken] = field(default_factory=list)

    def has_structured_tokens(self) -> bool:
        return any(
            [
                self.numbers,
                self.money,
                self.percents,
                self.ranges,
                self.dates,
                self.funding_rounds,
                self.multipliers,
            ]
        )


def _strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )


# --- Spelled-out number dictionaries (accent-stripped lowercase) ---
_UNITS: dict[str, int] = {
    # English
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    # Portuguese
    "um": 1,
    "uma": 1,
    "dois": 2,
    "duas": 2,
    "tres": 3,
    "quatro": 4,
    "cinco": 5,
    "seis": 6,
    "sete": 7,
    "oito": 8,
    "nove": 9,
    "dez": 10,
    "onze": 11,
    "doze": 12,
    "treze": 13,
    "catorze": 14,
    "quatorze": 14,
    "quinze": 15,
    "dezesseis": 16,
    "dezessete": 17,
    "dezoito": 18,
    "dezenove": 19,
}

_TENS: dict[str, int] = {
    # English
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    # Portuguese
    "vinte": 20,
    "trinta": 30,
    "quarenta": 40,
    "cinquenta": 50,
    "sessenta": 60,
    "setenta": 70,
    "oitenta": 80,
    "noventa": 90,
}

_PT_HUNDREDS: dict[str, int] = {
    "cem": 100,
    "cento": 100,
    "duzentos": 200,
    "duzentas": 200,
    "trezentos": 300,
    "trezentas": 300,
    "quatrocentos": 400,
    "quatrocentas": 400,
    "quinhentos": 500,
    "quinhentas": 500,
    "seiscentos": 600,
    "seiscentas": 600,
    "setecentos": 700,
    "setecentas": 700,
    "oitocentos": 800,
    "oitocentas": 800,
    "novecentos": 900,
    "novecentas": 900,
}

_SCALES: dict[str, int] = {
    "hundred": 100,
    "thousand": 1_000,
    "mil": 1_000,
    "million": 1_000_000,
    "millions": 1_000_000,
    "milhao": 1_000_000,
    "milhoes": 1_000_000,
    "billion": 1_000_000_000,
    "billions": 1_000_000_000,
    "bilhao": 1_000_000_000,
    "bilhoes": 1_000_000_000,
}

# Words that should NOT start a standalone spelled-out number phrase by themselves
# (e.g., "um sistema", "uma empresa", "a startup") unless followed by a scale word.
_AMBIGUOUS_SINGLE_WORDS = {"um", "uma", "a"}

_NUMBER_WORDS = (
    set(_UNITS) | set(_TENS) | set(_PT_HUNDREDS) | set(_SCALES) | {"and", "e", "a"}
)

_SCALE_SUFFIX_RE = re.compile(
    r"^(k|m|b|mil|thousand|million|millions|milhao|milhoes|billion|billions|bilhao|bilhoes)$",
    re.IGNORECASE,
)

_SCALE_MULTIPLIERS: dict[str, float] = {
    "k": 1_000,
    "mil": 1_000,
    "thousand": 1_000,
    "thousands": 1_000,
    "m": 1_000_000,
    "million": 1_000_000,
    "millions": 1_000_000,
    "milhao": 1_000_000,
    "milhoes": 1_000_000,
    "b": 1_000_000_000,
    "billion": 1_000_000_000,
    "billions": 1_000_000_000,
    "bilhao": 1_000_000_000,
    "bilhoes": 1_000_000_000,
}

_MONTHS: dict[str, int] = {
    # English
    "january": 1,
    "jan": 1,
    "february": 2,
    "feb": 2,
    "march": 3,
    "mar": 3,
    "april": 4,
    "apr": 4,
    "may": 5,
    "june": 6,
    "jun": 6,
    "july": 7,
    "jul": 7,
    "august": 8,
    "aug": 8,
    "september": 9,
    "sep": 9,
    "sept": 9,
    "october": 10,
    "oct": 10,
    "november": 11,
    "nov": 11,
    "december": 12,
    "dec": 12,
    # Portuguese (accent-stripped)
    "janeiro": 1,
    "fevereiro": 2,
    "fev": 2,
    "marco": 3,
    "abril": 4,
    "abr": 4,
    "maio": 5,
    "mai": 5,
    "junho": 6,
    "julho": 7,
    "agosto": 8,
    "ago": 8,
    "setembro": 9,
    "set": 9,
    "outubro": 10,
    "out": 10,
    "novembro": 11,
    "dezembro": 12,
    "dez": 12,
}

_CURRENCY_PREFIX_MAP: dict[str, str] = {
    "r$": "BRL",
    "us$": "USD",
    "u$": "USD",
    "ca$": "CAD",
    "c$": "CAD",
    "au$": "AUD",
    "a$": "AUD",
    "$": "USD",  # Documented assumption (docs/decisions.md P3): bare "$" -> USD
    "€": "EUR",
    "£": "GBP",
    "brl": "BRL",
    "usd": "USD",
    "eur": "EUR",
    "gbp": "GBP",
    "cad": "CAD",
    "aud": "AUD",
}

_CURRENCY_SUFFIX_MAP: dict[str, str] = {
    "usd": "USD",
    "us$": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "dolar": "USD",
    "dolares": "USD",
    "brl": "BRL",
    "r$": "BRL",
    "real": "BRL",
    "reais": "BRL",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "gbp": "GBP",
    "pound": "GBP",
    "pounds": "GBP",
    "libra": "GBP",
    "libras": "GBP",
    "cad": "CAD",
    "aud": "AUD",
}


def parse_localized_number(raw: str) -> float:
    """Parse a numeric literal supporting both EN (1,000.50) and PT (1.000,50) formats."""
    s = raw.strip().replace(" ", "")
    if not s:
        raise ValueError("Empty number string")

    has_dot = "." in s
    has_comma = "," in s

    if has_dot and has_comma:
        # Whichever appears last is the decimal separator
        if s.rfind(",") > s.rfind("."):
            # PT-BR: 1.234,56
            s = s.replace(".", "").replace(",", ".")
        else:
            # EN-US: 1,234.56
            s = s.replace(",", "")
    elif has_comma:
        parts = s.split(",")
        # Multiple commas (1,000,000) or single comma + 3 digits (1,000) -> thousands separator
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3):
            s = s.replace(",", "")
        else:
            # Decimal comma (1,5 or 12,75)
            s = s.replace(",", ".")
    elif has_dot:
        parts = s.split(".")
        # Multiple dots (1.000.000) or single dot followed by exactly 3 digits (1.000) -> thousands
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and len(parts[0]) <= 3):
            s = s.replace(".", "")
        # else standard decimal dot (1.5, 2.75)

    return float(s)


def _words_to_number(words: list[str]) -> float | None:
    """Convert a sequence of normalized PT/EN number words into a float, or None if invalid."""
    filtered = [w for w in words if w not in {"and", "e"}]
    if not filtered:
        return None
    if len(filtered) == 1 and filtered[0] in _AMBIGUOUS_SINGLE_WORDS:
        return None
    if filtered == ["a"]:
        return None

    total = 0
    current = 0
    saw_numeric = False

    for w in filtered:
        if w == "a":
            if current == 0:
                current = 1
            continue
        if w in _UNITS:
            current += _UNITS[w]
            saw_numeric = True
        elif w in _TENS:
            current += _TENS[w]
            saw_numeric = True
        elif w in _PT_HUNDREDS:
            current += _PT_HUNDREDS[w]
            saw_numeric = True
        elif w == "hundred":
            current = (current or 1) * 100
            saw_numeric = True
        elif w in _SCALES:
            scale = _SCALES[w]
            total += (current or 1) * scale
            current = 0
            saw_numeric = True
        else:
            return None

    if not saw_numeric:
        return None
    return float(total + current)


def _replace_spelled_out_numbers(text: str) -> str:
    """Replace PT/EN spelled-out numbers with canonical digit equivalents while preserving context.

    Examples:
        "two hundred employees" -> "200 employees"
        "duzentos funcionários" -> "200 funcionários"
        "vinte milhões de dólares" -> "20000000 de dólares"
        "between fifty and one hundred" -> "between 50 and 100"
    """
    # Split hyphenated number compounds like "twenty-five" into tokens while preserving ranges
    norm_text = re.sub(
        r"\b(" + "|".join(_TENS) + r")-(" + "|".join(_UNITS) + r")\b",
        r"\1 \2",
        text,
        flags=re.IGNORECASE,
    )

    token_re = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+|\d+(?:[.,]\d+)*|[^A-Za-zÀ-ÖØ-öø-ÿ\d]+")
    raw_tokens = token_re.findall(norm_text)

    result: list[str] = []
    i = 0
    n = len(raw_tokens)

    # Track whether we are inside a "between X and Y" / "entre X e Y" construction
    # so "and"/"e" acts as the range delimiter rather than joining X and Y into X+Y!
    while i < n:
        tok = raw_tokens[i]
        low = _strip_accents(tok).lower()

        # Check if previous non-space word was "between" or "entre"
        prev_word = ""
        for prev in reversed(result):
            if prev.strip():
                prev_word = _strip_accents(prev.strip()).lower()
                break
        in_between_range = prev_word in {"between", "entre"}

        if low in _NUMBER_WORDS and low not in {"and", "e"}:
            # Don't turn bare scale words directly following a digit (e.g. "20 milhões")
            # — let the numeric+scale parser handle "20 milhões" directly.
            if low in _SCALES and prev_word and re.fullmatch(r"\d+(?:[.,]\d+)*", prev_word):
                result.append(tok)
                i += 1
                continue

            # Greedily collect consecutive number words separated only by single spaces
            phrase_words: list[str] = [low]
            phrase_end = i + 1
            j = i + 1
            while j + 1 < n:
                sep = raw_tokens[j]
                nxt = raw_tokens[j + 1]
                nxt_low = _strip_accents(nxt).lower()

                if not sep.isspace():
                    break
                # Stop at "and"/"e" if we started right after "between"/"entre"
                if in_between_range and nxt_low in {"and", "e"}:
                    break
                if nxt_low in _NUMBER_WORDS and nxt_low != "a":
                    phrase_words.append(nxt_low)
                    phrase_end = j + 2
                    j += 2
                else:
                    break

            # Trim trailing connector ("and"/"e")
            while phrase_words and phrase_words[-1] in {"and", "e"}:
                phrase_words.pop()
                phrase_end -= 2

            # Avoid converting standalone "a"/"um"/"uma" when not followed by scale
            if (
                len(phrase_words) == 1
                and phrase_words[0] in _AMBIGUOUS_SINGLE_WORDS
            ):
                result.append(tok)
                i += 1
                continue

            # Avoid converting "um"/"uma" followed by non-scale in PT like "uma empresa"
            val = _words_to_number(phrase_words)
            if val is not None:
                # Format cleanly as integer if whole
                rendered = str(int(val)) if val.is_integer() else str(val)
                result.append(rendered)
                i = phrase_end
                continue

        result.append(tok)
        i += 1

    return "".join(result)


def _consume_span(mask: list[bool], start: int, end: int) -> bool:
    """Return True and mark [start, end) as consumed if not already overlapping."""
    if any(mask[start:end]):
        return False
    for idx in range(start, end):
        mask[idx] = True
    return True


def _apply_scale(val: float, scale_str: str | None) -> float:
    if not scale_str:
        return val
    mult = _SCALE_MULTIPLIERS.get(_strip_accents(scale_str).strip().lower(), 1.0)
    return val * mult


def _normalize_currency(prefix: str | None, suffix: str | None) -> str | None:
    if prefix:
        key = _strip_accents(prefix).strip().lower()
        if key in _CURRENCY_PREFIX_MAP:
            return _CURRENCY_PREFIX_MAP[key]
    if suffix:
        key = _strip_accents(suffix).strip().lower()
        key = re.sub(r"^de\s+", "", key).strip()
        if key in _CURRENCY_SUFFIX_MAP:
            return _CURRENCY_SUFFIX_MAP[key]
    return None


# --- Compiled regex patterns ---
_MONTH_PATTERN = "|".join(sorted(_MONTHS.keys(), key=len, reverse=True))

_CURR_PREFIX = r"(?:R\$|US\$|U\$|CA\$|C\$|AU\$|A\$|\$|€|£|\b(?:USD|BRL|EUR|GBP|CAD|AUD)\b)"
_CURR_SUFFIX = (
    r"(?:\s*(?:de\s+)?"
    r"(?:USD|BRL|EUR|GBP|CAD|AUD|US\$|R\$|dollars?|d[oó]lar(?:es)?|reais|real|euros?|pounds?|libras?)\b)"
)
_SCALE_PART = (
    r"(?:\s*(?:k|m|b|mil|thousands?|millions?|milh(?:[oõ]es|[aã]o)|billions?|bilh(?:[oõ]es|[aã]o))\b)"
)
_NUM_CORE = r"\d+(?:[.,]\d+)*"

# 1. Funding rounds (exact categorical tokens)
_FUNDING_RE = re.compile(
    r"\b("
    r"pre[\s-]?seed|pr[eé][\s-]?seed|"
    r"series\s+[a-h]|s[eé]ries?\s+[a-h]|"
    r"seed(?:\s+(?:round|stage|funding))?|"
    r"rodada\s+(?:seed|semente)|"
    r"ipo|"
    r"bootstrapped|autofinanciada|"
    r"angel\s+round|investimento\s+anjo"
    r")\b",
    re.IGNORECASE,
)

# 2. Multipliers ("3x", "2.5x", "doubled", "dobrou", "tripled", "triplicou")
_MULTIPLIER_RE = re.compile(
    r"\b(?:(\d+(?:[.,]\d+)?)\s*x|(doubled|dobrou|duplicou)|(tripled|triplicou)|(quadrupled|quadruplicou))\b",
    re.IGNORECASE,
)

# 3. Dates (ISO YYYY-MM-DD / YYYY-MM, MM/YYYY, Month DD YYYY, DD de Month de YYYY, Month YYYY)
_DATE_ISO_RE = re.compile(r"\b((?:19|20)\d{2})-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?\b")
_DATE_MMYYYY_RE = re.compile(r"\b(0?[1-9]|1[0-2])/((?:19|20)\d{2})\b")
_DATE_MONTH_EN_RE = re.compile(
    rf"\b({_MONTH_PATTERN})\.?\s+(?:(\d{{1,2}})(?:st|nd|rd|th)?,?\s+)?((?:19|20)\d{{2}})\b",
    re.IGNORECASE,
)
_DATE_MONTH_PT_RE = re.compile(
    rf"\b(?:(\d{{1,2}})\s+de\s+)?({_MONTH_PATTERN})\.?(?:\s+de)?\s+((?:19|20)\d{{2}})\b",
    re.IGNORECASE,
)

# 4. Ranges ("between 50 and 100", "entre 50 e 100", "de 50 a 100", "50-100", "$100k-$150k")
_RANGE_VAL = (
    rf"(?:(?P<c1>{_CURR_PREFIX})\s*)?(?P<n1>{_NUM_CORE})(?P<s1>{_SCALE_PART})?(?P<p1>%)?"
)
_RANGE_VAL2 = (
    rf"(?:(?P<c2>{_CURR_PREFIX})\s*)?(?P<n2>{_NUM_CORE})(?P<s2>{_SCALE_PART})?(?P<p2>%)?(?P<cs>{_CURR_SUFFIX})?"
)
_RANGE_RE = re.compile(
    rf"(?:\b(?:between|entre|de)\s+)?{_RANGE_VAL}\s*(?:[-–—]|\b(?:to|and|a|e)\b)\s*{_RANGE_VAL2}",
    re.IGNORECASE,
)

# 5. Money ("$20M", "R$ 20 milhões", "20 million USD", "US$ 20 milhões de dólares")
_MONEY_PREFIX_RE = re.compile(
    rf"(?P<cp>{_CURR_PREFIX})\s*(?P<n>{_NUM_CORE})(?P<s>{_SCALE_PART})?(?P<cs>{_CURR_SUFFIX})?",
    re.IGNORECASE,
)
_MONEY_SUFFIX_RE = re.compile(
    rf"\b(?P<n>{_NUM_CORE})(?P<s>{_SCALE_PART})?(?P<cs>{_CURR_SUFFIX})",
    re.IGNORECASE,
)

# 6. Percentages ("15%", "3,5%")
_PERCENT_RE = re.compile(rf"\b(?P<n>{_NUM_CORE})\s*%")

# 7. Standalone years ("founded in 2021", "em 2021", "since 2019") vs general numbers
_YEAR_CONTEXT_BEFORE_RE = re.compile(
    r"\b(?:in|em|since|desde|founded|fundada|launched|lancada|from|de|until|ate|by|q[1-4]|©)\s*$",
    re.IGNORECASE,
)
_NON_YEAR_AFTER_RE = re.compile(
    r"^\s*(?:k|m|b|%|x|employees?|funcion[aá]rios?|pessoas?|people|users?|usu[aá]rios?|clientes?|customers?|engineers?|devs?)\b",
    re.IGNORECASE,
)

# 8. General numbers with optional scale ("500", "1,000", "1.000", "2.5k", "1 mil")
_GENERAL_NUM_RE = re.compile(
    rf"\b(?P<n>{_NUM_CORE})(?P<s>{_SCALE_PART})?",
    re.IGNORECASE,
)


def _canonicalize_funding(raw: str) -> str:
    clean = _strip_accents(raw).lower().strip()
    if "pre" in clean and "seed" in clean:
        return "PRE_SEED"
    if "seed" in clean or "semente" in clean:
        return "SEED"
    m = re.search(r"series?\s+([a-h])", clean)
    if m:
        return f"SERIES_{m.group(1).upper()}"
    if "ipo" in clean:
        return "IPO"
    if "bootstrapped" in clean or "autofinanciada" in clean:
        return "BOOTSTRAPPED"
    if "angel" in clean or "anjo" in clean:
        return "ANGEL"
    return clean.upper()


def extract_fact_tokens(text: str) -> ExtractedFactsTokens:
    """Extract normalized numeric, money, range, date, funding, and multiplier tokens from text."""
    tokens = ExtractedFactsTokens()
    if not text or not text.strip():
        return tokens

    # Pre-pass: convert spelled-out numbers ("two hundred", "duzentos", "vinte milhões") to digits
    prepared = _replace_spelled_out_numbers(text)
    stripped_for_match = _strip_accents(prepared)
    mask = [False] * len(stripped_for_match)

    # 1. Funding rounds (don't mask digits since funding rounds have letters only)
    for m in _FUNDING_RE.finditer(stripped_for_match):
        tokens.funding_rounds.append(
            FundingRoundToken(round_name=_canonicalize_funding(m.group(0)), raw=m.group(0))
        )

    # 2. Multipliers ("3x", "doubled", "dobrou", "tripled", "triplicou")
    for m in _MULTIPLIER_RE.finditer(stripped_for_match):
        if m.group(1):
            if _consume_span(mask, m.start(), m.end()):
                tokens.multipliers.append(
                    MultiplierToken(factor=parse_localized_number(m.group(1)), raw=m.group(0))
                )
        elif m.group(2):
            tokens.multipliers.append(MultiplierToken(factor=2.0, raw=m.group(0)))
        elif m.group(3):
            tokens.multipliers.append(MultiplierToken(factor=3.0, raw=m.group(0)))
        elif m.group(4):
            tokens.multipliers.append(MultiplierToken(factor=4.0, raw=m.group(0)))

    # 3. Dates (consume before ranges/numbers so "2021-03" isn't misread as range 2021..3)
    for m in _DATE_ISO_RE.finditer(stripped_for_match):
        if _consume_span(mask, m.start(), m.end()):
            tokens.dates.append(
                DateToken(
                    year=int(m.group(1)),
                    month=int(m.group(2)),
                    day=int(m.group(3)) if m.group(3) else None,
                    raw=m.group(0),
                )
            )

    for m in _DATE_MMYYYY_RE.finditer(stripped_for_match):
        if _consume_span(mask, m.start(), m.end()):
            tokens.dates.append(
                DateToken(year=int(m.group(2)), month=int(m.group(1)), raw=m.group(0))
            )

    for m in _DATE_MONTH_PT_RE.finditer(stripped_for_match):
        if _consume_span(mask, m.start(), m.end()):
            month_num = _MONTHS[_strip_accents(m.group(2)).lower()]
            tokens.dates.append(
                DateToken(
                    year=int(m.group(3)),
                    month=month_num,
                    day=int(m.group(1)) if m.group(1) else None,
                    raw=m.group(0),
                )
            )

    for m in _DATE_MONTH_EN_RE.finditer(stripped_for_match):
        if _consume_span(mask, m.start(), m.end()):
            month_num = _MONTHS[_strip_accents(m.group(1)).lower()]
            tokens.dates.append(
                DateToken(
                    year=int(m.group(3)),
                    month=month_num,
                    day=int(m.group(2)) if m.group(2) else None,
                    raw=m.group(0),
                )
            )

    # 4. Numeric Ranges ("50-100", "between 50 and 100", "de 50 a 100", "$100k-$150k")
    for m in _RANGE_RE.finditer(stripped_for_match):
        # Guard: if separator is "and"/"e" without "between"/"entre" prefix, skip
        # (e.g. "2021 and 50 employees" is NOT a range!)
        raw_match = m.group(0)
        low_raw = raw_match.lower()
        has_between = bool(re.match(r"^(?:between|entre|de)\b", low_raw))
        is_conjunction_sep = bool(re.search(r"\b(?:and|e)\b", low_raw)) and not bool(
            re.search(r"[-–—]|\b(?:to|a)\b", low_raw)
        )
        if is_conjunction_sep and not has_between:
            continue

        # Guard: skip date-like year ranges where both are 1900-2099 only if needed?
        # Keeping year ranges (2020-2024) as RangeToken(2020, 2024) is actually accurate!
        v1 = _apply_scale(parse_localized_number(m.group("n1")), m.group("s1"))
        v2 = _apply_scale(parse_localized_number(m.group("n2")), m.group("s2"))
        if v1 >= v2:
            continue

        c1 = _normalize_currency(m.group("c1"), None)
        c2 = _normalize_currency(m.group("c2"), m.group("cs"))
        if c1 and c2 and c1 != c2:
            continue
        currency = c1 or c2
        is_pct = bool(m.group("p1") or m.group("p2"))

        if _consume_span(mask, m.start(), m.end()):
            tokens.ranges.append(
                RangeToken(low=v1, high=v2, currency=currency, is_percent=is_pct, raw=raw_match)
            )

    # 5. Money (prefix first, then suffix)
    for m in _MONEY_PREFIX_RE.finditer(stripped_for_match):
        if any(mask[m.start() : m.end()]):
            continue
        curr = _normalize_currency(m.group("cp"), m.group("cs"))
        if not curr:
            continue
        if _consume_span(mask, m.start(), m.end()):
            val = _apply_scale(parse_localized_number(m.group("n")), m.group("s"))
            tokens.money.append(MoneyToken(value=val, currency=curr, raw=m.group(0)))

    for m in _MONEY_SUFFIX_RE.finditer(stripped_for_match):
        if any(mask[m.start() : m.end()]):
            continue
        curr = _normalize_currency(None, m.group("cs"))
        if not curr:
            continue
        if _consume_span(mask, m.start(), m.end()):
            val = _apply_scale(parse_localized_number(m.group("n")), m.group("s"))
            tokens.money.append(MoneyToken(value=val, currency=curr, raw=m.group(0)))

    # 6. Percentages
    for m in _PERCENT_RE.finditer(stripped_for_match):
        if _consume_span(mask, m.start(), m.end()):
            tokens.percents.append(
                PercentToken(value=parse_localized_number(m.group("n")), raw=m.group(0))
            )

    # 7. General numbers and standalone years
    for m in _GENERAL_NUM_RE.finditer(stripped_for_match):
        if any(mask[m.start() : m.end()]):
            continue
        raw_num = m.group("n")
        scale = m.group("s")
        val = _apply_scale(parse_localized_number(raw_num), scale)

        # Check standalone year (e.g. "founded in 2021")
        is_four_digit_year = (
            scale is None
            and re.fullmatch(r"(?:19|20)\d{2}", raw_num) is not None
            and not _NON_YEAR_AFTER_RE.match(stripped_for_match[m.end() :])
        )
        before_ctx = stripped_for_match[max(0, m.start() - 20) : m.start()]
        if is_four_digit_year and _YEAR_CONTEXT_BEFORE_RE.search(before_ctx):
            if _consume_span(mask, m.start(), m.end()):
                tokens.dates.append(DateToken(year=int(raw_num), raw=raw_num))
            continue

        if _consume_span(mask, m.start(), m.end()):
            tokens.numbers.append(NumberToken(value=val, raw=m.group(0)))

    return tokens


def tokens_supported_by_source(
    claim_tokens: ExtractedFactsTokens,
    source_tokens: ExtractedFactsTokens,
) -> tuple[bool, list[str]]:
    """Verify every normalized numeric/date/range/currency/funding/multiplier token in claim."""
    mismatches: list[str] = []

    for r in claim_tokens.ranges:
        if not any(r.matches(sr) for sr in source_tokens.ranges):
            mismatches.append(f"range_mismatch:{r.raw}")

    for mon in claim_tokens.money:
        if not any(mon.matches(sm) for sm in source_tokens.money):
            mismatches.append(f"money_mismatch:{mon.currency}:{mon.value:g} ({mon.raw})")

    for pct in claim_tokens.percents:
        if not any(pct.matches(sp) for sp in source_tokens.percents):
            mismatches.append(f"percent_mismatch:{pct.value:g}% ({pct.raw})")

    for dt in claim_tokens.dates:
        # Exact date match OR standalone 4-digit year match against source numbers
        date_ok = any(dt.is_supported_by(sd) for sd in source_tokens.dates)
        if not date_ok and dt.month is None and dt.day is None:
            date_ok = any(
                math.isclose(float(dt.year), sn.value, rel_tol=1e-9, abs_tol=1e-9)
                for sn in source_tokens.numbers
            )
        if not date_ok:
            mismatches.append(f"date_mismatch:{dt.raw}")

    for fr in claim_tokens.funding_rounds:
        if not any(fr.round_name == sf.round_name for sf in source_tokens.funding_rounds):
            mismatches.append(f"funding_round_mismatch:{fr.round_name} ({fr.raw})")

    for mult in claim_tokens.multipliers:
        if not any(mult.matches(sm) for sm in source_tokens.multipliers):
            mismatches.append(f"multiplier_mismatch:{mult.factor:g}x ({mult.raw})")

    for num in claim_tokens.numbers:
        # Must match a standalone number (or a standalone year if claim lacked date context),
        # NEVER silently match an endpoint of a RangeToken (50-100 must NOT validate point 100!)
        num_ok = any(num.matches(sn) for sn in source_tokens.numbers)
        if not num_ok and num.value.is_integer() and 1900 <= int(num.value) <= 2099:
            num_ok = any(sd.year == int(num.value) for sd in source_tokens.dates)
        if not num_ok:
            mismatches.append(f"number_mismatch:{num.value:g} ({num.raw})")

    return (len(mismatches) == 0), mismatches
