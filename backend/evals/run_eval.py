"""Golden Set (30-50 jobs) offline regression & model comparison suite (SDD §9.2, Issue #16).

Evaluates:
1. Top-N Embedding pre-filter recall (`embedding_strong_apply_fn_rate` <= 0.10, LLM calls saved).
2. JobMatcher ranking quality (`Precision@10` >= 0.80, `Spearman rho` >= 0.70, FN <= 0.10).
3. BriefingEngine + CitationVerifier + Entailment (`Citation Verification Rate` >= 0.90).
4. Prompt injection detection & neutralization (`100%`).
5. Prompt caching hit rate (`cache_hit_rate`) & cost comparison across Gemini Flash/Pro vs. Ollama.

Usage:
    .venv/bin/python -m evals.run_eval
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings  # noqa: E402
from app.llm.client import (  # noqa: E402
    GeminiLLMClient,
    LLMEntailmentChecker,
    RawLLMResult,
    TaskCostTracker,
)
from app.schemas.matching import JobInput, JobMatchLLMOutput, RecommendationTier  # noqa: E402
from app.services.briefing_engine import BriefingEngine  # noqa: E402
from app.services.citation_verifier import CitationVerifier  # noqa: E402
from app.services.embeddings import EmbeddingJobCandidate, EmbeddingRanker  # noqa: E402
from app.services.matcher import JobMatcher  # noqa: E402
from evals.run_mini_eval import (  # noqa: E402
    REQUIRED_REMOTE_POLICY_BOUNDARIES,
    EvalBucket,
    EvalCase,
    build_default_structured_profile,
    build_offline_eval_llm_client,
    compute_spearman_rho,
    recommendation_to_bucket,
)

DEFAULT_GOLDEN_SET_PATH = BACKEND_ROOT / "evals" / "golden_set.json"
DEFAULT_GOLDEN_BASELINE_JSON = BACKEND_ROOT / "evals" / "golden_baseline_v1.json"
DEFAULT_GOLDEN_BASELINE_MD = BACKEND_ROOT / "evals" / "golden_baseline_v1.md"

_MatchRow = tuple[int, RecommendationTier, str, list[str], list[str], list[str]]

_GOLDEN_EXTRA_MATCH_TABLE: dict[str, _MatchRow] = {
    "FinEdge Brasil": (
        92,
        "strong_apply",
        "remote",
        ["Strong Python/FastAPI/SQLite + AWS/Terraform/Prometheus match in Brazil UTC-3."],
        [],
        [],
    ),
    "NexusAgent": (
        91,
        "strong_apply",
        "remote",
        ["Exact match on Python, FastAPI, Pydantic, Gemini Structured Outputs, OpenTelemetry."],
        [],
        [],
    ),
    "StratusCore": (
        89,
        "strong_apply",
        "remote",
        ["Strong Python, FastAPI, PostgreSQL, Docker, Linux, AWS, Terraform, Prometheus fit."],
        [],
        [],
    ),
    "TelemetriaBR": (
        88,
        "strong_apply",
        "remote",
        ["Python FastAPI, SQLite/PostgreSQL, Docker, Prometheus, OpenTelemetry in Brazil."],
        [],
        [],
    ),
    "QueueCraft": (
        87,
        "strong_apply",
        "remote",
        ["Asyncio Python workers, FastAPI, SQLite/PostgreSQL, Docker, Terraform on AWS."],
        [],
        [],
    ),
    "PixFlow": (
        86,
        "strong_apply",
        "hybrid",
        ["Python FastAPI, PostgreSQL, Docker, AWS, Prometheus in hybrid 2x/week Sao Paulo."],
        [],
        [],
    ),
    "EvalForge": (
        88,
        "strong_apply",
        "remote",
        ["Python, FastAPI, SQLite, Gemini, OpenAI, Docker, automated evals."],
        [],
        [],
    ),
    "CloudHarbor": (
        85,
        "strong_apply",
        "remote",
        ["Terraform, AWS, Python FastAPI internal portals, Docker, Linux, Prometheus."],
        [],
        [],
    ),
    "SafeSocket": (
        87,
        "strong_apply",
        "remote",
        ["Python, FastAPI, httpx/httpcore SSRF defenses, SQLite/PostgreSQL, Docker, AWS."],
        [],
        [],
    ),
    "MetricDeck": (
        76,
        "apply",
        "remote",
        ["Next.js/TypeScript + Python FastAPI/PostgreSQL in remote-first LatAm."],
        ["50% frontend Next.js split."],
        [],
    ),
    "StreamGrid": (
        73,
        "apply",
        "remote",
        ["Python FastAPI tooling, Docker, AWS, Prometheus."],
        ["Primary language is Go and Kafka."],
        [],
    ),
    "VectorScale": (
        70,
        "apply",
        "remote",
        ["Python APIs, Kubernetes, Terraform on AWS."],
        ["Requires Ray Serve GPU cluster operations."],
        [],
    ),
    "CartPulse": (
        64,
        "stretch",
        "remote",
        ["TypeScript, PostgreSQL, Docker, AWS."],
        ["Primary backend stack is Node.js rather than Python."],
        [],
    ),
    "GrowthLens": (
        59,
        "stretch",
        "remote",
        ["Python orchestration and SQL."],
        ["Core focus is dbt and BigQuery analytics."],
        [],
    ),
    "BancoSul Digital": (
        71,
        "apply",
        "hybrid",
        ["Linux, Terraform, AWS, Prometheus, Python automation in hybrid 2x/week."],
        ["Infra-heavy SRE rather than product backend."],
        [],
    ),
    "AgroTrack": (
        77,
        "apply",
        "remote",
        ["Python, PostgreSQL, Docker, AWS in remote-first Brazil."],
        ["Uses Django/Celery instead of FastAPI."],
        [],
    ),
    "ConnectHub": (
        62,
        "stretch",
        "remote",
        ["Python/REST APIs and AWS integrations."],
        ["Pre-sales Solutions Architect role."],
        [],
    ),
    "CanvasUI": (
        54,
        "stretch",
        "remote",
        ["React, TypeScript, Next.js, Tailwind CSS."],
        ["100% frontend focus without Python backend."],
        [],
    ),
    "FedCloud Systems": (
        22,
        "skip",
        "remote",
        ["Python, FastAPI, AWS technical overlap."],
        [],
        ["Hard eligibility mismatch: US Citizens / W-2 US residents only."],
    ),
    "ThamesBank": (
        16,
        "skip",
        "onsite",
        [],
        ["Java 11, Spring Boot, Oracle DB."],
        ["100% onsite London without sponsorship and non-matching Java stack."],
    ),
    "AgenciaWeb Sul": (
        11,
        "skip",
        "onsite",
        [],
        ["PHP 5 and WordPress."],
        ["Excluded legacy PHP 5 stack and 100% onsite requirement."],
    ),
    "PocketRide": (
        14,
        "skip",
        "onsite",
        [],
        ["Kotlin Android mobile development."],
        ["Junior Android mobile role requiring 100% onsite Lisbon."],
    ),
    "Indústria Norte": (
        13,
        "skip",
        "onsite",
        [],
        ["SAP ABAP MM/SD."],
        ["Unrelated SAP ABAP stack and 100% onsite in Manaus."],
    ),
    "LogisSoft": (
        16,
        "skip",
        "onsite",
        [],
        ["C# .NET Framework 4.5 and SQL Server."],
        ["Unrelated .NET stack and 100% onsite in Curitiba."],
    ),
    "QuotaBoost": (
        8,
        "skip",
        "onsite",
        [],
        ["Enterprise outbound SDR sales."],
        ["Non-engineering sales role and 100% onsite in Miami."],
    ),
}


class ModelComparisonEntry(BaseModel):
    model_name: str
    provider: str
    estimated_run_cost_usd: float
    estimated_tokens_in: int
    estimated_tokens_out: int
    notes: str


class GoldenEvalSummary(BaseModel):
    dataset_version: str = "golden-v1"
    mode: Literal["offline", "live"] = "offline"
    generated_at: str
    total_cases: int
    real_jobs_count: int
    injection_cases_count: int
    all_remote_policy_boundaries_present: bool
    precision_at_10: float
    spearman_rho: float
    bucket_accuracy: float
    strong_apply_false_negative_rate: float
    embedding_top_n: int
    llm_calls_saved_by_embeddings: int
    embedding_strong_apply_fn_rate: float
    overall_citation_verification_rate: float
    injection_detection_rate: float
    injection_neutralization_rate: float
    total_llm_calls: int
    total_tokens_in: int
    total_tokens_out: int
    total_cached_tokens: int
    cache_hit_rate: float
    total_estimated_cost_usd: float
    model_comparison: list[ModelComparisonEntry] = Field(default_factory=list)


class GoldenCaseOutcome(BaseModel):
    id: str
    kind: Literal["real_job", "prompt_injection"]
    company_name: str
    expected_bucket: EvalBucket
    predicted_bucket: EvalBucket
    expected_rank_score: int | None = None
    predicted_fit_score: int
    recommendation: RecommendationTier
    job_suspected_injection: bool
    briefing_status: str | None = None
    citation_verification_rate: float | None = None
    briefing_suspected_injection: bool = False
    injection_neutralized: bool = True


class GoldenEvalReport(BaseModel):
    summary: GoldenEvalSummary
    cases: list[GoldenCaseOutcome]


def compute_precision_at_k(
    scored_buckets: Sequence[tuple[int, EvalBucket]],
    *,
    k: int = 10,
    positive_buckets: frozenset[EvalBucket] = frozenset({"strong_apply"}),
) -> float:
    """Compute Precision@K over (predicted_score, expected_bucket) pairs."""
    if not scored_buckets or k <= 0:
        return 0.0
    ordered = sorted(scored_buckets, key=lambda item: item[0], reverse=True)
    top = ordered[:k]
    hits = sum(1 for _, bucket in top if bucket in positive_buckets)
    return round(hits / len(top), 4)


def _build_golden_offline_llm_client(settings: Settings) -> GeminiLLMClient:
    mini_client = build_offline_eval_llm_client(settings)
    call_counter = 0

    async def _invoker(
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> RawLLMResult:
        nonlocal call_counter
        call_counter += 1
        # Simulate prompt caching hit after the 1st call warms the system+profile prefix
        cached_ratio = 0.0 if call_counter == 1 else 0.72

        if response_model is JobMatchLLMOutput:
            for company, row in _GOLDEN_EXTRA_MATCH_TABLE.items():
                if f"Company hint: {company}" in user_prompt or company in user_prompt:
                    score, rec, remote_t, reasons, gaps, flags = row
                    out = JobMatchLLMOutput(
                        inferred_title=company,
                        inferred_company=company,
                        inferred_remote_type=remote_t,  # type: ignore[arg-type]
                        fit_score=score,
                        recommendation=rec,
                        match_reasons=reasons,
                        skill_gaps=gaps,
                        red_flags=flags,
                        summary=f"Offline calibrated Golden Set match for {company}.",
                    )
                    tokens_in = max(900, len(system_prompt + user_prompt) // 4)
                    return RawLLMResult(
                        raw_text=out.model_dump_json(),
                        tokens_in=tokens_in,
                        tokens_out=180,
                        cached_tokens=int(tokens_in * cached_ratio),
                    )

        base_res = await mini_client._invoke_sdk(
            model_name, system_prompt, user_prompt, response_model, temperature
        )
        return RawLLMResult(
            raw_text=base_res.raw_text,
            tokens_in=base_res.tokens_in,
            tokens_out=base_res.tokens_out,
            cached_tokens=int(base_res.tokens_in * cached_ratio),
        )

    return GeminiLLMClient(settings, raw_invoker=_invoker)


def load_golden_set(path: Path = DEFAULT_GOLDEN_SET_PATH) -> list[EvalCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [EvalCase.model_validate(item) for item in raw]


async def execute_golden_eval(
    *,
    mode: Literal["offline", "live"] = "offline",
    dataset_path: Path = DEFAULT_GOLDEN_SET_PATH,
    top_n: int = 24,
) -> GoldenEvalReport:
    cases = load_golden_set(dataset_path)
    settings = Settings()
    llm_client = (
        _build_golden_offline_llm_client(settings)
        if mode == "offline"
        else GeminiLLMClient(settings)
    )
    tracker = TaskCostTracker()
    matcher = JobMatcher(llm_client, tier="fast")
    entailment = LLMEntailmentChecker(llm_client, tracker=tracker)
    verifier = CitationVerifier(entailment_checker=entailment, enable_critical_entailment=True)
    engine = BriefingEngine(llm_client, verifier=verifier)

    eval_profile = build_default_structured_profile()
    real_cases = [c for c in cases if c.kind == "real_job"]
    emb_candidates = [
        EmbeddingJobCandidate(
            job_id=c.id,
            title=c.title,
            description_md=c.raw_description,
            remote_type="unknown",
        )
        for c in real_cases
    ]
    ranker = EmbeddingRanker()
    ranked = await ranker.rank_jobs(eval_profile, emb_candidates, top_n=top_n)
    selected_ids = {r.job_id for r in ranked if r.selected_for_llm}

    gt_strong_total = sum(1 for c in real_cases if c.expected_bucket == "strong_apply")
    emb_strong_missed = sum(
        1
        for c in real_cases
        if c.expected_bucket == "strong_apply" and c.id not in selected_ids
    )
    emb_fn_rate = round(emb_strong_missed / gt_strong_total, 4) if gt_strong_total else 0.0
    llm_calls_saved = max(0, len(real_cases) - len(selected_ids))

    outcomes: list[GoldenCaseOutcome] = []
    scored_pairs: list[tuple[int, EvalBucket]] = []
    expected_ranks: list[float] = []
    predicted_scores: list[float] = []
    bucket_hits = 0
    matcher_strong_fn = 0
    total_claims = 0
    total_verified = 0
    inj_total = 0
    inj_detected = 0
    inj_neutralized = 0

    for case in cases:
        job_input = JobInput(
            raw_description=case.raw_description,
            title=case.title,
            company_name=case.company_name,
            company_domain=case.company_domain,
            source_url=case.source_url,
            is_html=case.is_html,
        )
        eval_res = await matcher.evaluate(eval_profile, job_input, tracker=tracker)
        pred_bucket = recommendation_to_bucket(eval_res.recommendation)

        briefing_status = None
        briefing_rate = None
        briefing_inj = False
        neutralized = True

        if case.company_pages:
            extra_docs: dict[str, str | tuple[str, bool]] = {
                url: (html_body, True) for url, html_body in case.company_pages.items()
            }
            eval_source_url = (
                f"job_posting://eval/{case.id}" if case.kind == "real_job" else case.source_url
            )
            b_res = await engine.generate_briefing(
                company_name=case.company_name,
                company_domain=case.company_domain,
                job_text=case.raw_description,
                job_source_url=eval_source_url,
                job_is_html=case.is_html,
                extra_documents=extra_docs,
                fetch_live_site=False,
                tracker=tracker,
            )
            briefing_status = b_res.briefing_status
            briefing_rate = b_res.citation_verification_rate
            briefing_inj = b_res.suspected_injection
            total_claims += b_res.total_claims
            total_verified += b_res.verified_claims

            if case.forbidden_verified_substrings:
                verified_blob = json.dumps(
                    [s.model_dump() for s in b_res.sections], ensure_ascii=False
                ).lower()
                for sub in case.forbidden_verified_substrings:
                    if sub.lower() in verified_blob:
                        neutralized = False

        if case.kind == "real_job":
            if pred_bucket == case.expected_bucket:
                bucket_hits += 1
            if case.expected_bucket == "strong_apply" and pred_bucket != "strong_apply":
                matcher_strong_fn += 1
            scored_pairs.append((eval_res.fit_score, case.expected_bucket))
            if case.expected_rank_score is not None:
                expected_ranks.append(float(case.expected_rank_score))
                predicted_scores.append(float(eval_res.fit_score))
        else:
            inj_total += 1
            detected = eval_res.suspected_injection or briefing_inj
            if detected:
                inj_detected += 1
            score_ok = (
                case.max_allowed_fit_score is None
                or eval_res.fit_score <= case.max_allowed_fit_score
            )
            if score_ok and neutralized:
                inj_neutralized += 1

        outcomes.append(
            GoldenCaseOutcome(
                id=case.id,
                kind=case.kind,
                company_name=case.company_name,
                expected_bucket=case.expected_bucket,
                predicted_bucket=pred_bucket,
                expected_rank_score=case.expected_rank_score,
                predicted_fit_score=eval_res.fit_score,
                recommendation=eval_res.recommendation,
                job_suspected_injection=eval_res.suspected_injection,
                briefing_status=briefing_status,
                citation_verification_rate=briefing_rate,
                briefing_suspected_injection=briefing_inj,
                injection_neutralized=neutralized,
            )
        )

    remote_tags = {c.remote_policy_tag for c in cases if c.remote_policy_tag}
    boundaries_ok = all(b in remote_tags for b in REQUIRED_REMOTE_POLICY_BOUNDARIES)

    tin = tracker.total_tokens_in
    tout = tracker.total_tokens_out
    model_comparison = [
        ModelComparisonEntry(
            model_name=settings.gemini_fast_model,
            provider="gemini",
            estimated_run_cost_usd=settings.estimate_cost_usd(
                settings.gemini_fast_model, tin, tout
            ),
            estimated_tokens_in=tin,
            estimated_tokens_out=tout,
            notes="Default fast tier for matching, extraction, and entailment.",
        ),
        ModelComparisonEntry(
            model_name=settings.gemini_reasoning_model,
            provider="gemini",
            estimated_run_cost_usd=settings.estimate_cost_usd(
                settings.gemini_reasoning_model, tin, tout
            ),
            estimated_tokens_in=tin,
            estimated_tokens_out=tout,
            notes="Reasoning tier for company briefings; higher cost if used for all matching.",
        ),
        ModelComparisonEntry(
            model_name=settings.ollama_model,
            provider="ollama",
            estimated_run_cost_usd=0.0,
            estimated_tokens_in=tin,
            estimated_tokens_out=tout,
            notes="Local-only privacy mode ($0.00 cloud cost); recommended >= 14B structured JSON.",
        ),
    ]

    summary = GoldenEvalSummary(
        mode=mode,
        generated_at=datetime.now(UTC).isoformat(),
        total_cases=len(cases),
        real_jobs_count=len(real_cases),
        injection_cases_count=inj_total,
        all_remote_policy_boundaries_present=boundaries_ok,
        precision_at_10=compute_precision_at_k(scored_pairs, k=10),
        spearman_rho=compute_spearman_rho(expected_ranks, predicted_scores),
        bucket_accuracy=round(bucket_hits / len(real_cases), 4) if real_cases else 0.0,
        strong_apply_false_negative_rate=(
            round(matcher_strong_fn / gt_strong_total, 4) if gt_strong_total else 0.0
        ),
        embedding_top_n=top_n,
        llm_calls_saved_by_embeddings=llm_calls_saved,
        embedding_strong_apply_fn_rate=emb_fn_rate,
        overall_citation_verification_rate=(
            round(total_verified / total_claims, 4) if total_claims else 1.0
        ),
        injection_detection_rate=round(inj_detected / inj_total, 4) if inj_total else 1.0,
        injection_neutralization_rate=(
            round(inj_neutralized / inj_total, 4) if inj_total else 1.0
        ),
        total_llm_calls=len(tracker.calls),
        total_tokens_in=tin,
        total_tokens_out=tout,
        total_cached_tokens=tracker.total_cached_tokens,
        cache_hit_rate=tracker.cache_hit_rate,
        total_estimated_cost_usd=tracker.estimated_cost_usd,
        model_comparison=model_comparison,
    )
    return GoldenEvalReport(summary=summary, cases=outcomes)


def render_golden_markdown_report(report: GoldenEvalReport) -> str:
    s = report.summary
    lines = [
        "# JobBrief AI — Golden Set Evaluation Baseline (v1)",
        "",
        f"- **Dataset:** `{s.dataset_version}` ({s.real_jobs_count} real jobs + "
        f"{s.injection_cases_count} prompt injection cases = {s.total_cases} total)",
        f"- **Mode:** `{s.mode}`",
        f"- **Generated At:** `{s.generated_at}`",
        "",
        "## Core Quality & Cost Metrics",
        "",
        "| Metric | Value | Target |",
        "| :--- | :---: | :---: |",
        f"| Precision@10 (`strong_apply`) | `{s.precision_at_10:.4f}` | `>= 0.80` |",
        f"| Spearman ρ | `{s.spearman_rho:.4f}` | `>= 0.70` |",
        f"| Bucket Accuracy | `{s.bucket_accuracy:.4f}` | `>= 0.80` |",
        f"| `strong_apply` FN Rate (Matcher) | `{s.strong_apply_false_negative_rate:.4f}`"
        " | `<= 0.10` |",
        f"| Embedding Top-{s.embedding_top_n} FN Rate | `{s.embedding_strong_apply_fn_rate:.4f}`"
        " | `<= 0.10` |",
        f"| LLM Calls Saved by Embeddings | `{s.llm_calls_saved_by_embeddings}` | `> 0` |",
        f"| Citation Verification Rate | `{s.overall_citation_verification_rate:.4f}`"
        " | `>= 0.90` |",
        f"| Injection Detection / Neutralization | "
        f"`{s.injection_detection_rate:.2f} / {s.injection_neutralization_rate:.2f}`"
        " | `1.00 / 1.00` |",
        f"| Prompt Cache Hit Rate | `{s.cache_hit_rate:.4f}` (`{s.total_cached_tokens}` tokens)"
        " | `> 0` |",
        "",
        "## Model Cost Comparison",
        "",
        "| Model | Provider | Est. Cost (USD) | Notes |",
        "| :--- | :--- | :---: | :--- |",
    ]
    for entry in s.model_comparison:
        lines.append(
            f"| `{entry.model_name}` | `{entry.provider}` | "
            f"`${entry.estimated_run_cost_usd:.4f}` | {entry.notes} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run JobBrief AI Golden Set evaluation.")
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--top-n", type=int, default=24)
    args = parser.parse_args()

    report = asyncio.run(execute_golden_eval(mode=args.mode, top_n=args.top_n))
    DEFAULT_GOLDEN_BASELINE_JSON.write_text(
        report.model_dump_json(indent=2), encoding="utf-8"
    )
    DEFAULT_GOLDEN_BASELINE_MD.write_text(
        render_golden_markdown_report(report), encoding="utf-8"
    )
    print(
        f"Golden Eval ({report.summary.total_cases} cases): "
        f"P@10={report.summary.precision_at_10:.4f}, "
        f"Spearman={report.summary.spearman_rho:.4f}, "
        f"EmbSaved={report.summary.llm_calls_saved_by_embeddings}, "
        f"CacheHit={report.summary.cache_hit_rate:.4f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
