import json
from pathlib import Path

import httpx2
import pytest

from helpers_eval import completion
from prompt_puzzle_evals import cli
from prompt_puzzle_evals.client import GatewayClient


@pytest.fixture
def fake_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every answer is wrong, except that calls with a grader schema pass."""

    def answer(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if "response_format" in body:
            return completion(json.dumps({"pass": True, "reason": "ok"}))
        return completion("Paris")

    original = GatewayClient.__post_init__

    def with_transport(self: GatewayClient) -> None:
        self.http_client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
        original(self)

    monkeypatch.setattr(GatewayClient, "__post_init__", with_transport)


def test_run_writes_results_report_and_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_gateway: None,
) -> None:
    monkeypatch.setenv("PP_EVAL_API_KEY", "pp_test")
    out = tmp_path / "run"

    code = cli.main(
        [
            "run",
            "--puzzle",
            "capital-city",
            "--puzzle",
            "uppercase",
            "--rpm",
            "0",
            "--out",
            str(out),
        ]
    )

    assert code == 0
    assert {p.name for p in out.iterdir()} == {"results.json", "report.html", "summary.md"}
    printed = capsys.readouterr().out
    assert "| default | 50% |" in printed
    assert "pp_test" not in printed + (out / "results.json").read_text()

    rerendered = tmp_path / "again"
    assert (
        cli.main(
            [
                "report",
                str(out / "results.json"),
                "--baseline",
                str(out / "results.json"),
                "--out",
                str(rerendered),
            ]
        )
        == 0
    )
    assert "±0" in (rerendered / "summary.md").read_text()


def test_run_needs_an_api_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("PP_EVAL_API_KEY", raising=False)

    assert cli.main(["run"]) == 2
    assert "PP_EVAL_API_KEY" in capsys.readouterr().err


def test_run_rejects_unknown_puzzles_and_bad_repeats(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PP_EVAL_API_KEY", "pp_test")

    assert cli.main(["run", "--puzzle", "nope"]) == 2
    assert cli.main(["run", "--repeat", "0"]) == 2
    assert "nope" in capsys.readouterr().err


def test_errors_make_the_run_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PP_EVAL_API_KEY", "pp_test")
    original = GatewayClient.__post_init__

    def broken(self: GatewayClient) -> None:
        self.http_client = httpx2.AsyncClient(
            transport=httpx2.MockTransport(lambda r: httpx2.Response(503))
        )
        original(self)

    monkeypatch.setattr(GatewayClient, "__post_init__", broken)

    assert cli.main(["run", "--puzzle", "uppercase", "--rpm", "0", "--out", str(tmp_path)]) == 1
