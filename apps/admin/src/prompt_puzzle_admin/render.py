"""Markdown for the console. Every value from the API is treated as text, never as markup."""

import difflib
import re
from collections.abc import Iterable, Sequence

MAX_CELL_CHARS = 120
# Enough to stop emphasis, links, images, code, tables and HTML; parentheses alone are harmless.
_MARKDOWN_SPECIAL = re.compile(r"([\\`*_{}\[\]<>#!|~])")


def text(value: object) -> str:
    """Inline text with Markdown and HTML characters escaped."""
    return _MARKDOWN_SPECIAL.sub(r"\\\1", str(value))


def cell(value: object, limit: int = MAX_CELL_CHARS) -> str:
    raw = " ".join(str("" if value is None else value).split())
    if len(raw) > limit:
        raw = raw[: limit - 1] + "…"
    return text(raw) if raw else "-"


def table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines)


def code(body: str, language: str = "") -> str:
    """A fenced block whose fence is longer than any run of backticks inside."""
    longest = max((len(run) for run in re.findall(r"`+", body)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{body}\n{fence}"


def diff(old: str, new: str, old_label: str, new_label: str) -> str:
    lines = difflib.unified_diff(
        old.splitlines(), new.splitlines(), old_label, new_label, lineterm=""
    )
    body = "\n".join(lines)
    return code(body, "diff") if body else "_No differences._"
