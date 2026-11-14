"""A file attached to a request is named in its words (2026-11-14, the page's attachments).

A person who puts a file in the box types "convert this to word", not the file's name, and every
capability's rules (triggers, ``intent.needs``, the parameter readers) read a file from the
words. So the front door says in the words what the person pointed at: "convert report.pdf to
word". Rules only, and only ever the attached files' own names:

1. a file the words already name is left alone;
2. "this pdf", "the report", "my spreadsheet": the one attached file of that kind;
3. "these", "them", "both", "the two files": every file not yet named, when there are several;
4. a bare "this" or "it" used as the thing acted on: the one file left;
5. otherwise the names follow the words ("convert to word report.pdf").

Never a guess between two files: when a pointer could mean either, nothing is put in its place
and both names follow the words, so the capability's own rules ask which. Words that are only a
"thanks" are left alone, and with no words the names are the request. The request's row keeps
the words as they were run; the page shows what was typed and the files beside it.
"""

import re
from collections.abc import Sequence

_DOCUMENTS = frozenset({"pdf", "docx", "doc", "odt", "rtf", "md", "txt", "tex"})
_IMAGES = frozenset({"png", "jpg", "jpeg", "webp", "gif", "bmp"})
_SHEETS = frozenset({"xlsx", "xls", "xlsm", "ods", "csv", "tsv"})
_DATA = frozenset({"csv", "tsv", "jsonl", "json", "parquet", "xlsx"})
_DECKS = frozenset({"pptx", "ppt", "odp"})
_CODE = frozenset({"py", "js", "ts", "java", "c", "cpp", "rs", "go", "sh", "ps1", "ipynb"})
_ANY: frozenset[str] = frozenset()  # every kind of file

# The word a person uses for a file, and the kinds of file it can mean.
KINDS: dict[str, frozenset[str]] = {
    "file": _ANY, "attachment": _ANY, "upload": _ANY,
    "document": _DOCUMENTS, "doc": _DOCUMENTS, "paper": _DOCUMENTS, "report": _DOCUMENTS,
    "draft": _DOCUMENTS, "essay": _DOCUMENTS, "resume": _DOCUMENTS, "cv": _DOCUMENTS,
    "letter": _DOCUMENTS, "article": _DOCUMENTS, "chapter": _DOCUMENTS, "book": _DOCUMENTS,
    "pdf": frozenset({"pdf"}), "word": frozenset({"docx", "doc"}),
    "image": _IMAGES, "picture": _IMAGES, "photo": _IMAGES, "pic": _IMAGES,
    "screenshot": _IMAGES, "scan": _IMAGES | {"pdf"}, "diagram": _IMAGES,
    "spreadsheet": _SHEETS, "sheet": _SHEETS, "workbook": _SHEETS, "excel": _SHEETS,
    "table": _SHEETS, "dataset": _DATA, "csv": frozenset({"csv"}),
    "json": frozenset({"json", "jsonl"}),
    "deck": _DECKS, "slides": _DECKS, "presentation": _DECKS, "powerpoint": _DECKS,
    "notebook": frozenset({"ipynb"}), "script": _CODE, "code": _CODE,
}  # fmt: skip
_PLURALS = (
    "files|attachments|documents|docs|papers|reports|drafts|pdfs|images|pictures|photos|"
    "screenshots|spreadsheets|sheets|workbooks|tables|datasets|decks|versions|scripts"
)
_COUNT = r"(?:two|three|four|five|\d+)"
_ONE = re.compile(
    r"(?i)\b(?:this|that|the|my)\s+(?:attached\s+|uploaded\s+)?(?P<kind>"
    + "|".join(sorted(KINDS, key=len, reverse=True))
    + r")(?:\s+(?:file|document))?\b"
)
_SEVERAL = re.compile(
    rf"(?i)\b(?:(?:these|those|them|both)(?:\s+{_COUNT})?(?:\s+(?:{_PLURALS}))?"
    rf"|(?:the|my)\s+(?:{_COUNT}\s+)?(?:attached\s+)?(?:{_PLURALS}))\b"
)
# "this" or "it" as the thing acted on: at the end, or before a word that follows an object.
# Never "that" (it introduces a clause as often as it points) and never before an adjective
# ("is it true ...").
_BARE = re.compile(
    r"(?i)\b(?:this|it)\b(?=\s*(?:$|[?.!,;:]|(?:to|into|as|in|for|from|with|against|by|and|"
    r"have|has|say|show|mean|contain|a|an)\b))"
)


def _kind(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _said(name: str) -> str:
    """A name as the words carry it: quoted when it holds a space, as a path is typed."""
    return f'"{name}"' if any(ch.isspace() for ch in name) else name


def _listed(names: Sequence[str]) -> str:
    said = [_said(name) for name in names]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def name_files(words: str, attached: Sequence[str]) -> str:
    """The words with each attached file named in them once (the module's five rules)."""
    from vesper.core.conversation import acknowledgement

    text = words.strip()
    left = [name for name in attached if name.lower() not in text.lower()]
    if not left:
        return text
    if not text:
        return _listed(left)
    if acknowledgement(text):
        return text
    # 2. a kind word names the one file of that kind
    position = 0
    while left:
        found = _ONE.search(text, position)
        if found is None:
            break
        wanted = KINDS[found.group("kind").lower()]
        fitting = [name for name in left if not wanted or _kind(name) in wanted]
        if len(fitting) == 1:
            text = text[: found.start()] + _said(fitting[0]) + text[found.end() :]
            left.remove(fitting[0])
            position = found.start() + len(_said(fitting[0]))
        else:
            position = found.end()
    # 3. several at once
    if len(left) > 1:
        found = _SEVERAL.search(text)
        if found is not None:
            return text[: found.start()] + _listed(left) + text[found.end() :]
    # 4. a bare pointer and one file left
    if len(left) == 1:
        found = _BARE.search(text)
        if found is not None:
            return text[: found.start()] + _said(left[0]) + text[found.end() :]
    # 5. said after the words
    return f"{text} {_listed(left)}" if left else text
