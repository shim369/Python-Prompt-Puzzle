"""Prompt length in tokens: the game's score."""

from functools import cache

import tiktoken

ENCODING = "o200k_base"


@cache
def _encoding() -> tiktoken.Encoding:
    # The vocabulary is downloaded on first use and verified against a known hash.
    # The Docker image ships it, so production never downloads it.
    return tiktoken.get_encoding(ENCODING)


def load_tokenizer() -> None:
    """Load the vocabulary now, so the first scored prompt is not slow."""
    _encoding()


def count_tokens(text: str) -> int:
    return len(_encoding().encode(text, disallowed_special=()))
