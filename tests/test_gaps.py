"""The wish list: what was asked for and could not be done, grouped so the next build is obvious.

`vesper gaps` reads columns every request already writes (outcome, closest capability, score),
so these tests write ordinary trace rows and check what the list makes of them: which rows
count, how phrasings group, what kind of fix each group wants, and that nothing is written.
"""

import json
import time

import pytest

from vesper.cli import gaps as gaps_cli
from vesper.cli.main import main
from vesper.memory import gaps
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor

QUESTION = "what is write-ahead logging in SQLite"
DO_WISH = "compress my videos folder to save space"


def request(text, outcome="no_capability", *, entry_point="cli", ts=None, **extra):
    return TraceRecord(
        entry_point=entry_point,
        raw_text=text,
        ts=ts if ts is not None else time.time(),
        outcome=outcome,
        **extra,
    )


@pytest.fixture
def traces(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield writer, store


def submit(traces, *records):
    writer, store = traces
    for record in records:
        writer.submit(record)
    writer.flush()
    return store


class Grouping:
    """Two requests are 'the same wish' when they share their first word: a stand-in for
    meaning that keeps the test about grouping, not about bge-small."""

    def embed(self, texts):
        firsts = sorted({t.split()[0].lower() for t in texts})
        return [[1.0 if f == t.split()[0].lower() else 0.0 for f in firsts] for t in texts]


# ------------------------------------------------------------------ which rows count
def test_only_requests_vesper_could_not_act_on_are_wishes(traces):
    store = submit(
        traces,
        request(DO_WISH),
        request("convert report.pdf to word", "executed", matched_capability="doc.convert"),
        request("open notepad", "unavailable", matched_capability="app.open"),
        request("organise my downloads", "declined"),
        request("something from an import", entry_point="import:claude", is_bootstrap=True),
    )
    wished = {row["raw_text"] for row in store.unmet_requests()}
    assert wished == {DO_WISH, "open notepad"}


def test_since_leaves_out_older_requests(traces):
    now = time.time()
    store = submit(
        traces,
        request("ancient wish", ts=now - 40 * 86400),
        request("recent wish", ts=now - 86400),
    )
    assert [r["raw_text"] for r in store.unmet_requests(now - 7 * 86400)] == ["recent wish"]


def test_child_rows_and_shadow_runs_are_not_wishes(traces):
    parent = request("a real wish")
    child = request("a child row", parent_id=parent.id)
    shadow = request("a shadow run", is_shadow=True)
    assert [r["raw_text"] for r in submit(traces, parent, child, shadow).unmet_requests()] == [
        "a real wish"
    ]


# ------------------------------------------------------------------ what kind of wish
@pytest.mark.parametrize(
    ("text", "outcome", "kind"),
    [
        (QUESTION, "no_capability", gaps.ASK),
        ("write me a poem about autumn", "no_capability", gaps.ASK),
        (DO_WISH, "no_capability", gaps.DO),
        ("book a table at an italian restaurant", "no_capability", gaps.DO),
        ("open notepad", "unavailable", gaps.BLOCKED),
    ],
)
def test_a_wish_is_read_by_its_own_grammar(text, outcome, kind):
    row = {"id": "t1", "ts": 1.0, "raw_text": text, "entry_point": "cli", "outcome": outcome}
    assert gaps.classify_request(row).kind == kind


def test_suggested_class_follows_what_the_words_would_change():
    assert gaps.suggest(DO_WISH, gaps.DO).startswith("ACTION")  # it writes files
    assert gaps.suggest(QUESTION, gaps.ASK).startswith("MODEL")
    assert gaps.suggest("open notepad", gaps.BLOCKED).startswith("no new capability")


# ------------------------------------------------------------------ grouping
def wish_request(text, *, ts=1.0, kind=gaps.DO, closest=None, score=None, entry_point="cli"):
    return gaps.WishRequest(f"id-{text}-{ts}", ts, text, entry_point, kind, closest, score, None)


def test_the_same_wish_in_different_words_is_one_group_most_asked_first():
    wishes = gaps.cluster(
        [
            wish_request("compress my videos", ts=1),
            wish_request("resize my photos", ts=2),
            wish_request("compress the holiday videos folder", ts=3),
            wish_request("compress these clips", ts=4),
        ],
        Grouping().embed,
        similarity=0.9,
    )
    assert [w.count for w in wishes] == [3, 1]
    assert wishes[0].latest.text == "compress these clips"
    assert wishes[1].latest.text == "resize my photos"


def test_a_question_and_an_instruction_are_never_one_group():
    wishes = gaps.cluster(
        [
            wish_request("compress how", kind=gaps.ASK),
            wish_request("compress that", kind=gaps.DO),
        ],
        Grouping().embed,
        similarity=0.5,
    )
    assert sorted(w.kind for w in wishes) == [gaps.ASK, gaps.DO]


def test_blocked_requests_group_by_the_capability_that_could_not_run():
    blocked = [
        gaps.WishRequest("a", 1.0, "open notepad", "cli", gaps.BLOCKED, "app.open", 0.9, "no"),
        gaps.WishRequest("b", 2.0, "launch calculator", "cli", gaps.BLOCKED, "app.open", 0.9, "no"),
    ]
    (group,) = gaps.cluster(blocked, Grouping().embed)
    assert group.kind == gaps.BLOCKED and group.count == 2


def test_a_near_miss_says_improve_the_capability_not_build_a_new_one():
    close = gaps.cluster(
        [wish_request("shrink pdf", closest="pdf.extract_text", score=0.73)], Grouping().embed
    )[0]
    far = gaps.cluster(
        [wish_request("shrink pdf", closest="pdf.extract_text", score=0.4)], Grouping().embed
    )[0]
    assert close.near_miss and not far.near_miss
    assert close.closest == ("pdf.extract_text", 0.73)


# ------------------------------------------------------------------ capabilities that stumbled
def test_capabilities_that_stumbled_are_listed_worst_first():
    rows = [
        {"capability": "doc.convert", "outcome": "executed", "n": 10, "undone": 0},
        {"capability": "doc.convert", "outcome": "failed", "n": 1},
        {"capability": "fs.organise", "outcome": "executed", "n": 4, "undone": 2},
        {"capability": "fs.organise", "outcome": "needs_input", "n": 1},
        {"capability": "fs.search", "outcome": "ambiguous", "n": 4, "runner_up": "web.fetch_clean"},
        {"capability": "pdf.extract_text", "outcome": "executed", "n": 9, "undone": 0},
    ]
    found = gaps.struggles(rows)
    assert [s.capability for s in found] == ["fs.search", "fs.organise", "doc.convert"]
    assert found[0].confused_with == (("web.fetch_clean", 4),)
    assert found[1].undone == 2 and found[1].needs_input == 1
    assert all(s.capability != "pdf.extract_text" for s in found)  # nothing wrong with it


def test_the_store_groups_outcomes_by_capability(traces):
    store = submit(
        traces,
        request("a", "executed", matched_capability="doc.convert"),
        request("b", "executed", matched_capability="doc.convert", undone=True),
        request("c", "failed", matched_capability="doc.convert"),
        request(
            "d", "ambiguous", matched_capability="fs.search", match_runner_up="web.fetch_clean"
        ),
    )
    found = {(r["capability"], r["outcome"]): r for r in store.capability_outcomes()}
    assert found[("doc.convert", "executed")]["n"] == 2
    assert found[("doc.convert", "executed")]["undone"] == 1
    assert found[("fs.search", "ambiguous")]["runner_up"] == "web.fetch_clean"


# ------------------------------------------------------------------ the report and command
def test_the_report_names_the_kind_the_closest_capability_and_the_fix(traces):
    store = submit(
        traces,
        request(DO_WISH, matched_capability="fs.organise", match_score=0.72),
        request(QUESTION),
    )
    report = gaps_cli.build_report(
        store.unmet_requests(), store.capability_outcomes(), embed=Grouping().embed
    )
    text = gaps_cli.render(report)
    assert "Things you asked for that vesper cannot do yet" in text
    assert "closest today: fs.organise (0.72)  <- a near miss" in text
    assert "would be: ACTION" in text
    assert "a model's job" in text and QUESTION in text


def test_an_empty_list_says_how_it_fills(traces):
    text = gaps_cli.render(gaps_cli.build_report([], []))
    assert "Nothing yet" in text and "noted here" in text


def test_the_command_reads_the_store_and_writes_nothing_to_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(gaps_cli, "_embedder", lambda requests: gaps_cli._exact_text_embedding)
    with TraceWriter(redactor=Redactor()) as writer:
        writer.submit(request(DO_WISH))
        writer.submit(request(DO_WISH))
        writer.submit(request(QUESTION, entry_point="shell"))
    before = (tmp_path / "data" / "traces.sqlite").stat().st_size

    assert main(["gaps", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [(w["kind"], w["count"]) for w in report["wishes"]] == [("do", 2), ("ask", 1)]
    assert report["wishes"][1]["entry_points"] == ["shell"]
    assert (tmp_path / "data" / "traces.sqlite").stat().st_size == before


def test_export_writes_a_private_markdown_file_under_data(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    monkeypatch.setattr(gaps_cli, "_embedder", lambda requests: gaps_cli._exact_text_embedding)
    with TraceWriter(redactor=Redactor()) as writer:
        writer.submit(request(DO_WISH))
    assert main(["gaps", "--export"]) == 0
    written = list((tmp_path / "data" / "reports").glob("wishlist-*.md"))
    assert len(written) == 1
    assert DO_WISH in written[0].read_text(encoding="utf-8")


def test_the_embedding_fallback_still_groups_identical_requests():
    vectors = gaps_cli._exact_text_embedding(["Compress  videos", "compress videos", "resize"])
    assert vectors[0] == vectors[1] and vectors[0] != vectors[2]
