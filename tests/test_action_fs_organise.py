"""fs.organise — the Phase 2 exit criterion: organise, confirm, undo.

Everything runs on temporary folders. The known-folder lookup is pointed at a temporary
folder too, so no test ever reads the real Downloads.
"""

import os
import time

import pytest

from vesper.capabilities.actions import known_folders
from vesper.capabilities.actions.filesystem import PreconditionError
from vesper.capabilities.actions.filesystem import apply as apply_plan
from vesper.capabilities.actions.organise import organise, plan_organise
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.actions import organised_by_rule

JUNE = time.mktime((2026, 6, 15, 12, 0, 0, 0, 0, -1))


@pytest.fixture
def downloads(tmp_path):
    folder = tmp_path / "Downloads ñ"
    folder.mkdir()
    for name in ("report.pdf", "photo.JPG", "data.csv", "backup.zip", "no_extension"):
        path = folder / name
        path.write_bytes(name.encode())
        os.utime(path, (JUNE, JUNE))
    (folder / "movie.mp4.crdownload").write_bytes(b"still arriving")
    (folder / "~$draft.docx").write_bytes(b"lock")
    (folder / "desktop.ini").write_bytes(b"[.ShellClassInfo]")
    (folder / "project").mkdir()
    (folder / "project" / "main.py").write_bytes(b"print()")
    return folder


@pytest.fixture
def journal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as opened:
        yield opened


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("fs.organise")


def moves(plan):
    return {c.source.name: c.target for c in plan.changes if c.operation == "move"}


# ------------------------------------------------------------------ the rules
def test_by_type(downloads):
    moved = moves(plan_organise(str(downloads), "type"))
    assert moved == {
        "backup.zip": downloads / "Archives" / "backup.zip",
        "data.csv": downloads / "Spreadsheets" / "data.csv",
        "no_extension": downloads / "Other" / "no_extension",
        "photo.JPG": downloads / "Images" / "photo.JPG",  # extension case does not matter
        "report.pdf": downloads / "Documents" / "report.pdf",
    }


def test_by_type_and_date(downloads):
    moved = moves(plan_organise(str(downloads), "type_and_date"))
    assert moved["report.pdf"] == downloads / "Documents" / "2026-06" / "report.pdf"
    plan = plan_organise(str(downloads), "type_and_date")
    folders = [c.target for c in plan.changes if c.operation == "mkdir"]
    assert downloads / "Documents" in folders and downloads / "Documents" / "2026-06" in folders


def test_by_date(downloads):
    assert moves(plan_organise(str(downloads), "date"))["data.csv"] == (
        downloads / "2026-06" / "data.csv"
    )


def test_what_is_left_alone(downloads):
    moved = moves(plan_organise(str(downloads)))
    for name in ("movie.mp4.crdownload", "~$draft.docx", "desktop.ini", "project"):
        assert name not in moved
    assert all(c.source.parent == downloads for c in plan_organise(str(downloads)).changes
               if c.operation == "move")  # fmt: skip


def test_a_taken_name_gets_a_number_never_an_overwrite(downloads):
    (downloads / "Documents").mkdir()
    (downloads / "Documents" / "report.pdf").write_bytes(b"already filed")
    plan = plan_organise(str(downloads))
    assert moves(plan)["report.pdf"] == downloads / "Documents" / "report (1).pdf"
    assert downloads / "Documents" not in [c.target for c in plan.changes if c.operation == "mkdir"]


def test_a_file_named_like_a_category_is_moved_before_the_folder_is_made(downloads, journal):
    """The plan sees its own changes: the file leaves for Other/, then the name is free."""
    (downloads / "Documents").write_bytes(b"a file, not a folder")
    plan = plan_organise(str(downloads))
    order = [(c.operation, c.target) for c in plan.changes]
    file_moved = order.index(("move", downloads / "Other" / "Documents"))
    folder_made = order.index(("mkdir", downloads / "Documents"))
    assert file_moved < folder_made
    applied, skipped = apply_plan(plan, journal=journal, trace_id="t1")
    assert skipped == []
    assert (downloads / "Documents" / "report.pdf").exists()
    assert (downloads / "Other" / "Documents").read_bytes() == b"a file, not a folder"


def test_a_folder_blocked_by_a_file_that_stays_is_refused(tmp_path):
    """A hidden file is always left alone, so if it holds a category's name, planning stops."""
    import ctypes
    import stat as stat_module

    folder = tmp_path / "blocked"
    folder.mkdir()
    (folder / "report.pdf").write_bytes(b"pdf")
    blocker = folder / "Documents"
    blocker.write_bytes(b"x")
    if not hasattr(blocker.stat(), "st_file_attributes"):
        pytest.skip("needs Windows file attributes")
    ctypes.windll.kernel32.SetFileAttributesW(str(blocker), stat_module.FILE_ATTRIBUTE_HIDDEN)
    try:
        with pytest.raises(PreconditionError, match="cannot be used as a folder"):
            plan_organise(str(folder))
    finally:
        ctypes.windll.kernel32.SetFileAttributesW(str(blocker), stat_module.FILE_ATTRIBUTE_NORMAL)


def test_an_unknown_rule_is_refused(downloads):
    with pytest.raises(PreconditionError, match="by must be one of"):
        plan_organise(str(downloads), "size")


# ------------------------------------------------------------------ through the executor
def test_organise_confirmed_verified_and_fully_undone(spec, downloads, journal, tmp_path):
    before = sorted(p.name for p in downloads.iterdir())
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"folder": str(downloads), "by": "type_and_date"}
    planned = executor.plan_action(spec, params)
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    assert execution.succeeded, execution.reason
    assert execution.result["moved"] == 5
    assert {c.name for c in execution.verification.runs} >= {"organised_by_rule"}
    assert all(r.reversed for r in journal.undo("t1"))
    assert sorted(p.name for p in downloads.iterdir()) == before


def test_the_rule_check_catches_a_misplaced_file(spec, downloads, journal, tmp_path):
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"folder": str(downloads), "by": "type"}
    planned = executor.plan_action(spec, params)
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    doctored = dict(execution.result)
    moved_pdf = downloads / "Documents" / "report.pdf"
    wrong_place = downloads / "Images" / "report.pdf"
    moved_pdf.rename(wrong_place)
    doctored["applied"] = [
        dict(c, target=str(wrong_place)) if c["target"] == str(moved_pdf) else c
        for c in execution.result["applied"]
    ]
    result = organised_by_rule(doctored, params, None)
    assert not result.passed and "not where 'type' puts it" in result.reason


# ------------------------------------------------------------------ from the request
@pytest.fixture
def my_downloads(monkeypatch, downloads):
    monkeypatch.setattr(
        known_folders, "location", lambda name: downloads if name == "Downloads" else None
    )
    return downloads


def test_the_exit_request_fills_both_parameters(spec, my_downloads):
    extraction = extract(spec, "organise my downloads by type and date")
    assert extraction.complete
    assert extraction.params == {"folder": str(my_downloads), "by": "type_and_date"}


@pytest.mark.parametrize(
    ("text", "by"),
    [
        ("organise my downloads", None),  # the default applies: nothing was said
        ("sort out my downloads by date and type", "type_and_date"),
        ("tidy up my downloads by date", "date"),
    ],
)
def test_the_rule_is_read_from_the_words(spec, my_downloads, text, by):
    extraction = extract(spec, text)
    assert extraction.complete and extraction.params.get("by") == by


def test_two_rules_are_a_question_not_the_default(spec, my_downloads):
    extraction = extract(spec, "organise my downloads by type or date")
    assert "by" in extraction.missing
    assert "more than one by" in extraction.problems[0]


def test_two_folders_are_a_question(spec, my_downloads):
    assert "folder" in extract(spec, "organise my downloads and my desktop").missing


def test_a_folder_windows_cannot_locate_is_a_question(spec, monkeypatch):
    monkeypatch.setattr(known_folders, "location", lambda name: None)
    extraction = extract(spec, "organise my downloads")
    assert extraction.missing == ("folder",)
    assert "Windows does not say where" in extraction.problems[0]


def test_the_handler_is_the_file_action(spec):
    assert spec.handler.entrypoint == "vesper.capabilities.actions.organise:organise"
    assert callable(organise.plan) and callable(organise.apply)
