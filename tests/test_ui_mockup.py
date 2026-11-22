"""The page as the plan's mockups drew it (2026-11-15): the bar with Menu and the search, the
approval card in the conversation, the evidence panel beside an answer (the whole screen on a
phone), per-file reading states, the box's draft over a reload, the rail's destinations and
recent conversations, the workbench's header and panel, and the Builds, Automation and
Accounts spaces.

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


NEW_SCRIPTS = ("evidence.js", "workbench.js", "history.js", "spaces.js", "load.js")


def test_the_new_scripts_build_elements_never_html_and_load_in_order():
    parts = _between(_static("load.js"), "const PAGE_PARTS = [", "];")  # run in this order
    names = ("views", "evidence", "workbench", "history", "spaces", "menu")
    order = [parts.index(f'"{name}"') for name in names]
    assert order == sorted(order)
    for name in NEW_SCRIPTS:
        script = _static(name)
        if name == "load.js":  # its one read: the page's look (2026-11-22), set before it is drawn
            assert script.count("localStorage") == 1, "load.js reads the look and nothing else"
            script = script.replace("localStorage.getItem(THEME_KEY)", "")
        for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", "localStorage",
                       "sessionStorage"):  # fmt: skip
            assert banned not in script, (name, banned)


def test_the_bar_has_menu_in_words_and_the_search_is_the_palette():
    page = _static("index.html")
    bar = _between(page, '<header class="bar">', "</header>")
    assert '<span class="label">Menu</span>' in bar and 'id="search-bar"' in bar
    assert "Search what vesper can do" in bar and 'id="link-state"' in bar
    assert '$("search-bar").addEventListener("click", openPalette);' in _static("menu.js")


def test_the_approval_card_sits_under_its_request_and_only_go_ahead_approves():
    app = _static("app.js")
    placed = _between(app, "function placeSheet(q)", "\n}")
    assert "turn.node.insertBefore(sheet, turn.card);" in placed
    assert 'sheet.removeAttribute("aria-modal");' in placed  # inline: a region, not a dialog
    card = _between(app, "function approvalCard(sheet, q)", "\n}")
    assert "gate.title || gate.headline" in card and "gate.summary" in card
    asking = _between(app, "function nextQuestion()", "\n}")
    # The gate's own words for the two answers ("Save the file", "Don't save"): a yes still
    # only ever approves; the phone's says when it asks for the fingerprint
    assert 'const yes = q.gate.yes || "Go ahead";' in asking
    assert 'button(q.gate.no || "No", "secondary", () => answer(q, false))' in asking
    assert "() => answer(q, true))" in asking
    assert 'button("Show every detail"' in asking  # every line of the gate, one press away
    # Escape is still the safe answer for every kind of question
    assert 'answer(q, q.kind === "choose" ? null : q.kind === "compare" ? "" : false);' in app


def test_the_evidence_panel_reads_the_passage_again_and_fills_a_phone():
    evidence = _static("evidence.js")
    opened = _between(evidence, "async function openInspector(", "\n}")
    assert "/api/evidence?trace=" in opened and "found.changed" in opened
    assert "found.version" in opened and "found.around" in opened
    rich = _static("rich.js")
    assert 'root.dataset.passages === "1"' in rich and "openInspector(" in rich  # chips open it
    css = _static("style.css")
    assert ".inspector { inset: 0;" in css and ".back-to-answer { display: block;" in css
    assert "body.tabbed .inspector { bottom: var(--tabs); }" in css  # the phone keeps its tabs
    # The boards' passage: Supports, Checked, Version, then Previous / Next source
    assert '"Supports"' in opened and '"Checked"' in opened
    steps = _between(evidence, "function inspectorSteps(", "\n}")
    assert '"Previous source"' in steps and '"Next source"' in steps
    assert 'class="back-to-answer"' in _static("index.html")


def test_each_attached_file_says_what_it_holds_and_send_waits_for_the_reading():
    app = _static("app.js")
    assert "attach_state: (e) => attachState(e)" in app
    words = _between(app, "function readingWords(file)", "\n}")
    assert "Reading: page ${file.page} of ${file.of}" in words
    shown = _between(app, "function showAttachments()", "\n}")
    assert "send.disabled = state.attach.pending > 0 || Boolean(reading);" in shown


def test_the_draft_is_kept_by_vesper_ui_in_memory_never_by_the_browser():
    app = _static("app.js")
    keep = _between(app, "function keepDraft()", "\n}")
    assert 'call("/api/draft"' in keep
    restore = _between(app, "async function restoreDraft()", "\n}")
    assert 'get("/api/draft")' in restore and '!$("words").value' in restore  # never over typing
    assert "localStorage.setItem" not in app.replace("stored(", "")  # the token's helper only


def test_the_rail_leads_with_today_and_the_conversation_and_lists_recent_ones():
    menu = _static("menu.js")
    rail = _between(menu, "function renderRail()", "\n}")
    assert 'railRow("today", "Today"' in rail and 'railRow("conversation", "Conversation"' in rail
    assert "refreshRecent(recent)" in rail and "refreshRailNotes()" in rail
    # The workbench board's destinations, in its order, each with its note from /api/rail
    board = _between(menu, "const RAIL_GROUPS = [", "];")
    assert board.index('"library"') < board.index('"memory"') < board.index('"learning"')
    assert '["Work", ["projects", "builds", "research"]]' in board
    assert '["Manage", ["automation", "accounts"]]' in board
    assert 'get("/api/rail")' in _between(menu, "async function refreshRailNotes()", "\n}")
    recent = _between(menu, "async function refreshRecent(box)", "\n}")
    assert 'get("/api/conversations")' in recent and "showConversation(c.last, c.title)" in recent
    groups = _between(menu, "const MENU_GROUPS", "];")
    for label in ("Knowledge", "Work", "Manage"):
        assert f'["{label}",' in groups


def test_continuing_is_a_press_and_says_what_it_gives_a_model():
    history = _static("history.js")
    shown = _between(history, "async function showConversation(last, title)", "\n}")
    assert 'call("/api/conversation/continue", { trace: last })' in shown
    assert "Nothing here runs again" in shown
    assert "continuing: (e) => showContinuing(e)" in _static("app.js")


def test_the_workbench_panel_reads_only_what_the_page_was_sent():
    bench = _static("workbench.js")
    assert set(re.findall(r'get\("(/api/[a-z/]+)"', bench)) == {
        "/api/projects",
        "/api/conversations",
    }
    assert "call(" not in bench  # an undo goes through views.js undo(), which asks first
    assert "undo({ trace: c.trace })" in bench
    page = _static("index.html")
    assert re.findall(r'data-tab="(\w+)" aria-selected', page) == ["evidence", "files", "changes"]


def test_builds_automation_and_accounts_read_and_never_change():
    views = _static("views.js")
    for name, opener in (("builds", "showBuilds"), ("automation", "showAutomation"),
                         ("accounts", "showAccounts")):  # fmt: skip
        assert f"{name}: {{ title:" in views and f"{opener}()" in views
    spaces = _static("spaces.js")
    part = spaces[spaces.index("async function showBuilds()") :]
    assert "call(" not in part  # typed commands are shown to copy; nothing is enabled here
