"""Reading a request to total a column of a workbook, by rules (W04, F5). No model, no disk.

``asked(text)`` is the request to add a total under a column's data ("total the amount
column", "add up the amount column of X", "with a checked total of the amounts", "put a total
under the data"), with the column as the words name it, or "" when they name none (the step
that locates the total then needs the sheet to hold exactly one column of numbers).

Never read as one: a formula or a cell written out ("write =SUM(C2:C6) in C7", "put the
total in C7": the person chose the cell, which is ``xlsx.set_cell``'s), and a question ("what
is the total of ...", "how do I sum a column"): asking is not an instruction to change a file.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Total:
    column: str  # the heading as said, in lower case; "" when the words name no column


_QUESTION = re.compile(
    r"^\s*(?:how|what|which|why|when|where|who|whose|is|are|was|were|does|do|did|"
    r"can\s+i|could\s+i|should|shall\s+i|would\s+it)\b",
    re.IGNORECASE,
)
_FORMULA = re.compile(r"=\s*[A-Za-z]+\s*\(")
# A cell the total should go in, written out: the person chose it.
_CELL_TARGET = re.compile(
    r"\b(?:in|into|at|to)\s+(?:cell\s+)?\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6}\b(?!\s*:)"
)
_VERB = r"(?:total|sum(?:\s+up)?|add\s+up|tot\s+up)"
_WORD = r"[a-z][\w\-]*"
_NAME = rf"{_WORD}(?:\s+{_WORD}){{0,2}}?"
_END = r"(?=\s+(?:in|of|from|on|to|below|under|beneath|column)\b|\s*[\"'.,;:!?]|\s*$)"
_RULES = (
    # "total the amount column", "sum the Net Price column", "total the column headed cost"
    re.compile(
        rf"(?<!\bthe\s)(?<!\ba\s)\b{_VERB}\s+(?:the|all\s+the)\s+(?:"
        rf"column\s+(?:headed|called|named|labell?ed)\s+[\"']?(?P<headed>{_NAME})[\"']?{_END}"
        rf"|(?P<named>{_NAME})\s+column\b"
        r"|column\b)",
        re.IGNORECASE,
    ),
    # "with a checked total of the amounts", "add a total of the hours to timesheet.xlsx": the
    # noun alone ("the total of the amount column is wrong") asks for nothing
    re.compile(
        r"\b(?:with|add|adding|put|insert|include|including|need|want)\s+(?:a|the)\s+"
        r"(?:checked\s+|correct\s+|verified\s+|grand\s+)?(?:total|sum)\s+"
        rf"(?:of|for)\s+(?:the\s+|all\s+the\s+)?(?P<named>{_NAME})(?:\s+column)?{_END}",
        re.IGNORECASE,
    ),
    # "add up the numbers in sales.xlsx": a total of whatever column holds them
    re.compile(
        rf"\b{_VERB}\s+(?:the|all\s+the)\s+(?:numbers|values|figures|data|rows)\b",
        re.IGNORECASE,
    ),
    # "put a total under the data"
    re.compile(
        r"\b(?:put|add|insert|write|place)\s+a\s+(?:checked\s+)?total\s+"
        r"(?:under|below|beneath|at\s+the\s+(?:bottom|end)\s+of)\b",
        re.IGNORECASE,
    ),
)


def asked(text: str) -> Total | None:
    """The total the words ask for, or None when they do not ask to add one."""
    if _QUESTION.match(text) or _FORMULA.search(text) or _CELL_TARGET.search(text):
        return None
    for rule in _RULES:
        found = rule.search(text)
        if found is None:
            continue
        named = next(
            (found[g] for g in ("headed", "named") if g in rule.groupindex and found[g]), ""
        )
        return Total(" ".join(named.lower().split()))
    return None
