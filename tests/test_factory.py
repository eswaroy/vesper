"""The capability factory's pieces (2026-10-18, feature 10 of the engineer features): the store,
the gap detector, the scan, the mutants, the generator's contract, the runner and validation.

Nothing here reaches a model, Docker or the owner's stores: conftest keeps the factory's store and
Docker scratch, the model is a recorded answer, and the runner runs on this machine through
vesper's own sandbox child (its guard included), exactly the code the container runs.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

from vesper.factory import gaps, generate, mutate, runner, scan, store, validate
from vesper.safety.sandbox import (
    Enforcement,
    Isolation,
    Outcome,
    SandboxResult,
)

GOOD_MODULE = '''"""Count the words in a text file."""

from pathlib import Path


def run(path, minimum=1):
    """How many words of at least ``minimum`` letters the file holds."""
    file = Path(path)
    if not file.is_file():
        raise ValueError("there is no such file")
    if minimum < 1:
        raise ValueError("minimum must be at least 1")
    words = [w for w in file.read_text(encoding="utf-8").split() if len(w) >= minimum]
    return {"words": len(words), "longest": max((len(w) for w in words), default=0)}
'''

GOOD_TESTS = """import pytest
from tool import run


def test_counts_every_word(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("one two three", encoding="utf-8")
    assert run(str(f)) == {"words": 3, "longest": 5}


def test_a_minimum_leaves_short_words_out(tmp_path):
    f = tmp_path / "b.txt"
    f.write_text("a bb ccc", encoding="utf-8")
    assert run(str(f), minimum=2) == {"words": 2, "longest": 3}


def test_an_empty_file_has_no_words(tmp_path):
    f = tmp_path / "e.txt"
    f.write_text("", encoding="utf-8")
    assert run(str(f)) == {"words": 0, "longest": 0}


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(ValueError):
        run(str(tmp_path / "nope.txt"))


def test_a_minimum_below_one_is_refused(tmp_path):
    f = tmp_path / "c.txt"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        run(str(f), minimum=0)
"""

REQUESTS = ["count the words in my essay file", "how many words does notes.txt have",
            "word count for the report text file"]  # fmt: skip


def answer(**changes):
    data = {
        "id": "made.word_count",
        "summary": "Count the words in a text file, and the longest one",
        "examples": [
            "count the words in report.txt",
            "how many words are in draft.txt",
            "give me the word count of letter.txt",
        ],  # fmt: skip
        "anti_examples": ["count the files in my downloads", "what does word mean"],
        "inputs": {
            "path": {"type": "string", "format": "file-path", "description": "the text file"},
            "minimum": {"type": "integer", "default": 1, "description": "shortest word counted"},
        },
        "required": ["path"],
        "outputs": {
            "words": {"type": "integer", "description": "how many words"},
            "longest": {"type": "integer", "description": "the longest word's length"},
        },  # fmt: skip
        "module": GOOD_MODULE,
        "tests": GOOD_TESTS,
    }
    data.update(changes)
    return json.dumps(data)


def draft(**changes):
    found = generate.check_answer(answer(**changes), known_ids={"doc.convert"},
                                  requests=REQUESTS)  # fmt: skip
    assert found.passed, found.reason
    return found.value


# ---------------------------------------------------------------------- the store
def found(ids, conversations=3, suggested="TOOL", near=False):
    return store.FoundGroup(tuple(ids), conversations, ("words", "count"), suggested,
                            "doc.convert", 0.6, near)  # fmt: skip


def test_a_group_keeps_its_number_while_most_of_its_requests_stay(tmp_path):
    with store.FactoryStore(tmp_path / "f.sqlite") as kept:
        first = kept.refresh([found(["a", "b", "c"]), found(["x", "y", "z"])])
        number = {g.trace_ids[0]: g.id for g in first}
        again = kept.refresh([found(["a", "b", "c", "d"]), found(["x", "y", "w"])])
        assert {g.id for g in again} == set(number.values())
        assert kept.group(number["a"]).trace_ids == ("a", "b", "c", "d")


def test_a_group_gone_from_the_wish_list_goes_unless_a_tool_was_proposed(tmp_path):
    with store.FactoryStore(tmp_path / "f.sqlite") as kept:
        one, two = kept.refresh([found(["a", "b", "c"]), found(["x", "y", "z"])])
        kept.add_proposal(two.id, tmp_path / "p", trace_id=None)
        assert [g.id for g in kept.refresh([])] == [two.id]  # its proposal's provenance


def test_a_closed_or_dismissed_group_is_never_reopened_by_a_new_look(tmp_path):
    with store.FactoryStore(tmp_path / "f.sqlite") as kept:
        (group,) = kept.refresh([found(["a", "b", "c"])])
        kept.set_status(group.id, store.CLOSED, closed_by="made.word_count")
        groups = kept.refresh([found(["a", "b", "c"])])
        assert len(groups) == 1 and groups[0].status == store.CLOSED
        assert groups[0].closed_by == "made.word_count" and groups[0].closed_at


def test_forgetting_a_request_takes_its_groups_and_proposals_not_yet_approved(tmp_path):
    with store.FactoryStore(tmp_path / "f.sqlite") as kept:
        one, two = kept.refresh([found(["a", "b", "c"]), found(["x", "y", "z"])])
        waiting = kept.add_proposal(one.id, tmp_path / "p1", trace_id="t-propose")
        approved = kept.add_proposal(two.id, tmp_path / "p2", trace_id=None)
        kept.update_proposal(approved.id, status=store.APPROVED)
        assert kept.forget_traces(["b"]) == (1, [str(tmp_path / "p1")])
        assert kept.proposal(waiting.id) is None and kept.group(one.id) is None
        assert kept.forget_traces(["y"]) == (1, [])  # an approved tool is the owner's code
        assert kept.proposal(approved.id) is not None


def test_forgetting_a_propose_request_takes_its_proposal_and_reopens_the_group(tmp_path):
    with store.FactoryStore(tmp_path / "f.sqlite") as kept:
        (group,) = kept.refresh([found(["a", "b", "c"])])
        proposal = kept.add_proposal(group.id, tmp_path / "p", trace_id="t")
        kept.set_status(group.id, store.PROPOSED)
        outputs = [json.dumps({"proposal_id": proposal.id}), None, "not json"]
        assert store.proposal_ids_in(outputs) == [proposal.id]
        assert kept.forget_proposals([proposal.id]) == [str(tmp_path / "p")]
        assert kept.group(group.id).status == store.OPEN


def test_a_proposal_field_must_be_known(tmp_path):
    with store.FactoryStore(tmp_path / "f.sqlite") as kept:
        (group,) = kept.refresh([found(["a", "b", "c"])])
        proposal = kept.add_proposal(group.id, tmp_path / "p", trace_id=None)
        with pytest.raises(ValueError, match="not a proposal field"):
            kept.update_proposal(proposal.id, folder_x="nope")
        updated = kept.update_proposal(proposal.id, report={"passed": True}, attempts=2)
        assert updated.report == {"passed": True} and updated.attempts == 2


# ---------------------------------------------------------------------- the detector
@pytest.mark.parametrize(("text", "kind"), [
    ("convert notes.csv to json", "TOOL"),
    ("count the words in report.txt", "TOOL"),
    ("check if my json file is valid", "TOOL"),
    ("rename my photos by date", "ACTION"),
    ("delete duplicate lines in list.txt", "ACTION"),
    ("download the latest release notes", "NETWORK"),
])  # fmt: skip
def test_what_a_request_would_take_is_read_from_the_rules_own_signals(text, kind):
    assert gaps.kind_of(text) == kind


def unit(*hot, noise=0.0, seed=0):
    vector = np.zeros(384)
    for index in hot:
        vector[index] = 1.0
    vector += np.random.default_rng(seed).normal(0, noise, 384)
    return vector / np.linalg.norm(vector)


def wish(trace_id, text, session, score=0.5, closest="doc.convert"):
    return {"id": trace_id, "ts": float(len(trace_id)), "raw_text": text, "entry_point": "cli",
            "matched_capability": closest, "match_score": score, "outcome": "no_capability",
            "outcome_reason": None, "sensitivity": "NORMAL", "session_id": session}  # fmt: skip


def test_the_wish_list_is_grouped_by_meaning_and_counted_in_conversations():
    rows = [wish(f"w{i}", f"count the words in file{i}.txt", f"s{i % 4}") for i in range(5)]
    rows += [wish(f"c{i}", f"convert table{i}.csv to json", "same") for i in range(4)]
    rows += [wish("lone", "convert the sunset into a song", "s9")]
    vectors = {r["id"]: unit(1, noise=0.02, seed=i) for i, r in enumerate(rows[:5])}
    vectors |= {r["id"]: unit(2, noise=0.02, seed=10 + i) for i, r in enumerate(rows[5:9])}
    vectors["lone"] = unit(3)
    found_now = gaps.detect(rows, vectors)
    by_size = sorted(found_now.groups, key=lambda g: -len(g.trace_ids))
    assert [len(g.trace_ids) for g in by_size] == [5, 4]
    assert by_size[0].conversations == 4 and by_size[1].conversations == 1  # one sitting
    assert gaps.actionable(by_size[0]) and not gaps.actionable(by_size[1])
    assert "1 conversation" in gaps.why_not(by_size[1]) and found_now.one_offs == 1
    assert "words" in by_size[0].keywords


def test_far_members_go_back_to_the_one_offs(monkeypatch):
    """HDBSCAN can attach a far point to a group (the bootstrap analysis found it); the centre
    rule returns it, and a group left too small dissolves."""
    import sklearn.cluster

    class Everything:  # a clustering that puts every point in one group, as HDBSCAN can
        def __init__(self, **kwargs):
            pass

        def fit_predict(self, matrix):
            return np.zeros(len(matrix), dtype=int)

    monkeypatch.setattr(sklearn.cluster, "HDBSCAN", Everything)
    tight = [unit(1, noise=0.01, seed=i) for i in range(4)]
    far = unit(2, 5, 6, 7, 8, 9, 10, 11, 12, noise=0.01, seed=9)  # 0.0 cosine to the others
    labels = gaps._labels(np.stack([*tight, far]), 3, 2)  # noqa: SLF001
    assert labels == [0, 0, 0, 0, -1]
    two = gaps._labels(np.stack([tight[0], tight[1], far]), 3, 2)  # noqa: SLF001
    assert two == [-1, -1, -1]  # what stays is below three: no group at all


def test_a_group_of_actions_a_near_miss_or_the_network_is_not_the_factorys():
    action = found(["a", "b", "c"], suggested="ACTION")
    network = found(["a", "b", "c"], suggested="NETWORK")
    near = store.FoundGroup(("a", "b", "c"), 3, (), "TOOL", "fs.search", 0.74, True)
    assert "ACTION" in gaps.why_not(action) and "network" in gaps.why_not(network)
    assert "near miss of fs.search (0.74)" in gaps.why_not(near)
    assert not any(gaps.actionable(g) for g in (action, network, near))


def test_a_tie_reads_as_the_stronger_kind():
    members = [gaps.WishRequest("a", 1, "x", "s1", None, None, "TOOL"),
               gaps.WishRequest("b", 2, "y", "s2", None, None, "ACTION")]  # fmt: skip
    assert gaps._found(members, []).suggested == "ACTION"  # noqa: SLF001


def test_questions_and_blocked_requests_are_left_out_and_counted():
    rows = [wish("q", "how do I convert a csv file to json", "s1"),
            dict(wish("b", "convert report.pdf to word", "s2"), outcome="unavailable")]  # fmt: skip
    detection = gaps.detect(rows, {})
    assert detection.instructions == 0 and detection.others == 2 and detection.groups == ()


def test_a_request_without_a_stored_vector_is_embedded_here_or_counted():
    rows = [wish(f"w{i}", f"count the words in file{i}.txt", f"s{i}") for i in range(5)]
    assert gaps.detect(rows, {}).without_vector == 5

    def embed(texts):
        return [unit(1, noise=0.01, seed=i) for i, _ in enumerate(texts)]

    embedded = gaps.detect(rows, {}, embed=embed)
    assert embedded.without_vector == 0 and len(embedded.groups) == 1


# ---------------------------------------------------------------------- the scan
def test_a_plain_tool_and_its_tests_pass_the_scan():
    assert scan.scan_module(GOOD_MODULE) == []
    assert scan.scan_tests(GOOD_TESTS) == []
    found_now = scan.signature(GOOD_MODULE)
    assert found_now.names == ("path", "minimum") and found_now.with_default == {"minimum"}


@pytest.mark.parametrize(("snippet", "why"), [
    ("import os\ndef run():\n    return {}\n", "import os"),
    ("import subprocess\ndef run():\n    return {}\n", "import subprocess"),
    ("from socket import socket\ndef run():\n    return {}\n", "from socket"),
    ("def run(x):\n    return {'v': eval(x)}\n", "eval"),
    ("def run(x):\n    exec(x)\n    return {}\n", "exec"),
    ("def run(x):\n    return {'m': __import__(x)}\n", "__import__"),
    ("def run(o, n):\n    return {'v': getattr(o, n)}\n", "getattr only"),
    ("def run(o):\n    return {'v': o.__class__.__subclasses__()}\n", ".__class__"),
    ("from pathlib import Path\ndef run(p):\n    Path(p).unlink()\n    return {}\n", ".unlink"),
    ("import zipfile\ndef run(p):\n    zipfile.ZipFile(p).extractall('.')\n    return {}\n",
     ".extractall"),
    ("import json\nDATA = json.loads('{}')\ndef run():\n    return {}\n", "when the tool is"),
    ("if True:\n    pass\ndef run():\n    return {}\n", "would run when the tool is imported"),
    ("import functools\n@functools.singledispatch\ndef run():\n    return {}\n", "decorator"),
    ("async def run():\n    return {}\n", "async"),
    ("def run():\n    try:\n        return {}\n    except:\n        return {}\n", "bare except"),
    ("from . import thing\ndef run():\n    return {}\n", "relative imports"),
    ("def nothing():\n    return {}\n", "no module-level function run"),
    ("def run(*args):\n    return {}\n", ""),
])  # fmt: skip
def test_the_scan_refuses_what_a_tool_must_never_do(snippet, why):
    problems = scan.scan_module(snippet)
    if why:
        assert any(why in p for p in problems), problems
    else:
        assert scan.signature(snippet) is None


def test_the_tests_must_import_the_tool_assert_and_be_three():
    lazy = "import pytest\n\ndef test_a():\n    pass\n"
    problems = scan.scan_tests(lazy)
    assert any("must import the tool" in p for p in problems)
    assert any("at least 3" in p for p in problems)
    assert any("asserts nothing" in p for p in problems)
    marked = GOOD_TESTS.replace("def test_counts_every_word", "@pytest.mark.slow\ndef test_x")
    assert any("decorator pytest.mark.slow" in p for p in scan.scan_tests(marked))


def test_the_scan_says_too_long_or_not_python():
    assert any("not valid Python" in p for p in scan.scan_module("def run(:\n"))
    assert any("at most 400" in p for p in scan.scan_module("x = 1\n" * 450 + "def run():\n"))


# ---------------------------------------------------------------------- the mutants
def test_mutants_are_small_changes_inside_functions_the_same_every_time():
    source = "LIMIT = 10\n\ndef run(a, b):\n    if a < b and not a:\n        return {'v': a + 1}\n    return {'v': b}\n"  # noqa: E501
    places = mutate.sites(source)
    assert all(line >= 3 for line, _ in places)  # LIMIT = 10 is a setting, never mutated
    changes = {change for _, change in places}
    assert {"< became <=", "and became or", "a not was removed", "+ became -", "1 became 2",
            "a condition was turned around"} <= changes  # fmt: skip
    first, second = mutate.mutants(source), mutate.mutants(source)
    assert [m.source for m in first] == [m.source for m in second]
    for made in first:
        compile(made.source, "tool.py", "exec")
        assert made.source.strip() != source.strip()


def test_mutants_are_capped_and_spread_over_the_code():
    lines = "".join(f"    x{i} = a < {i}\n" for i in range(40))
    source = f"def run(a):\n{lines}    return {{}}\n"
    made = mutate.mutants(source, limit=12)
    assert len(made) == 12
    assert made[0].line < made[-1].line and made[-1].line >= 35


# ---------------------------------------------------------------------- the contract
def test_an_answer_that_keeps_the_contract_is_a_draft():
    made = draft()
    assert made.capability_id == "made.word_count" and made.module_name == "word_count"
    assert made.required == ("path",) and made.inputs["minimum"]["default"] == 1
    fenced = "Here you are:\n```json\n" + answer() + "\n```"
    assert generate.check_answer(fenced, known_ids=set(), requests=REQUESTS).passed


def test_a_refusal_is_said_and_never_repaired():
    found_now = generate.check_answer('{"refuse": "it needs the network"}', known_ids=set(),
                                      requests=REQUESTS)  # fmt: skip
    assert not found_now.passed and not found_now.repairable
    assert isinstance(found_now.value, generate.Refusal)
    assert "it needs the network" in found_now.reason


@pytest.mark.parametrize(("changes", "why"), [
    ({"id": "Word Count"}, "must be made."),
    ({"id": "made.doc_convert_again"}, ""),
    ({"examples": REQUESTS}, "copy a request word for word"),
    ({"examples": ["one"]}, "3 to 8"),
    ({"inputs": {"path": {"type": "string", "format": "file-path", "default": "C:/x.txt"}},
      "required": []}, "never a path"),
    ({"inputs": {"path": {"type": "list"}}}, "type must be one of"),
    ({"inputs": {"path": {"type": "string", "format": "url"}}}, "the only format is file-path"),
    ({"outputs": {"words": {"type": "dataframe"}}}, "a lowercase name and a type"),
    ({"required": ["path", "minimum"]}, "gives required 'minimum' a default"),
    ({"module": GOOD_MODULE.replace("def run(path, minimum=1)", "def run(path)")}, "run takes"),
    ({"module": "import os\n" + GOOD_MODULE}, "import os is not allowed"),
    ({"summary": "x"}, "summary must be one sentence"),
])  # fmt: skip
def test_what_the_model_chose_is_checked_by_rules_and_repairable(changes, why):
    found_now = generate.check_answer(answer(**changes), known_ids={"made.doc_convert_again"},
                                      requests=REQUESTS)  # fmt: skip
    assert not found_now.passed and found_now.repairable
    assert why in found_now.reason, found_now.reason


def test_a_broken_answer_is_repairable():
    for text in ("no json here", '{"id": ', "[1, 2]"):
        found_now = generate.check_answer(text, known_ids=set(), requests=REQUESTS)
        assert not found_now.passed and found_now.repairable


def test_vesper_writes_the_spec_itself():
    made = draft()
    spec = generate.build_spec(made)
    assert (spec["class"], spec["status"], spec["confirmation"]) == ("TOOL", "QUARANTINED", "AUTO")
    assert spec["side_effects"] == "FILESYSTEM_READ" and spec["requires_network"] is False
    assert spec["handler"] == {"type": "python", "sandbox": True, "timeout_s": 60.0,
                               "entrypoint": "vesper.capabilities.made.word_count:run"}  # fmt: skip
    path = spec["input_schema"]["properties"]["path"]
    assert path == {"type": "string", "format": "file-path", "must_exist": True}
    minimum = spec["input_schema"]["properties"]["minimum"]
    assert minimum == {"type": "integer", "extract": "model", "default": 1}
    assert spec["verifier"] == ["output_matches_schema"]
    writes = draft(outputs={"table": {"type": "file"}})
    built = generate.build_spec(writes)
    assert built["side_effects"] == "FILESYSTEM_WRITE"
    assert built["verifier"] == ["output_matches_schema", "file_exists"]
    assert (
        generate.spec_problems(made) == []
        and generate.candidate(made).status.value == "QUARANTINED"
    )


def test_a_string_input_is_read_by_rule_first_and_an_enum_as_a_choice():
    made = draft(inputs={"path": {"type": "string", "format": "file-path"},
                         "word": {"type": "string", "default": ""},
                         "mode": {"type": "string", "enum": ["words", "lines"],
                                  "default": "words"}},  # fmt: skip
                 module=GOOD_MODULE.replace("def run(path, minimum=1)",
                                            "def run(path, word='', mode='words')"))  # fmt: skip
    properties = generate.build_spec(made)["input_schema"]["properties"]
    assert properties["word"] == {"type": "string", "source": "term_in_request",
                                  "extract": "model", "default": ""}  # fmt: skip
    assert properties["mode"] == {"type": "string", "enum": ["words", "lines"],
                                  "source": "choice_in_request", "default": "words"}  # fmt: skip


def test_the_cost_is_measured_or_a_stated_guess():
    made = draft()
    measured = generate.build_spec(made, cost={"p50": 74.0, "p95": 120.0})["cost_model"]
    assert (measured["latency_ms_p50"], measured["latency_ms_p95"]) == (130, 230)
    guessed = generate.build_spec(made)["cost_model"]
    assert (guessed["latency_ms_p50"], guessed["latency_ms_p95"]) == (300, 1500)


def test_the_quarantine_is_written_with_lf_line_ends_and_hashed(tmp_path):
    made = draft()
    hashes = generate.write_quarantine(tmp_path / "q", made, ["made.word_count — a test"])
    assert set(hashes) == {"tool.py", "test_tool.py", "draft.json", "spec.yaml"}
    assert b"\r\n" not in (tmp_path / "q" / "tool.py").read_bytes()
    assert generate.hashes_of(tmp_path / "q") == hashes
    text = (tmp_path / "q" / "spec.yaml").read_text(encoding="utf-8")
    assert text.startswith("# made.word_count") and "status: QUARANTINED" in text
    again = generate.Draft.from_dict(json.loads((tmp_path / "q" / "draft.json").read_text("utf-8")))
    assert again == made


def test_the_feedback_never_carries_a_requests_words_or_answers():
    report = validate.Report(
        tests={
            "total": 4,
            "passed": 3,
            "failed": 1,
            "failures": [{"test": "test_counts", "message": "assert 2 == 3"}],
        },  # fmt: skip
        mutation={"survivors": [{"line": 7, "change": "< became <="}]},
        cases=[
            {"reached": False, "text": "SECRET WORDS"},
            {
                "reached": True,
                "ran": True,
                "answered": False,
                "error": "ValueError: could not read SECRET LINE",
            },
        ],  # fmt: skip
    )
    told = generate.feedback(report)
    assert "test_counts failed: assert 2 == 3" in told and "line 7 changed (< became <=)" in told
    assert "1 of the owner's 2 requests would not reach" in told and "(ValueError)" in told
    assert "SECRET" not in told


def test_the_prompt_lists_vesper_and_the_requests_and_nothing_else():
    messages = generate.messages(REQUESTS, known_ids=["doc.convert", "fs.search"],
                                 closest=[("doc.convert", "Convert a document")])  # fmt: skip
    system, user = messages[0]["content"], messages[1]["content"]
    assert "doc.convert, fs.search" in system and "doc.convert (Convert a document)" in system
    assert "pathlib" in system and "subprocess" not in system
    assert all(request in user for request in REQUESTS)


# ---------------------------------------------------------------------- the runner, here
@pytest.fixture
def here(tmp_path):
    """The runner on this machine: vesper's own sandbox child (with its guard) and .venv."""
    import vesper.safety.sandbox as sandbox_package

    child = str(Path(sandbox_package.__file__).parent)
    deps = str(Path(sys.executable).parent.parent / "Lib" / "site-packages")
    code = tmp_path / "code"
    validate.code_folder(code := code, GOOD_MODULE, GOOD_TESTS) if code.mkdir() is None else None

    def run(cases=(), module=None):
        if module is not None:
            (code / "proposal" / "tool.py").write_text(module, encoding="utf-8")
        folders = sorted(str(p) for p in (code / "mutants").glob("m*"))
        return runner.validate(str(code / "proposal"), folders, list(cases), child=child,
                               deps=deps, tmp=str(tmp_path / "tmp"))  # fmt: skip

    return run, tmp_path


def test_the_runner_runs_the_tests_the_mutants_and_the_cases(here):
    run, tmp_path = here
    source = tmp_path / "essay.txt"
    source.write_text("alpha beta gamma", encoding="utf-8")
    gone = str(tmp_path / "gone.txt")
    found_now = run([{"id": 0, "params": {"path": str(source)}, "files": []},
                     {"id": 1, "params": {"path": gone}, "files": []}])  # fmt: skip
    assert found_now["tests"]["passed"] == 5 and found_now["tests"]["exit"] == 0
    assert found_now["mutants"] and all(m["killed"] for m in found_now["mutants"])
    first, second = found_now["cases"]
    assert first["ok"] and first["value"] == {"words": 3, "longest": 5}
    assert not second["ok"] and second["error_type"] == "ValueError"


def test_the_runners_cases_run_under_the_guard(here):
    run, tmp_path = here
    outside = tmp_path / "outside.txt"
    sneaky = GOOD_MODULE.replace(
        '    return {"words"',
        f"    Path({str(outside)!r}).write_text('x')\n    return {{\"words\"",
    )
    source = tmp_path / "essay.txt"
    source.write_text("alpha", encoding="utf-8")
    found_now = run([{"id": 0, "params": {"path": str(source)}, "files": []}], module=sneaky)
    assert found_now["cases"][0]["error_type"] == "PermissionError" and not outside.exists()


def test_weak_tests_let_mutants_survive(here, tmp_path):
    run, _ = here
    weak = GOOD_TESTS.split("def test_a_minimum_leaves")[0] + (
        "def test_b():\n    assert True\n\n\ndef test_c():\n    assert 1\n"
    )
    (tmp_path / "code" / "proposal" / "test_tool.py").write_text(weak, encoding="utf-8")
    for folder in (tmp_path / "code" / "mutants").glob("m*"):
        (folder / "test_tool.py").write_text(weak, encoding="utf-8")
    found_now = run()
    survived = [m for m in found_now["mutants"] if not m["killed"]]
    assert found_now["tests"]["exit"] == 0 and survived


# ---------------------------------------------------------------------- validation
class FakeContainer:
    """The Docker backend's shape, answering as the runner would; it runs nothing."""

    name, isolation = "fake-docker", Isolation.CONTAINER
    enforced = Enforcement(timeout=True, memory=True, cpu=True, network=True, filesystem=True)

    def __init__(self, answers=()):
        self.answers, self.requests = list(answers), []

    def available(self):
        return True

    def unavailable_reason(self):
        return None

    def refusal(self, request):
        return None

    def run(self, request):
        self.requests.append(request)
        value = self.answers.pop(0) if self.answers else passing
        return SandboxResult(
            run_id=request.run_id, outcome=Outcome.OK, value=value(request), error_type=None,
            error_message=None, stdout="", stderr="", exit_code=0, duration_ms=5.0,
            backend=self.name, isolation=self.isolation, enforced=self.enforced,
        )  # fmt: skip


def passing(request, *, killed=True, value=None):
    params = request.params
    return {
        "tests": {
            "total": 5,
            "passed": 5,
            "failed": 0,
            "errors": 0,
            "skipped": 0,
            "failures": [],
            "exit": 0,
            "seconds": 0.7,
        },  # fmt: skip
        "mutants": [
            {"name": Path(m).name, "killed": killed, "exit": 1, "seconds": 0.5}
            for m in params["mutants"]
        ],  # fmt: skip
        "cases": [
            {
                "id": c["id"],
                "ok": True,
                "value": value or {"words": 3, "longest": 5},
                "seconds": 0.05,
                "files": {},
            }
            for c in params["cases"]
        ],  # fmt: skip
    }


def reach(case):
    return {"verdict": "dispatch", "chosen": "made.word_count", "top": "made.word_count",
            "score": 0.91, "reached": True}  # fmt: skip


def test_validation_runs_only_as_untrusted_code_in_the_container(tmp_path):
    made = draft()
    essay = tmp_path / "essay.txt"
    essay.write_text("alpha beta gamma", encoding="utf-8")
    cases = [validate.LoggedCase("t1", f"count the words in {essay}", None),
             validate.LoggedCase("t2", "count the words in Z:/gone/file.txt", None)]  # fmt: skip
    container = FakeContainer()
    report = validate.validate(made.module, made.tests, generate.candidate(made), cases,
                               route=reach, backend=container)  # fmt: skip
    (request,) = container.requests
    assert request.trust.value == "untrusted" and request.entrypoint.startswith(
        validate.RUNNER_MODULE)  # fmt: skip
    assert not request.confine_writes  # the runner starts processes; each one is guarded
    assert request.inputs == (essay,) and request.output_dir is None
    assert request.code_dir is not None and request.params["proposal"] == "/code/proposal"
    assert report.passed, report.reasons
    assert report.cases[0]["ran"] and report.cases[0]["answered"]
    assert not report.cases[1]["filled"] and report.cases[1]["missing"] == ["path"]
    assert report.run_ms["p50"] == 50.0 and "1 of 1 ran" in report.summary()
    assert "SECRET" not in json.dumps(report.as_dict())


def test_validation_fails_weak_tests_unreached_tools_and_wrong_answers():
    made = draft()
    cases = [validate.LoggedCase("t1", "count the words in a file", None)]
    weak = validate.validate(made.module, made.tests, generate.candidate(made), cases,
                             route=reach, backend=FakeContainer(
                                 [lambda r: passing(r, killed=False)]))  # fmt: skip
    assert not weak.passed and "small changes to the code" in weak.reasons[0]
    unreached = validate.validate(made.module, made.tests, generate.candidate(made), cases,
                                  route=lambda c: {**reach(c), "reached": False},
                                  backend=FakeContainer())  # fmt: skip
    assert any("none of the requests it was written for" in r for r in unreached.reasons)


def test_a_scanned_out_tool_never_reaches_the_container():
    container = FakeContainer()
    report = validate.validate("import os\ndef run():\n    return {}\n", GOOD_TESTS,
                               generate.candidate(draft()), [], route=reach,
                               backend=container)  # fmt: skip
    assert not report.passed and "failed the scan" in report.reasons[0]
    assert container.requests == []


def test_a_sandbox_that_went_away_is_a_reason_not_a_crash():
    class Gone(FakeContainer):
        def available(self):
            return False

        def unavailable_reason(self):
            return "Docker Desktop is not running"

    report = validate.validate(GOOD_MODULE, GOOD_TESTS, generate.candidate(draft()), [],
                               route=reach, backend=Gone())  # fmt: skip
    assert not report.passed and "would not run it" in report.reasons[0]


def test_failing_tests_are_said_with_the_first_failure():
    def failing(request):
        found_now = passing(request)
        found_now["tests"] |= {"passed": 4, "failed": 1, "exit": 1, "failures": [
            {"test": "test_counts_every_word", "message": "assert 2 == 3"}]}  # fmt: skip
        return found_now

    report = validate.validate(GOOD_MODULE, GOOD_TESTS, generate.candidate(draft()), [],
                               route=reach, backend=FakeContainer([failing]))  # fmt: skip
    assert "1 of 5 of its own tests failed: test_counts_every_word" in report.reasons[0]
    assert report.mutation == {} or report.mutation.get("total", 0) >= 0


def test_an_anti_example_may_never_be_a_request_it_was_written_for():
    found_now = generate.check_answer(
        answer(anti_examples=[REQUESTS[0], "what does word mean"]), known_ids=set(),
        requests=REQUESTS,
    )  # fmt: skip
    assert not found_now.passed and found_now.repairable
    assert "anti-example(s) are requests it was written for" in found_now.reason


def test_an_example_another_capabilitys_trigger_takes_is_repaired_before_validation():
    from vesper.capabilities.registry import Registry

    declared = Registry.load().declared
    examples = ["how many lines does sales.csv have", "count the words in report.txt",
                "word count of letter.txt"]  # fmt: skip
    taken = answer(examples=examples)
    found_now = generate.check_answer(taken, known_ids=set(), requests=REQUESTS,
                                      known_specs=declared)  # fmt: skip
    assert not found_now.passed and found_now.repairable
    assert "trigger already takes" in found_now.reason and "data.inspect" in found_now.reason
    clear = generate.check_answer(answer(), known_ids=set(), requests=REQUESTS,
                                  known_specs=declared)  # fmt: skip
    assert clear.passed, clear.reason
