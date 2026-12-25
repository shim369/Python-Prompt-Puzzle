from datetime import UTC, datetime

from prompt_puzzle_evals.report import (
    by_model,
    html_report,
    judge_stats,
    markdown_summary,
    percentile,
)
from prompt_puzzle_evals.results import AttemptRecord, EvalResults, JudgeCheck


def attempt(
    status: str,
    *,
    model: str = "default",
    puzzle: str = "uppercase",
    tokens: int = 3,
    latency: float = 100.0,
    output: str = "OUT",
) -> AttemptRecord:
    return AttemptRecord.model_validate(
        {
            "model": model,
            "puzzle": puzzle,
            "prompt": "Uppercase:",
            "prompt_tokens": tokens,
            "status": status,
            "code": "passed" if status == "passed" else "mismatch",
            "output": output,
            "latencies_ms": [latency],
            "usage_prompt_tokens": 10,
            "usage_completion_tokens": 2,
        }
    )


def results(
    *attempts: AttemptRecord,
    versions: dict[str, str] | None = None,
    checks: tuple[JudgeCheck, ...] = (),
) -> EvalResults:
    return EvalResults(
        started_at=datetime(2026, 12, 26, tzinfo=UTC),
        finished_at=datetime(2026, 12, 26, 0, 5, tzinfo=UTC),
        models=tuple(dict.fromkeys(a.model for a in attempts)),
        judge_model="default",
        repeat=1,
        puzzle_versions=versions or {"uppercase": "aaa"},
        attempts=attempts,
        judge_checks=checks,
    )


def test_pass_rate_ignores_demo_answers_and_errors() -> None:
    stats = by_model(
        results(
            attempt("passed", tokens=5),
            attempt("passed", tokens=3),
            attempt("failed"),
            attempt("demo"),
            attempt("error"),
        ),
        "default",
    )

    assert (stats.passed, stats.failed, stats.demo, stats.errors) == (2, 1, 1, 1)
    assert stats.pass_rate == 2 / 3
    assert stats.best_tokens == 3
    assert (stats.prompt_tokens, stats.completion_tokens) == (50, 10)


def test_no_scored_attempts_means_no_pass_rate() -> None:
    assert by_model(results(attempt("demo")), "default").pass_rate is None


def test_percentiles() -> None:
    assert percentile([], 0.5) is None
    assert percentile([7.0], 0.95) == 7.0
    assert percentile([float(v) for v in range(1, 101)], 0.5) == 50.5
    assert percentile([float(v) for v in range(1, 101)], 0.95) == 95.05


def test_grader_agreement() -> None:
    def check(expected: str, actual: str) -> JudgeCheck:
        return JudgeCheck.model_validate(
            {
                "judge_model": "j",
                "puzzle": "p",
                "output": "o",
                "expected": expected,
                "actual": actual,
            }
        )

    stats = judge_stats(
        [check("pass", "pass"), check("fail", "pass"), check("pass", "fail"), check("fail", "demo")]
    )

    assert (stats.agreed, stats.false_accepts, stats.false_rejects, stats.unavailable) == (
        1,
        1,
        1,
        1,
    )
    assert stats.checked == 3


def test_markdown_summary_compares_with_a_baseline() -> None:
    current = results(attempt("passed"), attempt("passed"))
    baseline = results(attempt("passed"), attempt("failed"))

    summary = markdown_summary(current, baseline)

    assert "| default | 100% +50 pt | 2 | 0 | 0 | 0 | 100 ms | 100 ms | 20/4 |" in summary


def test_html_report_escapes_everything_and_needs_no_scripts() -> None:
    nasty = '<script>alert("x")</script>'
    report = html_report(
        results(
            attempt("passed", output=nasty),
            attempt("failed", model="local<b>"),
            checks=(
                JudgeCheck.model_validate(
                    {
                        "judge_model": "j",
                        "puzzle": "p",
                        "output": nasty,
                        "expected": "fail",
                        "actual": "pass",
                        "note": nasty,
                    }
                ),
            ),
        )
    )

    assert "<script" not in report
    assert "&lt;script&gt;" in report
    assert "local&lt;b&gt;" in report
    assert "http" not in report  # no external resources
    assert "1 false accepts" in report


def test_html_report_flags_changed_puzzles_and_deltas() -> None:
    current = results(attempt("passed"), versions={"uppercase": "new"})
    baseline = results(attempt("failed"), versions={"uppercase": "old"})

    report = html_report(current, baseline)

    assert "definition changed" in report
    assert "+100 pt" in report
    assert "compared with" in report
