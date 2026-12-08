"""Programmatic citation verification for Company Briefing facts (SDD v1.3 §4.5 & decisions.md P3).

Enforces deterministic grounding checks on LLM-generated briefing facts:
1. Source URL must belong to the fetched documents dictionary of the current session.
2. Exact quote must exist in the fetched document (normalized substring or fuzzy >= 0.90 prose).
3. All normalized numeric, money, range, date, funding-round, and multiplier tokens must match
   exactly (quote against source document, and claim against quote).
4. Critical factual categories (funding, headcount, revenue_model, remote_policy) run through
   an entailment checker by default when configured.
5. Global verdict follows minimum-facts and threshold policies:
   - total_claims < 4 -> "insufficient_evidence" (no retry triggered)
   - rate >= 0.85     -> "verified"
   - 0.60 <= rate < 0.85 -> "partial_warning"
   - rate < 0.60      -> trigger 1 strict retry; if still < 0.60 -> "unreliable_low_evidence"
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Awaitable, Callable
from difflib import SequenceMatcher
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from app.services.numeric_normalizer import (
    extract_fact_tokens,
    tokens_supported_by_source,
)

FactCategory = Literal[
    "funding",
    "headcount",
    "revenue_model",
    "remote_policy",
    "product",
    "engineering",
    "culture",
    "general",
]

CRITICAL_FACT_CATEGORIES: frozenset[str] = frozenset(
    {"funding", "headcount", "revenue_model", "remote_policy"}
)

EntailmentVerdict = Literal["supported", "unsupported", "overstated"]

BriefingStatus = Literal[
    "verified",
    "partial_warning",
    "insufficient_evidence",
    "unreliable_low_evidence",
]

MIN_CLAIMS_FOR_RATE = 4
VERIFIED_THRESHOLD = 0.85
PARTIAL_THRESHOLD = 0.60
FUZZY_PROSE_THRESHOLD = 0.90


class BriefingFact(BaseModel):
    category: FactCategory = "general"
    claim: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    exact_quote: str = Field(min_length=1)


class FactVerificationOutcome(BaseModel):
    fact: BriefingFact
    verified: bool
    quote_similarity: float = 0.0
    entailment_verdict: EntailmentVerdict | None = None
    rejection_reasons: list[str] = Field(default_factory=list)


class BriefingVerificationResult(BaseModel):
    briefing_status: BriefingStatus
    total_claims: int
    verified_claims: int
    citation_verification_rate: float
    needs_strict_retry: bool = False
    verified_facts: list[BriefingFact] = Field(default_factory=list)
    rejected_outcomes: list[FactVerificationOutcome] = Field(default_factory=list)
    outcomes: list[FactVerificationOutcome] = Field(default_factory=list)


class EntailmentChecker(Protocol):
    async def check(
        self,
        claim: str,
        exact_quote: str,
        category: FactCategory,
    ) -> EntailmentVerdict:
        """Evaluate whether exact_quote directly supports claim without overstatement."""
        ...


def _normalize_prose(text: str) -> str:
    """Lowercase, strip accents, collapse punctuation/whitespace for prose comparison."""
    no_accents = "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )
    lowered = no_accents.lower()
    # Keep alphanumeric and spaces only for punctuation-insensitive prose matching
    cleaned = re.sub(r"[^a-z0-9\s]", " ", lowered)
    return re.sub(r"\s+", " ", cleaned).strip()


def compute_quote_similarity(exact_quote: str, source_text: str) -> float:
    """Compute best normalized substring similarity of exact_quote inside source_text."""
    norm_quote = _normalize_prose(exact_quote)
    norm_source = _normalize_prose(source_text)

    if not norm_quote or not norm_source:
        return 0.0

    if norm_quote in norm_source:
        return 1.0

    q_words = norm_quote.split()
    s_words = norm_source.split()
    q_len = len(q_words)
    s_len = len(s_words)

    if q_len == 0 or s_len == 0:
        return 0.0

    if s_len <= q_len:
        return SequenceMatcher(None, norm_quote, norm_source).ratio()

    # Sliding window over word spans around quote length (+/- 2 words)
    best_ratio = 0.0
    min_w = max(1, q_len - 2)
    max_w = min(s_len, q_len + 2)
    q_set = set(q_words)

    for start in range(0, s_len - min_w + 1):
        # Quick Jaccard pre-check to skip unrelated windows
        base_window = s_words[start : start + q_len]
        overlap = len(q_set.intersection(base_window))
        if overlap / len(q_set) < 0.65:
            continue

        for w_len in range(min_w, max_w + 1):
            if start + w_len > s_len:
                break
            candidate = " ".join(s_words[start : start + w_len])
            ratio = SequenceMatcher(None, norm_quote, candidate).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                if best_ratio >= 0.99:
                    return best_ratio

    return best_ratio


class CitationVerifier:
    """Deterministic citation verifier with optional/default critical-fact entailment."""

    def __init__(
        self,
        entailment_checker: EntailmentChecker | None = None,
        enable_critical_entailment: bool = True,
        min_claims_for_rate: int = MIN_CLAIMS_FOR_RATE,
        fuzzy_threshold: float = FUZZY_PROSE_THRESHOLD,
    ) -> None:
        self.entailment_checker = entailment_checker
        self.enable_critical_entailment = enable_critical_entailment
        self.min_claims_for_rate = min_claims_for_rate
        self.fuzzy_threshold = fuzzy_threshold

    async def verify_fact(
        self,
        fact: BriefingFact,
        fetched_documents: dict[str, str],
    ) -> FactVerificationOutcome:
        reasons: list[str] = []
        source_text = fetched_documents.get(fact.source_url)

        # 1. Source URL must have been fetched in this session
        if not source_text or not source_text.strip():
            return FactVerificationOutcome(
                fact=fact,
                verified=False,
                quote_similarity=0.0,
                rejection_reasons=["unknown_or_empty_source_url"],
            )

        # 2. Quote prose existence check
        similarity = compute_quote_similarity(fact.exact_quote, source_text)
        if similarity < self.fuzzy_threshold:
            reasons.append(f"quote_not_found_in_source (similarity={similarity:.2f})")

        # 3. Exact normalized numeric/money/range/date/funding/multiplier checks
        source_tokens = extract_fact_tokens(source_text)
        quote_tokens = extract_fact_tokens(fact.exact_quote)
        claim_tokens = extract_fact_tokens(fact.claim)

        quote_ok, quote_mismatches = tokens_supported_by_source(quote_tokens, source_tokens)
        if not quote_ok:
            reasons.extend(f"quote_{m}" for m in quote_mismatches)

        # Verify claim tokens against the cited quote itself so cross-paragraph numbers
        # or distorted ranges/currencies/funding rounds cannot slip through
        claim_ok, claim_mismatches = tokens_supported_by_source(claim_tokens, quote_tokens)
        if not claim_ok:
            reasons.extend(f"claim_{m}" for m in claim_mismatches)

        # 4. Critical-fact entailment check (default on when checker is provided)
        entailment_verdict: EntailmentVerdict | None = None
        if (
            not reasons
            and self.enable_critical_entailment
            and self.entailment_checker is not None
            and fact.category in CRITICAL_FACT_CATEGORIES
        ):
            entailment_verdict = await self.entailment_checker.check(
                claim=fact.claim,
                exact_quote=fact.exact_quote,
                category=fact.category,
            )
            if entailment_verdict != "supported":
                reasons.append(f"entailment_{entailment_verdict}")

        return FactVerificationOutcome(
            fact=fact,
            verified=len(reasons) == 0,
            quote_similarity=similarity,
            entailment_verdict=entailment_verdict,
            rejection_reasons=reasons,
        )

    async def verify_briefing(
        self,
        facts: list[BriefingFact],
        fetched_documents: dict[str, str],
        *,
        is_retry: bool = False,
    ) -> BriefingVerificationResult:
        outcomes: list[FactVerificationOutcome] = []
        for fact in facts:
            outcome = await self.verify_fact(fact, fetched_documents)
            outcomes.append(outcome)

        total = len(outcomes)
        verified_outcomes = [o for o in outcomes if o.verified]
        rejected_outcomes = [o for o in outcomes if not o.verified]
        verified_count = len(verified_outcomes)
        rate = (verified_count / total) if total > 0 else 0.0

        needs_strict_retry = False
        if total < self.min_claims_for_rate:
            status: BriefingStatus = "insufficient_evidence"
        elif rate >= VERIFIED_THRESHOLD:
            status = "verified"
        elif rate >= PARTIAL_THRESHOLD:
            status = "partial_warning"
        else:
            status = "unreliable_low_evidence"
            needs_strict_retry = not is_retry

        return BriefingVerificationResult(
            briefing_status=status,
            total_claims=total,
            verified_claims=verified_count,
            citation_verification_rate=round(rate, 4),
            needs_strict_retry=needs_strict_retry,
            verified_facts=[o.fact for o in verified_outcomes],
            rejected_outcomes=rejected_outcomes,
            outcomes=outcomes,
        )

    async def verify_with_retry(
        self,
        generate_facts: Callable[[bool], Awaitable[list[BriefingFact]]],
        fetched_documents: dict[str, str],
    ) -> BriefingVerificationResult:
        """Run briefing verification with 1 automatic strict-mode retry if rate < 60%."""
        initial_facts = await generate_facts(False)
        first_result = await self.verify_briefing(
            initial_facts, fetched_documents, is_retry=False
        )
        if not first_result.needs_strict_retry:
            return first_result

        strict_facts = await generate_facts(True)
        return await self.verify_briefing(strict_facts, fetched_documents, is_retry=True)
