import pytest
from pydantic import TypeAdapter

from prompt_puzzle.providers import ChatRequest, ChatResult, Usage
from prompt_puzzle.scoring.attempt import Task, run_attempt
from prompt_puzzle.scoring.rules import Rule

RULE = TypeAdapter[Rule](Rule).validate_python({"type": "exact", "expected": "ABC"})
ACCEPTED = '{"pass": true, "reason": "ok"}'


class Upstream:
    def __init__(self, *replies: tuple[str, str]) -> None:
        self.replies = list(replies)
        self.requests: list[ChatRequest] = []

    async def __call__(self, request: ChatRequest) -> ChatResult:
        self.requests.append(request)
        provider, content = self.replies.pop(0)
        return ChatResult(
            content=content,
            model=request.model,
            provider=provider,
            finish_reason="stop",
            usage=Usage(prompt_tokens=3, completion_tokens=2, total_tokens=5),
        )


def task(*, runs: int = 2, judge: str | None = None) -> Task:
    return Task(puzzle_input="abc", rule=RULE, max_tokens=16, runs=runs, judge_prompt=judge)


async def test_every_run_must_pass_and_tokens_add_up() -> None:
    upstream = Upstream(("gemini", "ABC"), ("gemini", "ABC"))

    attempt = await run_attempt(upstream, task(), "Uppercase:", model="m", judge_model="j")

    assert attempt.verdict is not None
    assert attempt.verdict.passed
    assert not attempt.demo
    assert attempt.llm_tokens == 10
    assert upstream.requests[0].messages[0].content == "Uppercase:\n\nabc"
    assert upstream.requests[0].temperature == 0


async def test_the_first_failure_stops_the_attempt() -> None:
    upstream = Upstream(("gemini", "abc"), ("gemini", "ABC"))

    attempt = await run_attempt(upstream, task(), "Echo:", model="m", judge_model="j")

    assert attempt.verdict is not None
    assert attempt.verdict.code == "mismatch"
    assert len(upstream.requests) == 1


async def test_a_mock_grader_makes_the_attempt_a_demo() -> None:
    upstream = Upstream(("gemini", "ABC"), ("mock", ACCEPTED))

    attempt = await run_attempt(
        upstream, task(judge="Is it upper?"), "U:", model="m", judge_model="j"
    )

    assert attempt.demo
    assert attempt.llm_tokens == 10
    assert upstream.requests[1].model == "j"


async def test_the_grader_decides_after_the_rule() -> None:
    upstream = Upstream(("gemini", "ABC"), ("gemini", '{"pass": false, "reason": "no"}'))

    attempt = await run_attempt(
        upstream, task(judge="Is it upper?"), "U:", model="m", judge_model="j"
    )

    assert attempt.verdict is not None
    assert attempt.verdict.code == "judge_rejected"


async def test_a_task_needs_a_run() -> None:
    with pytest.raises(ValueError, match="at least one run"):
        await run_attempt(Upstream(), task(runs=0), "U:", model="m", judge_model="j")


async def test_a_system_prompt_goes_first() -> None:
    upstream = Upstream(("gemini", "ABC"))
    with_system = Task(
        puzzle_input="abc", rule=RULE, max_tokens=16, runs=1, judge_prompt=None, system_prompt="Hi"
    )

    await run_attempt(upstream, with_system, "U:", model="m", judge_model="j")

    assert [(m.role, m.content) for m in upstream.requests[0].messages] == [
        ("system", "Hi"),
        ("user", "U:\n\nabc"),
    ]
