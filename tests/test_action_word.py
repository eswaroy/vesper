"""docx.append_text and docx.replace_text: Word files, edited as files.

Every document is built in a temporary folder with python-docx, and the known-folder lookup
is pointed at one, so no test touches a real document.
"""

import hashlib
import zipfile

import docx
import pytest
from docx.enum.text import WD_BREAK
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from vesper.capabilities.actions import known_folders
from vesper.capabilities.actions.filesystem import PreconditionError
from vesper.capabilities.actions.wordfiles import (
    anywhere_count,
    body_paragraphs,
    plan_append_text,
    plan_replace_text,
    replace_in_paragraph,
    run_text,
)
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.core.resolver import Resolver, Verdict
from vesper.safety.confirm import decide
from vesper.safety.side_effects import classify, combine
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.wordfiles import (
    only_the_asked_paragraphs_added,
    only_the_asked_text_replaced,
)


@pytest.fixture
def journal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as opened:
        yield opened


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    folder = tmp_path / "Desktop ñ"
    folder.mkdir()
    monkeypatch.setattr(
        known_folders, "location", lambda name: folder if name == "Desktop" else None
    )
    return folder


def make_doc(path):
    """A heading; a sentence whose word "colour" is split across three runs (the middle one
    bold); a paragraph that must not change; a paragraph with the word twice; a table."""
    document = docx.Document()
    document.add_heading("Report", level=1)
    sentence = document.add_paragraph("The ")
    sentence.add_run("col").bold = True
    sentence.add_run("our of the sky is ")
    sentence.add_run("blue.")
    document.add_paragraph().add_run("Nothing to change here.").italic = True
    document.add_paragraph("colour twice: colour")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "colour chart"
    table.cell(0, 1).text = "other"
    document.save(path)
    return path


@pytest.fixture
def doc(tmp_path):
    return make_doc(tmp_path / "report ñ.docx")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def texts(path):
    return [run_text(p) for p in body_paragraphs(docx.Document(str(path)))]


def run(spec, journal, tmp_path, **params):
    executor = Executor(runs_root=tmp_path / "runs")
    planned = executor.plan_action(spec, params)
    assert planned.planned, planned.reason
    return executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)


def rewrite_zip(path, member, transform):
    """Copy the archive with one member's bytes transformed."""
    with zipfile.ZipFile(path) as source:
        members = {name: source.read(name) for name in source.namelist()}
    members[member] = transform(members[member])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in members.items():
            target.writestr(name, data)


# ------------------------------------------------------------------ append: the plan
def test_the_plan_adds_a_paragraph_at_the_end(doc):
    plan = plan_append_text(str(doc), "see attached invoice")
    (change,) = plan.changes
    assert change.operation == "edit" and change.before_sha256 == sha(doc)
    assert change.note == "add a paragraph at the end: 'see attached invoice'"


def test_several_lines_are_several_paragraphs(doc):
    note = plan_append_text(str(doc), "first\nsecond\nthird").changes[0].note
    assert note == "add a paragraph at the end: 'first' and 2 more paragraph(s)"


def test_there_is_no_empty_paragraph_by_guess(doc):
    with pytest.raises(PreconditionError, match="no text to add"):
        plan_append_text(str(doc), "   ")


def test_a_note_has_a_size_limit(doc):
    with pytest.raises(PreconditionError, match="the most vesper adds"):
        plan_append_text(str(doc), "x" * 20_001)


# ------------------------------------------------------------------ refusals shared by both
@pytest.mark.parametrize("name", ["old.doc", "macros.docm", "notes.txt", "book.xlsx"])
def test_other_file_types_are_refused(tmp_path, name):
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(PreconditionError, match="not a .docx document"):
        plan_append_text(str(tmp_path / name), "hi")


def test_a_document_open_in_word_is_refused(doc):
    (doc.parent / f"~${doc.name}").write_bytes(b"lock")
    with pytest.raises(PreconditionError, match="open in Word"):
        plan_append_text(str(doc), "hi")


def test_a_document_that_is_not_a_zip_is_refused(tmp_path):
    (tmp_path / "broken.docx").write_bytes(b"this is not a document")
    with pytest.raises(PreconditionError, match="not a readable .docx"):
        plan_replace_text(str(tmp_path / "broken.docx"), "a", "b")


def test_tracked_changes_are_refused_because_their_text_is_invisible(doc):
    marker = (
        b'<w:ins w:id="9" w:author="a" w:date="2026-01-01T00:00:00Z">'
        b"<w:r><w:t>x</w:t></w:r></w:ins></w:p>"
    )
    rewrite_zip(doc, "word/document.xml", lambda data: data.replace(b"</w:p>", marker, 1))
    before = sha(doc)
    with pytest.raises(PreconditionError, match="tracked changes"):
        plan_replace_text(str(doc), "colour", "color")
    assert sha(doc) == before


def test_a_document_with_macros_or_embedded_objects_is_refused(doc):
    with zipfile.ZipFile(doc, "a") as archive:
        archive.writestr("word/embeddings/oleObject1.bin", b"x")
    with pytest.raises(PreconditionError, match="embedded objects"):
        plan_append_text(str(doc), "hi")


def test_a_relative_path_is_never_guessed():
    with pytest.raises(PreconditionError, match="not a full path"):
        plan_append_text("report.docx", "hi")


# ------------------------------------------------------------------ replace: the engine
def test_a_word_split_across_runs_is_replaced_and_keeps_the_first_runs_formatting(doc):
    document = docx.Document(str(doc))
    sentence = [p for p in document.paragraphs if p.text.startswith("The ")][0]
    runs_before = len(sentence.runs)
    assert replace_in_paragraph(sentence, "colour", "color") == 1
    assert sentence.text == "The color of the sky is blue."
    assert len(sentence.runs) == runs_before  # no run added or removed
    assert sentence.runs[1].text == "color" and sentence.runs[1].bold  # the "col" run, bold


def test_every_occurrence_in_a_paragraph_is_replaced(doc):
    document = docx.Document(str(doc))
    paragraph = [p for p in document.paragraphs if p.text.startswith("colour twice")][0]
    assert replace_in_paragraph(paragraph, "colour", "hue") == 2
    assert paragraph.text == "hue twice: hue"


def test_a_replacement_that_contains_the_text_does_not_loop(doc):
    document = docx.Document(str(doc))
    paragraph = [p for p in document.paragraphs if p.text.startswith("colour twice")][0]
    assert replace_in_paragraph(paragraph, "colour", "colours") == 2
    assert paragraph.text == "colours twice: colours"


def test_a_match_that_spans_a_page_break_is_refused(tmp_path):
    path = tmp_path / "breaks.docx"
    document = docx.Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("col")
    paragraph.add_run().add_break(WD_BREAK.PAGE)
    paragraph.add_run("our")
    document.save(path)
    before = sha(path)
    with pytest.raises(PreconditionError, match="picture, a field or a page break"):
        plan_replace_text(str(path), "colour", "color")
    assert sha(path) == before


def test_a_rendering_hint_word_saves_does_not_block_a_replacement(tmp_path):
    path = tmp_path / "hint.docx"
    document = docx.Document()
    paragraph = document.add_paragraph()
    run = paragraph.add_run("the colour")
    run._r.insert(0, parse_xml(f"<w:lastRenderedPageBreak {nsdecls('w')}/>"))
    document.save(path)
    assert "in 1 place(s)" in plan_replace_text(str(path), "colour", "color").changes[0].note


def test_every_cell_of_a_table_is_reached_and_none_twice(tmp_path):
    """Regression: paragraphs were once de-duplicated by id(), which Python reuses after an
    object is freed, so a different table cell could be skipped as "already seen"."""
    path = tmp_path / "grid.docx"
    document = docx.Document()
    for i in range(30):
        document.add_paragraph(f"paragraph {i} colour")
    table = document.add_table(rows=10, cols=4)
    for r in range(10):
        for c in range(4):
            table.cell(r, c).text = f"cell {r}-{c} colour"
    merged = table.cell(0, 0).merge(table.cell(0, 1))  # a merged cell is one paragraph, once
    merged.text = "merged colour"
    document.save(path)
    found = [run_text(p) for p in body_paragraphs(docx.Document(str(path)))]
    assert len(found) == len(set(found)) == 30 + 39  # 40 cells, two of them merged into one
    plan = plan_replace_text(str(path), "colour", "color")
    assert plan.changes[0].note == "replace 'colour' with 'color' in 69 place(s)"


def test_repeated_replacements_of_a_larger_document_keep_verifying(registry, tmp_path, journal):
    path = tmp_path / "long.docx"
    document = docx.Document()
    for i in range(60):
        paragraph = document.add_paragraph("The colour of item ")
        paragraph.add_run(f"{i} ").bold = True
        paragraph.add_run("is a shade of colour.")
    table = document.add_table(rows=6, cols=4)
    for r in range(6):
        for c in range(4):
            table.cell(r, c).text = f"cell {r}-{c} colour"
    document.save(path)
    spec = registry.get("docx.replace_text")
    for i in range(6):
        find, replace = ("colour", "color") if i % 2 == 0 else ("color", "colour")
        params = {"document": str(path), "find": find, "replace": replace}
        assert run(spec, journal, tmp_path, **params).succeeded, i


# ------------------------------------------------------------------ replace: the plan
def test_the_plan_counts_the_places_including_a_table(doc):
    note = plan_replace_text(str(doc), "colour", "color").changes[0].note
    assert note == "replace 'colour' with 'color' in 4 place(s)"  # split, twice, and the table


def test_text_that_is_not_there_is_refused(doc):
    with pytest.raises(PreconditionError, match="is not in report"):
        plan_replace_text(str(doc), "purple", "violet")


def test_text_only_where_vesper_does_not_edit_is_said_so(tmp_path):
    path = tmp_path / "link.docx"
    document = docx.Document()
    paragraph = document.add_paragraph("see ")
    paragraph._p.append(
        parse_xml(
            f'<w:hyperlink {nsdecls("w")} w:anchor="x"><w:r><w:t>colour</w:t></w:r></w:hyperlink>'
        )
    )
    document.save(path)
    with pytest.raises(PreconditionError, match="only in places vesper does not edit"):
        plan_replace_text(str(path), "colour", "color")


def test_occurrences_left_in_a_hyperlink_are_counted_not_skipped_in_silence(tmp_path):
    path = tmp_path / "mixed.docx"
    document = docx.Document()
    document.add_paragraph("the colour is nice")
    paragraph = document.add_paragraph("see ")
    paragraph._p.append(
        parse_xml(
            f'<w:hyperlink {nsdecls("w")} w:anchor="x"><w:r><w:t>colour</w:t></w:r></w:hyperlink>'
        )
    )
    document.save(path)
    note = plan_replace_text(str(path), "colour", "color").changes[0].note
    assert note.endswith(
        "in 1 place(s); 1 more sit in places vesper does not edit and stay as they are"
    )
    assert anywhere_count(docx.Document(str(path)), "colour") == 2


@pytest.mark.parametrize(
    ("find", "replace", "message"),
    [
        ("colour", "", "does not delete text this way"),
        ("colour", "colour", "the same"),
        ("", "x", "nothing to look for"),
        ("a\nb", "x", "single line"),
        ("x" * 501, "y", "single line"),
    ],
)
def test_a_replacement_that_is_empty_or_pointless_is_refused(doc, find, replace, message):
    with pytest.raises(PreconditionError, match=message):
        plan_replace_text(str(doc), find, replace)


# ------------------------------------------------------------------ through the executor
def test_append_confirmed_verified_and_undone_to_the_exact_bytes(registry, doc, journal, tmp_path):
    original = sha(doc)
    params = {"document": str(doc), "text": "see attached invoice"}
    execution = run(registry.get("docx.append_text"), journal, tmp_path, **params)
    assert execution.succeeded, execution.reason
    assert docx.Document(str(doc)).paragraphs[-1].text == "see attached invoice"  # the last one
    assert {c.name for c in execution.verification.runs} >= {"only_the_asked_paragraphs_added"}
    assert all(r.reversed for r in journal.undo("t1"))
    assert sha(doc) == original


def test_replace_confirmed_verified_and_undone_to_the_exact_bytes(registry, doc, journal, tmp_path):
    original = sha(doc)
    params = {"document": str(doc), "find": "colour", "replace": "color"}
    execution = run(registry.get("docx.replace_text"), journal, tmp_path, **params)
    assert execution.succeeded, execution.reason
    assert not any("colour" in t for t in texts(doc))
    assert {c.name for c in execution.verification.runs} >= {"only_the_asked_text_replaced"}
    assert all(r.reversed for r in journal.undo("t1"))
    assert sha(doc) == original


def test_a_replacement_leaves_every_other_paragraph_byte_for_byte(registry, doc, journal, tmp_path):
    before = docx.Document(str(doc))
    untouched = [p._p.xml for p in body_paragraphs(before) if "colour" not in run_text(p)]
    params = {"document": str(doc), "find": "colour", "replace": "color"}
    assert run(registry.get("docx.replace_text"), journal, tmp_path, **params).succeeded
    after = docx.Document(str(doc))
    kept = [p._p.xml for p in body_paragraphs(after) if "color" not in run_text(p)]
    assert kept == untouched and len(untouched) >= 2  # the heading and the italic paragraph


def test_a_file_saved_after_the_plan_is_never_overwritten(registry, doc, journal, tmp_path):
    spec = registry.get("docx.replace_text")
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"document": str(doc), "find": "colour", "replace": "color"}
    planned = executor.plan_action(spec, params)
    theirs = docx.Document(str(doc))
    theirs.add_paragraph("written in Word after the plan")
    theirs.save(doc)
    saved = sha(doc)
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    assert not execution.succeeded and sha(doc) == saved


def test_undo_refuses_to_overwrite_work_saved_after_the_edit(registry, doc, journal, tmp_path):
    params = {"document": str(doc), "text": "appended"}
    run(registry.get("docx.append_text"), journal, tmp_path, **params)
    later = docx.Document(str(doc))
    later.add_paragraph("and then I kept working")
    later.save(doc)
    kept = sha(doc)
    assert not any(r.reversed for r in journal.undo("t1")) and sha(doc) == kept


def test_the_append_check_catches_changed_existing_content(registry, doc, journal, tmp_path):
    params = {"document": str(doc), "text": "appended"}
    execution = run(registry.get("docx.append_text"), journal, tmp_path, **params)
    sneaky = docx.Document(str(doc))
    sneaky.paragraphs[0].runs[0].text = "Changed heading"
    sneaky.save(doc)
    outcome = only_the_asked_paragraphs_added(execution.result, params, None)
    assert not outcome.passed and "existing content changed" in outcome.reason


def test_the_append_check_catches_the_wrong_text(registry, doc, journal, tmp_path):
    params = {"document": str(doc), "text": "appended"}
    execution = run(registry.get("docx.append_text"), journal, tmp_path, **params)
    outcome = only_the_asked_paragraphs_added(execution.result, dict(params, text="other"), None)
    assert not outcome.passed and "do not hold the text" in outcome.reason


def test_the_replace_check_catches_a_paragraph_changed_that_did_not_hold_the_text(
    registry, doc, journal, tmp_path
):
    params = {"document": str(doc), "find": "colour", "replace": "color"}
    execution = run(registry.get("docx.replace_text"), journal, tmp_path, **params)
    sneaky = docx.Document(str(doc))
    sneaky.paragraphs[0].runs[0].text = "Changed heading"
    sneaky.save(doc)
    outcome = only_the_asked_text_replaced(execution.result, params, None)
    assert not outcome.passed and "did not hold" in outcome.reason


def test_the_replace_check_catches_an_edit_that_is_not_exactly_the_replacement(
    registry, doc, journal, tmp_path
):
    params = {"document": str(doc), "find": "colour", "replace": "color"}
    execution = run(registry.get("docx.replace_text"), journal, tmp_path, **params)
    outcome = only_the_asked_text_replaced(execution.result, dict(params, replace="hue"), None)
    assert not outcome.passed and "exactly the replaced text" in outcome.reason


def test_the_gate_asks_and_shows_the_change(registry, doc):
    spec = registry.get("docx.replace_text")
    plan = plan_replace_text(str(doc), "colour", "color")
    words = classify('replace "colour" with "color" in report.docx')
    decision = decide(spec, combine(words, spec.side_effects), {}, changes=plan.changes)
    assert decision.required and decision.reversible and "in 4 place(s)" in decision.writes[0]


# ------------------------------------------------------------------ from the request
def test_append_from_a_quoted_line_and_a_written_path(registry, doc):
    text = f'add the line "meeting moved to friday" to "{doc}"'
    extraction = extract(registry.get("docx.append_text"), text)
    assert extraction.params == {"document": str(doc), "text": "meeting moved to friday"}


def test_append_text_that_is_not_quoted_never_includes_the_location(registry, desktop):
    make_doc(desktop / "cover.docx")
    text = (
        "write a new paragraph saying thanks for your time at the end of cover.docx on my desktop"
    )
    extraction = extract(registry.get("docx.append_text"), text)
    assert extraction.params["text"] == "thanks for your time"
    assert extraction.params["document"] == str(desktop / "cover.docx")


def test_two_quoted_texts_are_a_question(registry, desktop):
    make_doc(desktop / "report.docx")
    extraction = extract(
        registry.get("docx.append_text"), 'add "one" and "two" to report.docx on my desktop'
    )
    assert "text" in extraction.missing and "more than one" in " ".join(extraction.problems)


def test_replace_from_the_request(registry, desktop):
    make_doc(desktop / "report.docx")
    text = 'replace "colour" with "color" in report.docx on my desktop'
    assert extract(registry.get("docx.replace_text"), text).params == {
        "document": str(desktop / "report.docx"),
        "find": "colour",
        "replace": "color",
    }


def test_replace_a_bare_word(registry, desktop):
    make_doc(desktop / "proposal.docx")
    text = "replace the word draft with final in proposal.docx on my desktop"
    params = extract(registry.get("docx.replace_text"), text).params
    assert params["find"] == "draft" and params["replace"] == "final"


def test_two_replacements_in_one_request_are_a_question(registry, desktop):
    make_doc(desktop / "report.docx")
    text = 'replace "a" with "b" and "c" with "d" in report.docx on my desktop'
    extraction = extract(registry.get("docx.replace_text"), text)
    assert "find" in extraction.missing and "more than one replacement" in " ".join(
        extraction.problems
    )


def test_a_replacement_with_no_replacement_is_a_question(registry, desktop):
    make_doc(desktop / "report.docx")
    extraction = extract(
        registry.get("docx.replace_text"), "replace colour in report.docx on my desktop"
    )
    assert set(extraction.missing) >= {"find", "replace"}


# ------------------------------------------------------------------ resolution
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('add the line "meeting moved to friday" to report.docx', "docx.append_text"),
        ('append "see attached invoice" to letter.docx', "docx.append_text"),
        ('replace "colour" with "color" in report.docx', "docx.replace_text"),
        ("change every draft to final in proposal.docx", "docx.replace_text"),
    ],
)
def test_the_requests_dispatch_by_trigger(registry, text, expected):
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == expected


@pytest.mark.parametrize(
    "text",
    [
        "how do I add a paragraph to a word document",
        "how do I find and replace text in word",
        "how should I replace colour with color in report.docx",
    ],
)
def test_a_question_about_it_changes_nothing(registry, text):
    resolution = Resolver(registry).resolve(text, None)
    assert not (resolution.capability and resolution.capability.id.startswith("docx.append"))
    assert not (resolution.capability and resolution.capability.id == "docx.replace_text")


def test_the_neighbours_keep_their_own_requests(registry):
    for text, expected in (
        ("create a text file called notes.txt on my desktop saying buy milk", "fs.write_text"),
        ("set B3 to 45 in budget.xlsx", "xlsx.set_cell"),
        ("open D:\\Work\\minutes.docx in word", "app.open"),
    ):
        assert Resolver(registry).resolve(text, None).capability.id == expected
