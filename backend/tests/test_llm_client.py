"""Unit tests for Settings, profile PII separation, secret redaction, and LLMClient (Issue #4)."""

from __future__ import annotations

import logging

import pytest
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.config import Settings
from app.llm.client import (
    GeminiLLMClient,
    LLMConfigurationError,
    LLMEntailmentChecker,
    LLMProviderError,
    LLMStructuredOutputError,
    RawLLMResult,
    TaskCostTracker,
)
from app.llm.secret_redactor import REDACTED, SecretRedactingFilter, sanitize_secrets
from app.schemas.profile import (
    CandidatePreferences,
    CandidateSkills,
    LocalCandidateProfile,
    StructuredCandidateProfile,
)
from app.services.citation_verifier import BriefingFact, CitationVerifier


class _SampleOutput(BaseModel):
    fit_score: int = Field(ge=0, le=100)
    summary: str


# ---------------------------------------------------------------------------
# 1. Settings & ADR-01 defaults
# ---------------------------------------------------------------------------


def test_settings_defaults_and_csv_parsing() -> None:
    fake_secret = "demo_" + "secret_value_123456"
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        gemini_api_key=SecretStr(fake_secret),
        allowed_hosts="127.0.0.1:8080, localhost:8080",  # type: ignore[arg-type]
        allowed_origins="http://localhost:8080,http://127.0.0.1:8080",  # type: ignore[arg-type]
    )
    assert settings.llm_provider == "gemini"
    assert settings.gemini_fast_model == "gemini-2.5-flash"
    assert settings.gemini_reasoning_model == "gemini-2.5-pro"
    assert settings.api_bind_host == "127.0.0.1"
    assert settings.allowed_hosts == ["127.0.0.1:8080", "localhost:8080"]
    assert settings.allowed_origins == ["http://localhost:8080", "http://127.0.0.1:8080"]
    assert fake_secret not in repr(settings)


def test_ollama_provider_reports_zero_cost() -> None:
    settings = Settings(_env_file=None, llm_provider="ollama")  # type: ignore[call-arg]
    assert not settings.is_cloud_provider()
    assert settings.estimate_cost_usd("qwen2.5:14b", 10_000, 2_000) == 0.0


# ---------------------------------------------------------------------------
# 2. Strict separation of raw_resume_text & PII from cloud LLM payloads
# ---------------------------------------------------------------------------


def test_structured_profile_never_exposes_raw_resume_text_or_pii() -> None:
    local = LocalCandidateProfile(
        version=3,
        name="Fulano da Silva",
        email="fulano@example.com",
        phone="+55 11 99999-8888",
        raw_resume_text="CPF 123.456.789-00. Trabalhei na Empresa Secreta XYZ.",
        skills=CandidateSkills(core_skills=["Python", "FastAPI"]),
        preferences=CandidatePreferences(target_roles=["Backend Engineer"]),
    )
    projected = local.to_structured_for_llm()
    prompt_json = projected.to_prompt_json()

    assert "Python" in prompt_json
    assert "Backend Engineer" in prompt_json
    assert "Fulano" not in prompt_json
    assert "fulano@example.com" not in prompt_json
    assert "99999-8888" not in prompt_json
    assert "123.456.789-00" not in prompt_json
    assert "Empresa Secreta XYZ" not in prompt_json

    # Unknown fields (like raw_resume_text) are strictly forbidden on StructuredCandidateProfile
    with pytest.raises(ValidationError):
        StructuredCandidateProfile(raw_resume_text="should fail")  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# 3. Secret redaction in text, exceptions, and logs
# ---------------------------------------------------------------------------


def test_sanitize_secrets_scrubs_headers_queries_and_provider_keys() -> None:
    # Constructed dynamically so static secret scanners do not see literal provider tokens
    google_key = "AIza" + "FakeKeyForUnitTestOnly00000000001"
    openai_key = "sk-" + "FakeOpenAIKeyForUnitTestOnly00001"
    raw_msg = (
        f"POST https://generativelanguage.googleapis.com/v1/models?key={google_key} "
        f"headers={{'x-goog-api-key': '{google_key}', 'Authorization': 'Bearer {openai_key}'}}"
    )
    sanitized = sanitize_secrets(raw_msg, extra_secrets=[google_key, openai_key])

    assert google_key not in sanitized
    assert openai_key not in sanitized
    assert REDACTED in sanitized


def test_secret_redacting_log_filter_scrubs_messages_and_tracebacks(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_val = "AIza" + "LogTracebackTestSecret00000000009"
    test_logger = logging.getLogger("test.secret.redactor")
    test_logger.setLevel(logging.ERROR)
    filt = SecretRedactingFilter(extra_secrets=[secret_val])
    test_logger.addFilter(filt)
    try:
        with caplog.at_level(logging.ERROR, logger="test.secret.redactor"):
            try:
                raise RuntimeError(f"Upstream error with x-goog-api-key: {secret_val}")
            except RuntimeError:
                test_logger.exception("Call failed using key %s", secret_val)

        assert len(caplog.records) == 1
        rec = caplog.records[0]
        assert secret_val not in rec.getMessage()
        assert secret_val not in (rec.exc_text or "")
        assert REDACTED in rec.getMessage()
    finally:
        test_logger.removeFilter(filt)


# ---------------------------------------------------------------------------
# 4. GeminiLLMClient: structured output retry, telemetry (incl. entailment), error redaction
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_structured_retries_on_invalid_json_and_tracks_tokens() -> None:
    settings = Settings(_env_file=None, llm_max_json_retries=2)  # type: ignore[call-arg]
    attempts: list[str] = []

    async def fake_invoker(
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> RawLLMResult:
        attempts.append(user_prompt)
        if len(attempts) == 1:
            return RawLLMResult(
                raw_text='{"fit_score": "not-an-int"}', tokens_in=500, tokens_out=40
            )
        return RawLLMResult(
            raw_text='{"fit_score": 88, "summary": "Strong Python/FastAPI fit"}',
            tokens_in=600,
            tokens_out=60,
        )

    client = GeminiLLMClient(settings, raw_invoker=fake_invoker)
    tracker = TaskCostTracker()

    resp = await client.generate_structured(
        system_prompt="Score job fit.",
        user_prompt="Job description here.",
        response_model=_SampleOutput,
        tier="fast",
        purpose="matching",
        tracker=tracker,
    )

    assert len(attempts) == 2
    assert "failed strict schema validation" in attempts[1]
    assert resp.parsed.fit_score == 88
    assert resp.usage.model == "gemini-2.5-flash"
    # Both failed attempt and successful retry tokens are accounted for in TaskCostTracker
    assert tracker.total_tokens_in == 1100
    assert tracker.total_tokens_out == 100
    assert tracker.estimated_cost_usd > 0.0


@pytest.mark.asyncio
async def test_generate_structured_raises_after_exhausting_json_retries() -> None:
    settings = Settings(_env_file=None, llm_max_json_retries=1)  # type: ignore[call-arg]

    async def always_bad(*args: object) -> RawLLMResult:
        return RawLLMResult(raw_text="not json at all", tokens_in=100, tokens_out=20)

    client = GeminiLLMClient(settings, raw_invoker=always_bad)
    with pytest.raises(LLMStructuredOutputError):
        await client.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=_SampleOutput,
        )


@pytest.mark.asyncio
async def test_task_cost_tracker_accounts_for_briefing_and_entailment_calls() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    models_used: list[str] = []

    async def fake_invoker(
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> RawLLMResult:
        models_used.append(model_name)
        if response_model is _SampleOutput:
            return RawLLMResult(
                raw_text='{"fit_score": 90, "summary": "Great fit"}',
                tokens_in=2000,
                tokens_out=300,
            )
        return RawLLMResult(
            raw_text='{"verdict": "supported", "reason": "Direct match"}',
            tokens_in=400,
            tokens_out=50,
        )

    client = GeminiLLMClient(settings, raw_invoker=fake_invoker)
    tracker = TaskCostTracker()

    # 1. Briefing call uses reasoning tier (Gemini Pro)
    await client.generate_structured(
        system_prompt="Synthesize briefing.",
        user_prompt="Company docs.",
        response_model=_SampleOutput,
        tier="reasoning",
        purpose="briefing",
        tracker=tracker,
    )

    # 2. Entailment pass via CitationVerifier uses fast tier (Gemini Flash)
    checker = LLMEntailmentChecker(client, tracker=tracker)
    verifier = CitationVerifier(entailment_checker=checker)
    docs = {"https://acme.example/about": "Acme raised $20M Series B."}
    fact = BriefingFact(
        category="funding",
        claim="Captou US$ 20 milhões na Série B.",
        source_url="https://acme.example/about",
        exact_quote="Acme raised $20M Series B.",
    )
    outcome = await verifier.verify_fact(fact, docs)

    assert outcome.verified
    assert outcome.entailment_verdict == "supported"
    assert models_used == ["gemini-2.5-pro", "gemini-2.5-flash"]
    assert tracker.entailment_calls_count == 1
    assert tracker.entailment_cost_usd > 0.0
    assert tracker.estimated_cost_usd > tracker.entailment_cost_usd
    summary = tracker.summary_dict()
    assert summary["total_calls"] == 2
    assert summary["entailment_calls"] == 1


@pytest.mark.asyncio
async def test_provider_exception_redacts_api_key_in_error_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_key = "AIza" + "SensitiveProviderKey000000000007"
    settings = Settings(_env_file=None, gemini_api_key=SecretStr(secret_key))  # type: ignore[call-arg]

    async def failing_invoker(*args: object) -> RawLLMResult:
        raise RuntimeError(
            f"HTTP 403 calling https://api.example/v1?key={secret_key} "
            f"with header x-goog-api-key: {secret_key}"
        )

    client = GeminiLLMClient(settings, raw_invoker=failing_invoker)
    with (
        caplog.at_level(logging.ERROR, logger="app.llm.client"),
        pytest.raises(LLMProviderError) as exc_info,
    ):
        await client.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=_SampleOutput,
        )

    assert secret_key not in str(exc_info.value)
    assert exc_info.value.__cause__ is None  # Raw upstream exception not chained
    assert REDACTED in str(exc_info.value)
    assert all(secret_key not in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_missing_gemini_api_key_raises_configuration_error() -> None:
    settings = Settings(_env_file=None, gemini_api_key=None)  # type: ignore[call-arg]
    client = GeminiLLMClient(settings)
    with pytest.raises(LLMConfigurationError, match="JOBBRIEF_GEMINI_API_KEY"):
        await client.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=_SampleOutput,
        )
