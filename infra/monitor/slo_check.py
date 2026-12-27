"""Compares recent production logs with the thresholds in docs/ops/slo.md.

Run every six hours by GitHub Actions; a breach fails the run, and GitHub emails the owner.
Azure's own log alerts are billed per rule, so they are not used (docs/adr/0019).

Needs LOG_WORKSPACE_ID and LOG_TOKEN (a token for https://api.loganalytics.io).
"""

import json
import os
import sys
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass

# One row. Request-level figures cover 6 hours; daily quotas and the log cap cover 24.
QUERY = """
let app = ContainerAppConsoleLogs_CL
| where TimeGenerated > ago(24h) and ContainerAppName_s == 'prompt-puzzle-api'
| extend r = parse_json(Log_s)
| extend event = tostring(r.event), level = tostring(r.level), reason = tostring(r.reason),
    path = tostring(r.path), status = toint(r.status), ms = todouble(r.duration_ms);
let recent = app | where TimeGenerated > ago(6h);
let requests = recent | where event == 'http_request' and path !in ('/healthz', '/readyz');
let submissions = requests | where path endswith '/submissions' and status == 200;
print
    requests = toscalar(requests | count),
    server_errors = toscalar(requests | where status >= 500 | count),
    submissions = toscalar(submissions | count),
    submission_p95_ms = toscalar(submissions | summarize percentile(ms, 95)),
    upstream_429 = toscalar(recent | where event == 'demo_mode'
        and reason == 'rate_limited' | count),
    upstream_failures = toscalar(recent | where event == 'demo_mode'
        and reason !in ('rate_limited', 'upstream_quota_reached') | count),
    quota_reached = toscalar(recent | where event == 'demo_mode'
        and reason == 'upstream_quota_reached' | count),
    error_logs = toscalar(recent | where level in ('error', 'critical') | count),
    db_unready = toscalar(recent | where event == 'readiness_check_failed' | count),
    tokens_24h = toscalar(app | where event == 'submission' | summarize sum(tolong(r.llm_tokens))),
    log_mb_24h = toscalar(union ContainerAppConsoleLogs_CL, ContainerAppSystemLogs_CL
        | where TimeGenerated > ago(24h) | summarize sum(_BilledSize) / 1e6)
"""

MIN_SAMPLES = 5  # fewer requests than this say little about a rate or a percentile


@dataclass(frozen=True)
class Check:
    name: str
    value: str
    threshold: str
    ok: bool


def evaluate(row: Mapping[str, float | None]) -> list[Check]:
    def number(key: str) -> float:
        return float(row.get(key) or 0)

    requests, errors = number("requests"), number("server_errors")
    rate = errors / requests if requests else 0.0
    p95, submissions = number("submission_p95_ms"), number("submissions")

    def limit(name: str, key: str, below: int) -> Check:
        return Check(name, f"{number(key):,.0f}", f"< {below:,}", number(key) < below)

    return [
        Check(
            "Server errors (6 h)",
            f"{errors:.0f} of {requests:.0f} ({rate:.1%})",
            f"< 2%, or fewer than {MIN_SAMPLES}",
            errors < MIN_SAMPLES or rate < 0.02,
        ),
        Check(
            "Submission p95 (6 h)",
            f"{p95:,.0f} ms from {submissions:.0f}",
            f"<= 8,000 ms, from {MIN_SAMPLES} on",
            submissions < MIN_SAMPLES or p95 <= 8_000,
        ),
        limit("Upstream 429s (6 h)", "upstream_429", 5),
        limit("Other upstream failures (6 h)", "upstream_failures", 5),
        limit("Free-tier limit reached (6 h)", "quota_reached", 1),
        limit("Error logs (6 h)", "error_logs", 1),
        limit("Database not ready (6 h)", "db_unready", 5),
        # 80% of the gateway's own daily limit, and of the workspace's daily cap.
        limit("Game tokens (24 h)", "tokens_24h", 400_000),
        limit("Log volume, MB (24 h)", "log_mb_24h", 80),
    ]


def render(checks: list[Check]) -> str:
    lines = ["| Check | Value | Threshold | |", "| --- | --- | --- | --- |"]
    lines += [
        f"| {c.name} | {c.value} | {c.threshold} | {'ok' if c.ok else '**BREACH**'} |"
        for c in checks
    ]
    return "\n".join(lines) + "\n"


def fetch(workspace_id: str, token: str) -> dict[str, float | None]:
    request = urllib.request.Request(
        f"https://api.loganalytics.io/v1/workspaces/{workspace_id}/query",
        data=json.dumps({"query": QUERY}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
        table = json.load(response)["tables"][0]
    return dict(zip((c["name"] for c in table["columns"]), table["rows"][0], strict=True))


def main() -> int:
    checks = evaluate(fetch(os.environ["LOG_WORKSPACE_ID"], os.environ["LOG_TOKEN"]))
    sys.stdout.write(render(checks))
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
