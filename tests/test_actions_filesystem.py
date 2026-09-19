"""File operations for ACTIONs: planned read-only, applied through the journal."""

import pytest

from vesper.capabilities.actions.filesystem import (
    FileAction,
    FilePlan,
    PreconditionError,
    apply,
)
from vesper.safety.undo import UndoJournal


@pytest.fixture
def folder(tmp_path):
    home = tmp_path / "Downloads ñ"  # a space and non-ASCII, as real folders have
    home.mkdir()
    for name in ("a.pdf", "b.pdf", "photo.jpg"):
        (home / name).write_bytes(name.encode())
    return home


@pytest.fixture
def journal(tmp_path):
    recycled = tmp_path / "recycle-bin"
    recycled.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(recycled / p.name)) as opened:
        yield opened


# ------------------------------------------------------------------ planning is read-only
def test_planning_changes_nothing_and_lists_every_change_exactly(folder):
    before = sorted(p.name for p in folder.iterdir())
    plan = FilePlan()
    plan.make_folder(folder / "PDF")
    plan.move(folder / "a.pdf", folder / "PDF" / "a.pdf")  # into a folder the plan makes
    plan.rename(folder / "photo.jpg", "holiday.jpg")
    plan.trash(folder / "b.pdf")
    assert sorted(p.name for p in folder.iterdir()) == before
    assert [c.describe() for c in plan.changes] == [
        f"make folder {folder / 'PDF'}",
        f"move {folder / 'a.pdf'} -> {folder / 'PDF' / 'a.pdf'}",
        f"rename {folder / 'photo.jpg'} -> holiday.jpg",
        f"send to the Recycle Bin {folder / 'b.pdf'}",
    ]


def test_the_plan_sees_its_own_earlier_changes(folder):
    plan = FilePlan()
    plan.move(folder / "a.pdf", folder / "c.pdf")
    with pytest.raises(PreconditionError, match="does not exist"):
        plan.move(folder / "a.pdf", folder / "d.pdf")  # already moved away
    with pytest.raises(PreconditionError, match="never overwrites"):
        plan.move(folder / "b.pdf", folder / "c.pdf")  # already claimed
    plan.move(folder / "b.pdf", folder / "a.pdf")  # a.pdf was vacated: free again


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        (lambda p, f: p.move(f / "a.pdf", f / "b.pdf"), "never overwrites"),
        (lambda p, f: p.make_folder(f / "missing" / "deeper"), "does not create it silently"),
        (lambda p, f: p.move(f / "a.pdf", f / "missing" / "a.pdf"), "does not create it"),
        (lambda p, f: p.trash(f / "nothing.txt"), "does not exist"),
        (lambda p, f: p.rename(f / "a.pdf", "../escape.pdf"), "plain file name"),
        (lambda p, f: p.make_folder("relative"), "not a full path"),
    ],
)
def test_unsafe_changes_are_refused_while_planning(folder, operation, message):
    with pytest.raises(PreconditionError, match=message):
        operation(FilePlan(), folder)


def test_a_folder_cannot_be_moved_into_itself(folder):
    (folder / "sub").mkdir()
    with pytest.raises(PreconditionError, match="into itself"):
        FilePlan().move(folder / "sub", folder / "sub" / "inner")


@pytest.mark.parametrize(
    "target",
    ["C:\\", "C:\\Windows\\notes.txt", "C:\\Program Files\\x", "C:\\ProgramData\\x"],
)
def test_system_locations_are_refused(target):
    with pytest.raises(PreconditionError, match="drive root|system folder"):
        FilePlan().trash(target)


def test_the_home_folder_itself_and_vesper_are_refused(tmp_path):
    from pathlib import Path

    from vesper.core import paths

    with pytest.raises(PreconditionError, match="home folder itself"):
        FilePlan().make_folder(Path.home())
    with pytest.raises(PreconditionError, match="vesper's own folder"):
        FilePlan().trash(paths.home() / "README.md")


def test_planning_hundreds_of_files_stays_fast(tmp_path):
    """A quadratic lookup once made planning 300 files take 11 s; it is now ~0.5 s."""
    import time

    many = tmp_path / "many"
    many.mkdir()
    for i in range(300):
        (many / f"f{i}.pdf").write_bytes(b"x")
    started = time.perf_counter()
    plan = FilePlan()
    plan.make_folder(many / "PDF")
    for path in sorted(many.glob("*.pdf")):
        plan.move(path, many / "PDF" / path.name)
    assert len(plan.changes) == 301
    assert time.perf_counter() - started < 3.0


# ------------------------------------------------------------------ applying
def test_apply_makes_exactly_the_plan_through_the_journal(folder, journal):
    plan = FilePlan()
    plan.make_folder(folder / "PDF")
    plan.move(folder / "a.pdf", folder / "PDF" / "a.pdf")
    plan.trash(folder / "b.pdf")
    applied, skipped = apply(plan, journal=journal, trace_id="t1")
    assert skipped == [] and len(applied) == 3
    assert (folder / "PDF" / "a.pdf").exists() and not (folder / "b.pdf").exists()
    assert [e.id for e in journal.entries("t1")] == [a.undo_id for a in applied]
    assert all(r.reversed for r in journal.undo("t1"))
    assert sorted(p.name for p in folder.iterdir()) == ["a.pdf", "b.pdf", "photo.jpg"]


def test_a_change_that_no_longer_fits_is_skipped_and_the_rest_continue(folder, journal):
    plan = FilePlan()
    plan.move(folder / "a.pdf", folder / "x.pdf")
    plan.move(folder / "b.pdf", folder / "y.pdf")
    (folder / "x.pdf").write_bytes(b"appeared after planning")  # someone else's file
    applied, skipped = apply(plan, journal=journal, trace_id="t1")
    assert [s.change.target.name for s in skipped] == ["x.pdf"]
    assert "already exists" in skipped[0].reason
    assert (folder / "x.pdf").read_bytes() == b"appeared after planning"  # untouched
    assert [a.change.target.name for a in applied] == ["y.pdf"]


def test_a_file_action_plans_when_called_and_reports_what_it_did(folder, journal):
    def sort_pdfs(folder_path):
        plan = FilePlan()
        plan.make_folder(folder_path / "PDF")
        for pdf in sorted(folder_path.glob("*.pdf")):
            plan.move(pdf, folder_path / "PDF" / pdf.name)
        return plan

    action = FileAction(sort_pdfs)
    plan = action(folder_path=folder)  # calling plans; nothing moves
    assert len(plan.changes) == 3 and (folder / "a.pdf").exists()
    result = action.apply(plan, journal=journal, trace_id="t1")
    assert result["planned"] == 3 and len(result["applied"]) == 3 and result["skipped"] == []
    assert result["journal"] == str(journal.directory)
