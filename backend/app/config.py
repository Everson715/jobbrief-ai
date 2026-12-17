"""Application settings for JobBrief AI (SDD v1.3, decisions.md ADR-01 & ADR-OPS-01)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LLMProviderName = Literal["gemini", "ollama", "openai", "anthropic"]

# Reference USD pricing per 1M tokens (input_usd, output_usd) for cost estimation telemetry.
# Values are configurable/overridable via Settings.model_pricing_per_million.
DEFAULT_MODEL_PRICING_PER_MILLION: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 5.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "ollama": (0.0, 0.0),
}

DEFAULT_FX_RATES_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "BRL": 0.17,
    "EUR": 1.08,
    "GBP": 1.27,
    "CAD": 0.72,
    "AUD": 0.65,
}


_REPO_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Typed runtime configuration loaded from environment variables / local .env."""

    model_config = SettingsConfigDict(
        env_prefix="JOBBRIEF_",
        env_file=(_REPO_ROOT_ENV, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- LLM Provider (ADR-01: Gemini default) ---
    llm_provider: LLMProviderName = "gemini"
    gemini_api_key: SecretStr | None = None
    gemini_fast_model: str = "gemini-2.5-flash"
    gemini_reasoning_model: str = "gemini-2.5-pro"

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:14b"

    redact_pii_for_cloud: bool = True

    # --- Local Storage ---
    database_path: Path = Path("data/jobbrief.db")

    # --- Local API Security (SDD §5.3 & ADR-OPS-01) ---
    api_bind_host: str = "127.0.0.1"
    api_port: int = 8000
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["127.0.0.1:8000", "localhost:8000"]
    )
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # --- Worker Concurrency & Budget Caps ---
    max_concurrent_llm_calls: int = Field(default=3, ge=1, le=20)
    max_concurrent_collectors: int = Field(default=4, ge=1, le=20)
    max_jobs_to_evaluate_per_run: int = Field(default=40, ge=1)
    max_briefings_per_run: int = Field(default=15, ge=1)
    min_score_for_auto_briefing: int = Field(default=70, ge=0, le=100)
    briefing_ttl_days: int = Field(default=14, ge=1)
    llm_max_json_retries: int = Field(default=2, ge=0, le=5)

    # --- Pricing & FX Reference ---
    model_pricing_per_million: dict[str, tuple[float, float]] = Field(
        default_factory=lambda: dict(DEFAULT_MODEL_PRICING_PER_MILLION)
    )
    fx_rates_to_usd: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_FX_RATES_TO_USD)
    )
    fx_rates_updated_at: str = "2026-12-08"

    @field_validator("allowed_hosts", "allowed_origins", mode="before")
    @classmethod
    def _split_csv_list(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    def is_cloud_provider(self) -> bool:
        return self.llm_provider != "ollama"

    def estimate_cost_usd(self, model_name: str, tokens_in: int, tokens_out: int) -> float:
        """Compute estimated USD cost for a call given model name and token counts."""
        if self.llm_provider == "ollama":
            return 0.0
        price_in, price_out = self.model_pricing_per_million.get(model_name, (0.0, 0.0))
        cost = (tokens_in / 1_000_000) * price_in + (tokens_out / 1_000_000) * price_out
        return round(cost, 8)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
