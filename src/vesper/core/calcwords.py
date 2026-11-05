"""A calculation in words, read by rules (W09). Never a model, never a guess.

``asked(text)`` is the calculation a request states, or None:

- an expression, alone or after "what is", "calculate", "compute", "work out", "evaluate"
  ("what is (1200 + 350) * 1.18", "17.5 x 240", "12 times 7 plus 3");
- a share: "what is 17.5% of 2,400", "15 percent of 80";
- a conversion: "convert 5 miles to km", "how many cm is 3 inches", "100 f in c";
- a rounding: "round 2.675 to 2 decimal places", "... half up".

Numbers in typed words are read the English way (vesper reads English): "2,400" is 2400 and
the result says so; "1.234,56" is still read by its own marks. Never read as a calculation:
a file named (a spreadsheet's numbers are ``xlsx.analyze``'s), code ("in python"), a how-to
("how do I calculate ..."), a date or a time of day, or anything with words the rules do not
know between the numbers ("what is 12 apples plus 3"): a model would only guess.
"""

import re
from dataclasses import dataclass, field

from vesper.core.numbers import parse_number

_ASK = (
    r"^\s*(?:please\s+)?(?:hey\s+)?(?:vesper[,\s]+)?"
    r"(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
)
_LEAD = re.compile(
    _ASK + r"(?:(?:what(?:'s|\s+is|\s+are|\s+does)|whats|how\s+much\s+is|calculate|compute|"
    r"work\s+out|evaluate|figure\s+out|tell\s+me)\s+)?",
    re.IGNORECASE,
)
_END = re.compile(r"[\s?.!=]*(?:equal|come\s+to)?[\s?.!=]*$", re.IGNORECASE)
_NUMBER = r"[-+]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)"
_WORD_OPS = (
    (r"\bmultiplied\s+by\b", "*"),
    (r"\btimes\b", "*"),
    (r"(?<=\d)\s*x\s*(?=[\d(.])", "*"),
    (r"\bdivided\s+by\b", "/"),
    (r"\bover\b", "/"),
    (r"\bplus\b", "+"),
    (r"\bminus\b", "-"),
    (r"\bto\s+the\s+power\s+of\b", "**"),
    (r"\bsquared\b", "**2"),
    (r"\bcubed\b", "**3"),
    (r"\bmod(?:ulo)?\b", "%"),
)
_EXPRESSION_CHARS = re.compile(
    r"^[\d\s.,+\-*/%^()x×÷−]+$|^[\d\s.,+\-*/%^()]*(?:sqrt|abs|round|"
    r"min|max)\s*\([\d\s.,+\-*/%^()]*\)[\d\s.,+\-*/%^()]*$"
)
_SHARE = re.compile(
    rf"^(?P<pct>{_NUMBER})\s*(?:%|percent|per\s*cent)\s+of\s+(?P<base>{_NUMBER})$", re.IGNORECASE
)
_CONVERT = re.compile(
    rf"^(?:convert\s+)?(?P<value>{_NUMBER})\s*(?P<source>[a-z°²/]+(?:\s+[a-z]+)?)\s+"
    r"(?:to|in|into|as)\s+(?P<target>[a-z°²/]+(?:\s+[a-z]+)?)$",
    re.IGNORECASE,
)
_HOW_MANY = re.compile(
    rf"^how\s+many\s+(?P<target>[a-z°²/]+)\s+(?:is|are|in|make)\s+(?P<value>{_NUMBER})\s*"
    r"(?P<source>[a-z°²/]+(?:\s+[a-z]+)?)$",
    re.IGNORECASE,
)
_ROUND = re.compile(
    rf"^round\s+(?P<value>{_NUMBER})\s+to\s+(?P<places>\d{{1,2}}|one|two|three|four|zero)\s+"
    r"(?:decimal\s+places?|places?|decimals?|dp)(?:\s*,?\s*(?P<mode>half\s+up|half\s+even|"
    r"bankers?'?\s+rounding))?$",
    re.IGNORECASE,
)
_NOT_A_CALCULATION = re.compile(
    r"\.(?:xlsx|xls|csv|docx|pdf|txt|md|json)\b|\bin\s+(?:python|excel|javascript|java|sql|"
    r"code)\b|^\s*how\s+(?:do|can|should|would)\b|\b(?:am|pm|o'?clock|today|tomorrow|date|"
    r"days?\s+(?:from|after|before))\b|\d{1,2}:\d{2}",
    re.IGNORECASE,
)
_PLACES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4}


@dataclass(frozen=True, slots=True)
class Calculation:
    operation: str  # expression | percent_of | convert | round
    expression: str = ""
    value: str = ""
    source: str = ""
    target: str = ""
    places: int = 0
    mode: str = "half_even"
    notes: tuple[str, ...] = field(default=())

    def params(self) -> dict:
        return {
            "operation": self.operation,
            "expression": self.expression,
            "value": self.value,
            "source": self.source,
            "target": self.target,
            "places": self.places,
            "mode": self.mode,
        }


def _plain(number: str, notes: list[str]) -> str | None:
    """A number as typed, read the English way; None when it cannot be read at all."""
    reading = parse_number(number, mark=".")
    if reading.value is None:
        return None
    text = format(reading.value, "f")
    if "," in number:
        notes.append(f"{number} read as {text}")
    return text


def asked(text: str) -> Calculation | None:
    """The calculation the words state, or None (then nothing here answers them)."""
    if _NOT_A_CALCULATION.search(text):
        return None
    lead = _LEAD.match(text)
    body = text[lead.end() :] if lead else text
    body = _END.sub("", body).strip()
    if not body or len(body) > 200:
        return None
    notes: list[str] = []
    if (found := _ROUND.match(body)) is not None:
        value = _plain(found["value"], notes)
        places = found["places"]
        mode = "half_up" if (found["mode"] or "").lower().startswith("half up") else "half_even"
        if value is None:
            return None
        count = int(places) if places.isdigit() else _PLACES[places.lower()]
        return Calculation("round", value=value, places=count, mode=mode, notes=tuple(notes))
    if (found := _SHARE.match(body)) is not None:
        pct, base = _plain(found["pct"], notes), _plain(found["base"], notes)
        if pct is None or base is None:
            return None
        return Calculation(
            "percent_of", expression=f"{pct} / 100 * {base}", value=pct, notes=tuple(notes)
        )
    for pattern in (_HOW_MANY, _CONVERT):
        if (found := pattern.match(body)) is not None:
            value = _plain(found["value"], notes)
            if value is None or not _unit_words(found["source"], found["target"]):
                return None
            return Calculation(
                "convert",
                value=value,
                source=found["source"].strip(),
                target=found["target"].strip(),
                notes=tuple(notes),
            )
    expression = re.sub(
        rf"\b(?:the\s+)?square\s+root\s+of\s+({_NUMBER})", r"sqrt(\1)", body.lower()
    )
    for pattern, op in _WORD_OPS:
        expression = re.sub(pattern, f" {op} ", expression)
    expression = re.sub(rf"({_NUMBER})\s*%\s*of\s*", r"\1 / 100 * ", expression)
    if not _EXPRESSION_CHARS.match(expression) or not re.search(r"\d", expression):
        return None
    if not re.search(r"[+\-*/%^×÷]|\*\*|sqrt|abs|round|min|max", expression.lstrip("+-")):
        return None  # a number alone is not a calculation
    numbers = re.findall(r"\d[\d,]*(?:\.\d+)?", expression)
    for number in sorted(set(numbers), key=len, reverse=True):
        plain = _plain(number, notes)
        if plain is None:
            return None
        expression = re.sub(rf"(?<![\d.,]){re.escape(number)}(?![\d.,]|\d)", plain, expression)
    if re.search(r"\d,\d", expression):
        return None
    return Calculation("expression", expression=" ".join(expression.split()), notes=tuple(notes))


def _unit_words(source: str, target: str) -> bool:
    from vesper.core.numbers import NumberError, unit

    for name in (source, target):
        try:
            unit(name)
        except NumberError as error:
            # a currency: the handler says why it is not converted; anything else is no unit
            return "exchange rate" in str(error)
    return True


def found(text: str) -> bool:
    return asked(text) is not None
