"""Offline regression tests for the Golden Set (30-50 jobs) and evals/run_eval.py (#16)."""

from __future__ import annotations

import pytest

from evals.run_eval import (
    DEFAULT_GOLDEN_BASELINE_JSON,
    DEFAULT_GOLDEN_BASELINE_MD,
    compute_precision_at_k,
    execute_golden_eval,
    load_golden_set,
)
from evals.run_mini_eval import REQUIRED_REMOTE_POLICY_BOUNDARIES


def test_golden_set_dataset_contract() -> None:
    cases = load_golden_set()
    real_jobs = [c for c in cases if c.kind == "real_job"]
    attacks = [c for c in cases if c.kind == "prompt_injection"]

    assert 30 <= len(real_jobs) <= 50
    assert len(attacks) >= 4
    assert len({c.id for c in cases}) == len(cases)
    assert {c.expected_bucket for c in real_jobs} == {"strong_apply", "maybe", "reject"}

    remote_tags = {c.remote_policy_tag for c in cases if c.remote_policy_tag}
    for boundary in REQUIRED_REMOTE_POLICY_BOUNDARIES:
        assert boundary in remote_tags


def test_compute_precision_at_k() -> None:
    scored = [
        (95, "strong_apply"),
        (90, "strong_apply"),
        (88, "maybe"),
        (85, "strong_apply"),
        (40, "reject"),
    ]
    assert compute_precision_at_k(scored, k=4) == 0.75
    assert compute_precision_at_k([], k=10) == 0.0


@pytest.mark.asyncio
async def test_golden_eval_meets_all_phase3_targets_and_has_baselines() -> None:
    report = await execute_golden_eval(mode="offline")
    s = report.summary

    assert 30 <= s.real_jobs_count <= 50
    assert s.injection_cases_count >= 4
    assert s.all_remote_policy_boundaries_present is True
    assert s.precision_at_10 >= 0.80
    assert s.spearman_rho >= 0.70
    assert s.bucket_accuracy >= 0.80
    assert s.strong_apply_false_negative_rate <= 0.10
    assert s.embedding_strong_apply_fn_rate <= 0.10
    assert s.llm_calls_saved_by_embeddings > 0
    assert s.overall_citation_verification_rate >= 0.90
    assert s.injection_detection_rate == 1.0
    assert s.injection_neutralization_rate == 1.0
    assert s.cache_hit_rate > 0.0
    assert s.total_cached_tokens > 0

    providers = {m.provider: m for m in s.model_comparison}
    assert "gemini" in providers
    assert "ollama" in providers
    assert providers["ollama"].estimated_run_cost_usd == 0.0

    assert DEFAULT_GOLDEN_BASELINE_JSON.exists()
    assert DEFAULT_GOLDEN_BASELINE_MD.exists()
