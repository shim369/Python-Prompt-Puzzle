from prompt_puzzle_admin import render


def test_text_escapes_markdown_and_html() -> None:
    assert render.text("<b>*hi*</b> | [x](y)") == r"\<b\>\*hi\*\</b\> \| \[x\](y)"


def test_cells_are_one_line_and_bounded() -> None:
    assert render.cell("a\nb|c") == r"a b\|c"
    assert render.cell(None) == "-"
    assert render.cell("x" * 200).endswith("…")
    assert len(render.cell("x" * 200)) == render.MAX_CELL_CHARS


def test_table() -> None:
    assert render.table(["A", "B"], [(1, "<x>")]) == "| A | B |\n| --- | --- |\n| 1 | \\<x\\> |"


def test_code_fences_outgrow_backticks_inside() -> None:
    assert render.code("plain", "toml") == "```toml\nplain\n```"
    assert render.code("a ```` b").startswith("`````\n")


def test_diff() -> None:
    assert render.diff("same", "same", "v1", "v2") == "_No differences._"
    shown = render.diff("old line", "new line", "v1", "v2")
    assert "-old line" in shown
    assert "+new line" in shown
