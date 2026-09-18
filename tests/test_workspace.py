"""The workspace: typed immutable artifacts, references, checkpoints, delivery."""

import json

import pytest

from vesper.core.enums import Sensitivity
from vesper.core.workspace import (
    CHECKPOINT_FILE,
    SPILL_BYTES,
    ArtifactType,
    Workspace,
    WorkspaceError,
    accepts,
    deliver,
    raise_sensitivity,
    references_in,
)


@pytest.fixture
def workspace(tmp_path):
    return Workspace("task-1", tmp_path / "task")


@pytest.fixture
def report(tmp_path):
    path = tmp_path / "report.txt"
    path.write_text("three pages", encoding="utf-8")
    return path


def bind(workspace, name, value, kind, sensitivity=Sensitivity.NORMAL, step="s1"):
    return workspace.bind(
        name,
        value,
        artifact_type=kind,
        produced_by="demo.tool",
        step_id=step,
        sensitivity=sensitivity,
    )


# ------------------------------------------------------------------ binding
def test_artifacts_are_typed_and_files_are_hashed(workspace, report):
    artifact = bind(workspace, "source", report, ArtifactType.FILE)
    assert artifact.value == str(report)
    assert artifact.sha256 and len(artifact.sha256) == 64
    assert artifact.size_bytes == len("three pages")


def test_a_name_is_bound_once(workspace):
    # Rebinding mid-task is how a later step reads a value no earlier step produced.
    bind(workspace, "summary", "first", ArtifactType.TEXT)
    with pytest.raises(WorkspaceError, match="immutable"):
        bind(workspace, "summary", "second", ArtifactType.TEXT)


@pytest.mark.parametrize(
    ("value", "kind", "message"),
    [
        (42, ArtifactType.TEXT, "should be text, got int"),
        (True, ArtifactType.NUMBER, "should be number, got bool"),
        ("C:/no/such/file.pdf", ArtifactType.FILE, "should be a file on disk"),
        ("a string", ArtifactType.JSON, "should be json, got str"),
    ],
)
def test_a_value_must_match_its_declared_type(workspace, value, kind, message):
    with pytest.raises(WorkspaceError, match=message):
        bind(workspace, "thing", value, kind)


# ------------------------------------------------------------------ references
def test_whole_value_references_resolve_including_nested(workspace):
    bind(workspace, "text", "hello", ArtifactType.TEXT)
    bind(workspace, "count", 3, ArtifactType.NUMBER)
    schema = {"properties": {"body": {"type": "string"}, "items": {"type": "array"}}}
    resolved = workspace.resolve({"body": "$text", "items": ["$text", {"n": "$count"}]}, schema)
    assert resolved == {"body": "hello", "items": ["hello", {"n": 3}]}


@pytest.mark.parametrize("literal", ["costs $5", "$5", "C:/data/$weird/x.txt", "plain", "$Upper"])
def test_text_that_merely_contains_a_dollar_is_left_alone(workspace, literal):
    schema = {"properties": {"body": {"type": "string"}}}
    assert workspace.resolve({"body": literal}, schema) == {"body": literal}


def test_every_unbound_or_mistyped_reference_is_reported(workspace):
    bind(workspace, "count", 3, ArtifactType.NUMBER)
    schema = {"properties": {"body": {"type": "string"}, "other": {"type": "string"}}}
    with pytest.raises(WorkspaceError) as raised:
        workspace.resolve({"body": "$count", "other": "$missing"}, schema)
    problems = " | ".join(raised.value.problems)
    assert "$count is number, but the parameter expects string" in problems
    assert "$missing is not bound" in problems


def test_a_string_parameter_accepts_a_file_path_but_not_the_reverse():
    assert accepts("string", ArtifactType.FILE)
    assert not accepts("file", ArtifactType.TEXT)
    assert not accepts("integer", ArtifactType.TEXT)


def test_references_are_found_anywhere_in_a_parameter():
    assert references_in({"a": ["$x", "not $y"], "b": "$z"}) == ["x", "z"]


def test_sensitivity_only_rises():
    assert raise_sensitivity("NORMAL", "CRITICAL", "HIGH") is Sensitivity.CRITICAL
    assert raise_sensitivity() is Sensitivity.NORMAL


# ------------------------------------------------------------------ checkpoints
def test_a_checkpoint_round_trips_every_type(workspace, report):
    workspace.inputs = {"source_path": str(report)}
    bind(workspace, "source", report, ArtifactType.FILE, Sensitivity.HIGH, step=None)
    bind(workspace, "text", "héllo", ArtifactType.TEXT)
    bind(workspace, "count", 2.5, ArtifactType.NUMBER)
    bind(workspace, "flag", False, ArtifactType.BOOLEAN)
    bind(workspace, "data", {"rows": [1, 2]}, ArtifactType.JSON)
    workspace.completed.append("s1")
    workspace.checkpoint()

    loaded = Workspace.load(workspace.root)
    assert loaded.artifacts == workspace.artifacts
    assert loaded.completed == ["s1"]
    assert loaded.inputs == {"source_path": str(report)}


def test_checkpoints_are_written_atomically(workspace):
    bind(workspace, "text", "v", ArtifactType.TEXT)
    path = workspace.checkpoint()
    assert path.name == CHECKPOINT_FILE
    assert not list(workspace.root.glob(".*.tmp"))  # replaced into place, nothing left over
    json.loads(path.read_text(encoding="utf-8"))


def test_a_large_value_spills_out_of_the_checkpoint(workspace):
    big = "x" * (SPILL_BYTES + 10)
    bind(workspace, "big", big, ArtifactType.TEXT)
    workspace.checkpoint()
    assert (workspace.root / "artifacts" / "big.json").is_file()
    assert (workspace.root / CHECKPOINT_FILE).stat().st_size < SPILL_BYTES
    assert Workspace.load(workspace.root).artifacts["big"].value == big


def test_an_unknown_checkpoint_version_is_refused(workspace):
    workspace.checkpoint()
    path = workspace.root / CHECKPOINT_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    document["version"] = 99
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(WorkspaceError, match="unsupported version"):
        Workspace.load(workspace.root)


def test_a_changed_or_vanished_file_is_stale(workspace, tmp_path):
    kept, edited = tmp_path / "kept.txt", tmp_path / "edited.txt"
    for path in (kept, edited):
        path.write_text("original", encoding="utf-8")
    bind(workspace, "kept", kept, ArtifactType.FILE)
    bind(workspace, "edited", edited, ArtifactType.FILE)
    edited.write_text("changed!", encoding="utf-8")
    assert workspace.stale() == ["edited"]

    kept.replace(tmp_path / "moved.txt")
    assert sorted(workspace.stale()) == ["edited", "kept"]


def test_discarding_a_step_forgets_only_its_outputs(workspace):
    bind(workspace, "a", "one", ArtifactType.TEXT, step="s1")
    bind(workspace, "b", "two", ArtifactType.TEXT, step="s2")
    workspace.completed = ["s1", "s2"]
    workspace.discard_step("s2")
    assert set(workspace.artifacts) == {"a"}
    assert workspace.completed == ["s1"]


# ------------------------------------------------------------------ delivery
@pytest.fixture
def journal(tmp_path):
    from vesper.safety.undo import UndoJournal

    recycled = tmp_path / "recycle-bin"
    recycled.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.rename(recycled / p.name)) as opened:
        yield opened


def test_a_delivery_is_journalled_and_undoable(report, tmp_path, journal):
    folder = tmp_path / "out"
    folder.mkdir()
    delivered = deliver(report, folder, journal=journal, trace_id="t1")
    assert [e.id for e in journal.entries("t1")] == [delivered.undo_id]
    [result] = journal.undo("t1")
    assert result.reversed and not delivered.destination.exists()


def test_delivery_copies_into_the_chosen_folder(report, tmp_path, journal):
    folder = tmp_path / "out"
    folder.mkdir()
    delivered = deliver(report, folder, journal=journal, trace_id="t1")
    assert delivered.destination == folder / "report.txt"
    assert delivered.destination.read_text(encoding="utf-8") == "three pages"
    assert delivered.created and len(delivered.sha256) == 64


def test_delivery_never_overwrites(report, tmp_path, journal):
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "report.txt").write_text("someone else's work", encoding="utf-8")
    (folder / "report (1).txt").write_text("also theirs", encoding="utf-8")

    delivered = deliver(report, folder, journal=journal, trace_id="t1")
    assert delivered.destination.name == "report (2).txt"
    assert (folder / "report.txt").read_text(encoding="utf-8") == "someone else's work"
    assert (folder / "report (1).txt").read_text(encoding="utf-8") == "also theirs"


def test_delivery_can_rename_but_only_to_a_plain_name(report, tmp_path, journal):
    assert (
        deliver(report, tmp_path, name="final.txt", journal=journal, trace_id="t1").destination.name
        == "final.txt"
    )
    with pytest.raises(WorkspaceError, match="plain file name"):
        deliver(report, tmp_path, name="../escape.txt", journal=journal, trace_id="t1")


@pytest.mark.parametrize(
    ("destination", "message"),
    [("relative/folder", "full path"), (None, "does not exist")],
)
def test_delivery_needs_an_existing_absolute_folder(
    report, tmp_path, journal, destination, message
):
    target = destination or tmp_path / "missing"
    with pytest.raises(WorkspaceError, match=message):
        deliver(report, target, journal=journal, trace_id="t1")


def test_there_must_be_something_to_deliver(tmp_path, journal):
    with pytest.raises(WorkspaceError, match="not a file"):
        deliver(tmp_path / "nothing.txt", tmp_path, journal=journal, trace_id="t1")
