"""Checks for the Word capabilities (``docx.append_text``, ``docx.replace_text``).

Like the Excel checks, each compares the edited document with **the backup the journal took
before the write**, not with the plan:

- ``only_the_asked_paragraphs_added`` — every element of the original body is byte-for-byte
  unchanged, and after them come exactly the paragraphs that were asked for.
- ``only_the_asked_text_replaced`` — every paragraph whose XML changed is one that held the
  text, its new text is exactly the old text with the replacement made (computed with
  ``str.replace``, a different route from the one that edited the runs), no run was added or
  removed, and no paragraph that still holds the text was left untouched.

None is repairable: a wrong edit is not fixed by editing again.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _backup_and_after(
    result: Mapping[str, Any], params: Mapping[str, Any]
) -> tuple[Any, Any] | str:
    """(before, after) documents, or a sentence saying why they cannot be compared."""
    import docx

    from vesper.safety.undo import UndoJournal

    edits = [c for c in result.get("applied", []) if c.get("operation") == "edit"]
    if len(edits) != 1:
        return f"expected one document to be edited, {len(edits)} were"
    edit, directory = edits[0], result.get("journal")
    document = Path(str(params.get("document")))
    if Path(str(edit.get("target"))) != document:
        return f"edited {edit.get('target')}, but {document} was asked for"
    if not isinstance(directory, str) or not isinstance(edit.get("undo_id"), int):
        return "the result does not say where the previous version is kept"
    with UndoJournal(Path(directory)) as journal:
        entry = journal.entry(edit["undo_id"])
    if entry is None or entry.backup_path is None or not entry.backup_path.is_file():
        return "there is no backup of the previous version to compare with"
    try:
        return docx.Document(str(entry.backup_path)), docx.Document(str(document))
    except Exception as error:  # noqa: BLE001  a file python-docx cannot read is a failed edit
        return f"the edited document does not open ({error})"


def _children(document: Any) -> list[Any]:
    """The body's elements except the final section properties."""
    return [c for c in document.element.body if c.tag != f"{_W}sectPr"]


def _xml(element: Any) -> bytes:
    from lxml import etree

    return etree.tostring(element)


@check("only_the_asked_paragraphs_added")
def only_the_asked_paragraphs_added(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """docx.append_text: the original is untouched, and the asked text follows it."""
    pair = _backup_and_after(result, params)
    if isinstance(pair, str):
        return CheckResult.failed(pair)
    before, after = pair
    old, new = _children(before), _children(after)
    lines = str(params.get("text", "")).replace("\r\n", "\n").split("\n")
    if len(new) != len(old) + len(lines):
        return CheckResult.failed(
            f"expected {len(lines)} new paragraph(s), found {len(new) - len(old)}"
        )
    changed = [i + 1 for i, (a, b) in enumerate(zip(old, new, strict=False)) if _xml(a) != _xml(b)]
    if changed:
        return CheckResult.failed(f"existing content changed (body element {changed[0]})")
    added = ["".join(t.text or "" for t in p.iter(f"{_W}t")) for p in new[len(old) :]]
    if added != lines:
        return CheckResult.failed("the added paragraphs do not hold the text that was asked for")
    return CheckResult.ok(f"the original is unchanged and {len(lines)} paragraph(s) follow it")


@check("only_the_asked_text_replaced")
def only_the_asked_text_replaced(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """docx.replace_text: exactly the paragraphs holding the text changed, and only that text."""
    from vesper.capabilities.actions.wordfiles import body_paragraphs, run_text

    pair = _backup_and_after(result, params)
    if isinstance(pair, str):
        return CheckResult.failed(pair)
    before, after = pair
    find, replace = str(params.get("find", "")), str(params.get("replace", ""))
    if not find or not replace:
        return CheckResult.failed("the request's text to find and its replacement are missing")
    if len(_children(before)) != len(_children(after)):
        return CheckResult.failed("the number of paragraphs and tables changed")
    old_paragraphs, new_paragraphs = list(body_paragraphs(before)), list(body_paragraphs(after))
    if len(old_paragraphs) != len(new_paragraphs):
        return CheckResult.failed("the number of paragraphs changed")

    changed = 0
    for i, (old, new) in enumerate(zip(old_paragraphs, new_paragraphs, strict=True), start=1):
        held = find in run_text(old)
        same = _xml(old._p) == _xml(new._p)  # noqa: SLF001
        if not held:
            if not same:
                return CheckResult.failed(f"paragraph {i} changed but did not hold {find!r}")
            continue
        if len(old.runs) != len(new.runs):
            return CheckResult.failed(f"paragraph {i} gained or lost formatting runs")
        if run_text(new) != run_text(old).replace(find, replace):
            return CheckResult.failed(f"paragraph {i} does not hold exactly the replaced text")
        changed += 1
    if changed == 0:
        return CheckResult.failed(f"no paragraph held {find!r}, so nothing was replaced")
    return CheckResult.ok(f"{changed} paragraph(s) changed, each only by the replacement")
