"""Puzzle definitions.

puzzles.toml seeds the database; after that the database is the source of truth, edited
through the admin API. `prompt-puzzle export-puzzles` writes it back as TOML for review.
"""

import tomllib
from importlib.resources import files
from typing import Annotated, Literal, Self

import tomli_w
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from prompt_puzzle.scoring.rules import Rule, WordCountRule

Language = Literal["en", "ja"]
LANGUAGES: tuple[Language, ...] = ("en", "ja")
MAX_PROMPT_TEMPLATE_CHARS = 4_000

# Surrounding whitespace is dropped, so the same text always makes the same version.
PromptTemplate = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PROMPT_TEMPLATE_CHARS),
]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class LocalizedText(_Model):
    title: Annotated[str, Field(min_length=1, max_length=100)]
    description: Annotated[str, Field(min_length=1, max_length=1_000)]
    output_format: Annotated[str, Field(min_length=1, max_length=300)]


class PuzzleDefinition(_Model):
    slug: Annotated[str, Field(pattern=r"^[a-z0-9-]{1,50}$")]
    difficulty: Annotated[int, Field(ge=1, le=3)]
    sort_order: int
    published: bool = True
    input: Annotated[str, Field(max_length=2_000)]
    max_tokens: Annotated[int, Field(ge=1, le=1_024)] = 64
    rule: Rule
    # Answers and near-answers. A prompt that contains one is disqualified. The first one
    # must pass `rule` (checked by the tests).
    reference_answers: Annotated[list[str], Field(max_length=10)] = []
    # Sent as a system message before the player's prompt. Most puzzles have none.
    system_prompt: PromptTemplate | None = None
    # The judge's system prompt. Only for puzzles that rules alone cannot decide.
    judge_prompt: PromptTemplate | None = None
    runs: Annotated[int | None, Field(ge=1, le=3)] = None
    texts: dict[Language, LocalizedText]

    @model_validator(mode="after")
    def _check(self) -> Self:
        if set(self.texts) != set(LANGUAGES):
            raise ValueError(f"texts must have exactly {LANGUAGES}")
        if isinstance(self.rule, WordCountRule) and self.judge_prompt is None:
            raise ValueError("a word_count rule needs a judge_prompt to check the content")
        return self

    @property
    def run_count(self) -> int:
        """LLM-judged puzzles run twice by default, because the judge itself can waver."""
        if self.runs is not None:
            return self.runs
        return 2 if self.judge_prompt else 1


class _File(_Model):
    puzzles: list[PuzzleDefinition]


def load_definitions(text: str | None = None) -> list[PuzzleDefinition]:
    if text is None:
        text = files("prompt_puzzle.game").joinpath("puzzles.toml").read_text(encoding="utf-8")
    puzzles = _File.model_validate(tomllib.loads(text)).puzzles
    slugs = [p.slug for p in puzzles]
    if len(set(slugs)) != len(slugs):
        raise ValueError("puzzle slugs must be unique")
    return puzzles


_HEADER = """\
# Puzzle definitions. Seed an empty database with: uv run --env-file .env prompt-puzzle setup-game
#
# The model receives the puzzle's system prompt (if any), then the player's prompt, a blank
# line and `input`. Inputs must not contain personal data: on Gemini's free tier, Google may
# read them.

"""


def dump_definitions(definitions: list[PuzzleDefinition]) -> str:
    """TOML that load_definitions reads back to the same definitions."""
    data = {
        "puzzles": [
            d.model_dump(mode="json", by_alias=True, exclude_none=True) for d in definitions
        ]
    }
    return _HEADER + tomli_w.dumps(data, multiline_strings=True)
