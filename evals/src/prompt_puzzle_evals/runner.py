"""Runs every solution prompt against every model, the same way the game scores players."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

import structlog

from prompt_puzzle.game.content import PuzzleDefinition
from prompt_puzzle.scoring.attempt import DEMO_PROVIDER, Task, judge_verdict, run_attempt
from prompt_puzzle.scoring.judge import build_judge_request
from prompt_puzzle.scoring.rules import check
from prompt_puzzle.scoring.tokens import count_tokens
from prompt_puzzle_evals.client import EvalCallError, GatewayClient
from prompt_puzzle_evals.dataset import GoldenSet
from prompt_puzzle_evals.results import (
    AttemptRecord,
    EvalResults,
    JudgeCheck,
    Status,
    puzzle_version,
)

logger = structlog.stdlib.get_logger(__name__)

MAX_OUTPUT_CHARS = 500


def task_for(puzzle: PuzzleDefinition) -> Task:
    return Task(
        puzzle_input=puzzle.input,
        rule=puzzle.rule,
        max_tokens=puzzle.max_tokens,
        runs=puzzle.run_count,
        judge_prompt=puzzle.judge_prompt,
        system_prompt=puzzle.system_prompt,
    )


async def run_eval(
    client: GatewayClient,
    *,
    models: Sequence[str],
    judge_model: str,
    puzzles: Sequence[PuzzleDefinition],
    golden: dict[str, GoldenSet],
    repeat: int = 1,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> EvalResults:
    started_at = clock()
    attempts: list[AttemptRecord] = []
    for model in models:
        for puzzle in puzzles:
            for prompt in golden[puzzle.slug].solutions:
                for _ in range(repeat):
                    attempts.append(await _attempt(client, model, judge_model, puzzle, prompt))
    checks = [
        check_result
        for puzzle in puzzles
        if puzzle.judge_prompt is not None
        for check_result in await _judge_checks(client, judge_model, puzzle, golden[puzzle.slug])
    ]
    return EvalResults(
        started_at=started_at,
        finished_at=clock(),
        models=tuple(models),
        judge_model=judge_model,
        repeat=repeat,
        puzzle_versions={p.slug: puzzle_version(p) for p in puzzles},
        attempts=tuple(attempts),
        judge_checks=tuple(checks),
    )


async def _attempt(
    client: GatewayClient, model: str, judge_model: str, puzzle: PuzzleDefinition, prompt: str
) -> AttemptRecord:
    before = len(client.records)
    status: Status
    try:
        attempt = await run_attempt(
            client.complete, task_for(puzzle), prompt, model=model, judge_model=judge_model
        )
    except EvalCallError as error:
        status, code, output = "error", str(error), ""
    else:
        output = attempt.result.content[:MAX_OUTPUT_CHARS]
        if attempt.verdict is None:
            status, code = "demo", "demo_mode"
        else:
            status = "passed" if attempt.verdict.passed else "failed"
            code = attempt.verdict.code
    calls = client.records[before:]
    logger.info("eval_attempt", model=model, puzzle=puzzle.slug, status=status, code=code)
    return AttemptRecord(
        model=model,
        puzzle=puzzle.slug,
        prompt=prompt,
        prompt_tokens=count_tokens(prompt),
        status=status,
        code=code,
        output=output,
        latencies_ms=tuple(round(c.latency_ms, 1) for c in calls if c.kind == "generation"),
        usage_prompt_tokens=sum(c.prompt_tokens for c in calls),
        usage_completion_tokens=sum(c.completion_tokens for c in calls),
    )


async def _judge_checks(
    client: GatewayClient, judge_model: str, puzzle: PuzzleDefinition, golden: GoldenSet
) -> list[JudgeCheck]:
    """Does the grader agree with the golden verdicts? Only outputs the rule passes reach it."""
    assert puzzle.judge_prompt is not None  # noqa: S101 - callers filter
    results: list[JudgeCheck] = []
    for case in golden.outputs:
        if case.judge is None or not check(puzzle.rule, case.output).passed:
            continue
        request = build_judge_request(judge_model, puzzle.judge_prompt, puzzle.input, case.output)
        try:
            reply = await client.complete(request)
        except EvalCallError:
            actual = "error"
        else:
            if reply.provider == DEMO_PROVIDER:
                actual = "demo"
            else:
                actual = "pass" if judge_verdict(reply.content).passed else "fail"
        results.append(
            JudgeCheck(
                judge_model=judge_model,
                puzzle=puzzle.slug,
                output=case.output,
                expected=case.judge,
                actual=actual,
                note=case.note,
            )
        )
    return results
