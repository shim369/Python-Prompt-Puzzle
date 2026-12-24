"""Text normalization shared by the scorers and the cheat check."""

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")
# Full-width forms included on purpose: Japanese answers end with them.
_TRAILING_PUNCTUATION = ".。!！?？"  # noqa: RUF001


def normalize(text: str) -> str:
    """For answers that may differ in width, case, spacing and a final full stop."""
    text = _WHITESPACE.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()
    return text.rstrip(_TRAILING_PUNCTUATION).strip()


def compact(text: str) -> str:
    """normalize() without any whitespace, so that spacing cannot hide an answer."""
    return _WHITESPACE.sub("", unicodedata.normalize("NFKC", text).casefold())
