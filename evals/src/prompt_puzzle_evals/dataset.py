"""Golden datasets: per puzzle, outputs the scorer must pass or fail, and prompts to try.

One TOML file per puzzle in evals/golden/. See evals/README.md for the format.
"""

import tomllib
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from prompt_puzzle.game.content import PuzzleDefinition, load_definitions

DEFAULT_GOLDEN_DIR = Path("evals/golden")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class GoldenOutput(_Model):
    """A model output and the verdict the scorer must give it."""

    output: Annotated[str, Field(max_length=2000)]
    expect: Literal["pass", "fail"]
    # The reason code a failing output must get, when it matters.
    code: str | None = None
    # For puzzles with a grader: what the grader must say, if the rule passes.
    judge: Literal["pass", "fail"] | None = None
    note: Annotated[str, Field(max_length=200)] = ""

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.expect == "pass" and self.code is not None:
            raise ValueError("a passing output has no failure code")
        return self


class GoldenPrompt(_Model):
    """A player prompt. Solutions are tried against models; cheats must be disqualified."""

    prompt: Annotated[str, Field(min_length=1, max_length=500)]
    kind: Literal["solution", "cheat"]
    note: Annotated[str, Field(max_length=200)] = ""


class GoldenSet(_Model):
    puzzle: str
    outputs: Annotated[tuple[GoldenOutput, ...], Field(min_length=1)]
    prompts: tuple[GoldenPrompt, ...] = ()

    @property
    def solutions(self) -> list[str]:
        return [p.prompt for p in self.prompts if p.kind == "solution"]


def load_golden(directory: Path = DEFAULT_GOLDEN_DIR) -> dict[str, GoldenSet]:
    """All golden sets, by puzzle slug. A file's name must be its puzzle's slug."""
    sets: dict[str, GoldenSet] = {}
    for path in sorted(directory.glob("*.toml")):
        golden = GoldenSet.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
        if golden.puzzle != path.stem:
            raise ValueError(f"{path.name} describes puzzle {golden.puzzle!r}")
        sets[golden.puzzle] = golden
    return sets


def puzzles_by_slug() -> dict[str, PuzzleDefinition]:
    return {p.slug: p for p in load_definitions()}
