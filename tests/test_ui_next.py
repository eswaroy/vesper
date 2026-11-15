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
    assert "text: (e) => { const turn = turnFor(e.rid); turn.answer.textContent += e.piece;" in (
        _static("app.js")
    )  # while it streams it stays plain text, so a half-written table never jumps about


# ------------------------------------------------------------------ Today and "Needs you"
def test_today_is_one_of_the_views_and_reads_only_what_the_server_already_serves():
    views = _static("views.js")
    assert 'today: { title: "Today", open: () => showToday() }' in views
    today = _static("today.js")
    reads = set(re.findall(r'get\(`?"?(/api/[a-z/]+)', today))
    assert reads == {"/api/tasks", "/api/reminders", "/api/away"}, reads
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
    assert "send.disabled = state.attach.pending > 0;" in shown


# ------------------------------------------------------------------ the rail and the phone's tabs
def test_the_rail_is_an_option_beside_the_menu_and_grants_nothing():
    menu = _static("menu.js")
    rail = _between(menu, "function renderRail()", "\n}")
    assert "menuGroups()" in rail and "itemRow(" in rail  # the menu's own rows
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
