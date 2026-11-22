"""The canvas (2026-11-22; core/canvas.py, api/present.py, static/canvas.js): a model names one
kind from a fixed catalogue and fills its fields; the server checks every field and that every
number it shows is in the answer's words; the page draws it with its own code. Never markup."""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, ok
from test_orchestrator import Harness
from vesper.api import present
from vesper.core import canvas, orchestrator
from vesper.core.canvas import CanvasError, StreamFilter, extract, validate
from vesper.core.provider_config import GEMINI, GROQ
from vesper.core.speech import clean_for_speech

GOOD = {
    "table": {"kind": "table", "title": "Plans", "columns": ["plan", "price"],
              "rows": [["basic", "10"], ["pro", "25"]]},
    "checklist": {"kind": "checklist", "items": [{"text": "pack", "done": True},
                                                 {"text": "book a cab"}]},
    "bar": {"kind": "bar", "labels": ["north", "south"], "values": [120, 95], "unit": "units"},
    "line": {"kind": "line", "labels": ["mon", "tue", "wed"],
             "series": [{"name": "loss", "values": [2.5, 1.75, 1.25]}]},
    "timeline": {"kind": "timeline", "events": [{"when": "1969", "what": "the moon landing"}]},
    "cards": {"kind": "cards", "cards": [{"title": "Rust", "body": "memory safety"}]},
    "comparison": {"kind": "comparison", "options": ["SQLite", "Postgres"],
                   "criteria": [{"name": "server", "values": ["none", "yes"]}]},
    "facts": {"kind": "facts", "pairs": [["capital", "Paris"]]},
}  # fmt: skip


@pytest.mark.parametrize("kind", sorted(GOOD))
def test_every_kind_in_the_catalogue_checks_out(kind):
    shape = validate(GOOD[kind])
    assert shape["kind"] == kind
    assert tuple(GOOD) == canvas.KINDS or kind in canvas.KINDS


@pytest.mark.parametrize(("data", "why"), [
    ({"kind": "html", "body": "<b>x</b>"}, "kind is one of"),
    ({"kind": "table", "columns": ["a"], "rows": [["<script>x</script>"]]}, "markup"),
    ({"kind": "facts", "pairs": [["a", '<img src=x onerror="y">']]}, "markup"),
    ({"kind": "table", "columns": ["a", "b"], "rows": [["only one"]]}, "one cell per column"),
    ({"kind": "bar", "labels": ["a"], "values": [float("nan")]}, "not a number"),
    ({"kind": "bar", "labels": ["a"], "values": [True]}, "not a number"),
    ({"kind": "bar", "labels": ["a", "b"], "values": [1]}, "one value per label"),
    ({"kind": "bar", "labels": ["a"], "values": [1], "colour": "red"}, "may not"),
    ({"kind": "table", "columns": ["a"], "rows": [["x"]] * 51}, "1 to 50"),
    ({"kind": "checklist", "items": [{"text": "x" * 201}]}, "longer than"),
    ({"kind": "checklist", "items": [{"text": {"nested": 1}}]}, "not text"),
    ({"kind": "line", "labels": ["a"], "series": [{"name": "s", "values": [1]}]}, "2 to"),
    ("not an object", "one JSON object"),
])  # fmt: skip
def test_anything_outside_the_catalogue_is_refused(data, why):
    with pytest.raises(CanvasError, match=why):
        validate(data)


def block(shape):
    return f"\n\n```canvas\n{json.dumps(shape)}\n```"


def test_a_picture_is_drawn_only_when_its_numbers_are_in_the_answers_words():
    words = "North sold 120 units and south 95."
    said, shape, why = extract(words + block(GOOD["bar"]))
    assert said == words and shape["values"] == [120.0, 95.0] and why == ""
    invented = dict(GOOD["bar"], values=[120, 999])
    said, shape, why = extract(words + block(invented))
    assert said == words and shape is None and "numbers the answer does not say" in why
    # a table's numbers too, with thousands separators read as numbers
    table = {"kind": "table", "columns": ["city", "people"], "rows": [["Pune", "3,124,458"]]}
    assert extract("Pune has 3124458 people." + block(table))[1] is not None
    assert extract("Pune is large." + block(table))[1] is None


def test_a_broken_block_is_dropped_and_the_words_stand():
    said, shape, why = extract("The answer.\n\n```canvas\n{not json\n```")
    assert (said, shape) == ("The answer.", None) and why.startswith("the picture was not drawn")
    assert extract("No picture here.") == ("No picture here.", None, "")


@pytest.mark.parametrize("size", [1, 2, 3, 5, 7, 11, 64])
def test_a_streamed_answer_never_shows_the_pictures_json_however_it_is_cut(size):
    answer = "Here it is: 120 and 95." + block(GOOD["bar"]) + "\nAnd after."
    hold = StreamFilter()
    shown = "".join(hold.feed(answer[i : i + size]) for i in range(0, len(answer), size))
    shown += hold.flush()
    assert "canvas" not in shown and "values" not in shown and "{" not in shown
    assert shown.startswith("Here it is: 120 and 95.") and shown.endswith("And after.")


def test_backticks_that_are_not_a_picture_stream_through():
    hold = StreamFilter()
    text = "run `ls` then ```python\nprint(1)\n```"
    shown = "".join(hold.feed(text[i : i + 2]) for i in range(0, len(text), 2)) + hold.flush()
    assert shown == text


def test_a_picture_is_never_read_aloud():
    spoken = clean_for_speech("North sold 120." + block(GOOD["bar"]))
    assert spoken == "North sold 120." and "code" not in spoken


# ------------------------------------------------------------------ the presenter
def answered(text):
    completion = SimpleNamespace(text=text)
    cascade = SimpleNamespace(completion=completion)
    return SimpleNamespace(
        status="answered",
        trace_id="0123456789abcdef",
        answer=SimpleNamespace(cascade=cascade),
        reply=None,
        grounded=None,
        execution=None,
        goal=None,
        resolution=None,
        route=None,
        references=(),
        deliveries=(),
    )


def test_the_page_gets_the_checked_picture_or_a_line_saying_why_not():
    view = {}
    present._with_canvas(answered("North 120, south 95." + block(GOOD["bar"])), view)
    assert view["canvas"]["kind"] == "bar"
    view = {}
    present._with_canvas(answered("North 120." + block(GOOD["bar"])), view)
    assert "canvas" not in view and "not drawn" in view["canvas_note"]
    view = {}
    present._with_canvas(answered("Plain."), view)
    assert view == {}


def test_a_capabilitys_canvas_field_is_checked_as_a_models_is():
    assert present._field("canvas", GOOD["checklist"])["value"]["kind"] == "checklist"
    bad = present._field("canvas", {"kind": "table", "columns": ["a"], "rows": [["<b>x</b>"]]})
    assert bad["value"] is None and "markup" in bad["note"]


# ------------------------------------------------------------------ the prompt
def test_only_a_typed_page_answer_is_offered_the_catalogue():
    assert {"ui", "ui_remote"} == canvas.OFFERED
    for entry in ("cli", "shell", "voice", "ui_voice", "ui_remote_voice", "signal", "mcp"):
        assert not orchestrator._canvas_offered(entry)


def _sent(db_path, *, spoken=False, canvas_on=True, reply="short"):
    from vesper.memory.traces import TraceRecord

    h = Harness(db_path, {GEMINI_HOST: ok(reply), GROQ_HOST: ok("x")})
    try:
        record = TraceRecord(entry_point="ui")
        answerer = orchestrator.ModelAnswerer(
            providers=[GEMINI, GROQ], vault=h.vault, client=h.client, on_text=lambda piece: None
        )
        answer = orchestrator._answer_with_model(
            record, "compare the plans", h.gate.classify("compare the plans"), answerer, h.store,
            h.gate, spoken=spoken, canvas=canvas_on,
        )  # fmt: skip
        if answer.status == "answered":
            orchestrator._note_canvas(record, answer)
        return json.loads(h.recorder.requests[0].content)["messages"], record
    finally:
        h.close()


def test_the_hint_comes_after_the_persona_and_a_spoken_answer_never_gets_it(db_path):
    messages, _ = _sent(db_path)
    assert messages[0]["content"] == orchestrator.PERSONA
    assert messages[1]["content"] == canvas.HINT
    spoken, _ = _sent(db_path, spoken=True)
    assert canvas.HINT not in [m["content"] for m in spoken]


def test_an_answer_with_a_picture_is_noted_without_its_words_and_never_cached(db_path):
    reply = "Basic costs 10 and pro 25." + block(GOOD["table"])
    _, record = _sent(db_path, reply=reply)
    assert record.plan_json["canvas"] == {"kind": "table", "drawn": True, "dropped": None}
    from vesper.memory.cache import _TRUSTED

    assert "$.canvas') IS NULL" in _TRUSTED
