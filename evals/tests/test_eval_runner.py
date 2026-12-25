import json
from collections.abc import Callable
from datetime import UTC, datetime

import httpx2
import pytest

from helpers_eval import FakeGateway, completion
from prompt_puzzle_evals.client import EvalCallError
from prompt_puzzle_evals.dataset import GoldenSet, load_golden, puzzles_by_slug
from prompt_puzzle_evals.runner import run_eval

PUZZLES = puzzles_by_slug()
GOLDEN = load_golden()
CLOCK = iter([datetime(2026, 12, 26, 1, tzinfo=UTC), datetime(2026, 12, 26, 2, tzinfo=UTC)])


def _user_text(body: dict[str, object]) -> str:
    messages = body["messages"]
    assert isinstance(messages, list)
    return str(messages[-1]["content"])


def correct(body: dict[str, object]) -> httpx2.Response:
    """Answers every puzzle correctly, and the grader always passes."""
    if "response_format" in body:
        return completion(json.dumps({"pass": True, "reason": "ok"}))
    text = _user_text(body)
    for puzzle in PUZZLES.values():
        if text.endswith(puzzle.input):
            return completion((puzzle.reference_answers or ["City plants trees"])[0])
    return completion("?")


async def test_runs_every_solution_and_records_scores() -> None:
    gateway = FakeGateway(correct)
    client = gateway.client()
    puzzles = [PUZZLES["uppercase"], PUZZLES["three-word-summary"]]

    results = await run_eval(
        client,
        models=["default", "local"],
        judge_model="judge",
        puzzles=puzzles,
        golden=GOLDEN,
        clock=lambda: next(CLOCK),
    )
    await client.aclose()

    assert results.models == ("default", "local")
    assert len(results.attempts) == 2 * (2 + 2)
    assert {a.status for a in results.attempts} == {"passed"}
    first = results.attempts[0]
    assert (first.model, first.puzzle, first.prompt, first.prompt_tokens) == (
        "default",
        "uppercase",
        "Uppercase:",
        3,
    )
    assert len(first.latencies_ms) == 1
    assert (first.usage_prompt_tokens, first.usage_completion_tokens) == (10, 2)
    summary = next(a for a in results.attempts if a.puzzle == "three-word-summary")
    assert len(summary.latencies_ms) == 2  # two runs; grader calls are not counted
    assert summary.usage_prompt_tokens == 40  # 2 generations + 2 grader calls
    # Grader calls use the judge model; generations use the model under test.
    assert {r["model"] for r in gateway.requests if "response_format" in r} == {"judge"}
    assert results.puzzle_versions.keys() == {"uppercase", "three-word-summary"}
    # The grader agrees with every golden verdict it reaches... except the "fail" ones,
    # since this fake grader passes everything.
    expected = [c.judge for c in GOLDEN["three-word-summary"].outputs if c.judge]
    assert [c.expected for c in results.judge_checks] == expected
    assert {c.actual for c in results.judge_checks} == {"pass"}


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (lambda body: completion("the quick brown fox"), "failed", "mismatch"),
        (lambda body: completion("This is a mock response.", provider="mock"), "demo", "demo_mode"),
        (
            lambda body: httpx2.Response(502, json={"error": {"code": "upstream_rejected"}}),
            "error",
            "gateway returned 502",
        ),
    ],
)
async def test_failures_demo_answers_and_errors_are_told_apart(
    answer: Callable[[dict[str, object]], httpx2.Response], status: str, code: str
) -> None:
    gateway = FakeGateway(answer)
    client = gateway.client()

    results = await run_eval(
        client,
        models=["default"],
        judge_model="judge",
        puzzles=[PUZZLES["uppercase"]],
        golden=GOLDEN,
    )
    await client.aclose()

    assert {(a.status, a.code) for a in results.attempts} == {(status, code)}


async def test_grader_checks_report_demo_and_errors() -> None:
    golden = {"three-word-summary": GOLDEN["three-word-summary"].model_copy(update={"prompts": ()})}
    for answer, actual in (
        (lambda body: completion("x", provider="mock"), "demo"),
        (lambda body: httpx2.Response(500), "error"),
        (lambda body: completion(json.dumps({"pass": False, "reason": "no"})), "fail"),
    ):
        client = FakeGateway(answer).client()
        results = await run_eval(
            client,
            models=["default"],
            judge_model="judge",
            puzzles=[PUZZLES["three-word-summary"]],
            golden=golden,
        )
        await client.aclose()
        assert {c.actual for c in results.judge_checks} == {actual}


async def test_repeat_runs_each_prompt_several_times() -> None:
    client = FakeGateway(correct).client()
    golden: dict[str, GoldenSet] = {"capital-city": GOLDEN["capital-city"]}

    results = await run_eval(
        client,
        models=["m"],
        judge_model="j",
        puzzles=[PUZZLES["capital-city"]],
        golden=golden,
        repeat=3,
    )
    await client.aclose()

    assert len(results.attempts) == 3 * len(golden["capital-city"].solutions)


async def test_rate_limits_are_retried_after_the_given_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("prompt_puzzle_evals.client.asyncio.sleep", sleep)
    responses = [httpx2.Response(429, headers={"retry-after": "2"}), completion("Paris")]
    client = FakeGateway(lambda body: responses.pop(0)).client()
    from prompt_puzzle.providers import ChatRequest

    request = ChatRequest.model_validate(
        {"model": "m", "messages": [{"role": "user", "content": "x"}]}
    )
    assert (await client.complete(request)).content == "Paris"

    assert sleeps == [2.0]

    sleeps.clear()
    client = FakeGateway(
        lambda body: httpx2.Response(429, headers={"retry-after": "soon"})
    ).client()
    with pytest.raises(EvalCallError, match="rate limited"):
        await client.complete(request)
    await client.aclose()
    assert sleeps == [5.0, 5.0, 5.0]  # unreadable Retry-After: a default delay


async def test_pacing_spaces_out_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("prompt_puzzle_evals.client.asyncio.sleep", sleep)
    client = FakeGateway(lambda body: completion("x")).client()
    client.requests_per_minute = 60
    from prompt_puzzle.providers import ChatRequest

    request = ChatRequest.model_validate(
        {"model": "m", "messages": [{"role": "user", "content": "x"}]}
    )
    await client.complete(request)
    await client.complete(request)
    await client.aclose()

    assert len(sleeps) == 1
    assert 0.5 < sleeps[0] <= 1.0


async def test_unreachable_gateway_is_an_error() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    from prompt_puzzle.providers import ChatRequest
    from prompt_puzzle_evals.client import GatewayClient

    client = GatewayClient(
        "http://gateway.test/v1",
        "k",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(refuse)),
    )
    request = ChatRequest.model_validate(
        {"model": "m", "messages": [{"role": "user", "content": "x"}]}
    )
    with pytest.raises(EvalCallError, match="unreachable"):
        await client.complete(request)
    await client.aclose()
