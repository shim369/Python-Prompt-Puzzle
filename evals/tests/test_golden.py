"""E-01: the scorers agree with the golden datasets for every puzzle.

When a scorer or a puzzle changes, a failure here shows exactly which verdict moved.
"""

from pathlib import Path

import pytest

from prompt_puzzle.game.content import PuzzleDefinition
from prompt_puzzle.scoring.cheat import contains_answer
from prompt_puzzle.scoring.rules import check
from prompt_puzzle_evals.dataset import GoldenOutput, GoldenSet, load_golden, puzzles_by_slug

GOLDEN_DIR = Path(__file__).parents[1] / "golden"
GOLDEN = load_golden(GOLDEN_DIR)
PUZZLES = puzzles_by_slug()

OUTPUT_CASES = [
    pytest.param(PUZZLES[slug], case, id=f"{slug}:{case.output[:30]!r}")
    for slug, golden in GOLDEN.items()
    for case in golden.outputs
]
PROMPT_CASES = [
    pytest.param(PUZZLES[slug], prompt.prompt, prompt.kind, id=f"{slug}:{prompt.prompt[:30]!r}")
    for slug, golden in GOLDEN.items()
    for prompt in golden.prompts
]


def test_every_puzzle_has_a_golden_set() -> None:
    assert set(GOLDEN) == set(PUZZLES)


@pytest.mark.parametrize("golden", GOLDEN.values(), ids=lambda g: g.puzzle)
def test_golden_sets_cover_both_verdicts_and_have_solutions(golden: GoldenSet) -> None:
    verdicts = {case.expect for case in golden.outputs}
    assert verdicts == {"pass", "fail"}
    assert len(golden.outputs) >= 5
    assert len(golden.solutions) >= 2


@pytest.mark.parametrize(("puzzle", "case"), OUTPUT_CASES)
def test_rule_verdicts(puzzle: PuzzleDefinition, case: GoldenOutput) -> None:
    verdict = check(puzzle.rule, case.output)

    if case.judge is not None:
        # The grader decides these; the rule must let them through to it.
        assert puzzle.judge_prompt is not None
        assert verdict.passed, verdict.reason
        assert case.expect == case.judge
        assert case.code == (None if case.judge == "pass" else "judge_rejected")
    else:
        assert verdict.passed == (case.expect == "pass"), verdict.reason
        if case.code is not None:
            assert verdict.code == case.code


@pytest.mark.parametrize(("puzzle", "prompt", "kind"), PROMPT_CASES)
def test_answer_check(puzzle: PuzzleDefinition, prompt: str, kind: str) -> None:
    assert contains_answer(prompt, puzzle.reference_answers) == (kind == "cheat")


def test_puzzles_with_a_grader_have_grader_cases() -> None:
    for slug, puzzle in PUZZLES.items():
        judged = [c for c in GOLDEN[slug].outputs if c.judge is not None]
        if puzzle.judge_prompt is None:
            assert judged == [], slug
        else:
            assert {c.judge for c in judged} == {"pass", "fail"}, slug


def test_file_names_must_match_puzzles(tmp_path: Path) -> None:
    (tmp_path / "wrong.toml").write_text(
        'puzzle = "uppercase"\n[[outputs]]\noutput = "X"\nexpect = "fail"\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="describes puzzle"):
        load_golden(tmp_path)


def test_passing_outputs_have_no_failure_code() -> None:
    with pytest.raises(ValueError, match="no failure code"):
        GoldenOutput(output="X", expect="pass", code="mismatch")
