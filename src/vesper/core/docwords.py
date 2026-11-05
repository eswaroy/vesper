"""Reading a request for document or data work, by rules (W09). No model, no disk.

``parse(text)`` is ``(capability id, values)`` or None, for exactly one of:

- ``calc.evaluate``: a calculation stated in the words (``core/calcwords``);
- ``xlsx.analyze``: one aggregation of a column of one spreadsheet or CSV named in the words
  ("what is the total of amount in sales.xlsx", "average price by region in sales.csv",
  "how many distinct customers are in orders.xlsx"); a total to *add* under the data is
  ``xlsx.add_total``'s, and a question about a dataset's rows, columns or tokens with no
  aggregation stays ``data.inspect``'s;
- ``xlsx.reconcile``: two spreadsheets or CSVs compared or reconciled ("what changed between
  january.xlsx and february.xlsx", "reconcile ledger.csv with bank.csv by invoice");
- ``doc.compare``: two documents (``.docx``, ``.md``, ``.txt``, ``.pdf``) compared, checked
  against each other, or searched for contradictions ("compare plan-v1.docx and
  plan-v2.docx"); a diff or merge of two plain-text files stays ``text.diff_and_merge``'s;
- ``doc.check_report``: a document's figures checked, alone or against a spreadsheet's data
  ("check the numbers in report.docx against sales.xlsx", "do the totals in report.md add
  up").

File paths are never read here (``existing_path_in_request`` does that, from the disk); only
the extensions the words name decide which form it is. Every form needs its own verb: two
files named with no word that asks to compare, check or aggregate are nobody's.
"""

import re
from typing import Any

TABLES = ("xlsx", "csv")
DOCUMENTS = ("docx", "md", "markdown", "txt", "pdf")
_FILE = re.compile(
    r"""(?:"[^"]+\.(?P<q>[A-Za-z]{2,8})"|'[^']+\.(?P<s>[A-Za-z]{2,8})'|"""
    r"""(?<![\w.])[^\s"'`]*?\.(?P<p>[A-Za-z]{2,8}))(?![\w])"""
)
_HOW_TO = re.compile(
    r"^\s*(?:how\s+(?:do|can|should|would)\s+(?:i|you|we|one)|how\s+to|what\s+is\s+the\s+"
    r"(?:formula|function)|which\s+formula|explain)\b",
    re.IGNORECASE,
)
_CODE = re.compile(r"\b(?:in|with|using)\s+(?:python|pandas|excel\s+vba|vba|sql|r)\b", re.I)
_ACTION = re.compile(  # words that change a file: never a read-only analysis or check
    r"\b(?:add|insert|put|write|set|change|update|fix|correct|replace|delete|remove|"
    r"convert|merge|split|rename|move|open|send|email)\b",
    re.IGNORECASE,
)
_COMPARE = re.compile(
    r"\b(?:compare[sd]?|comparing|comparison|reconcil\w*|difference[s]?|differ|diff|"
    r"what(?:'s|\s+has|\s+have)?\s+changed|changes?\s+(?:between|from|in)|contradict\w*|"
    r"inconsisten\w*|disagree\w*|conflict\w*|match(?:es)?\s+(?:up\s+)?(?:with|against)|"
    r"check\s+\S+(?:\s+\S+)?\s+against|versus|vs\.?)\b",
    re.IGNORECASE,
)
_CHECK = re.compile(
    r"\b(?:check\w*|verify|verif\w+|validate|audit|proof-?read|"
    r"(?:do|does)\s+(?:the\s+)?(?:totals?|numbers?|figures?|sums?|percentages?)\s+"
    r"(?:\w+\s+){0,3}(?:add\s+up|match|agree|tally|sum)|add\s+up|tally|consistent|"
    r"are\s+(?:the\s+)?(?:numbers|figures|totals)\s+(?:right|correct))\b",
    re.IGNORECASE,
)
_FIGURE_WORDS = re.compile(
    r"\b(?:numbers?|figures?|totals?|sums?|percentages?|calculations?|maths?|arithmetic|"
    r"tables?|statistics|stats|data|consisten\w*|add\s+up)\b",
    re.IGNORECASE,
)
_OPERATIONS = (
    ("distinct", r"\b(?:distinct|unique|different)\b"),
    ("average", r"\b(?:average|mean|avg)\b"),
    ("median", r"\bmedian\b"),
    ("min", r"\b(?:minimum|min|lowest|smallest|least)\b"),
    ("max", r"\b(?:maximum|max|highest|largest|biggest|most)\b"),
    ("sum", r"\b(?:total|sum|add\s+up|added\s+up|summed|how\s+much)\b"),
    ("count", r"\b(?:count|number\s+of|how\s+many)\b"),
)
_ANALYSIS_LEAD = re.compile(
    r"^\s*(?:(?:what(?:'s|\s+is|\s+are|\s+was|\s+were)|whats|how\s+(?:much|many)|which|"
    r"calculate|compute|work\s+out|find|give\s+me|tell\s+me|show\s+me|get|sum|count|"
    r"analy[sz]e|break\s+down|summari[sz]e|(?:the\s+)?(?:average|mean|median|total|sum|"
    r"minimum|maximum|min|max|lowest|highest|count|number)\s+(?:of\s+)?)\b)",
    re.IGNORECASE,
)
_PLACE = re.compile(
    r"\b(?:where|which\s+cell|what\s+cell|goes|go\s+in|locate|whose|if|unless|only\s+for|"
    r"excluding|except|between\s+\d|after\s+\d|before\s+\d)\b",
    re.IGNORECASE,
)
_BY = re.compile(
    r"\b(?:by|per|for\s+each|for\s+every|grouped\s+by|broken\s+down\s+by|split\s+by|"
    r"across)\s+(?:the\s+|each\s+|every\s+)?(?P<by>[a-z][\w\- ]{0,30}?)"
    r"(?=\s+(?:in|of|from|on|for|column)\b|\s*[?.!,]|\s*$)",
    re.IGNORECASE,
)
_COLUMN = (  # the column as said: "of the amount column", "the amount column", "of amount"
    re.compile(r"\b(?:the\s+)?(?P<c>[a-z][\w\- ]{0,30}?)\s+column\b", re.I),
    re.compile(
        r"\bcolumn\s+(?:called\s+|named\s+)?['\"]?(?P<c>[a-z][\w\- ]{0,30}?)['\"]?"
        r"(?=\s+(?:in|of|from|on|by|per)\b|\s*[?.!,]|\s*$)",
        re.I,
    ),  # fmt: skip
    re.compile(
        r"\b(?:of|for)\s+(?:the\s+|all\s+(?:the\s+)?)?(?P<c>[a-z][\w\- ]{0,30}?)"
        r"(?=\s+(?:in|of|from|on|by|per|for\s+each|grouped|across)\b|\s*[?.!,]|\s*$)",
        re.I,
    ),
    re.compile(
        r"\b(?:how\s+many\s+(?:distinct\s+|unique\s+|different\s+)?|distinct\s+|unique\s+|"
        r"total\s+|average\s+|mean\s+|median\s+|minimum\s+|maximum\s+|lowest\s+|highest\s+)"
        r"(?P<c>[a-z][\w\-]{0,30}(?:\s+(?!(?:are|is|were|was|in|of|from|on|by|per|for|across)"
        r"\b)[a-z][\w\-]{0,30})?)"
        r"(?=\s+(?:are|is|were|was|in|of|from|on|by|per|for\s+each|across)\b|\s*[?.!,]|\s*$)",
        re.I,
    ),
)
_NOT_A_COLUMN = frozenset({
    "the", "it", "this", "that", "file", "sheet", "workbook", "spreadsheet", "table", "data",
    "rows", "row", "values", "numbers", "everything", "all", "them", "there", "each", "every",
    "total", "sum", "average", "mean", "median", "count", "number", "min", "max", "much",
    "many", "is", "are", "what", "a", "an", "of", "column", "columns", "me", "entries",
})  # fmt: skip
_KEY = re.compile(
    r"\b(?:by|on|using|matching\s+on|matched\s+on|keyed\s+(?:by|on)|with\s+key)\s+"
    r"(?:the\s+)?(?P<key>[a-z][\w\- ]{0,30}?)(?:\s+(?:column|key|id|number))?"
    r"(?=\s*[?.!,]|\s*$)",
    re.IGNORECASE,
)
_SHEET = re.compile(r"\b(?:on|in|from)\s+(?:the\s+)?sheet\s+['\"]?([\w\- ]{1,31}?)['\"]?"
                    r"(?=\s+(?:of|in|from|by|per)\b|\s*[?.!,]|\s*$)|"
                    r"\b(?:on|in|from)\s+the\s+([\w\-]{1,31})\s+(?:sheet|tab)\b", re.I)  # fmt: skip


def files_named(text: str) -> list[str]:
    """The extensions of the files the words name, in order, lower case."""
    found = []
    for match in _FILE.finditer(text):
        ext = (match["q"] or match["s"] or match["p"] or "").lower()
        if ext in TABLES or ext in DOCUMENTS or ext in ("xlsm", "xls", "xlsb", "docm", "doc"):
            found.append("md" if ext == "markdown" else ext)
    return found


def _strip_files(text: str) -> str:
    return _FILE.sub(lambda m: " FILE " if files_named(m.group(0)) else m.group(0), text)


def parse(text: str) -> tuple[str, dict[str, Any]] | None:
    from vesper.core import calcwords

    calculation = calcwords.asked(text)
    if calculation is not None:
        return "calc.evaluate", calculation.params()
    kinds = files_named(text)
    if not kinds or _HOW_TO.search(text) or _CODE.search(text):
        return None
    tables = [k for k in kinds if k in TABLES]
    documents = [k for k in kinds if k in DOCUMENTS]
    words = _strip_files(text)
    if len(kinds) == 2 and len(tables) == 2 and _COMPARE.search(words):
        if _ACTION.search(_COMPARE.sub(" ", words)):
            return None
        return "xlsx.reconcile", {"key": _key(words), "sheet": _sheet(words)}
    if len(kinds) == 2 and len(documents) == 2 and _COMPARE.search(words):
        if re.search(r"\b(?:diff|merge)\b", words, re.I) and {"txt", "md"} >= set(documents):
            return None  # a diff or merge of plain text files: text.diff_and_merge
        if _ACTION.search(_COMPARE.sub(" ", words)):
            return None
        return "doc.compare", {"asked": "compare"}
    if len(documents) == 1 and len(tables) <= 1 and len(kinds) == len(documents) + len(tables):
        checked = _CHECK.search(words) or (tables and _COMPARE.search(words))
        if checked and _FIGURE_WORDS.search(words) and not _ACTION.search(_CHECK.sub(" ", words)):
            return "doc.check_report", {"asked": "check"}
        return None
    if len(kinds) == 1 and len(tables) == 1:
        return _analysis(words)
    return None


def _analysis(words: str) -> tuple[str, dict[str, Any]] | None:
    from vesper.core.totalwords import asked as total_to_add

    if total_to_add(words.replace("FILE", "sheet.xlsx")) is not None:
        return None  # a total to add under the data: xlsx.add_total's
    lowered = words.lower()
    if not _ANALYSIS_LEAD.search(lowered) or _ACTION.search(lowered):
        return None
    if _PLACE.search(lowered):  # where a total goes, or a filter: neither is an aggregation
        return None
    operation = next((name for name, rule in _OPERATIONS if re.search(rule, lowered)), None)
    if operation is None:
        return None
    by = _by(words)
    column = _column(words, by)
    if operation == "count" and not column and not by:
        return None  # "how many rows ..." with no grouping: data.inspect's question
    if operation == "count" and re.search(r"\b(?:distinct|unique|different)\b", lowered):
        operation = "distinct"
    if operation in ("sum", "average", "median", "min", "max", "distinct") and not column:
        return None  # which column is the question: never a guess
    if column and by and column == by:
        return None
    return "xlsx.analyze", {"operation": operation, "column": column, "by": by,
                            "sheet": _sheet(words)}  # fmt: skip


def _clean(name: str) -> str:
    words = [w for w in name.lower().split() if w not in ("the", "a", "an", "all", "my")]
    while words and words[0] in ("of", "for", "in"):
        words.pop(0)
    while words and words[-1] in ("column", "columns", "field", "fields"):
        words.pop()
    text = " ".join(words).strip(" '\"")
    return "" if not text or text in _NOT_A_COLUMN or text == "file" else text


def _by(words: str) -> str:
    for match in _BY.finditer(words):
        name = _clean(match["by"])
        if name and name not in ("sheet", "tab"):
            return name
    return ""


def _column(words: str, by: str) -> str:
    stripped = _BY.sub(" ", words) if by else words
    stripped = _SHEET.sub(" ", stripped)
    stripped = re.sub(r"\bFILE\b", " ", stripped)
    for rule in _COLUMN:
        for match in rule.finditer(stripped):
            name = _clean(match["c"])
            name = re.sub(r"^(?:total|sum|average|mean|median|minimum|maximum|lowest|highest|"
                          r"distinct|unique|different|number\s+of)\s+", "", name)  # fmt: skip
            name = _clean(name)
            if name and name not in _NOT_A_COLUMN and name != by and not name.isdigit():
                return name
    return ""


def _key(words: str) -> str:
    match = _KEY.search(words)
    return _clean(match["key"]) if match else ""


def _sheet(words: str) -> str:
    match = _SHEET.search(words)
    return (match.group(1) or match.group(2) or "").strip() if match else ""


def capability(text: str) -> str | None:
    found = parse(text)
    return found[0] if found else None
