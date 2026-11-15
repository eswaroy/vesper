"""The page's next level, slices of documents/ui-next-level-plan.md built on 2026-11-15: answers
drawn with their formatting (rich.js), Today and "Needs you" (today.js), questions answered
elsewhere and after a reconnect (app.js), truthful attachment states, the optional rail
(menu.js) and the phone's four tabs (phoneviews.js).

The scripts are read as text, as the page's other tests read them; their behaviour was checked
in headless Chrome against a scratch vesper ui (the commit message says what was seen)."""

import re
from pathlib import Path

from vesper.api.server import STATIC


def _static(name: str) -> str:
    return (Path(STATIC) / name).read_text(encoding="utf-8")


def _between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin + len(start))]


# ------------------------------------------------------------------ answers worth reading
def test_the_formatter_loads_before_the_page_and_builds_elements_never_html():
    page = _static("index.html")
    assert (
        page.index("/static/queue.js")
        < page.index("/static/rich.js")
        < page.index("/static/app.js")
    )
    rich = _static("rich.js")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "DOMParser", "document.write"):
        assert banned not in rich, banned
    assert "document.createTextNode" in rich  # what no mark claims is plain text
    assert "parent.append(link(" in rich  # an address becomes a link only through app.js's link()


def test_the_formatter_cannot_loop_forever():
    """Found in the browser (2026-11-15): an answer with bold words froze the page. The inner
    call for bold reset a shared pattern's position, so the outer loop found the same mark
    again forever; and a line that only looked like a block's start never moved on."""
    rich = _static("rich.js")
    inline = _between(rich, "function inline(parent, text)", "\n}")
    assert 'new RegExp(INLINE.source, "g")' in inline and "INLINE.exec" not in inline
    assert "const para = [lines[i++]];" in rich  # a paragraph always takes its first line
    assert "RICH_MAX" in rich  # a very long answer is plain text, never parsed


def test_a_citation_is_a_chip_only_with_a_structured_source_behind_it():
    """The plan, section 8: chips come from structured sources, not a model typing [1]."""
    rich = _static("rich.js")
    linked = _between(rich, "function linkCitations(root)", "\n}")
    assert ".display-sources li" in linked
    assert "if (!target) continue;" in linked  # a number with no source stays text
    app = _static("app.js")
    assert "linkCitations(turn.node);" in _between(app, "function showResult(", "\n}")


def test_a_streamed_answer_is_formatted_only_once_it_is_complete():
    shown = _between(_static("app.js"), "function showResult(", "\n}")
    assert "turn.answer.replaceChildren(renderRich(streamed));" in shown
    streaming = _between(_static("app.js"), "  text: (e) =>", "\n")
    assert "turn.answer.textContent += e.piece;" in streaming
    assert "renderRich" not in streaming  # while it streams it stays plain text, never re-laid


# ------------------------------------------------------------------ Today and "Needs you"
def test_today_is_one_of_the_views_and_reads_only_what_the_server_already_serves():
    views = _static("views.js")
    assert 'today: { title: "Today", open: () => showToday() }' in views
    today = _static("today.js")
    reads = set(re.findall(r'get\(`?"?(/api/[a-z/]+)', today))
    assert reads == {"/api/tasks", "/api/reminders", "/api/away", "/api/today",
                     "/api/conversations"}, reads  # fmt: skip
    # Opening Today never gives the briefing (reading it marks it as given) or the wish list.
    assert '"/api/briefing"' not in today and "/api/gaps" not in today
    assert "VIEWS.briefing.open()" in today  # only the owner's press opens it


def test_a_question_in_today_is_answered_in_the_question_itself():
    today = _static("today.js")
    assert '"/api/answer"' not in today  # Today never answers for the owner
    assert "bringQuestion(q)" in today
    brought = _between(today, "function bringQuestion(q)", "\n}")
    assert "nextQuestion()" in brought and "ask(q)" in brought


def test_the_bar_counts_each_waiting_question_once():
    assert 'id="needs-you" hidden' in _static("index.html")
    app = _static("app.js")
    for function in (
        "function ask(question)",
        "function nextQuestion()",
        "function closeQuestion(id)",
    ):
        assert "updateNeeds()" in _between(app, function, "\n}"), function
    needs = _between(_static("today.js"), "function updateNeeds()", "\n}")
    assert "new Set(" in needs  # each question counted once


def test_the_page_opens_on_the_conversation_and_today_only_when_a_question_waits():
    app = _static("app.js")
    assert "openingView();" in app
    opening = _between(_static("today.js"), "async function openingView()", "\n}")
    assert "questions" in opening and "showToday()" in opening and "openingBriefing()" in opening


# ------------------------------------------------------------------ questions told truthfully
def test_a_question_answered_on_another_screen_says_so():
    app = _static("app.js")
    closing = _between(app, "function closeQuestion(id)", "\n}")
    assert '"Answered elsewhere"' in closing and "state.answeredHere !== id" in closing
    assert "state.answeredHere = question.id;" in _between(app, "async function answer(", "\n}")


def test_after_a_reconnect_the_servers_open_questions_are_the_truth():
    app = _static("app.js")
    assert "else reconcileQuestions();" in app  # every hello after the first
    reconcile = _between(app, "async function reconcileQuestions()", "\n}")
    assert '"/api/tasks"' in reconcile and "closeQuestion(id)" in reconcile
    assert "/api/answer" not in reconcile  # nothing is answered for the owner


# ------------------------------------------------------------------ attachments, truthfully
def test_a_file_that_was_not_added_stays_in_view_and_is_never_sent():
    app = _static("app.js")
    assert "state.attach.failed.push(" in app
    submit = _between(app, '$("prompt").addEventListener("submit"', "\n  });")
    assert "names: files.map((f) => f.name)" in submit and "failed" not in submit
    shown = _between(app, "function showAttachments()", "\n}")
    # Kept, never "safe" or "stays on this laptop": an upload decides nothing; the gate does
    assert "Kept on this laptop for your next request" in shown
    assert "stays on this laptop" not in app.lower() and "safe to send" not in app.lower()
    # Held while a file is adding, and while one is still being read (api/reading.py)
    assert "send.disabled = state.attach.pending > 0 || Boolean(reading);" in shown


# ------------------------------------------------------------------ the rail and the phone's tabs
def test_the_rail_is_an_option_beside_the_menu_and_grants_nothing():
    menu = _static("menu.js")
    rail = _between(menu, "function renderRail()", "\n}")
    assert "railRow(" in rail and "VIEWS[name].open()" in rail  # the views' own openers
    assert 'RAIL_KEY = "vesper-ui-rail"' in menu
    applied = _between(menu, "function applyRail()", "\n}")
    assert "!onPhone()" in applied and "RAIL_WIDE" in applied
    assert 'id="menu-button"' in _static("index.html")  # the menu stays


def test_the_phone_has_four_tabs_that_never_cover_a_question():
    page = _static("index.html")
    tabs = _between(page, '<nav id="tabs"', "</nav>")
    assert "hidden" in tabs.split(">", 1)[0]
    assert re.findall(r'data-tab="(\w+)"', tabs) == ["chat", "capture", "today", "more"]
    assert 'href="/capture"' in tabs
    phone = _static("phoneviews.js")
    assert "if (onPhone()) wirePhoneTabs();" in phone  # never on the laptop's page
    assert "body.tabbed.asking .tabs { display: none; }" in _static("style.css")


# ------------------------------------------------------------------ one answer, one question
def test_a_question_id_is_never_reused_by_another_run_of_vesper():
    """The plan's A06: an answer is bound to its question. Ids counted from q1 in every run, so a
    page or pill holding an old run's q1 could have answered a new run's q1. Each run of the hub
    now has its own prefix, and an id from another run answers nothing."""
    import threading

    from vesper.api.events import EventHub

    def first_id(hub):
        seen = []
        page = hub.subscribe()
        asking = threading.Thread(target=hub.ask, args=("confirm", {}), kwargs={"timeout": 2})
        asking.start()
        while not seen:
            event = page.get(timeout=2)
            if event["type"] == "question":
                seen.append(event["id"])
        return seen[0], asking

    old, new = EventHub(), EventHub()
    old_id, old_asking = first_id(old)
    new_id, new_asking = first_id(new)
    assert old_id != new_id
    assert re.fullmatch(r"q[0-9a-f]{8}-1", new_id)
    assert new.answer(old_id, True) is False  # another run's question: nothing is answered
    assert new.answer(new_id, False) is True
    old.answer(old_id, False)
    old_asking.join(3)
    new_asking.join(3)


# ------------------------------------------------------------------ the Evidence level
def test_a_result_carries_its_checks_goal_and_sources_as_evidence():
    from types import SimpleNamespace

    from vesper.api.present import evidence
    from vesper.verify.contract import CheckOutcome

    run = SimpleNamespace(name="file_answer_holds", outcome=CheckOutcome.PASSED, reason="ok")
    goal = SimpleNamespace(status="completed", summary=lambda: "met")
    outcome = SimpleNamespace(execution=SimpleNamespace(verification=SimpleNamespace(runs=(run,))),
                              goal=goal)  # fmt: skip
    view = {"fields": [{"display": "sources", "value": ["[1] Notes > Scaling: divided"]}]}
    assert evidence(outcome, view) == {
        "checks": [{"name": "file_answer_holds", "outcome": "passed", "reason": "ok"}],
        "goal": {"status": "completed", "summary": "met"},
        "sources": ["[1] Notes > Scaling: divided"],
        "passages": True,
    }
    assert evidence(SimpleNamespace(), {}) == {}  # nothing held, nothing shown


def _file_ask_row(path, question, ts):
    return {"matched_capability": "file.ask", "ts": ts, "decision_detail": {},
            "params_json": {"document": str(path), "question": question}}  # fmt: skip


def test_a_cited_passage_is_read_again_in_full_or_said_to_have_changed(tmp_path):
    import os
    import time

    from vesper.api.views import passage

    path = tmp_path / "notes.md"
    path.write_bytes(b"# Notes\n\n## Scaling\n\nDot products are divided by the square root of "
                     b"64.\n\n## Heads\n\nThe model uses 8 heads.\n")  # fmt: skip
    row = _file_ask_row(path, "why scale in notes.md", time.time() + 5)
    found = passage(row, 1, corpus=None)
    assert found["text"] == "Dot products are divided by the square root of 64."
    assert found["where"] == "Notes > Scaling" and found["document"] == "notes.md"
    assert found["number"] == 1 and found["of"] == 2
    assert passage(row, 3, corpus=None)["error"].startswith("this answer cites 2 passages")
    later = time.time() + 60
    os.utime(path, (later, later))  # changed after the answer: the old proof is not shown as new
    changed = passage(row, 1, corpus=None)
    assert changed["changed"] is True and "text" not in changed
    path.unlink()
    assert "no longer there" in passage(row, 1, corpus=None)["error"]
    other = {"matched_capability": "doc.convert", "ts": 0, "params_json": {}, "decision_detail": {}}
    assert "no passages" in passage(other, 1, corpus=None)["error"]


def test_an_answer_from_your_files_reads_its_excerpt_back_by_the_id_it_recorded():
    from types import SimpleNamespace

    from vesper.api.views import passage

    chunks = {"c-1": {"text": "We chose SQLite.", "title": "decisions.md > Storage",
                      "locator": {"line": 12}}}  # fmt: skip
    corpus = SimpleNamespace(store=SimpleNamespace(chunk=chunks.get))
    row = {"matched_capability": None, "ts": 0, "params_json": {},
           "decision_detail": {"corpus": {"answer": {"used": ["c-1", "c-2"]}}}}  # fmt: skip
    found = passage(row, 1, corpus=corpus)
    assert (
        found["text"] == "We chose SQLite." and found["where"] == "decisions.md > Storage (line 12)"
    )
    assert "no longer in the index" in passage(row, 2, corpus=corpus)["error"]
    assert "not open here" in passage(row, 1, corpus=None)["error"]


def test_the_three_levels_load_after_the_views_and_show_only_where_evidence_is():
    page = _static("index.html")
    assert (
        page.index("/static/views.js")
        < page.index("/static/evidence.js")
        < page.index("/static/menu.js")
    )
    levels = _static("evidence.js")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval("):
        assert banned not in levels, banned
    assert "turnLevels(turn, view);" in _between(_static("app.js"), "function showResult(", "\n}")
    opened = _between(levels, "function turnLevels(turn, view)", "\n}")
    # Every answer with a trace has the levels; Evidence only where the outcome holds it
    assert "if (!view.trace || turn.levels) return;" in opened
    assert "if (hasEvidence(view.evidence)) levels.push(" in opened
    assert 'setAttribute("role", "tablist")' in opened and '"aria-selected"' in opened
    # Evidence reads only what the outcome holds; the passage and the receipt are read again
    reads = set(re.findall(r"get\(`(/api/[a-z]+)", levels))
    assert reads == {"/api/evidence", "/api/receipt"}, reads
    assert "/api/answer" not in levels and "call(" not in levels  # nothing is changed from here


def test_a_passage_is_asked_for_by_the_number_the_answer_cites():
    panel = _between(_static("evidence.js"), "function evidencePanel(view)", "\n}")
    assert r"/^\[(\d+)\]\s*(.*)$/s.exec(line)" in panel and "Number(cited[1])" in panel
    assert "it is not a check that the whole answer is right" in panel  # a citation, not a proof
    read = _between(_static("evidence.js"), "async function openInspector(", "\n}")
    assert "found.changed" in read and "found.said" in read  # a changed file is said, not shown
    assert "/api/evidence?trace=" in read and "INSPECTOR.number !== number" in read


def test_an_answer_from_your_files_lists_them_under_their_own_label():
    app = _static("app.js")
    assert 'titled(f.label || "From the file:"' in app
    answer = _between(app, "  answer: (v, turn) =>", "\n  unmet:")
    assert "success(v)" in answer


def test_the_levels_use_the_pages_own_colours():
    css = _static("style.css")
    block = css[css.index("/* An answer's three levels") : css.index(".passage .sub")]
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", block)  # tokens only, no new colour
    assert not re.findall(r"font:[^;]*\binherit\b\s*;", block.replace("font: inherit;", ""))


# ------------------------------------------------------------------ History (UI3), read-only
def _history_store(rows):
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE traces_live (id TEXT, ts REAL, raw_text TEXT, outcome TEXT, "
        "sensitivity TEXT, entry_point TEXT, executed TEXT, matched_capability TEXT, "
        "route TEXT, parent_id TEXT)"
    )
    conn.executemany("INSERT INTO traces_live VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    return conn


def _row(n, words, *, entry="ui", sensitivity="NORMAL", executed=None, parent=None):
    return (f"{n:032x}", 1000.0 + n, words, "executed", sensitivity, entry, executed,
            None, "tool", parent)  # fmt: skip


def test_history_pages_the_owners_requests_newest_first_without_repeats():
    from vesper.api import history

    rows = [_row(n, f"request {n}") for n in range(1, 66)]
    rows += [
        _row(100, "a step", parent=f"{1:032x}"),  # a child row is never a request of its own
        _row(101, "nightly", entry="schedule"),  # a trigger's or a schedule's: not the owner's
        _row(102, "reminder said", executed="maintenance.reminder_alert"),
    ]
    conn = _history_store(rows)
    seen, before = [], ""
    while True:
        found = history.page(conn, before=before)
        seen += [item["words"] for item in found["items"]]
        before = found["next"]
        if not before:
            break
    assert seen == [f"request {n}" for n in range(65, 0, -1)]  # every one once, newest first
    assert len(history.page(conn)["items"]) == history.PAGE


def test_history_search_is_literal_and_never_tells_a_private_request_on_the_phone():
    import pytest

    from vesper.api import history

    conn = _history_store([
        _row(1, "convert 100% of report.pdf"),
        _row(2, "my blood test results are in", sensitivity="HIGH"),
        _row(3, "what is a_b"),
        _row(4, "what is ab"),
    ])  # fmt: skip
    assert [i["words"] for i in history.page(conn, words="100%")["items"]] == [
        "convert 100% of report.pdf"
    ]
    assert [i["words"] for i in history.page(conn, words="a_b")["items"]] == ["what is a_b"]
    laptop = history.page(conn, words="blood")["items"]
    assert laptop and laptop[0]["words"] == "my blood test results are in"
    assert history.page(conn, words="blood", phone=True)["items"] == []  # a match would tell
    listed = {i["trace"]: i for i in history.page(conn, phone=True)["items"]}
    private = listed[f"{2:032x}"]
    assert private["words"] == "a private request" and private["private"] is True
    with pytest.raises(ValueError):
        history.page(conn, words="x" * (history.MAX_WORDS + 1))
    with pytest.raises(ValueError):
        history.page(conn, before="'; DROP TABLE traces_live; --")


def test_history_is_read_only_and_offers_only_the_box():
    script = _static("history.js")
    reads = set(re.findall(r"`(/api/[a-z]+)", script))
    assert reads == {"/api/history", "/api/receipt", "/api/why", "/api/conversation"}, reads
    # Two presses send anything: Continue (context only), and starting a new conversation,
    # whose fixed words go through the request path like any typed request.
    sent = re.findall(r'call\("(/api/[a-z/]+)"', script)
    assert sorted(sent) == ["/api/conversation/continue", "/api/request"], sent
    assert 'call("/api/request", { text: "start a new conversation"' in script
    reuse = _between(script, "function reuseWords(words)", "\n}")
    assert '$("words").value = words;' in reuse and "submit" not in reuse
    assert "item.private ? null : button(" in script  # private words are never put back
    assert 'history: { title: "History", open: () => showHistory() }' in _static("views.js")
    page = _static("index.html")
    assert (
        page.index("/static/views.js")
        < page.index("/static/history.js")
        < page.index("/static/menu.js")
    )


def test_today_shows_every_capture_state_the_inbox_counts():
    """memory/inbox.counts: new (waiting for Run), running (Run pressed), expired (lapsed)."""
    today = _static("today.js")
    for state in ("t.inbox.new", "t.inbox.running", "t.inbox.expired"):
        assert state in today, state
    assert '"/api/inbox/run"' not in today  # Today never runs a capture: Run is the inbox's
