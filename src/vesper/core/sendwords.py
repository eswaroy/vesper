"""The words that ask for a file on the owner's phone (``telegram.send_file``, the Telegram plan's
T5): "send me report.pdf", "send it to my phone", "send the deck to my telegram".

The whole request is the sending and one file: written out, named with a type vesper can check
before it leaves, or pointed at ("it", "the pdf", read by the session's rules). Sending to anyone
else, by mail or another app, or something to be written first ("a summary of report.pdf") is
never this.
"""

import re

_TYPES = r"(?:pdf|docx|pptx|xlsx|txt|md|rst|csv|tsv|jsonl?|log|tex|ipynb|diff|png|jpe?g|webp)"
_ME = (r"(?:me(?:\s+(?:on|in|via|over|through)\s+(?:my\s+)?(?:telegram|phone))?|(?:my\s+|the\s+)?"
       r"(?:telegram(?:\s+chat)?|phone|mobile))")  # fmt: skip
_ON = r"(?:\s+(?:on|to|in|via|over|through)\s+(?:my\s+)?(?:telegram|phone|mobile))?"
_PLACE = (r"(?:\s+(?:in|from|on)\s+(?:my\s+|the\s+)?(?:downloads|documents|desktop|pictures)"
          r"(?:\s+folder)?)?")  # fmt: skip
_SEND = re.compile(
    rf"(?:send|text|share|forward)\s+(?:me\s+(?P<a>.+?){_PLACE}{_ON}"
    rf"|(?P<b>.+?){_PLACE}\s+(?:to|with|on)\s+{_ME})\s*[.!?]*",
    re.IGNORECASE,
)
_POINTER = re.compile(
    r"it|this|that|(?:the|this|that)\s+(?:(?:last|new)\s+)?(?:file|pdf|document|word\s+(?:file|doc"
    r"(?:ument)?)|presentation|deck|slides|powerpoint|spreadsheet|workbook|picture|image|chart)",
    re.IGNORECASE,
)
_ARTICLE = re.compile(r"(?:(?:my|the|this|that)\s+)?(?:file\s+)?", re.IGNORECASE)
_QUOTED = re.compile(r'["\u201c]([^"\u201c\u201d]+)["\u201d]')
_WRITTEN = re.compile(rf"(?:[A-Za-z]:[\\/]|~[\\/])?[^:*?\"<>|]{{1,200}}[.]{_TYPES}", re.IGNORECASE)
# Inside an unquoted name: the start of something else asked for.
_MORE = re.compile(rf"[.]{_TYPES}\s|\b(?:and|then|of|about|with|summary|copy|text)\b"
                   r"|^an?\s|\b(?:e-?mail|mail|message|note|saying)\s|@",
                   re.IGNORECASE)  # fmt: skip


def points(thing: str) -> bool:
    """Whether ``thing`` points at a file without naming it ("it", "the pdf")."""
    return _POINTER.fullmatch(thing) is not None


def asked(text: str) -> str | None:
    """The file the words ask to be sent to the owner: its name or path as written, or the words
    that point at it ("it"); None when they ask for anything else."""
    from vesper.core.parameters import courteous

    found = _SEND.fullmatch(courteous(text).strip())
    if found is None:
        return None
    thing = (found["a"] or found["b"]).strip()
    if points(thing):
        return thing
    thing = _ARTICLE.sub("", thing, count=1)
    quoted = _QUOTED.fullmatch(thing)
    if quoted:
        return quoted[1] if _WRITTEN.fullmatch(quoted[1]) else None
    if not _WRITTEN.fullmatch(thing) or _MORE.search(thing):
        return None
    return thing
