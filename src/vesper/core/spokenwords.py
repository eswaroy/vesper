"""What Whisper writes for things said aloud, as vesper's rule readers expect them (W12).

Only for speech (``core/conversation``), never a typed request: "at nine" reads as "at 9",
"five gigabytes" as "5 GB", "report dot docx" as "report.docx", "git hub" as "GitHub". Each rule
needs its context, so nothing else in a sentence moves: "one of those days" stays, "nine lives"
stays. No model. Measured in documents/voice-languages.md section 4 (technical-names slice).
"""

import re

_UNITS = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
          "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
          "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
          "nineteen": 19}  # fmt: skip
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}  # fmt: skip
_HOUR = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
_MINUTE = (
    r"(?:oh\s+(?:one|two|three|four|five|six|seven|eight|nine)|ten|eleven|twelve|thirteen|fourteen"
    r"|fifteen|sixteen|seventeen|eighteen|nineteen|(?:twenty|thirty|forty|fifty)"
    r"(?:[\s-](?:one|two|three|four|five|six|seven|eight|nine))?)"
)
_AM_PM = r"(?P<ampm>a\.?\s?m\.?|p\.?\s?m\.?)"
_AT_HOUR = re.compile(
    rf"\bat\s+(?P<hour>{_HOUR})(?:[\s:](?P<minute>{_MINUTE}))?(?:\s+{_AM_PM}|\s+o'?clock)?"
    r"(?=\s*(?:$|[,.!?]|(?:to|tomorrow|today|tonight|on|in|and|then|for|please|instead)\b))",
    re.IGNORECASE,
)
_HOUR_AM_PM = re.compile(
    rf"\b(?P<hour>{_HOUR})(?:\s(?P<minute>{_MINUTE}))?\s+{_AM_PM}(?=[\s,.!?]|$)", re.IGNORECASE
)
_NUMBER = (
    r"(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[\s-](?:one|two|three|four"
    r"|five|six|seven|eight|nine))?|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven"
    r"|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen)"
)
_SIZES = {"gigabytes": "GB", "gigabyte": "GB", "gigs": "GB", "gb": "GB", "megabytes": "MB",
          "megabyte": "MB", "mb": "MB", "terabytes": "TB", "terabyte": "TB", "tb": "TB",
          "percent": "%", "per cent": "%"}  # fmt: skip
_SIZE = re.compile(
    rf"\b(?P<whole>{_NUMBER}|\d+)(?:\s+point\s+(?P<part>{_NUMBER}|\d+))?\s+"
    r"(?P<unit>gigabytes?|gigs|gb|megabytes?|mb|terabytes?|tb|per\s?cent)\b",
    re.IGNORECASE,
)
_DIGIT_WORD = "zero|oh|one|two|three|four|five|six|seven|eight|nine"
_ARXIV_ID = re.compile(
    rf"\b(?P<head>ar\s?xiv|archive)(?:\s+(?:paper|id|number))?\s+"
    rf"(?P<yymm>(?:(?:{_DIGIT_WORD})[\s-]+){{3}}(?:{_DIGIT_WORD}))\s+(?:dot|point)\s+"
    rf"(?P<rest>(?:(?:{_DIGIT_WORD})[\s-]+){{3,4}}(?:{_DIGIT_WORD}))\b",
    re.IGNORECASE,
)
_EXTENSIONS = (
    "docx|doc|pdf|xlsx|xls|pptx|ppt|csv|tsv|txt|md|json|jsonl|py|ipynb|yaml|yml|zip|png|jpg|jpeg"
    "|html|parquet"
)
_FILE_DOT = re.compile(rf"\b([\w-]{{1,60}})\s+dot\s+({_EXTENSIONS})\b", re.IGNORECASE)
_DOMAIN_DOT = re.compile(r"\b([a-z0-9-]{2,40})\s+dot\s+(com|org|net|io|ai|dev|in)\b", re.IGNORECASE)
# Only what no other word is: hearings of technical names, written as the service writes them.
_NAMES = (
    (re.compile(r"\b(?:git|get)[\s-]hub\b", re.IGNORECASE), "GitHub"),
    (re.compile(r"\b(?:pie[\s-]?|pi[\s-]|pai[\s-]?)torch\b", re.IGNORECASE), "PyTorch"),
    (re.compile(r"\btensor[\s-]flow\b", re.IGNORECASE), "TensorFlow"),
    (re.compile(r"\bnum[\s-]?pie\b", re.IGNORECASE), "NumPy"),
    (re.compile(r"\bhugging[\s-]?phase\b", re.IGNORECASE), "Hugging Face"),
    (re.compile(r"\bopen[\s-]ai\b", re.IGNORECASE), "OpenAI"),
    (
        re.compile(
            r"\b(?:kegel|cagle|kaggel)\b(?=\s+(?:notebook|kernel|run|quota|gpu|dataset))|"
            r"(?<=\bon\s)(?:kegel|cagle|kaggel)\b",
            re.IGNORECASE,
        ),
        "Kaggle",
    ),  # fmt: skip
    (
        re.compile(
            r"\b(?:ar\s?kiv|archive)(?=\s+(?:for|paper|papers|id\b))"
            r"|(?<=\bsearch\s)archive\b|(?<=\bon\s)archive(?=\s+(?:for|about))",
            re.IGNORECASE,
        ),
        "arXiv",
    ),  # fmt: skip
    (re.compile(r"\bl\s+l\s+m\b", re.IGNORECASE), "LLM"),
    (re.compile(r"\bg\s+p\s+u\b", re.IGNORECASE), "GPU"),
    (re.compile(r"\bc\s+p\s+u\b", re.IGNORECASE), "CPU"),
    (re.compile(r"\bp\s+d\s+f\b", re.IGNORECASE), "PDF"),
    (re.compile(r"\bc\s+s\s+v\b", re.IGNORECASE), "CSV"),
    (re.compile(r"\bj\s+son\b", re.IGNORECASE), "JSON"),
)


def _value(words: str) -> int | None:
    words = words.lower().replace("-", " ").split()
    total = 0
    for word in words:
        if word in _TENS:
            total += _TENS[word]
        elif word in _UNITS:
            total += _UNITS[word]
        else:
            return None
    return total


def _digits(words: str) -> str:
    return "".join(str(_UNITS[w]) for w in re.split(r"[\s-]+", words.lower()))


def _as_number(word: str) -> str:
    if word.isdigit():
        return word
    found = _value(word)
    return str(found) if found is not None else word


def _clock(match: re.Match[str], lead: str) -> str:
    hour = _value(match["hour"])
    minute = match["minute"]
    written = str(hour)
    if minute:
        words = minute.lower().replace("-", " ").split()
        value = _UNITS[words[1]] if words[0] == "oh" else _value(minute)
        written += f":{value:02d}"
    ampm = (match["ampm"] or "").lower().replace(".", "").replace(" ", "")
    return f"{lead}{written}{' ' + ampm if ampm else ''}"


def _size(match: re.Match[str]) -> str:
    number = _as_number(match["whole"])
    if match["part"]:
        number += "." + _as_number(match["part"])
    unit = " ".join(match["unit"].lower().split())
    mark = _SIZES.get(unit, _SIZES.get(unit.replace(" ", ""), match["unit"]))
    return f"{number}%" if mark == "%" else f"{number} {mark}"


# Whisper ends every sentence with a full stop (and trails off with "...") the person never said.
# Left on, it stopped anchored triggers: "." alone changed 35 of 1,200 golden decisions, 15 of them
# lost dispatches (E4, 2026-12-06). A question mark stays: it is how a question was said.
_CLOSING_STOP = re.compile(r"(?<=[^.\s])\s*\.+\s*$")


def normalise(text: str) -> str:
    """The words as vesper's readers take them; anything no rule fits is left exactly as heard."""
    if text.isascii() is False and not any(c.isascii() and c.isalpha() for c in text):
        return text  # nothing in Latin letters: no rule below can apply
    text = _ARXIV_ID.sub(lambda m: f"arXiv {_digits(m['yymm'])}.{_digits(m['rest'])}", text)
    text = _AT_HOUR.sub(lambda m: _clock(m, "at "), text)
    text = _HOUR_AM_PM.sub(lambda m: _clock(m, ""), text)
    text = _SIZE.sub(_size, text)
    text = _FILE_DOT.sub(lambda m: f"{m[1]}.{m[2].lower()}", text)
    text = _DOMAIN_DOT.sub(lambda m: f"{m[1]}.{m[2].lower()}", text)
    for pattern, name in _NAMES:
        text = pattern.sub(name, text)
    return _CLOSING_STOP.sub("", text)
