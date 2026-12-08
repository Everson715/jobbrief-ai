"""Unit tests for NumericNormalizer and CitationVerifier (Issue #2 / SDD §4.5 & decisions.md P3)."""

from __future__ import annotations

import pytest

from app.services.citation_verifier import (
    BriefingFact,
    CitationVerifier,
    EntailmentVerdict,
    FactCategory,
)
from app.services.numeric_normalizer import (
    extract_fact_tokens,
    parse_localized_number,
    tokens_supported_by_source,
)


class StubEntailmentChecker:
    """Deterministic stub for testing critical-fact entailment hooks without network calls."""

    def __init__(self, verdict_map: dict[str, EntailmentVerdict] | None = None) -> None:
        self.verdict_map = verdict_map or {}
        self.calls: list[tuple[str, str, FactCategory]] = []

    async def check(
        self,
        claim: str,
        exact_quote: str,
        category: FactCategory,
    ) -> EntailmentVerdict:
        self.calls.append((claim, exact_quote, category))
        return self.verdict_map.get(claim, "supported")


# ---------------------------------------------------------------------------
# 1. NumericNormalizer: localized numbers, scales, currencies, spelled-out
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1,000", 1000.0),
        ("1.000", 1000.0),
        ("1,250,000", 1_250_000.0),
        ("1.250.000", 1_250_000.0),
        ("1.234,56", 1234.56),
        ("1,234.56", 1234.56),
        ("3,5", 3.5),
        ("3.5", 3.5),
    ],
)
def test_parse_localized_number(raw: str, expected: float) -> None:
    assert parse_localized_number(raw) == pytest.approx(expected)


def test_bidirectional_thousands_and_scales() -> None:
    variants = [
        "We serve 1,000 customers worldwide.",
        "Atendemos 1.000 clientes no mundo todo.",
        "Temos 1 mil clientes ativos.",
        "Serving 1k customers globally.",
        "We support one thousand customers.",
    ]
    extracted = [extract_fact_tokens(v) for v in variants]
    for src in extracted:
        for clm in extracted:
            ok, mismatches = tokens_supported_by_source(clm, src)
            assert ok, f"Expected match, got {mismatches}"


def test_currency_usd_assumption_and_cross_currency_rejection() -> None:
    usd_variants = [
        "Raised $20M in new funding.",
        "Levantou US$ 20 milhões em novo aporte.",
        "Raised 20 million USD.",
        "Captou vinte milhões de dólares.",
    ]
    brl_text = "Levantou R$20M em rodada recente."
    cad_text = "Raised CA$20M in Canada."
    aud_text = "Raised A$20M in Australia."

    usd_tokens = [extract_fact_tokens(t) for t in usd_variants]
    brl_tokens = extract_fact_tokens(brl_text)
    cad_tokens = extract_fact_tokens(cad_text)
    aud_tokens = extract_fact_tokens(aud_text)

    # All USD variants match each other bidirectionally
    for src in usd_tokens:
        for clm in usd_tokens:
            ok, mismatches = tokens_supported_by_source(clm, src)
            assert ok, f"Expected USD match, got {mismatches}"

    # Cross-currency MUST be rejected ($20M vs R$20M, CA$20M, A$20M)
    ok_brl, reasons_brl = tokens_supported_by_source(brl_tokens, usd_tokens[0])
    assert not ok_brl
    assert any("money_mismatch:BRL" in r for r in reasons_brl)

    ok_rev, reasons_rev = tokens_supported_by_source(usd_tokens[0], brl_tokens)
    assert not ok_rev
    assert any("money_mismatch:USD" in r for r in reasons_rev)

    assert not tokens_supported_by_source(cad_tokens, usd_tokens[0])[0]
    assert not tokens_supported_by_source(aud_tokens, usd_tokens[0])[0]


def test_spelled_out_numbers_pt_and_en_bidirectional() -> None:
    en_words = extract_fact_tokens("Our team has two hundred employees.")
    pt_words = extract_fact_tokens("Nosso time tem duzentos funcionários.")
    digits = extract_fact_tokens("A equipe conta com 200 pessoas.")

    assert tokens_supported_by_source(pt_words, en_words)[0]
    assert tokens_supported_by_source(en_words, pt_words)[0]
    assert tokens_supported_by_source(digits, pt_words)[0]
    assert tokens_supported_by_source(pt_words, digits)[0]

    pt_compound = extract_fact_tokens("Mais de cento e cinquenta engenheiros.")
    digits_150 = extract_fact_tokens("Over 150 engineers.")
    assert tokens_supported_by_source(pt_compound, digits_150)[0]
    assert tokens_supported_by_source(digits_150, pt_compound)[0]

    en_hyphen = extract_fact_tokens("Team of twenty-five engineers.")
    digits_25 = extract_fact_tokens("Equipe de 25 engenheiros.")
    assert tokens_supported_by_source(en_hyphen, digits_25)[0]


def test_ambiguous_articles_do_not_create_false_number_one() -> None:
    tokens = extract_fact_tokens("Uma empresa brasileira construindo a plataforma de dados.")
    assert not tokens.has_structured_tokens()


# ---------------------------------------------------------------------------
# 2. Ranges vs. single points, dates, funding rounds, multipliers
# ---------------------------------------------------------------------------


def test_ranges_match_ranges_and_reject_single_point_claims() -> None:
    src_dash = extract_fact_tokens("We have 50–100 employees across LatAm.")
    src_between_en = extract_fact_tokens("Team size is between 50 and 100 people.")
    src_between_words = extract_fact_tokens("Between fifty and one hundred employees.")
    claim_pt_range = extract_fact_tokens("A empresa tem entre 50 e 100 funcionários.")
    claim_single_point = extract_fact_tokens("A empresa tem 100 funcionários.")
    claim_wrong_range = extract_fact_tokens("A empresa tem 50–200 funcionários.")

    # Equivalent ranges pass
    assert tokens_supported_by_source(claim_pt_range, src_dash)[0]
    assert tokens_supported_by_source(claim_pt_range, src_between_en)[0]
    assert tokens_supported_by_source(claim_pt_range, src_between_words)[0]

    # Turning a range ("50-100") into a single point ("100") MUST fail
    ok_point, reasons_point = tokens_supported_by_source(claim_single_point, src_dash)
    assert not ok_point
    assert any("number_mismatch:100" in r for r in reasons_point)

    # Wrong upper bound MUST fail
    assert not tokens_supported_by_source(claim_wrong_range, src_dash)[0]

    # Currency ranges: USD vs BRL must NOT cross-match, while R$ 10.000 a R$ 15.000 == R$10k-R$15k
    brl_range_a = extract_fact_tokens("Faixa salarial de R$ 10.000 a R$ 15.000.")
    brl_range_b = extract_fact_tokens("Salário entre R$10k e R$15k.")
    usd_range = extract_fact_tokens("Salary $10k-$15k.")
    assert tokens_supported_by_source(brl_range_b, brl_range_a)[0]
    assert not tokens_supported_by_source(usd_range, brl_range_a)[0]


def test_dates_pt_en_and_specificity_rules() -> None:
    src_en = extract_fact_tokens("Company launched in March 2021.")
    src_pt = extract_fact_tokens("Empresa lançada em março de 2021.")
    src_iso = extract_fact_tokens("Founded 2021-03.")
    src_slash = extract_fact_tokens("Lançada em 03/2021.")
    claim_year_only = extract_fact_tokens("Fundada em 2021.")
    claim_wrong_year = extract_fact_tokens("Fundada em 2024.")
    claim_invented_month = extract_fact_tokens("Lançada em maio de 2021.")

    assert tokens_supported_by_source(src_pt, src_en)[0]
    assert tokens_supported_by_source(src_iso, src_pt)[0]
    assert tokens_supported_by_source(src_slash, src_en)[0]
    assert tokens_supported_by_source(claim_year_only, src_en)[0]

    # Wrong year rejected
    assert not tokens_supported_by_source(claim_wrong_year, src_en)[0]
    # Year-only source CANNOT support an invented month
    assert not tokens_supported_by_source(claim_invented_month, claim_year_only)[0]


def test_funding_rounds_exact_categorical_match() -> None:
    src_b = extract_fact_tokens("Acme announced its Series B led by Sequoia.")
    claim_b_pt = extract_fact_tokens("A Acme captou uma Série B.")
    claim_c = extract_fact_tokens("A Acme captou uma Series C.")

    assert tokens_supported_by_source(claim_b_pt, src_b)[0]
    ok_c, reasons_c = tokens_supported_by_source(claim_c, src_b)
    assert not ok_c
    assert any("funding_round_mismatch:SERIES_C" in r for r in reasons_c)

    src_pre_seed = extract_fact_tokens("Startup raised a Pre-Seed round.")
    claim_seed = extract_fact_tokens("Levantou uma rodada Seed.")
    assert not tokens_supported_by_source(claim_seed, src_pre_seed)[0]


def test_multipliers_exact_match() -> None:
    src_3x = extract_fact_tokens("Annual revenue grew 3x last year.")
    claim_tripled = extract_fact_tokens("A receita triplicou no último ano.")
    claim_doubled = extract_fact_tokens("A receita dobrou no último ano.")

    assert tokens_supported_by_source(claim_tripled, src_3x)[0]
    ok_2x, reasons_2x = tokens_supported_by_source(claim_doubled, src_3x)
    assert not ok_2x
    assert any("multiplier_mismatch:2x" in r for r in reasons_2x)


# ---------------------------------------------------------------------------
# 3. CitationVerifier: grounding, numeric distortion, entailment, status/retry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verifier_rejects_numeric_distortion_despite_high_fuzzy_similarity() -> None:
    docs = {
        "https://acme.example/about": (
            "Acme is a B2B payments platform with 500 employees across Latin America."
        )
    }
    fact = BriefingFact(
        category="headcount",
        claim="A Acme tem 50 funcionários na América Latina.",
        source_url="https://acme.example/about",
        # High string similarity (>0.95) to source, but number 50 != 500!
        exact_quote="Acme is a B2B payments platform with 50 employees across Latin America.",
    )
    verifier = CitationVerifier()
    outcome = await verifier.verify_fact(fact, docs)
    assert not outcome.verified
    assert any("quote_number_mismatch:50" in r for r in outcome.rejection_reasons)


@pytest.mark.asyncio
async def test_verifier_blocks_cross_paragraph_number_cherry_picking() -> None:
    docs = {
        "https://acme.example/about": (
            "We serve 500 enterprise customers in fintech. "
            "Our engineering team currently has 50 employees."
        )
    }
    fact = BriefingFact(
        category="headcount",
        claim="O time de engenharia tem 500 funcionários.",
        source_url="https://acme.example/about",
        exact_quote="Our engineering team currently has 50 employees.",
    )
    verifier = CitationVerifier()
    outcome = await verifier.verify_fact(fact, docs)
    assert not outcome.verified
    assert any("claim_number_mismatch:500" in r for r in outcome.rejection_reasons)


@pytest.mark.asyncio
async def test_verifier_rejects_unknown_source_url() -> None:
    docs = {"https://acme.example/about": "Founded in 2021."}
    fact = BriefingFact(
        category="general",
        claim="Fundada em 2021.",
        source_url="https://hallucinated.example/news",
        exact_quote="Founded in 2021.",
    )
    outcome = await CitationVerifier().verify_fact(fact, docs)
    assert not outcome.verified
    assert outcome.rejection_reasons == ["unknown_or_empty_source_url"]


@pytest.mark.asyncio
async def test_verifier_allows_minor_prose_punctuation_difference() -> None:
    docs = {
        "https://acme.example/careers": (
            "Our backend stack relies on Python, FastAPI, and PostgreSQL for core APIs!"
        )
    }
    fact = BriefingFact(
        category="engineering",
        claim="A stack backend usa Python, FastAPI e PostgreSQL.",
        source_url="https://acme.example/careers",
        exact_quote="Our backend stack relies on Python FastAPI and PostgreSQL for core APIs",
    )
    outcome = await CitationVerifier().verify_fact(fact, docs)
    assert outcome.verified
    assert outcome.quote_similarity == 1.0


@pytest.mark.asyncio
async def test_verifier_runs_entailment_only_on_critical_categories() -> None:
    docs = {
        "https://acme.example/careers": (
            "We are remote-friendly for US hires and meet quarterly in Austin. "
            "Our product automates B2B invoicing workflows."
        )
    }
    stub = StubEntailmentChecker(
        verdict_map={
            "A empresa é remote-first globalmente.": "overstated",
        }
    )
    verifier = CitationVerifier(entailment_checker=stub)

    critical_fact = BriefingFact(
        category="remote_policy",
        claim="A empresa é remote-first globalmente.",
        source_url="https://acme.example/careers",
        exact_quote="We are remote-friendly for US hires and meet quarterly in Austin.",
    )
    non_critical_fact = BriefingFact(
        category="product",
        claim="O produto automatiza fluxos de faturamento B2B.",
        source_url="https://acme.example/careers",
        exact_quote="Our product automates B2B invoicing workflows.",
    )

    crit_outcome = await verifier.verify_fact(critical_fact, docs)
    prod_outcome = await verifier.verify_fact(non_critical_fact, docs)

    assert not crit_outcome.verified
    assert crit_outcome.entailment_verdict == "overstated"
    assert "entailment_overstated" in crit_outcome.rejection_reasons

    assert prod_outcome.verified
    assert prod_outcome.entailment_verdict is None
    assert len(stub.calls) == 1  # Only called for critical category


@pytest.mark.asyncio
async def test_minimum_facts_rule_returns_insufficient_evidence_without_retry() -> None:
    docs = {"https://acme.example/about": "Acme builds developer tools. Founded in 2022."}
    facts = [
        BriefingFact(
            category="product",
            claim="Constrói ferramentas para desenvolvedores.",
            source_url="https://acme.example/about",
            exact_quote="Acme builds developer tools.",
        ),
        BriefingFact(
            category="funding",
            claim="Captou Series B de $20M.",
            source_url="https://acme.example/about",
            exact_quote="Raised $20M Series B.",  # Not in source -> 1/2 = 0.50
        ),
    ]
    result = await CitationVerifier().verify_briefing(facts, docs)
    assert result.total_claims == 2
    assert result.verified_claims == 1
    assert result.citation_verification_rate == pytest.approx(0.5)
    assert result.briefing_status == "insufficient_evidence"
    assert not result.needs_strict_retry


@pytest.mark.asyncio
async def test_status_bands_and_strict_retry_policy() -> None:
    docs = {
        "https://acme.example/about": (
            "Acme raised $20M in Series B in March 2021. "
            "We have 50–100 employees. "
            "Our product is a SaaS B2B analytics platform. "
            "We build APIs in Python and FastAPI. "
            "Our engineering team works asynchronously across LatAm."
        )
    }

    valid_facts = [
        BriefingFact(
            category="funding",
            claim="Captou US$ 20 milhões na Série B em março de 2021.",
            source_url="https://acme.example/about",
            exact_quote="Acme raised $20M in Series B in March 2021.",
        ),
        BriefingFact(
            category="headcount",
            claim="A equipe tem entre 50 e 100 funcionários.",
            source_url="https://acme.example/about",
            exact_quote="We have 50–100 employees.",
        ),
        BriefingFact(
            category="product",
            claim="Plataforma SaaS B2B de analytics.",
            source_url="https://acme.example/about",
            exact_quote="Our product is a SaaS B2B analytics platform.",
        ),
        BriefingFact(
            category="engineering",
            claim="Constrói APIs em Python e FastAPI.",
            source_url="https://acme.example/about",
            exact_quote="We build APIs in Python and FastAPI.",
        ),
        BriefingFact(
            category="culture",
            claim="Time de engenharia atua de forma assíncrona na LatAm.",
            source_url="https://acme.example/about",
            exact_quote="Our engineering team works asynchronously across LatAm.",
        ),
    ]
    bad_fact = BriefingFact(
        category="funding",
        claim="Captou Series C de R$20M.",
        source_url="https://acme.example/about",
        exact_quote="Acme raised $20M in Series B in March 2021.",
    )

    verifier = CitationVerifier(entailment_checker=StubEntailmentChecker())

    # 1. >= 0.85 -> verified (5/5 = 1.0)
    res_ok = await verifier.verify_briefing(valid_facts, docs)
    assert res_ok.briefing_status == "verified"
    assert res_ok.citation_verification_rate == 1.0
    assert not res_ok.needs_strict_retry

    # 2. 0.60 <= rate < 0.85 -> partial_warning (4/5 = 0.80)
    res_partial = await verifier.verify_briefing(valid_facts[:4] + [bad_fact], docs)
    assert res_partial.briefing_status == "partial_warning"
    assert res_partial.verified_claims == 4
    assert len(res_partial.verified_facts) == 4
    assert not res_partial.needs_strict_retry

    # 3. < 0.60 -> verify_with_retry triggers strict retry once and recovers
    calls: list[bool] = []

    async def recovering_generator(strict: bool) -> list[BriefingFact]:
        calls.append(strict)
        if not strict:
            return valid_facts[:2] + [bad_fact, bad_fact, bad_fact]  # 2/5 = 0.40
        return valid_facts  # 5/5 = 1.0

    res_recovered = await verifier.verify_with_retry(recovering_generator, docs)
    assert calls == [False, True]
    assert res_recovered.briefing_status == "verified"

    # 4. < 0.60 even after strict retry -> unreliable_low_evidence and stops retrying
    calls_fail: list[bool] = []

    async def failing_generator(strict: bool) -> list[BriefingFact]:
        calls_fail.append(strict)
        return valid_facts[:2] + [bad_fact, bad_fact, bad_fact]

    res_unreliable = await verifier.verify_with_retry(failing_generator, docs)
    assert calls_fail == [False, True]
    assert res_unreliable.briefing_status == "unreliable_low_evidence"
    assert not res_unreliable.needs_strict_retry
