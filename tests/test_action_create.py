"""fs.make_folder and fs.write_text: make a new folder or text file where the person says.

Everything runs on temporary folders, with the known-folder lookup pointed at one, so no
test touches the real Desktop or Documents.
"""

import pytest

from vesper.capabilities.actions import known_folders
from vesper.capabilities.actions.create import make_folder, plan_make_folder, plan_write_text
from vesper.capabilities.actions.filesystem import MAX_TEXT_BYTES, PreconditionError
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.core.resolver import Resolver, Verdict
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.actions import folder_created_where_asked, text_file_matches_request


@pytest.fixture
def journal(tmp_path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(bin_ / p.name)) as opened:
        yield opened


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    folder = tmp_path / "Desktop ñ"  # a space and a non-ASCII letter, as real paths have
    folder.mkdir()
    monkeypatch.setattr(
        known_folders, "location", lambda name: folder if name == "Desktop" else None
    )
    return folder


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


def run(spec, journal, tmp_path, **params):
    executor = Executor(runs_root=tmp_path / "runs")
    planned = executor.plan_action(spec, params)
    assert planned.planned, planned.reason
    return executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)


# ------------------------------------------------------------------ the folder plan
def test_a_new_folder_is_planned(tmp_path):
    plan = plan_make_folder(str(tmp_path / "Reports"))
    assert [(c.operation, c.target) for c in plan.changes] == [("mkdir", tmp_path / "Reports")]


def test_a_folder_that_exists_is_refused(tmp_path):
    (tmp_path / "Reports").mkdir()
    with pytest.raises(PreconditionError, match="already exists"):
        plan_make_folder(str(tmp_path / "Reports"))


def test_a_missing_parent_is_named_and_not_built(tmp_path):
    with pytest.raises(PreconditionError, match="does not create it silently"):
        plan_make_folder(str(tmp_path / "2026" / "Q1"))
    assert not (tmp_path / "2026").exists()


def test_a_relative_path_is_never_guessed():
    with pytest.raises(PreconditionError, match="not a full path"):
        plan_make_folder("Projects")


def test_system_folders_are_refused():
    with pytest.raises(PreconditionError, match="system folder"):
        plan_make_folder("C:\\Windows\\vesper-test")


# ------------------------------------------------------------------ the file plan
def test_a_new_file_is_planned_with_its_bytes(tmp_path):
    plan = plan_write_text(str(tmp_path / "todo.txt"), "buy milk ñ")
    (change,) = plan.changes
    assert change.operation == "create" and change.content == "buy milk ñ".encode()
    assert "10 bytes" in change.describe() or "11 bytes" in change.describe()


def test_a_file_that_exists_is_never_overwritten(tmp_path):
    (tmp_path / "todo.txt").write_text("mine")
    with pytest.raises(PreconditionError, match="never overwrites"):
        plan_write_text(str(tmp_path / "todo.txt"), "new")
    assert (tmp_path / "todo.txt").read_text() == "mine"


def test_there_is_no_empty_file_by_guess(tmp_path):
    with pytest.raises(PreconditionError, match="no text to write"):
        plan_write_text(str(tmp_path / "todo.txt"), "   ")


@pytest.mark.parametrize("name", ["run.bat", "setup.PS1", "tool.exe", "x.vbs", "link.lnk"])
def test_things_windows_runs_are_refused(tmp_path, name):
    with pytest.raises(PreconditionError, match="program or script"):
        plan_write_text(str(tmp_path / name), "echo hi")


def test_a_startup_folder_is_refused(tmp_path):
    startup = tmp_path / "Start Menu" / "Programs" / "Startup"
    startup.mkdir(parents=True)
    with pytest.raises(PreconditionError, match="Startup"):
        plan_write_text(str(startup / "note.txt"), "hi")


def test_a_note_has_a_size_limit(tmp_path):
    with pytest.raises(PreconditionError, match="not data dumps"):
        plan_write_text(str(tmp_path / "big.txt"), "x" * (MAX_TEXT_BYTES + 1))


def test_a_missing_folder_for_a_file_is_a_question(tmp_path):
    with pytest.raises(PreconditionError, match="does not create it silently"):
        plan_write_text(str(tmp_path / "nope" / "todo.txt"), "hi")


# ------------------------------------------------------------------ through the executor
def test_make_folder_confirmed_verified_and_undone(registry, journal, tmp_path):
    spec = registry.get("fs.make_folder")
    target = tmp_path / "New folder ñ"
    execution = run(spec, journal, tmp_path, path=str(target))
    assert execution.succeeded, execution.reason
    assert target.is_dir() and execution.result["folders_created"] == 1
    assert {c.name for c in execution.verification.runs} >= {"folder_created_where_asked"}
    assert all(r.reversed for r in journal.undo("t1"))
    assert not target.exists()


def test_write_text_confirmed_verified_and_undone(registry, journal, tmp_path):
    spec = registry.get("fs.write_text")
    target = tmp_path / "todo ñ.txt"
    execution = run(spec, journal, tmp_path, path=str(target), content="buy milk\nand bread")
    assert execution.succeeded, execution.reason
    assert target.read_bytes() == b"buy milk\nand bread" and execution.result["created"] == 1
    assert {c.name for c in execution.verification.runs} >= {"text_file_matches_request"}
    assert all(r.reversed for r in journal.undo("t1"))
    assert not target.exists()


def test_a_file_the_person_edited_is_not_undone(registry, journal, tmp_path):
    spec = registry.get("fs.write_text")
    target = tmp_path / "todo.txt"
    run(spec, journal, tmp_path, path=str(target), content="draft")
    target.write_text("draft, and then I kept working on it")
    results = journal.undo("t1")
    assert not any(r.reversed for r in results)
    assert target.exists()


def test_a_file_that_appears_after_planning_is_skipped_not_overwritten(registry, journal, tmp_path):
    spec = registry.get("fs.write_text")
    executor = Executor(runs_root=tmp_path / "runs")
    target = tmp_path / "todo.txt"
    params = {"path": str(target), "content": "mine"}
    planned = executor.plan_action(spec, params)
    target.write_text("theirs")  # took the name between the plan and the apply
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    assert not execution.succeeded  # every_planned_change_applied says what was left out
    assert target.read_text() == "theirs"


def test_the_text_check_catches_a_file_that_does_not_hold_the_text(registry, journal, tmp_path):
    spec = registry.get("fs.write_text")
    target = tmp_path / "todo.txt"
    params = {"path": str(target), "content": "buy milk"}
    execution = run(spec, journal, tmp_path, **params)
    target.write_text("something else")
    result = text_file_matches_request(execution.result, params, None)
    assert not result.passed and "does not hold the text" in result.reason


def test_the_folder_check_catches_the_wrong_folder(registry, journal, tmp_path):
    spec = registry.get("fs.make_folder")
    params = {"path": str(tmp_path / "A")}
    execution = run(spec, journal, tmp_path, **params)
    result = folder_created_where_asked(execution.result, {"path": str(tmp_path / "B")}, None)
    assert not result.passed and "was asked for" in result.reason


def test_the_handlers_are_file_actions(registry):
    assert registry.get("fs.make_folder").handler.entrypoint.endswith("create:make_folder")
    assert callable(make_folder.plan) and callable(make_folder.apply)


# ------------------------------------------------------------------ from the request
def test_a_full_path_is_taken_as_written(registry, tmp_path):
    spec = registry.get("fs.make_folder")
    extraction = extract(spec, f"create a folder at {tmp_path / 'Reports'}")
    assert extraction.params == {"path": str(tmp_path / "Reports")}


def test_a_name_and_a_known_folder(registry, desktop):
    spec = registry.get("fs.make_folder")
    extraction = extract(spec, "create a new folder called Projects on my desktop")
    assert extraction.params == {"path": str(desktop / "Projects")}


def test_a_name_and_a_folder_written_out(registry, tmp_path):
    spec = registry.get("fs.make_folder")
    extraction = extract(spec, f"make a folder named Invoices in {tmp_path}")
    assert extraction.params == {"path": str(tmp_path / "Invoices")}


def test_a_quoted_name(registry, desktop):
    spec = registry.get("fs.make_folder")
    extraction = extract(spec, 'make a folder "Old stuff" on my desktop')
    assert extraction.params == {"path": str(desktop / "Old stuff")}


def test_no_name_is_a_question(registry, desktop):
    extraction = extract(registry.get("fs.make_folder"), "create a folder on my desktop")
    assert extraction.missing == ("path",)
    assert "what to call the folder" in extraction.problems[0]


def test_no_place_is_a_question_not_the_current_directory(registry):
    extraction = extract(registry.get("fs.make_folder"), "create a folder called Projects")
    assert extraction.missing == ("path",)
    assert "which folder to put" in extraction.problems[0]


def test_two_places_are_a_question(registry, tmp_path):
    text = f"create a folder at {tmp_path / 'A'} and {tmp_path / 'B'}"
    extraction = extract(registry.get("fs.make_folder"), text)
    assert extraction.missing == ("path",) and "more than one" in extraction.problems[0]


def test_a_name_windows_cannot_hold_is_a_question(registry, desktop):
    extraction = extract(registry.get("fs.make_folder"), 'make a folder called "a:b" on my desktop')
    assert extraction.missing == ("path",) and "cannot be a folder name" in extraction.problems[0]


def test_write_text_from_a_name_a_folder_and_words(registry, desktop):
    spec = registry.get("fs.write_text")
    extraction = extract(spec, "create a text file called notes.txt on my desktop saying buy milk")
    assert extraction.params == {"path": str(desktop / "notes.txt"), "content": "buy milk"}


def test_write_text_with_quoted_text(registry, desktop):
    spec = registry.get("fs.write_text")
    text = 'write "meeting moved to friday" into a new file todo.txt on my desktop'
    extraction = extract(spec, text)
    assert extraction.params == {
        "path": str(desktop / "todo.txt"),
        "content": "meeting moved to friday",
    }


def test_write_text_to_a_full_path(registry, tmp_path):
    spec = registry.get("fs.write_text")
    extraction = extract(spec, f'make a new text file at {tmp_path / "hello.txt"} containing "hi"')
    assert extraction.params == {"path": str(tmp_path / "hello.txt"), "content": "hi"}


def test_a_full_path_to_a_file_that_exists_is_still_the_file_named(registry, tmp_path):
    """W03: as a name and a folder already are. The plan then says it exists (never overwriting
    it), and a retry after a stop can know it as the earlier run's (core/recovery.py)."""
    (tmp_path / "hello.txt").write_text("there", encoding="utf-8")
    spec = registry.get("fs.write_text")
    extraction = extract(spec, f'make a new text file at {tmp_path / "hello.txt"} containing "hi"')
    assert extraction.params == {"path": str(tmp_path / "hello.txt"), "content": "hi"}
    (tmp_path / "notes").write_text("x", encoding="utf-8")
    named = extract(spec, f'make a new text file at {tmp_path / "notes"} containing "hi"')
    assert named.params["path"] == str(tmp_path / "notes")  # as written: no extension guessed


def test_a_folder_that_exists_is_never_taken_for_a_new_one(registry, tmp_path):
    extraction = extract(registry.get("fs.make_folder"), f"create a new folder in {tmp_path}")
    assert extraction.missing == ("path",)  # a folder named there may be the parent


def test_a_file_name_without_an_extension_gets_txt(registry, desktop):
    spec = registry.get("fs.write_text")
    extraction = extract(spec, "create a file called notes on my desktop saying hi")
    assert extraction.params["path"] == str(desktop / "notes.txt")


def test_no_text_is_a_question_not_an_empty_file(registry, desktop):
    extraction = extract(
        registry.get("fs.write_text"), "create a text file called notes.txt on my desktop"
    )
    assert extraction.missing == ("content",)


def test_two_different_quoted_texts_are_a_question(registry, desktop):
    extraction = extract(
        registry.get("fs.write_text"), 'write "one" and "two" into todo.txt on my desktop'
    )
    assert extraction.missing == ("content",) and "more than one" in extraction.problems[0]


# ------------------------------------------------------------------ resolution
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("create a new folder called Projects on my desktop", "fs.make_folder"),
        ("make a folder at D:\\Work\\Reports", "fs.make_folder"),
        ("mkdir D:\\Work\\Backups", "fs.make_folder"),
        ("create a text file called notes.txt on my desktop saying buy milk", "fs.write_text"),
    ],
)
def test_the_requests_dispatch_by_trigger(registry, text, expected):
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == expected


@pytest.mark.parametrize(
    "text",
    [
        "how do I create a folder in windows",
        "how should I make a folder on my desktop for my notes",
        "what is a text file called notes.txt in linux",
    ],
)
def test_a_question_about_it_makes_nothing(registry, text):
    assert Resolver(registry).resolve(text, None).verdict is not Verdict.DISPATCH


def test_organise_still_owns_organise(registry):
    resolution = Resolver(registry).resolve("organise my downloads by type and date", None)
    assert resolution.capability.id == "fs.organise"
