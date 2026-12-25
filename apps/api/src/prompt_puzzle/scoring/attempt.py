"""One scored attempt: generate, check the rule, ask the grader, repeat for every run.

The game and the evaluation script share this, so evaluations measure exactly what players
get. `complete` is how a request reaches a model: the game passes the in-process gateway,
the evaluation script an HTTP client for the same gateway.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from prompt_puzzle.providers import ChatMessage, ChatRequest, ChatResult
from prompt_puzzle.scoring.judge import build_judge_request, parse_judge_reply
from prompt_puzzle.scoring.rules import Rule, Verdict, check

# Answers from this provider come from demo mode: they are shown, never scored.
DEMO_PROVIDER = "mock"

type Complete = Callable[[ChatRequest], Awaitable[ChatResult]]


@dataclass(frozen=True)
class Task:
    """What a puzzle asks, independent of where it is stored."""

    puzzle_input: str
    rule: Rule
    max_tokens: int
    runs: int
    judge_prompt: str | None
    system_prompt: str | None = None


@dataclass(frozen=True)
class Attempt:
    # The answer to show: the last generation, or the demo answer.
    result: ChatResult
    # None in demo mode.
    verdict: Verdict | None
    llm_tokens: int

    @property
    def demo(self) -> bool:
        return self.verdict is None


def compose_prompt(prompt: str, puzzle_input: str) -> str:
    """What the model sees: the player's prompt, a blank line, then the puzzle's input."""
    return f"{prompt}\n\n{puzzle_input}" if puzzle_input else prompt


def generation_request(model: str, prompt: str, task: Task) -> ChatRequest:
    user = ChatMessage(role="user", content=compose_prompt(prompt, task.puzzle_input))
    system = (ChatMessage(role="system", content=task.system_prompt),) if task.system_prompt else ()
    return ChatRequest(
        model=model,
        messages=(*system, user),
        temperature=0,
        max_tokens=task.max_tokens,
    )


def judge_verdict(content: str) -> Verdict:
    reply = parse_judge_reply(content)
    if reply is None:
        return Verdict(
            False, "judge_error", "The grader gave an unreadable answer. Please try again."
        )
    return Verdict(reply.passed, "passed" if reply.passed else "judge_rejected", reply.reason)


async def run_attempt(
    complete: Complete, task: Task, prompt: str, *, model: str, judge_model: str
) -> Attempt:
    """Every run must pass. Stops at the first failure so as not to spend quota."""
    llm_tokens = 0
    verdict: Verdict | None = None
    result: ChatResult | None = None
    for _ in range(task.runs):
        result = await complete(generation_request(model, prompt, task))
        llm_tokens += result.usage.total_tokens
        if result.provider == DEMO_PROVIDER:
            return Attempt(result, None, llm_tokens)
        verdict = check(task.rule, result.content)
        if verdict.passed and task.judge_prompt is not None:
            judged = await complete(
                build_judge_request(
                    judge_model, task.judge_prompt, task.puzzle_input, result.content
                )
            )
            llm_tokens += judged.usage.total_tokens
            if judged.provider == DEMO_PROVIDER:
                return Attempt(judged, None, llm_tokens)
            verdict = judge_verdict(judged.content)
        if not verdict.passed:
            break
    if result is None or verdict is None:
        raise ValueError("a task needs at least one run")
    return Attempt(result, verdict, llm_tokens)
