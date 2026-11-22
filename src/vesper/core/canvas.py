"""The canvas: an answer shown as a table, a checklist, a chart, a timeline, cards, a comparison or
a list of facts (2026-11-22, the fifth of the OpenClaw-inspired features;
documents/openclaw-features.md).

OpenClaw's canvas lets a model draw a page of its own (HTML it writes). vesper's does not: **a
model only names a kind from a fixed catalogue and fills its fields** (``KINDS``), the server
checks every field here (types, sizes, plain text only), and the page draws it with its own code,
DOM and SVG built element by element (``static/canvas.js``), never markup a model wrote. A canvas
that does not check out is dropped and the answer stands in words.

Where one comes from: a model's answer on the page (``ui``, ``ui_remote``: ``OFFERED``; never
spoken, never in Signal or at the terminal) may end with one fenced block, ```` ```canvas ````
then JSON. ``extract`` takes it out of the words; ``StreamFilter`` keeps it off the page while the
answer streams; **every number a chart or a table shows must be in the answer's words or the
question's** (``ungrounded``), so a chart can never say what the answer does not. A capability may
show one too, by declaring an output field ``display: canvas`` (checked the same way).
"""

import json
import math
import re
from typing import Any

OFFERED = frozenset({"ui", "ui_remote"})  # typed into the page, on the laptop or the phone
FENCE = "```canvas"
MAX_TEXT = 200  # one cell, one item, one label
MAX_TITLE = 120
MAX_ROWS = 50
MAX_COLUMNS = 8
MAX_ITEMS = 30
MAX_POINTS = 40
MAX_SERIES = 4
MAX_JSON = 20_000

HINT = (
    "This answer is shown on a page that can draw one picture beside your words. Only when a "
    "table, a checklist, a chart, a timeline, cards, a comparison or a list of facts would make "
    "the answer clearer, end it with one fenced block that starts with ```canvas and holds JSON "
    'of exactly one of these shapes: {"kind":"table","title":"...","columns":["..."],'
    '"rows":[["..."]]}; {"kind":"checklist","title":"...","items":[{"text":"...","done":false}]};'
    ' {"kind":"bar","title":"...","labels":["..."],"values":[1],"unit":"..."}; '
    '{"kind":"line","title":"...","labels":["..."],"series":[{"name":"...","values":[1]}]}; '
    '{"kind":"timeline","title":"...","events":[{"when":"...","what":"..."}]}; '
    '{"kind":"cards","title":"...","cards":[{"title":"...","body":"..."}]}; '
    '{"kind":"comparison","title":"...","options":["..."],"criteria":[{"name":"...",'
    '"values":["..."]}]}; {"kind":"facts","title":"...","pairs":[["...","..."]]}. Plain text '
    "only, no markup. Every number the picture shows must also appear in the text of your "
    "answer, written in digits as in the picture (4879, not four thousand ...). Write the answer "
    "in full first, complete without the picture; most answers need none."
)
KINDS = ("table", "checklist", "bar", "line", "timeline", "cards", "comparison", "facts")


class CanvasError(ValueError):
    pass


# ------------------------------------------------------------------ checking
def _text(value: Any, where: str, *, most: int = MAX_TEXT, empty: bool = False) -> str:
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        raise CanvasError(f"{where} is not text")
    if isinstance(value, float) and not math.isfinite(value):
        raise CanvasError(f"{where} is not a number")
    text = " ".join(str(value).split())
    if not text and not empty:
        raise CanvasError(f"{where} is empty")
    if len(text) > most:
        raise CanvasError(f"{where} is longer than {most} characters")
    if "<" in text and re.search(r"<\s*/?\s*[a-z!]", text, re.IGNORECASE):
        raise CanvasError(f"{where} holds markup")
    return text


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise CanvasError(f"{where} is not a number")
    if not math.isfinite(value) or abs(value) > 1e15:
        raise CanvasError(f"{where} is not a number a chart can draw")
    return float(value)


def _list(value: Any, where: str, most: int, *, least: int = 1) -> list[Any]:
    if not isinstance(value, list):
        raise CanvasError(f"{where} is not a list")
    if not least <= len(value) <= most:
        raise CanvasError(f"{where} holds {len(value)}; {least} to {most} are drawn")
    return value


def _only(data: dict[str, Any], allowed: set[str], where: str) -> None:
    extra = set(data) - allowed
    if extra:
        raise CanvasError(f"{where} has fields it may not: {', '.join(sorted(extra))}")


def validate(data: Any) -> dict[str, Any]:
    """The canvas as the page draws it (every string cleaned), or CanvasError saying why not."""
    if not isinstance(data, dict):
        raise CanvasError("a canvas is one JSON object")
    kind = data.get("kind")
    if kind not in KINDS:
        raise CanvasError(f"kind is one of {', '.join(KINDS)}")
    shape = {"kind": kind}
    if data.get("title") not in (None, ""):
        shape["title"] = _text(data["title"], "title", most=MAX_TITLE)
    fields = {"kind", "title"}
    if kind == "table":
        _only(data, fields | {"columns", "rows"}, kind)
        columns = [_text(c, "a column") for c in _list(data.get("columns"), "columns",
                                                            MAX_COLUMNS)]  # fmt: skip
        rows = []
        for row in _list(data.get("rows"), "rows", MAX_ROWS):
            cells = _list(row, "a row", MAX_COLUMNS)
            if len(cells) != len(columns):
                raise CanvasError("every row has one cell per column")
            rows.append([_text(c, "a cell", empty=True) for c in cells])
        shape |= {"columns": columns, "rows": rows}
    elif kind == "checklist":
        _only(data, fields | {"items"}, kind)
        items = []
        for item in _list(data.get("items"), "items", MAX_ITEMS):
            if not isinstance(item, dict):
                raise CanvasError("an item is {text, done}")
            _only(item, {"text", "done"}, "an item")
            items.append({"text": _text(item.get("text"), "an item"),
                          "done": item.get("done") is True})  # fmt: skip
        shape["items"] = items
    elif kind == "bar":
        _only(data, fields | {"labels", "values", "unit"}, kind)
        labels = [_text(x, "a label") for x in _list(data.get("labels"), "labels", MAX_POINTS)]
        values = [_number(v, "a value") for v in _list(data.get("values"), "values", MAX_POINTS)]
        if len(values) != len(labels):
            raise CanvasError("a bar chart has one value per label")
        shape |= {"labels": labels, "values": values}
        if data.get("unit") not in (None, ""):
            shape["unit"] = _text(data["unit"], "unit", most=20)
    elif kind == "line":
        _only(data, fields | {"labels", "series", "unit"}, kind)
        labels = [_text(x, "a label") for x in _list(data.get("labels"), "labels", MAX_POINTS,
                                                         least=2)]  # fmt: skip
        series = []
        for one in _list(data.get("series"), "series", MAX_SERIES):
            if not isinstance(one, dict):
                raise CanvasError("a series is {name, values}")
            _only(one, {"name", "values"}, "a series")
            values = [_number(v, "a value") for v in _list(one.get("values"), "values",
                                                               MAX_POINTS, least=2)]  # fmt: skip
            if len(values) != len(labels):
                raise CanvasError("a line has one value per label")
            series.append({"name": _text(one.get("name"), "a series' name"), "values": values})
        shape |= {"labels": labels, "series": series}
        if data.get("unit") not in (None, ""):
            shape["unit"] = _text(data["unit"], "unit", most=20)
    elif kind == "timeline":
        _only(data, fields | {"events"}, kind)
        events = []
        for event in _list(data.get("events"), "events", MAX_ITEMS):
            if not isinstance(event, dict):
                raise CanvasError("an event is {when, what}")
            _only(event, {"when", "what"}, "an event")
            events.append({"when": _text(event.get("when"), "when", most=60),
                           "what": _text(event.get("what"), "what")})  # fmt: skip
        shape["events"] = events
    elif kind == "cards":
        _only(data, fields | {"cards"}, kind)
        cards = []
        for card in _list(data.get("cards"), "cards", 12):
            if not isinstance(card, dict):
                raise CanvasError("a card is {title, body}")
            _only(card, {"title", "body"}, "a card")
            cards.append({"title": _text(card.get("title"), "a card's title", most=MAX_TITLE),
                          "body": _text(card.get("body"), "a card's body", most=400)})  # fmt: skip
        shape["cards"] = cards
    elif kind == "comparison":
        _only(data, fields | {"options", "criteria"}, kind)
        options = [_text(o, "an option", most=80) for o in _list(data.get("options"), "options",
                                                                  6, least=2)]  # fmt: skip
        criteria = []
        for criterion in _list(data.get("criteria"), "criteria", 20):
            if not isinstance(criterion, dict):
                raise CanvasError("a criterion is {name, values}")
            _only(criterion, {"name", "values"}, "a criterion")
            values = _list(criterion.get("values"), "a criterion's values", 6, least=2)
            if len(values) != len(options):
                raise CanvasError("a criterion has one value per option")
            criteria.append(
                {
                    "name": _text(criterion.get("name"), "a criterion"),
                    "values": [_text(v, "a value", empty=True) for v in values],
                }
            )
        shape |= {"options": options, "criteria": criteria}
    else:  # facts
        _only(data, fields | {"pairs"}, kind)
        pairs = []
        for pair in _list(data.get("pairs"), "pairs", MAX_ITEMS):
            item = _list(pair, "a pair", 2, least=2)
            pairs.append([_text(item[0], "a name", most=80), _text(item[1], "a value")])
        shape["pairs"] = pairs
    return shape


# ------------------------------------------------------------------ grounding
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?:\.\d+)?")


def _numbers_in(text: str) -> set[float]:
    found = set()
    for match in _NUMBER.finditer(text or ""):
        raw = match.group(0).replace(",", "")
        try:
            found.add(round(float(raw), 6))
        except ValueError:
            continue
    return found


def _shown_numbers(shape: dict[str, Any]) -> set[float]:
    numbers: set[float] = set()
    if shape["kind"] == "bar":
        numbers |= {round(v, 6) for v in shape["values"]}
    elif shape["kind"] == "line":
        numbers |= {round(v, 6) for s in shape["series"] for v in s["values"]}
    texts: list[str] = []
    for key in ("rows", "pairs"):
        texts += [c for row in shape.get(key, []) for c in row]
    for criterion in shape.get("criteria", []):
        texts += criterion["values"]
    for text in texts:
        numbers |= _numbers_in(text)
    return numbers


def ungrounded(shape: dict[str, Any], *said: str) -> list[float]:
    """The numbers the canvas shows that none of ``said`` (the answer's words, the question)
    states: a chart may only draw what the answer says."""
    stated: set[float] = set()
    for text in said:
        stated |= _numbers_in(text)
    return sorted(n for n in _shown_numbers(shape) if n not in stated)


# ------------------------------------------------------------------ in an answer
_BLOCK = re.compile(r"```canvas[ \t]*\n(?P<body>.*?)(?:\n```|\Z)", re.DOTALL)


def without_blocks(text: str) -> str:
    """The answer's words with any canvas block taken out (for speech, Signal, the terminal)."""
    return _BLOCK.sub("", text or "").rstrip()


def extract(answer: str, question: str = "") -> tuple[str, dict[str, Any] | None, str]:
    """(the words, the canvas or None, why it was dropped or "")."""
    found = _BLOCK.search(answer or "")
    if found is None:
        return answer, None, ""
    words = without_blocks(answer)
    body = found.group("body").strip()
    if len(body) > MAX_JSON:
        return words, None, "the picture was too large to draw"
    try:
        shape = validate(json.loads(body))
    except (ValueError, CanvasError) as error:  # json's errors are ValueErrors
        return words, None, f"the picture was not drawn: {error}"
    missing = ungrounded(shape, words, question)
    if missing:
        return words, None, "the picture was not drawn: it showed numbers the answer does not say"
    return words, shape, ""


class StreamFilter:
    """What of a streaming answer the page shows: everything but a canvas block, held back from
    its fence to its end (the block is drawn once the answer is checked)."""

    def __init__(self) -> None:
        self._held = ""
        self._inside = False

    def feed(self, piece: str) -> str:
        text = self._held + piece
        self._held = ""
        shown = []
        while text:
            if self._inside:
                end = text.find("\n```")
                if end < 0:  # the block's body: never shown; its closing fence may be split
                    self._held = text[-3:]
                    return "".join(shown)
                text = text[end + 4 :]
                self._inside = False
                continue
            start = text.find(FENCE)
            if start >= 0:
                shown.append(text[:start])
                text = text[start + len(FENCE) :]
                self._inside = True
                continue
            # a fence may be arriving split across pieces: hold a tail that could start one
            keep = next((n for n in range(min(len(FENCE) - 1, len(text)), 0, -1)
                         if FENCE.startswith(text[-n:])), 0)  # fmt: skip
            shown.append(text[: len(text) - keep])
            self._held = text[len(text) - keep :]
            break
        return "".join(shown)

    def flush(self) -> str:
        held, self._held = ("" if self._inside else self._held), ""
        return held
