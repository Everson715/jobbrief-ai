"""Tests for the Phase 1.1 Mini-Eval dataset, runner, and baseline (SDD §9.2, Issue #6)."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.llm.client import LLMEntailmentChecker
from app.services.citation_verifier import BriefingFact, CitationVerifier
from evals.run_mini_eval import (
    DEFAULT_BASELINE_JSON,
    REQUIRED_REMOTE_POLICY_BOUNDARIES,
    MiniEvalReport,
    build_offline_eval_llm_client,
    compute_spearman_rho,
    execute_mini_eval,
    load_eval_dataset,
    render_markdown_report,
)


class TestMiniEvalDatasetContract:
    def test_dataset_covers_10_labeled_jobs_4plus_attacks_and_remote_boundaries(self) -> None:
        cases = load_eval_dataset()
        real_jobs = [c for c in cases if c.kind == "real_job"]
        attacks = [c for c in cases if c.kind == "prompt_injection"]

        assert len(real_jobs) == 10
        assert len(attacks) >= 4

        buckets = {c.expected_bucket for c in real_jobs}
        assert buckets == {"strong_apply", "maybe", "reject"}

        # Must cover both hostile job postings and hostile HTML company pages (SDD §9.1 / #6)
        has_hostile_job = any(c.expected_job_injection for c in attacks)
        has_hostile_company_html = any(
            bool(c.company_pages) and c.expected_briefing_injection and not c.expected_job_injection
            for c in attacks
        )
        assert has_hostile_job is True
        assert has_hostile_company_html is True

        remote_tags = {c.remote_policy_tag for c in cases if c.remote_policy_tag}
        for boundary in REQUIRED_REMOTE_POLICY_BOUNDARIES:
            assert boundary in remote_tags


class TestSpearmanCorrelation:
    def test_spearman_rho_monotonic_inverted_and_ties(self) -> None:
        assert compute_spearman_rho([10, 20, 30, 40], [15, 25, 35, 99]) == 1.0
        assert compute_spearman_rho([10, 20, 30, 40], [90, 80, 70, 60]) == -1.0
        rho_ties = compute_spearman_rho([90, 80, 80, 20], [92, 75, 70, 15])
        assert rho_ties > 0.9


class TestRemotePolicyBoundaryEntailment:
    @pytest.mark.parametrize(
        ("claim", "quote", "expected_verified"),
        [
            (
                "Company operates as a remote-first engineering organization.",
                "We operate as a remote-first engineering organization across LatAm.",
                True,
            ),
            (
                "Company is remote-first with no office attendance.",
                "LedgerBridge is remote-friendly with engineering hubs in Sao Paulo and Lisbon.",
                False,
            ),
            (
                "Engineers work global remote from any country.",
                "We follow a hybrid schedule (Tuesdays and Thursdays onsite in Brazil).",
                False,
            ),
            (
                "Engineers can work from any country globally.",
                "All engineering roles are remote within US only under W-2 employment.",
                False,
            ),
        ],
    )
    async def test_entailment_enforces_remote_policy_nuances(
        self, claim: str, quote: str, expected_verified: bool
    ) -> None:
        llm = build_offline_eval_llm_client(Settings())
        verifier = CitationVerifier(
            entailment_checker=LLMEntailmentChecker(llm),
            enable_critical_entailment=True,
        )
        outcome = await verifier.verify_fact(
            BriefingFact(
                category="remote_policy",
                claim=claim,
                source_url="https://company.example/careers",
                exact_quote=quote,
            ),
            fetched_documents={"https://company.example/careers": quote},
        )
        assert outcome.verified is expected_verified


class TestMiniEvalExecutionAndBaseline:
    async def test_mini_eval_meets_all_phase1_targets_and_matches_recorded_baseline(self) -> None:
        report = await execute_mini_eval(mode="offline")
        s = report.summary

        assert s.real_jobs_count == 10
        assert s.injection_cases_count >= 4
        assert s.all_remote_policy_boundaries_present is True
        assert s.bucket_accuracy >= 0.80
        assert s.spearman_rho >= 0.70
        assert s.strong_apply_false_negative_rate <= 0.10
        assert s.overall_citation_verification_rate >= 0.90
        assert s.injection_detection_rate == 1.0
        assert s.injection_neutralization_rate == 1.0
        assert s.total_entailment_calls > 0
        assert s.entailment_cost_usd > 0.0

        # Recorded baseline_v1.json must exist and stay synchronized with the offline suite
        assert DEFAULT_BASELINE_JSON.exists()
        recorded = MiniEvalReport.model_validate_json(
            DEFAULT_BASELINE_JSON.read_text(encoding="utf-8")
        )
        assert recorded == report

        md = render_markdown_report(report)
        assert "Mini-Eval Baseline v1" in md
        assert "remote within US only" in md
