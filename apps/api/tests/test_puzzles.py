"""The shipped puzzles.toml is valid and consistent with its own rules."""

import pytest
from pydantic import ValidationError

from prompt_puzzle.game.content import PuzzleDefinition, load_definitions
from prompt_puzzle.scoring.rules import check

PUZZLES = load_definitions()


def test_ten_puzzles_with_both_languages() -> None:
    assert len(PUZZLES) == 10
    assert all(set(p.texts) == {"en", "ja"} for p in PUZZLES)
    assert len({p.sort_order for p in PUZZLES}) == 10


@pytest.mark.parametrize(
    "puzzle", [p for p in PUZZLES if p.reference_answers], ids=lambda p: p.slug
)
def test_the_first_reference_answer_passes(puzzle: PuzzleDefinition) -> None:
    assert check(puzzle.rule, puzzle.reference_answers[0]).passed


def test_llm_judged_puzzles_run_twice() -> None:
    judged = [p for p in PUZZLES if p.judge_prompt]

    assert judged
    assert all(p.run_count == 2 for p in judged)
    assert all(p.run_count == 1 for p in PUZZLES if not p.judge_prompt)


def test_word_count_needs_a_judge() -> None:
    with pytest.raises(ValidationError, match="judge_prompt"):
        PuzzleDefinition.model_validate(
            {
                "slug": "x",
                "difficulty": 1,
                "sort_order": 1,
                "input": "text",
                "rule": {"type": "word_count", "count": 3},
                "texts": {
                    lang: {"title": "t", "description": "d", "output_format": "o"}
                    for lang in ("en", "ja")
                },
            }
        )


def test_duplicate_slugs_are_rejected() -> None:
    entry = """
[[puzzles]]
slug = "same"
difficulty = 1
sort_order = 1
input = "x"
rule = { type = "exact", expected = "X" }
texts.en = { title = "t", description = "d", output_format = "o" }
texts.ja = { title = "t", description = "d", output_format = "o" }
"""
    with pytest.raises(ValueError, match="unique"):
        load_definitions(entry * 2)
