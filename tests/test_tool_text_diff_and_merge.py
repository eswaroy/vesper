"""text.diff_and_merge: a unified diff, and a three-way merge that never guesses."""

from pathlib import Path

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.text import diff_and_merge
from vesper.core.executor import ExecutionStatus, Executor
from vesper.verify.checks.text import diff_or_merge_matches_its_summary
from vesper.verify.contract import CheckContext

BASE = "alpha\nbeta\ngamma\ndelta\nepsilon\n"
LEFT = "alpha\nBETA\ngamma\ndelta\nepsilon\n"  # changed line 2
RIGHT = "alpha\nbeta\ngamma\nDELTA\nepsilon\nzeta\n"  # changed line 4, appended a line


@pytest.fixture(scope="module")
def spec():
    return Registry.load().get("text.diff_and_merge")


@pytest.fixture
def files(tmp_path, monkeypatch):
    for name, text in (("base.txt", BASE), ("left.txt", LEFT), ("right.txt", RIGHT)):
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def merged_text(tmp_path, result):
    return (tmp_path / result["artifact"]).read_text(encoding="utf-8")


# ------------------------------------------------------------------ diff mode
def test_a_unified_diff_is_written_with_honest_counts(files, spec):
    executor = Executor(runs_root=files / "runs")
    run = executor.execute(
        spec, {"left_path": str(files / "left.txt"), "right_path": str(files / "right.txt")}
    )
    assert run.status is ExecutionStatus.SUCCEEDED, run.reason
    assert run.result["mode"] == "diff"
    assert (run.result["added_lines"], run.result["removed_lines"]) == (3, 2)
    assert not run.result["identical"]
    text = Path(run.result["artifact"]).read_text(encoding="utf-8")
    assert text.startswith("--- left.txt\n+++ right.txt\n")
    assert "+zeta\n" in text and "-BETA\n" in text


def test_identical_files_produce_an_empty_diff(files):
    (files / "copy.txt").write_text(LEFT, encoding="utf-8")
    result = diff_and_merge(str(files / "left.txt"), str(files / "copy.txt"))
    assert result["identical"] and result["added_lines"] == 0
    assert merged_text(files, result) == ""


# ------------------------------------------------------------------ merge mode
def test_changes_from_both_sides_are_kept_when_they_do_not_overlap(files):
    result = diff_and_merge(
        str(files / "left.txt"), str(files / "right.txt"), str(files / "base.txt")
    )
    assert result["mode"] == "merge" and result["conflicts"] == 0
    assert merged_text(files, result) == "alpha\nBETA\ngamma\nDELTA\nepsilon\nzeta\n"


def test_the_same_edit_on_both_sides_is_taken_once(files):
    (files / "right.txt").write_text(LEFT, encoding="utf-8")
    result = diff_and_merge(
        str(files / "left.txt"), str(files / "right.txt"), str(files / "base.txt")
    )
    assert result["conflicts"] == 0 and merged_text(files, result) == LEFT


def test_overlapping_edits_become_a_marked_conflict_rather_than_a_guess(files):
    (files / "right.txt").write_text(
        "alpha\nbeta-theirs\ngamma\ndelta\nepsilon\n", encoding="utf-8"
    )
    result = diff_and_merge(
        str(files / "left.txt"), str(files / "right.txt"), str(files / "base.txt")
    )
    assert result["conflicts"] == 1
    text = merged_text(files, result)
    assert text == (
        "alpha\n"
        "<<<<<<< left.txt\nBETA\n||||||| base\nbeta\n=======\nbeta-theirs\n>>>>>>> right.txt\n"
        "gamma\ndelta\nepsilon\n"
    )


def test_a_file_without_a_trailing_newline_still_closes_its_conflict_block(files):
    (files / "left.txt").write_text("alpha\nmine", encoding="utf-8")
    (files / "right.txt").write_text("alpha\ntheirs", encoding="utf-8")
    result = diff_and_merge(
        str(files / "left.txt"), str(files / "right.txt"), str(files / "base.txt")
    )
    text = merged_text(files, result)
    assert result["conflicts"] == 1
    assert text.endswith(">>>>>>> right.txt\n")
    assert "\nmine\n|||||||" in text


def test_a_binary_file_is_refused(files):
    (files / "blob.bin").write_bytes(b"\x00\x81\xfe binary")
    with pytest.raises(PreconditionError, match="not UTF-8 text"):
        diff_and_merge(str(files / "blob.bin"), str(files / "left.txt"))


# ------------------------------------------------------------------ the summary check
def check(spec, path, **result):
    return diff_or_merge_matches_its_summary(
        {"artifact": str(path), "mode": "merge", "conflicts": 0, "identical": False} | result,
        {},
        CheckContext(spec=spec),
    )


def test_a_merge_whose_conflict_count_is_wrong_fails(files, spec):
    (files / "right.txt").write_text(
        "alpha\nbeta-theirs\ngamma\ndelta\nepsilon\n", encoding="utf-8"
    )
    result = diff_and_merge(
        str(files / "left.txt"), str(files / "right.txt"), str(files / "base.txt")
    )
    path = files / result["artifact"]
    assert check(spec, path, conflicts=1).passed
    lied = check(spec, path, conflicts=0)
    assert not lied.passed and "reports 0 conflict(s), the file has 1" in lied.reason


def test_a_malformed_conflict_block_fails(files, spec):
    path = files / "broken.txt"
    path.write_text("<<<<<<< mine\na\n=======\nb\n", encoding="utf-8")  # no base, never closed
    result = check(spec, path, conflicts=1)
    assert not result.passed and "malformed" in result.reason


def test_a_diff_whose_counts_are_wrong_fails(files, spec):
    path = files / "d.diff"
    path.write_text("--- a\n+++ b\n@@ -1 +1 @@\n-old\n+new\n", encoding="utf-8")
    good = check(spec, path, mode="diff", added_lines=1, removed_lines=1)
    assert good.passed  # the ---/+++ header lines are not counted as changes
    bad = check(spec, path, mode="diff", added_lines=9, removed_lines=1)
    assert not bad.passed and "the diff has +1/-1" in bad.reason


def test_calling_the_files_identical_while_writing_a_diff_fails(files, spec):
    path = files / "d.diff"
    path.write_text("--- a\n+++ b\n@@ -1 +1 @@\n-old\n+new\n", encoding="utf-8")
    result = check(spec, path, mode="diff", added_lines=1, removed_lines=1, identical=True)
    assert not result.passed and "identical" in result.reason
