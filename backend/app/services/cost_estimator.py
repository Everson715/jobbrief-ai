"""Pre-run token and USD cost estimator for POST /api/v1/runs/estimate (Issue #14)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.config import Settings

DEFAULT_EVAL_TOKENS_IN = 1400
DEFAULT_EVAL_TOKENS_OUT = 350
DEFAULT_BRIEFING_TOKENS_IN = 4200
DEFAULT_BRIEFING_TOKENS_OUT = 1100


class RunCostEstimateRequest(BaseModel):
    """Optional parameters to preview cost and budget caps before starting a SearchRun."""

    board_ids: list[str] | None = None
    include_catalog_boards: bool = False
    max_jobs_to_evaluate: int | None = Field(default=None, ge=1)
    max_briefings: int | None = Field(default=None, ge=1)
    estimated_jobs_per_board: int = Field(default=15, ge=1, le=200)


class RunCostEstimateResponse(BaseModel):
    """Estimated token usage, USD cost, and active caps for a SearchRun."""

    active_boards_count: int
    estimated_raw_jobs: int
    estimated_jobs_to_evaluate: int
    estimated_briefings: int
    llm_provider: str
    fast_model: str
    reasoning_model: str
    estimated_tokens_in: int
    estimated_tokens_out: int
    estimated_cost_usd: float
    fx_rates_updated_at: str
    caps_applied: dict[str, int]


def estimate_run_cost(
    settings: Settings,
    *,
    active_boards_count: int,
    max_jobs_to_evaluate: int | None = None,
    max_briefings: int | None = None,
    estimated_jobs_per_board: int = 15,
) -> RunCostEstimateResponse:
    """Compute bounded token and USD cost estimates using configured Settings."""
    eval_cap = min(
        max_jobs_to_evaluate or settings.max_jobs_to_evaluate_per_run,
        settings.max_jobs_to_evaluate_per_run,
    )
    briefing_cap = min(
        max_briefings or settings.max_briefings_per_run,
        settings.max_briefings_per_run,
    )

    estimated_raw_jobs = max(0, active_boards_count) * estimated_jobs_per_board
    jobs_to_eval = min(estimated_raw_jobs, eval_cap)
    # Roughly 30% of evaluated jobs exceed min_score_for_auto_briefing, capped by briefing_cap
    estimated_briefings = min(max(0, round(jobs_to_eval * 0.3)), briefing_cap)

    eval_tokens_in = jobs_to_eval * DEFAULT_EVAL_TOKENS_IN
    eval_tokens_out = jobs_to_eval * DEFAULT_EVAL_TOKENS_OUT
    brief_tokens_in = estimated_briefings * DEFAULT_BRIEFING_TOKENS_IN
    brief_tokens_out = estimated_briefings * DEFAULT_BRIEFING_TOKENS_OUT

    if settings.llm_provider == "ollama":
        fast_model = settings.ollama_model
        reasoning_model = settings.ollama_model
    else:
        fast_model = settings.gemini_fast_model
        reasoning_model = settings.gemini_reasoning_model

    eval_cost = settings.estimate_cost_usd(fast_model, eval_tokens_in, eval_tokens_out)
    brief_cost = settings.estimate_cost_usd(reasoning_model, brief_tokens_in, brief_tokens_out)

    return RunCostEstimateResponse(
        active_boards_count=active_boards_count,
        estimated_raw_jobs=estimated_raw_jobs,
        estimated_jobs_to_evaluate=jobs_to_eval,
        estimated_briefings=estimated_briefings,
        llm_provider=settings.llm_provider,
        fast_model=fast_model,
        reasoning_model=reasoning_model,
        estimated_tokens_in=eval_tokens_in + brief_tokens_in,
        estimated_tokens_out=eval_tokens_out + brief_tokens_out,
        estimated_cost_usd=round(eval_cost + brief_cost, 6),
        fx_rates_updated_at=settings.fx_rates_updated_at,
        caps_applied={
            "max_jobs_to_evaluate_per_run": eval_cap,
            "max_briefings_per_run": briefing_cap,
            "min_score_for_auto_briefing": settings.min_score_for_auto_briefing,
        },
    )
