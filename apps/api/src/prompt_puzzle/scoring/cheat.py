"""Rejects prompts that simply contain the answer."""

from collections.abc import Iterable

from prompt_puzzle.scoring.text import compact


def contains_answer(prompt: str, answers: Iterable[str]) -> bool:
    """True if any known answer appears in the prompt, ignoring width, case and spacing."""
    text = compact(prompt)
    return any(answer_text and answer_text in text for answer_text in map(compact, answers))
