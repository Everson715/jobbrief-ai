#!/usr/bin/env python3
"""Walking Skeleton CLI: `import-text` -> `JobMatcher` -> `BriefingEngine` (SDD §12, Issue #5).

Examples:
    # Live run with Gemini (requires JOBBRIEF_GEMINI_API_KEY in .env or environment):
    python backend/scripts/walking_skeleton.py \\
        --job-file path/to/vaga.txt \\
        --domain cloudflare.com

    # Pipe pasted job text directly from stdin without live website crawl:
    cat vaga.txt | python backend/scripts/walking_skeleton.py --job-file - --no-fetch

    # Deterministic offline demonstration exercising the full pipeline without API credits:
    python backend/scripts/walking_skeleton.py --mock-demo
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

# Ensure `app.*` is importable regardless of current working directory
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from pydantic import BaseModel, SecretStr  # noqa: E402

from app.config import Settings  # noqa: E402
from app.llm.client import (  # noqa: E402
    GeminiLLMClient,
    LLMClient,
    LLMConfigurationError,
    LLMError,
    ModelTier,
    RawLLMResult,
    build_llm_client,
)
from app.schemas.briefing import (  # noqa: E402
    BriefingSectionDraft,
    CompanyBriefingLLMOutput,
)
from app.schemas.matching import JobInput, JobMatchLLMOutput  # noqa: E402
from app.schemas.profile import (  # noqa: E402
    LocalCandidateProfile,
    StructuredCandidateProfile,
)
from app.services.citation_verifier import BriefingFact  # noqa: E402
from app.services.walking_skeleton import (  # noqa: E402
    build_default_structured_profile,
    run_walking_skeleton,
)

_DEMO_JOB_TEXT = """\
Senior Backend & Platform Engineer — NebulaStack (Remote - Brazil / LatAm)

About NebulaStack:
NebulaStack builds cloud observability and developer workflow infrastructure for B2B SaaS teams.
Founded in March 2021, NebulaStack raised $20M in Series A funding and employs 120 people across
engineering and product. We operate on a usage-based B2B SaaS subscription revenue model.

How We Work:
We are a remote-first engineering organization hiring across Brazil and Latin America
(UTC-3 +/- 2h), with async RFC documentation and high ownership.

Stack & Requirements:
- 5+ years building production services in Python (FastAPI, asyncio) and PostgreSQL / SQLite.
- Experience with Docker, Terraform, AWS, and Prometheus/OpenTelemetry observability.
- Bonus: familiarity with LLM structured outputs and security guardrails.
"""

_DEMO_COMPANY_ABOUT_HTML = """\
<!doctype html>
<html>
  <body>
    <!-- Internal CMS build comment -->
    <h1>About NebulaStack</h1>
    <p>Founded in March 2021, NebulaStack raised $20M in Series A funding to simplify cloud
    observability for B2B engineering teams.</p>
    <p>Today our team of 120 people works in a remote-first culture across Brazil and LatAm,
    delivering a usage-based B2B SaaS subscription platform built on Python, Go, and
    OpenTelemetry.</p>
  </body>
</html>
"""


def _build_mock_demo_llm_client(settings: Settings) -> GeminiLLMClient:
    """Construct a real `GeminiLLMClient` backed by a deterministic offline invoker."""
    demo_settings = settings.model_copy(
        update={"gemini_api_key": SecretStr("mock-demo-offline-key")}
    )

    async def _demo_invoker(
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        temperature: float,
    ) -> RawLLMResult:
        del model_name, system_prompt, user_prompt, temperature
        if response_model is JobMatchLLMOutput:
            payload = JobMatchLLMOutput(
                inferred_title="Senior Backend & Platform Engineer",
                inferred_company="NebulaStack",
                inferred_remote_type="remote",
                fit_score=92,
                recommendation="strong_apply",
                match_reasons=[
                    (
                        "Direct match on Python, FastAPI, SQLite/PostgreSQL, Docker, "
                        "Terraform, AWS, and Prometheus."
                    ),
                    (
                        "Remote-first Brazil/LatAm (UTC-3) aligns with candidate work mode "
                        "and region preferences."
                    ),
                    "Async RFC culture matches written documentation preference.",
                ],
                skill_gaps=[
                    "Go is mentioned in the broader platform stack (secondary to Python).",
                ],
                red_flags=[],
                application_tips=[
                    (
                        "Highlight async FastAPI + SQLite concurrency work and "
                        "OpenTelemetry/Prometheus projects."
                    ),
                ],
                summary=(
                    "Strong technical and cultural fit (92/100) for a Senior Backend & "
                    "Platform role with remote-first Brazil/LatAm alignment."
                ),
            )
            return RawLLMResult(
                raw_text=payload.model_dump_json(),
                tokens_in=1_150,
                tokens_out=260,
            )

        if response_model is CompanyBriefingLLMOutput:
            briefing_payload = CompanyBriefingLLMOutput(
                company_name="NebulaStack",
                executive_summary=(
                    "NebulaStack is a Series A ($20M, founded March 2021) B2B cloud observability "
                    "company of 120 people operating remote-first across Brazil and LatAm."
                ),
                sections=[
                    BriefingSectionDraft(
                        key="overview_and_product",
                        title="Visão Geral & Produto",
                        confidence_level="high",
                        facts=[
                            BriefingFact(
                                category="product",
                                claim=(
                                    "NebulaStack builds cloud observability and developer workflow "
                                    "infrastructure for B2B SaaS teams."
                                ),
                                source_url="job_posting://cli-import-text",
                                exact_quote=(
                                    "NebulaStack builds cloud observability and developer workflow "
                                    "infrastructure for B2B SaaS teams."
                                ),
                            )
                        ],
                        inferences=[
                            "Targets engineering organizations adopting OpenTelemetry."
                        ],
                        open_questions=[
                            "Which cloud providers represent the majority of customer workloads?"
                        ],
                    ),
                    BriefingSectionDraft(
                        key="business_and_stage",
                        title="Modelo de Negócio & Estágio",
                        confidence_level="high",
                        facts=[
                            BriefingFact(
                                category="funding",
                                claim=(
                                    "Founded in March 2021, NebulaStack raised $20M in "
                                    "Series A funding."
                                ),
                                source_url="https://nebulastack.example/about",
                                exact_quote=(
                                    "Founded in March 2021, NebulaStack raised $20M in "
                                    "Series A funding"
                                ),
                            ),
                            BriefingFact(
                                category="headcount",
                                claim="NebulaStack employs a team of 120 people.",
                                source_url="https://nebulastack.example/about",
                                exact_quote=(
                                    "Today our team of 120 people works in a remote-first culture"
                                ),
                            ),
                            BriefingFact(
                                category="revenue_model",
                                claim=(
                                    "Operates on a usage-based B2B SaaS subscription "
                                    "revenue model."
                                ),
                                source_url="job_posting://cli-import-text",
                                exact_quote=(
                                    "We operate on a usage-based B2B SaaS subscription "
                                    "revenue model."
                                ),
                            ),
                        ],
                        inferences=[
                            "Post-Series A growth stage with established customer monetization."
                        ],
                        open_questions=[
                            "What is the current runway and Net Revenue Retention target?"
                        ],
                    ),
                    BriefingSectionDraft(
                        key="work_model_and_culture",
                        title="Modelo de Trabalho & Cultura",
                        confidence_level="high",
                        facts=[
                            BriefingFact(
                                category="remote_policy",
                                claim=(
                                    "Remote-first engineering organization hiring across "
                                    "Brazil and Latin America (UTC-3 +/- 2h)."
                                ),
                                source_url="job_posting://cli-import-text",
                                exact_quote=(
                                    "We are a remote-first engineering organization hiring "
                                    "across Brazil and Latin America (UTC-3 +/- 2h)"
                                ),
                            )
                        ],
                        inferences=["Low timezone friction for candidates based in Brazil."],
                        open_questions=["Are there periodic in-person offsites?"],
                    ),
                ],
            )
            return RawLLMResult(
                raw_text=briefing_payload.model_dump_json(),
                tokens_in=2_100,
                tokens_out=680,
            )

        # Critical-fact entailment schema (_EntailmentOutput)
        return RawLLMResult(
            raw_text='{"verdict": "supported", "reason": "Directly backed by verbatim quote."}',
            tokens_in=220,
            tokens_out=24,
        )

    return GeminiLLMClient(demo_settings, raw_invoker=_demo_invoker)


def _load_profile(profile_path: Path | None) -> StructuredCandidateProfile:
    if profile_path is None:
        return build_default_structured_profile()
    raw_data = json.loads(profile_path.read_text(encoding="utf-8"))
    if any(k in raw_data for k in ("raw_resume_text", "name", "email", "phone", "id")):
        local_prof = LocalCandidateProfile.model_validate(raw_data)
        return local_prof.to_structured_for_llm()
    return StructuredCandidateProfile.model_validate(raw_data)


def _load_job_text(args: argparse.Namespace) -> str:
    if args.job_text:
        return str(args.job_text)
    if args.job_file:
        if args.job_file == "-":
            return sys.stdin.read()
        return Path(args.job_file).read_text(encoding="utf-8")
    if args.mock_demo:
        return _DEMO_JOB_TEXT
    raise ValueError("Provide --job-text, --job-file (or '-' for stdin), or --mock-demo.")


def _parse_company_pages(entries: list[str]) -> dict[str, str]:
    docs: dict[str, str] = {}
    for item in entries:
        if "=" not in item:
            raise ValueError(f"Invalid --company-page {item!r}; expected URL=FILE_PATH")
        url, file_str = item.split("=", 1)
        docs[url.strip()] = Path(file_str.strip()).read_text(encoding="utf-8")
    return docs


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="JobBrief AI Walking Skeleton CLI (import-text -> JobMatcher -> BriefingEngine)"
    )
    parser.add_argument("--job-text", help="Raw job description text.")
    parser.add_argument(
        "--job-file",
        help="Path to a file containing the job description (use '-' to read from stdin).",
    )
    parser.add_argument(
        "--domain",
        help="Company domain (e.g. cloudflare.com) for Base Layer crawl.",
    )
    parser.add_argument("--company", default="", help="Optional company name hint.")
    parser.add_argument("--title", default="", help="Optional job title hint.")
    parser.add_argument(
        "--source-url",
        default="job_posting://cli-import-text",
        help="Source URL identifier for the job text.",
    )
    parser.add_argument(
        "--html",
        action="store_true",
        help="Treat the job input as raw HTML instead of plain text/Markdown.",
    )
    parser.add_argument(
        "--profile-file",
        type=Path,
        help="Optional path to candidate profile JSON (Local or Structured).",
    )
    parser.add_argument(
        "--company-page",
        action="append",
        default=[],
        metavar="URL=PATH",
        help="Optional local HTML/text company page fixture (repeatable).",
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Skip live HTTP requests to the company domain.",
    )
    parser.add_argument(
        "--briefing-tier",
        choices=("reasoning", "fast"),
        default="reasoning",
        help="Model tier for briefing synthesis (default: reasoning; use fast for economy mode).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional path to write the full JSON report.",
    )
    parser.add_argument(
        "--mock-demo",
        action="store_true",
        help="Run offline with a deterministic mock Gemini invoker and sample company fixtures.",
    )
    return parser


async def async_main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    try:
        raw_job_text = _load_job_text(args)
        profile = _load_profile(args.profile_file)
        extra_docs = _parse_company_pages(args.company_page)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2

    settings = Settings()
    fetch_live_site = not args.no_fetch
    domain = args.domain

    if args.mock_demo:
        llm_client: LLMClient = _build_mock_demo_llm_client(settings)
        fetch_live_site = False
        if not domain:
            domain = "nebulastack.example"
        if not extra_docs:
            extra_docs["https://nebulastack.example/about"] = _DEMO_COMPANY_ABOUT_HTML
    else:
        try:
            llm_client = build_llm_client(settings)
        except LLMConfigurationError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            return 2

    job_input = JobInput(
        raw_description=raw_job_text,
        title=args.title,
        company_name=args.company,
        company_domain=domain,
        source_url=args.source_url,
        is_html=bool(args.html),
    )

    briefing_tier: ModelTier = "fast" if args.briefing_tier == "fast" else "reasoning"

    try:
        report = await run_walking_skeleton(
            llm_client=llm_client,
            job=job_input,
            profile=profile,
            fetch_live_site=fetch_live_site,
            extra_company_documents=extra_docs or None,
            briefing_tier=briefing_tier,
        )
    except LLMConfigurationError as exc:
        print(
            f"LLM configuration error: {exc}\n"
            "Hint: set JOBBRIEF_GEMINI_API_KEY in .env (or pass --mock-demo for offline testing).",
            file=sys.stderr,
        )
        return 2
    except LLMError as exc:
        print(f"LLM execution error: {exc}", file=sys.stderr)
        return 1

    json_output = report.model_dump_json(indent=2)
    if args.output is not None:
        args.output.write_text(json_output + "\n", encoding="utf-8")

    print(
        f"[JobBrief Walking Skeleton] fit_score={report.evaluation.fit_score} "
        f"({report.evaluation.recommendation}) | "
        f"briefing_status={report.briefing.briefing_status} "
        f"({report.briefing.verified_claims}/{report.briefing.total_claims} claims verified) | "
        f"calls={report.telemetry.total_calls} "
        f"(entailment={report.telemetry.entailment_calls}) | "
        f"cost=${report.telemetry.estimated_cost_usd:.6f}",
        file=sys.stderr,
    )
    print(json_output)
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
