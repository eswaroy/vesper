"""The golden set loader: strict, and everything wrong reported at once.

A golden set that silently drops a malformed entry reports a better number than the
system has earned, so every one of these cases is a hard failure rather than a skip.
"""

from pathlib import Path

import pytest
import yaml

from vesper.capabilities.registry import Registry
from vesper.eval import DEFAULT_GOLDEN, GoldenSetError, check_against_registry, load_golden

VALID = {
    "version": 1,
    "entries": [
        {
            "id": "a-01",
            "request": "convert report.pdf to word",
            "expect": {"verdict": "dispatch", "capability": "doc.convert"},
            "provenance": "file-conversion",
        },
        {"id": "n-01", "request": "what is the capital of France",
         "expect": {"verdict": "no_capability"}},
    ],
}  # fmt: skip


def write(tmp_path, document) -> Path:
    path = tmp_path / "golden.yaml"
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    return path


def test_a_valid_set_loads(tmp_path):
    golden = load_golden(write(tmp_path, VALID), home=tmp_path)
    assert len(golden) == 2
    first, second = golden.entries
    assert first.capability == "doc.convert" and first.is_positive and not first.executes
    assert second.verdict == "no_capability" and not second.is_positive


def test_fixture_paths_become_absolute(tmp_path):
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "a.pdf").write_bytes(b"%PDF-1.4\n")
    document = {
        "entries": [
            {
                "id": "a-01",
                "request": "extract the text",
                "expect": {"verdict": "dispatch", "capability": "pdf.extract_text"},
                "execute": {"params": {"source_path": "fixture:fixtures/a.pdf", "n": 2}},
            }
        ]
    }
    entry = load_golden(write(tmp_path, document), home=tmp_path).entries[0]
    assert Path(entry.params["source_path"]).is_absolute()  # the executor requires it
    assert Path(entry.params["source_path"]).is_file()
    assert entry.params["n"] == 2  # values that are not fixtures pass through
    assert entry.executes


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d["entries"].append(dict(d["entries"][0])), "appears more than once"),
        (lambda d: d["entries"][0].update(expect={"verdict": "maybe"}), "verdict must be one of"),
        (lambda d: d["entries"][0]["expect"].pop("capability"), "must name the capability"),
        (
            lambda d: d["entries"][1]["expect"].update(capability="doc.convert"),
            "must not name a capability",
        ),
        (lambda d: d["entries"][0].update(request="  "), "has no request text"),
        (lambda d: d["entries"][0].pop("id"), "has no id"),
        (lambda d: d["entries"][0].pop("expect"), "has no expect block"),
        (
            lambda d: d["entries"][1].update(execute={"params": {"a": 1}}),
            "only a dispatch entry can be executed",
        ),
        (
            lambda d: d["entries"][0].update(execute={"params": {"p": "fixture:nope.pdf"}}),
            "fixture nope.pdf does not exist",
        ),
    ],
)
def test_a_malformed_entry_is_refused(tmp_path, mutate, message):
    document = yaml.safe_load(yaml.safe_dump(VALID))  # deep copy
    mutate(document)
    with pytest.raises(GoldenSetError) as caught:
        load_golden(write(tmp_path, document), home=tmp_path)
    assert any(message in problem for problem in caught.value.problems)


def test_every_problem_is_reported_together(tmp_path):
    document = {
        "entries": [
            {"id": "a", "request": "x", "expect": {"verdict": "dispatch"}},
            {"id": "b", "request": "", "expect": {"verdict": "nonsense"}},
        ]
    }
    with pytest.raises(GoldenSetError) as caught:
        load_golden(write(tmp_path, document), home=tmp_path)
    assert len(caught.value.problems) >= 3  # not just the first one


def test_an_empty_or_unreadable_set_is_refused(tmp_path):
    with pytest.raises(GoldenSetError, match="has no entries"):
        load_golden(write(tmp_path, {"entries": []}), home=tmp_path)
    with pytest.raises(GoldenSetError, match="cannot read"):
        load_golden(tmp_path / "missing.yaml", home=tmp_path)


def test_entries_can_be_filtered_by_id_prefix(tmp_path):
    golden = load_golden(write(tmp_path, VALID), home=tmp_path)
    assert [entry.id for entry in golden.matching("n-").entries] == ["n-01"]


# ------------------------------------------------------------------ against the registry
def test_the_committed_golden_set_matches_the_capabilities_that_exist():
    """Guards the rot case: a capability renamed, the golden set left behind."""
    golden = load_golden(DEFAULT_GOLDEN)
    assert len(golden) >= 50  # the plan asks for ~50 hand-verified requests
    assert check_against_registry(golden, Registry.load()) == []


def test_the_committed_golden_set_carries_both_kinds_of_entry():
    golden = load_golden(DEFAULT_GOLDEN)
    positives = [entry for entry in golden.entries if entry.is_positive]
    negatives = [entry for entry in golden.entries if not entry.is_positive]
    assert len(negatives) >= 10  # wrong execution is worse than no match: negatives carry weight
    assert {entry.capability for entry in positives} == set(golden.capabilities)
    assert sum(entry.executes for entry in golden.entries) >= 8  # some run for real


def test_an_entry_naming_a_capability_that_is_gone_is_caught():
    class FakeRegistry:
        specs = ()

    golden = load_golden(DEFAULT_GOLDEN)
    problems = check_against_registry(golden, FakeRegistry())
    assert problems and all("is not registered" in problem for problem in problems)


def test_execute_params_are_checked_against_the_input_schema(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4\n")
    document = {
        "entries": [
            {
                "id": "a-01",
                "request": "extract the text",
                "expect": {"verdict": "dispatch", "capability": "pdf.extract_text"},
                "execute": {"params": {"wrong_name": "fixture:a.pdf"}},
            }
        ]
    }
    golden = load_golden(write(tmp_path, document), home=tmp_path)
    problems = check_against_registry(golden, Registry.load())
    assert any("not in pdf.extract_text's input schema" in problem for problem in problems)
    assert any("missing required param(s) ['source_path']" in problem for problem in problems)


# ------------------------------------------------------------------ known misses
def test_a_known_miss_must_name_a_real_entry(tmp_path):
    document = yaml.safe_load(yaml.safe_dump(VALID))
    document["known_misses"] = ["a-01", "does-not-exist"]
    with pytest.raises(GoldenSetError, match="which is not an entry"):
        load_golden(write(tmp_path, document), home=tmp_path)


def test_known_misses_are_loaded(tmp_path):
    document = yaml.safe_load(yaml.safe_dump(VALID))
    document["known_misses"] = ["a-01"]
    assert load_golden(write(tmp_path, document), home=tmp_path).known_misses == {"a-01"}


def test_from_request_replaces_params(tmp_path):
    document = yaml.safe_load(yaml.safe_dump(VALID))
    document["entries"][0]["execute"] = {"from_request": True}
    entry = load_golden(write(tmp_path, document), home=tmp_path).entries[0]
    assert entry.executes and entry.from_request and entry.params is None


def test_from_request_and_params_together_are_refused(tmp_path):
    document = yaml.safe_load(yaml.safe_dump(VALID))
    document["entries"][0]["execute"] = {"from_request": True, "params": {"a": 1}}
    with pytest.raises(GoldenSetError, match="alternatives"):
        load_golden(write(tmp_path, document), home=tmp_path)


def test_the_committed_set_exercises_the_whole_typed_path():
    """Some entries must be typed the way a person types them, paths and all."""
    golden = load_golden(DEFAULT_GOLDEN)
    typed = [entry for entry in golden.entries if entry.from_request]
    assert len(typed) >= 3
    assert all(entry.params is None for entry in typed)


def test_from_version_9_every_non_dispatch_entry_names_its_route(tmp_path):
    document = {**VALID, "version": 9}
    with pytest.raises(GoldenSetError, match="names its route"):
        load_golden(write(tmp_path, document), home=tmp_path)
    document["entries"][1] = {**VALID["entries"][1],
                              "expect": {"verdict": "no_capability", "route": "model"}}  # fmt: skip
    assert load_golden(write(tmp_path, document), home=tmp_path).entries[1].route == "model"


@pytest.mark.parametrize(
    ("expect", "message"),
    [
        ({"verdict": "no_capability", "route": "maybe"}, "route must be one of"),
        ({"verdict": "dispatch", "capability": "doc.convert", "route": "tool"},
         "route is its capability's class"),
    ],
)  # fmt: skip
def test_a_bad_route_is_refused(tmp_path, expect, message):
    document = {"version": 9, "entries": [{"id": "x", "request": "r", "expect": expect}]}
    with pytest.raises(GoldenSetError, match=message):
        load_golden(write(tmp_path, document), home=tmp_path)


def test_the_committed_set_names_a_route_for_every_entry_nothing_should_dispatch():
    golden = load_golden(DEFAULT_GOLDEN)
    assert golden.version >= 9
    negatives = [e for e in golden.entries if not e.is_positive]
    assert negatives and all(e.route in {"model", "wish"} for e in negatives)
    assert sum(e.route == "model" for e in negatives) >= 20
    assert sum(e.route == "wish" for e in negatives) >= 8


@pytest.mark.parametrize(("context", "ok"), [
    ({"draft_in_focus": 4}, True),
    ({"draft_in_focus": "4"}, False),
    ({"draft_in_focus": True}, False),
    ({"file_in_focus": 4}, False),
    ("draft 4", False),
])  # fmt: skip
def test_an_entry_may_say_what_the_session_supplies(tmp_path, context, ok):
    """v37 (mail.revise): "make it shorter" right after a draft is measured with that draft."""
    document = {**VALID, "entries": [{**VALID["entries"][0], "context": context}]}
    if ok:
        entry = load_golden(write(tmp_path, document), home=tmp_path).entries[0]
        assert entry.context == {"draft_in_focus": 4}
    else:
        with pytest.raises(GoldenSetError, match="context holds only"):
            load_golden(write(tmp_path, document), home=tmp_path)
