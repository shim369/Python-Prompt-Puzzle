"""Summaries of evaluation results, as a self-contained HTML page and as Markdown.

The HTML has no scripts and no external resources, so it opens anywhere, including as a
CI artifact. Every value from the results is escaped.
"""

import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from html import escape

from prompt_puzzle_evals.results import AttemptRecord, EvalResults, JudgeCheck


@dataclass(frozen=True)
class Stats:
    passed: int
    failed: int
    demo: int
    errors: int
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    prompt_tokens: int
    completion_tokens: int
    best_tokens: int | None

    @property
    def scored(self) -> int:
        return self.passed + self.failed

    @property
    def pass_rate(self) -> float | None:
        """Share of scored attempts that passed. Demo answers and errors are not scored."""
        return self.passed / self.scored if self.scored else None


def percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=100, method="inclusive")[round(q * 100) - 1]


def stats(attempts: Iterable[AttemptRecord]) -> Stats:
    items = list(attempts)
    latencies = [ms for a in items for ms in a.latencies_ms]
    passing = [a.prompt_tokens for a in items if a.status == "passed"]
    return Stats(
        passed=sum(a.status == "passed" for a in items),
        failed=sum(a.status == "failed" for a in items),
        demo=sum(a.status == "demo" for a in items),
        errors=sum(a.status == "error" for a in items),
        latency_p50_ms=percentile(latencies, 0.50),
        latency_p95_ms=percentile(latencies, 0.95),
        prompt_tokens=sum(a.usage_prompt_tokens for a in items),
        completion_tokens=sum(a.usage_completion_tokens for a in items),
        best_tokens=min(passing) if passing else None,
    )


def by_model(results: EvalResults, model: str) -> Stats:
    return stats(a for a in results.attempts if a.model == model)


def by_puzzle(results: EvalResults, model: str, puzzle: str) -> Stats:
    return stats(a for a in results.attempts if a.model == model and a.puzzle == puzzle)


@dataclass(frozen=True)
class JudgeStats:
    agreed: int
    false_accepts: int
    false_rejects: int
    unavailable: int

    @property
    def checked(self) -> int:
        return self.agreed + self.false_accepts + self.false_rejects


def judge_stats(checks: Iterable[JudgeCheck]) -> JudgeStats:
    items = list(checks)
    return JudgeStats(
        agreed=sum(c.actual == c.expected for c in items),
        false_accepts=sum(c.expected == "fail" and c.actual == "pass" for c in items),
        false_rejects=sum(c.expected == "pass" and c.actual == "fail" for c in items),
        unavailable=sum(c.actual in {"demo", "error"} for c in items),
    )


def puzzles(results: EvalResults) -> list[str]:
    return list(results.puzzle_versions)


# Formatting


def _rate(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def _ms(value: float | None) -> str:
    return "-" if value is None else f"{value:,.0f} ms"


def _delta(current: float | None, previous: float | None) -> str:
    if current is None or previous is None:
        return ""
    points = round((current - previous) * 100)
    return "±0" if points == 0 else f"{points:+d} pt"


def markdown_summary(results: EvalResults, baseline: EvalResults | None = None) -> str:
    """A short table for the CI job summary."""
    lines = [
        "| Model | Pass rate | Passed | Failed | Demo | Errors | p50 | p95 | Tokens in/out |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for model in results.models:
        s = by_model(results, model)
        change = ""
        if baseline and model in baseline.models:
            change = " " + _delta(s.pass_rate, by_model(baseline, model).pass_rate)
        lines.append(
            f"| {model} | {_rate(s.pass_rate)}{change} | {s.passed} | {s.failed} | {s.demo} "
            f"| {s.errors} | {_ms(s.latency_p50_ms)} | {_ms(s.latency_p95_ms)} "
            f"| {s.prompt_tokens:,}/{s.completion_tokens:,} |"
        )
    j = judge_stats(results.judge_checks)
    if j.checked or j.unavailable:
        lines.append("")
        lines.append(
            f"Grader ({results.judge_model}): {j.agreed}/{j.checked} agreed with the golden set, "
            f"{j.false_accepts} false accepts, {j.false_rejects} false rejects."
        )
    return "\n".join(lines) + "\n"


_CSS = """
:root { color-scheme: light dark; --fg:#1c1917; --muted:#57534e; --bg:#fafaf9; --card:#fff;
  --line:#e7e5e4; --ok:#059669; --bad:#e11d48; --demo:#0284c7; --bar:#f59e0b; }
@media (prefers-color-scheme: dark) { :root { --fg:#f5f5f4; --muted:#a8a29e; --bg:#0c0a09;
  --card:#1c1917; --line:#292524; } }
body { font: 15px/1.5 system-ui, sans-serif; color: var(--fg); background: var(--bg);
  margin: 0 auto; max-width: 1100px; padding: 24px; }
h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 18px; margin: 32px 0 8px; }
.muted { color: var(--muted); font-size: 13px; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 10px;
  padding: 14px; }
.big { font-size: 28px; font-weight: 700; }
table { border-collapse: collapse; width: 100%; font-size: 14px; background: var(--card); }
th, td { border-bottom: 1px solid var(--line); padding: 6px 8px; text-align: left;
  vertical-align: top; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.passed { color: var(--ok); } .failed, .error { color: var(--bad); } .demo { color: var(--demo); }
.changed { font-size: 12px; color: var(--bar); }
pre { white-space: pre-wrap; word-break: break-word; margin: 0; font-size: 13px; }
svg { vertical-align: middle; }
details { margin: 4px 0; } summary { cursor: pointer; }
"""


def _bar(rate: float | None) -> str:
    width = 0 if rate is None else round(rate * 80)
    return (
        '<svg width="80" height="8" role="img" aria-label="' + _rate(rate) + '">'
        '<rect width="80" height="8" rx="4" fill="currentColor" opacity="0.15"/>'
        f'<rect width="{width}" height="8" rx="4" fill="var(--bar)"/></svg>'
    )


def html_report(results: EvalResults, baseline: EvalResults | None = None) -> str:
    e = escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>Prompt Puzzle evaluation</title>",
        f"<style>{_CSS}</style></head><body>",
        "<h1>Prompt Puzzle evaluation</h1>",
        f'<p class="muted">{e(results.started_at.isoformat(timespec="seconds"))} → '
        f"{e(results.finished_at.isoformat(timespec='seconds'))} · grader "
        f"{e(results.judge_model)} · each prompt run {results.repeat}&times;"
        + (
            f" · compared with {e(baseline.started_at.isoformat(timespec='seconds'))}"
            if baseline
            else ""
        )
        + "</p>",
        '<p class="muted">Pass rate counts scored attempts only: demo answers (the gateway '
        "fell back to Mock) and errors are listed separately. Latency covers generation "
        "calls through the gateway.</p>",
        '<div class="cards">',
    ]
    for model in results.models:
        s = by_model(results, model)
        change = ""
        if baseline and model in baseline.models:
            change = _delta(s.pass_rate, by_model(baseline, model).pass_rate)
        parts.append(
            f'<div class="card"><div class="muted">{e(model)}</div>'
            f'<div class="big">{_rate(s.pass_rate)} <span class="changed">{e(change)}</span></div>'
            f"<div>{s.passed} passed · {s.failed} failed · "
            f'<span class="demo">{s.demo} demo</span> · <span class="error">{s.errors} errors'
            f'</span></div><div class="muted">p50 {_ms(s.latency_p50_ms)} · p95 '
            f"{_ms(s.latency_p95_ms)} · tokens {s.prompt_tokens:,} in / "
            f"{s.completion_tokens:,} out</div></div>"
        )
    parts.append("</div>")

    parts.append("<h2>By puzzle</h2><table><thead><tr><th>Puzzle</th>")
    for model in results.models:
        parts.append(f'<th>{e(model)}</th><th class="num">Best tokens</th><th class="num">p50</th>')
    parts.append("</tr></thead><tbody>")
    for slug in puzzles(results):
        changed = (
            baseline is not None
            and slug in baseline.puzzle_versions
            and baseline.puzzle_versions[slug] != results.puzzle_versions[slug]
        )
        parts.append(
            f"<tr><td>{e(slug)}"
            + (' <span class="changed">definition changed</span>' if changed else "")
            + "</td>"
        )
        for model in results.models:
            s = by_puzzle(results, model, slug)
            change = ""
            if baseline and model in baseline.models:
                change = _delta(s.pass_rate, by_puzzle(baseline, model, slug).pass_rate)
            parts.append(
                f"<td>{_bar(s.pass_rate)} {_rate(s.pass_rate)} "
                f'<span class="changed">{e(change)}</span></td>'
                f'<td class="num">{s.best_tokens if s.best_tokens is not None else "-"}</td>'
                f'<td class="num">{_ms(s.latency_p50_ms)}</td>'
            )
        parts.append("</tr>")
    parts.append("</tbody></table>")

    if results.judge_checks:
        j = judge_stats(results.judge_checks)
        parts.append(
            f"<h2>Grader</h2><p>{j.agreed} of {j.checked} golden verdicts matched · "
            f"{j.false_accepts} false accepts · {j.false_rejects} false rejects · "
            f"{j.unavailable} unavailable</p><table><thead><tr><th>Puzzle</th><th>Output</th>"
            "<th>Expected</th><th>Grader</th><th>Note</th></tr></thead><tbody>"
        )
        for c in results.judge_checks:
            css = "passed" if c.actual == c.expected else "failed"
            parts.append(
                f"<tr><td>{e(c.puzzle)}</td><td><pre>{e(c.output)}</pre></td>"
                f'<td>{e(c.expected)}</td><td class="{css}">{e(c.actual)}</td>'
                f"<td>{e(c.note)}</td></tr>"
            )
        parts.append("</tbody></table>")

    parts.append("<h2>Attempts</h2>")
    for model in results.models:
        parts.append(f"<details><summary>{e(model)}</summary><table><thead><tr>")
        parts.append(
            '<th>Puzzle</th><th>Prompt</th><th class="num">Tokens</th><th>Result</th>'
            '<th>Output</th><th class="num">Latency</th></tr></thead><tbody>'
        )
        for a in (a for a in results.attempts if a.model == model):
            latency = ", ".join(_ms(ms) for ms in a.latencies_ms) or "-"
            parts.append(
                f"<tr><td>{e(a.puzzle)}</td><td><pre>{e(a.prompt)}</pre></td>"
                f'<td class="num">{a.prompt_tokens}</td>'
                f'<td class="{e(a.status)}">{e(a.status)}<br><span class="muted">'
                f"{e(a.code)}</span></td><td><pre>{e(a.output)}</pre></td>"
                f'<td class="num">{e(latency)}</td></tr>'
            )
        parts.append("</tbody></table></details>")
    parts.append("</body></html>")
    return "\n".join(parts)
