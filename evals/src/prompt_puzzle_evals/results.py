"""Evaluation results: what was run and what happened, saved as JSON next to the report."""

import hashlib
import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from prompt_puzzle.game.content import PuzzleDefinition

RESULTS_VERSION = 1

type Status = Literal["passed", "failed", "demo", "error"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AttemptRecord(_Model):
    model: str
    puzzle: str
    prompt: str
    # The player's score for this prompt.
    prompt_tokens: int
    status: Status
    code: str
    output: str
    # One entry per generation call; grader calls are not included.
    latencies_ms: tuple[float, ...] = ()
    usage_prompt_tokens: int = 0
    usage_completion_tokens: int = 0


class JudgeCheck(_Model):
    judge_model: str
    puzzle: str
    output: str
    expected: Literal["pass", "fail"]
    actual: Literal["pass", "fail", "demo", "error"]
    note: str = ""


class EvalResults(_Model):
    version: int = RESULTS_VERSION
    started_at: datetime
    finished_at: datetime
    models: tuple[str, ...]
    judge_model: str
    repeat: int
    # A short hash of each puzzle's definition, to spot what changed between runs.
    puzzle_versions: dict[str, str]
    attempts: tuple[AttemptRecord, ...]
    judge_checks: tuple[JudgeCheck, ...] = ()


def puzzle_version(puzzle: PuzzleDefinition) -> str:
    """Changes whenever anything that affects scoring changes: input, rule, grader, limits."""
    material: dict[str, object] = {
        "input": puzzle.input,
        "rule": puzzle.rule.model_dump(mode="json", by_alias=True),
        "max_tokens": puzzle.max_tokens,
        "runs": puzzle.run_count,
        "judge_prompt": puzzle.judge_prompt,
        "reference_answers": puzzle.reference_answers,
    }
    # Added only when set, so that puzzles without one keep their earlier hashes.
    if puzzle.system_prompt is not None:
        material["system_prompt"] = puzzle.system_prompt
    encoded = json.dumps(material, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()[:12]
