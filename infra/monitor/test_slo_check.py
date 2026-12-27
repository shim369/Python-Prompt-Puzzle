import pytest

from slo_check import evaluate, render

QUIET: dict[str, float | None] = {"requests": 0, "submission_p95_ms": None}


def _breaches(**row: float) -> list[str]:
    return [c.name for c in evaluate(QUIET | row) if not c.ok]


def test_no_traffic_is_fine() -> None:
    assert _breaches() == []


@pytest.mark.parametrize(
    ("row", "breach"),
    [
        ({"requests": 100, "server_errors": 5}, "Server errors (6 h)"),
        ({"submissions": 5, "submission_p95_ms": 8001}, "Submission p95 (6 h)"),
        ({"upstream_429": 5}, "Upstream 429s (6 h)"),
        ({"upstream_failures": 5}, "Other upstream failures (6 h)"),
        ({"quota_reached": 1}, "Free-tier limit reached (6 h)"),
        ({"error_logs": 1}, "Error logs (6 h)"),
        ({"db_unready": 5}, "Database not ready (6 h)"),
        ({"tokens_24h": 400_000}, "Game tokens (24 h)"),
        ({"log_mb_24h": 80}, "Log volume, MB (24 h)"),
    ],
)
def test_each_threshold(row: dict[str, float], breach: str) -> None:
    assert _breaches(**row) == [breach]


def test_small_samples_do_not_alert() -> None:
    assert _breaches(requests=4, server_errors=4) == []
    assert _breaches(submissions=4, submission_p95_ms=60_000) == []
    # Many errors, but a small share of a busy period.
    assert _breaches(requests=1000, server_errors=10) == []


def test_render_marks_breaches() -> None:
    text = render(evaluate(QUIET | {"error_logs": 2}))
    assert "| Error logs (6 h) | 2 | < 1 | **BREACH** |" in text
    assert text.count("| ok |") == 8
