"""prompt-puzzle-eval: run evaluations through the gateway and write reports.

The gateway API key comes from PP_EVAL_API_KEY, never from the command line.
"""

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from prompt_puzzle_evals.client import GatewayClient
from prompt_puzzle_evals.dataset import DEFAULT_GOLDEN_DIR, load_golden, puzzles_by_slug
from prompt_puzzle_evals.report import html_report, markdown_summary
from prompt_puzzle_evals.results import EvalResults
from prompt_puzzle_evals.runner import run_eval

API_KEY_ENV = "PP_EVAL_API_KEY"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prompt-puzzle-eval", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the solution prompts against models")
    run.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    run.add_argument("--model", action="append", dest="models", help="repeatable; default: default")
    run.add_argument("--judge-model", default="default")
    run.add_argument("--puzzle", action="append", dest="puzzles", help="repeatable; default: all")
    run.add_argument("--repeat", type=int, default=1, help="runs per prompt (default 1)")
    run.add_argument(
        "--rpm", type=float, default=8, help="requests per minute, 0 for no pacing (default 8)"
    )
    run.add_argument("--golden-dir", type=Path, default=DEFAULT_GOLDEN_DIR)
    run.add_argument("--baseline", type=Path, help="results.json of an earlier run to compare")
    run.add_argument("--out", type=Path, help="default: evals/reports/<UTC time>")

    report = commands.add_parser("report", help="render the report of an earlier run again")
    report.add_argument("results", type=Path)
    report.add_argument("--baseline", type=Path)
    report.add_argument("--out", type=Path)
    return parser


def _load(path: Path) -> EvalResults:
    return EvalResults.model_validate_json(path.read_text(encoding="utf-8"))


def _write(out: Path, results: EvalResults, baseline: EvalResults | None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(results.model_dump_json(indent=2), encoding="utf-8")
    (out / "report.html").write_text(html_report(results, baseline), encoding="utf-8")
    (out / "summary.md").write_text(markdown_summary(results, baseline), encoding="utf-8")
    sys.stdout.write(markdown_summary(results, baseline))
    sys.stdout.write(f"\nReport: {out / 'report.html'}\n")


async def _run(args: argparse.Namespace) -> int:
    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        sys.stderr.write(f"error: set {API_KEY_ENV} to a gateway API key\n")
        return 2
    catalogue = puzzles_by_slug()
    golden = load_golden(args.golden_dir)
    slugs = args.puzzles or list(catalogue)
    unknown = [s for s in slugs if s not in catalogue or s not in golden]
    if unknown:
        sys.stderr.write(f"error: no puzzle or golden set for: {', '.join(unknown)}\n")
        return 2
    baseline = _load(args.baseline) if args.baseline else None
    client = GatewayClient(args.base_url, api_key, requests_per_minute=args.rpm)
    try:
        results = await run_eval(
            client,
            models=args.models or ["default"],
            judge_model=args.judge_model,
            puzzles=[catalogue[s] for s in slugs],
            golden=golden,
            repeat=args.repeat,
        )
    finally:
        await client.aclose()
    stamp = results.started_at.strftime("%Y%m%dT%H%M%SZ")
    _write(args.out or Path("evals/reports") / stamp, results, baseline)
    # Errors mean the evaluation itself is incomplete; low pass rates are for people to judge.
    return 1 if any(a.status == "error" for a in results.attempts) else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "report":
        results = _load(args.results)
        baseline = _load(args.baseline) if args.baseline else None
        _write(args.out or args.results.parent, results, baseline)
        return 0
    if args.repeat < 1:
        sys.stderr.write("error: --repeat must be at least 1\n")
        return 2
    return asyncio.run(_run(args))


__all__ = ["main"]
