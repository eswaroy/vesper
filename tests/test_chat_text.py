"""A model's Markdown as a chat shows it (core/chattext.py): the visible text and where it is bold
or code, never markup, so the egress gate reads exactly what the phone shows."""

import pytest

from vesper.core import chattext


def spans(words):
    text, entities = chattext.render(words)
    units = text.encode("utf-16-le")
    return text, [(e["type"], units[2 * e["offset"]:2 * (e["offset"] + e["length"])]
                   .decode("utf-16-le")) for e in entities]  # fmt: skip


@pytest.mark.parametrize(("words", "text", "marked"), [
    ("plain words", "plain words", []),
    ("a **b c** d", "a b c d", [("bold", "b c")]),
    ("run `pip list` now", "run pip list now", [("code", "pip list")]),
    ("## A **big** title\nx", "A big title\nx", [("bold", "A big title")]),
    ("- one\n  * two", "• one\n  • two", []),
    ("see [the docs](https://a.example/x)", "see the docs (https://a.example/x)", []),
    ("\U0001f600 **b**", "\U0001f600 b", [("bold", "b")]),
    ("`a **b**`", "a **b**", [("code", "a **b**")]),
    # Never markup: a wildcard, a power, a name with underscores, a tag.
    ("*.pdf, 2**3 or 4**5, my_file_name", "*.pdf, 2**3 or 4**5, my_file_name", []),
    ("<b>x</b> & <script>", "<b>x</b> & <script>", []),
])  # fmt: skip
def test_markdown_is_shown_as_text_and_marks(words, text, marked):
    assert spans(words) == (text, marked)


def test_a_code_block_and_a_table_are_monospace():
    text, marked = spans("Do:\n```python\nx = 1\n# not a title\n```\nthen\n|a|b|\n|---|:-:|\n|1|2|")
    assert text == "Do:\nx = 1\n# not a title\nthen\n|a|b|\n|1|2|"
    assert marked == [("pre", "x = 1\n# not a title"), ("pre", "|a|b|\n|1|2|")]


def test_an_identifier_dressed_in_markup_is_whole_in_the_text():
    assert "4111 1111 1111 1111" in chattext.render("card 4111 **1111** 1111 `1111`")[0]


def test_a_long_answer_is_split_at_its_paragraphs():
    parts = [f"{n} " + "word " * 100 for n in range(6)]
    found = chattext.split("\n\n".join(parts), 1200)
    assert len(found) == 3 and all(len(piece) <= 1200 for piece in found)
    assert " ".join(" ".join(found).split()) == " ".join(" ".join(parts).split())


def test_a_code_block_split_in_two_is_code_in_both():
    found = chattext.split("```\n" + "\n".join(f"line {n}" for n in range(200)) + "\n```", 1000)
    assert len(found) > 1 and all(piece.count("```") == 2 for piece in found)
    assert all(len(piece) <= 1000 for piece in found)


def test_one_endless_line_is_split_too():
    found = chattext.split("x" * 2500, 1000)
    assert "".join(found) == "x" * 2500 and max(map(len, found)) <= 1000


@pytest.mark.parametrize(("words", "shown"), [
    ("One. Two is not don", "One."), ("half a sentence", ""), ("Call 4111 1111 11", ""),
    ("line one\nline tw", "line one"), ("Is it? Yes", "Is it?"), ("Version 3.1 of", ""),
])  # fmt: skip
def test_only_whole_sentences_are_shown_early(words, shown):
    assert chattext.whole(words) == shown
