"""Manual on-demand smoke test for live Tier 1 job collectors (Issue #13).

Usage:
    .venv/bin/python scripts/smoke_collectors.py --all
    .venv/bin/python scripts/smoke_collectors.py --collector greenhouse --token stripe
"""

from __future__ import annotations

import argparse
import asyncio
import json

from app.collectors import BoardConfig, CollectionResult, default_registry
from app.security.safe_http import SafeHttpClient

DEFAULT_SMOKE_BOARDS: tuple[tuple[str, str], ...] = (
    ("greenhouse", "stripe"),
    ("lever", "spotify"),
    ("ashby", "linear"),
    ("workable", "workable"),
    ("smartrecruiters", "SmartRecruiters"),
    ("recruitee", "recruitee"),
    ("gupy", "gupy"),
)


async def _run_smoke(boards: list[BoardConfig], *, as_json: bool) -> int:
    http_client = SafeHttpClient()
    results: list[CollectionResult] = []
    exit_code = 0

    for board in boards:
        collector = default_registry.create(board.ats_type, http_client=http_client)
        result = await collector.collect(board)
        results.append(result)
        if result.status != "success":
            exit_code = 1

    if as_json:
        payload = [
            {
                "source_id": r.source_id,
                "ats_token": r.ats_token,
                "status": r.status,
                "http_status": r.http_status,
                "raw_count": r.raw_count,
                "duration_ms": r.duration_ms,
                "error_message": r.error_message,
                "sample_titles": [j.title for j in r.jobs[:3]],
            }
            for r in results
        ]
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for r in results:
            print(
                f"[{r.source_id}:{r.ats_token}] status={r.status} "
                f"http={r.http_status} count={r.raw_count} duration={r.duration_ms}ms"
            )
            if r.error_message:
                print(f"  error: {r.error_message}")
            for job in r.jobs[:3]:
                print(f"  - {job.title} ({job.location_raw or 'n/a'}, {job.remote_type})")

    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Live smoke test for Tier 1 collectors.")
    parser.add_argument(
        "--collector",
        choices=default_registry.supported_types(),
        help="Collector source_id to run.",
    )
    parser.add_argument("--token", help="ATS board token to query.")
    parser.add_argument("--url", help="Feed URL (used with --collector feed).")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Run against default public smoke boards for all registered ATS collectors.",
    )
    parser.add_argument("--json", action="store_true", help="Print output as JSON.")
    args = parser.parse_args()

    if args.all:
        boards = [
            BoardConfig(ats_type=ats_type, ats_token=token)
            for ats_type, token in DEFAULT_SMOKE_BOARDS
        ]
    elif args.collector and (args.token or args.url):
        boards = [
            BoardConfig(
                ats_type=args.collector,
                ats_token=args.token or "feed",
                board_url=args.url,
            )
        ]
    else:
        parser.error("Provide --all or --collector with --token / --url.")

    return asyncio.run(_run_smoke(boards, as_json=args.json))


if __name__ == "__main__":
    raise SystemExit(main())
