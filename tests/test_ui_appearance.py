"""The page's two looks and the box's one button (2026-11-22, the owner: "our options are the
current ui and the other option is dark theme ... don't change anything for voice tab design or
colors";
"use the chatgpt voice symbol ... when i type something it should turn into the send arrow").

Read as text, as the page's other tests read it; the looks were checked in headless Chrome against a
scratch vesper ui at laptop and phone widths (the commit message says what was seen)."""

import re
from pathlib import Path

from vesper.api.server import STATIC


def _static(name: str) -> str:
    return (Path(STATIC) / name).read_text(encoding="utf-8")


def _block(css: str, selector: str) -> str:
    start = css.index(selector + " {")
    return css[start : css.index("}", start)]


def _variables(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block))


# ------------------------------------------------------------------ the looks
def test_dark_overrides_every_surface_midnight_defines_and_leaves_the_accents():
    css = _static("style.css")
    midnight = _variables(_block(css, ":root"))
    dark = _variables(_block(css, 'html[data-theme="dark"]'))
    surfaces = {"--bg", "--bg-rgb", "--ink", "--muted", "--faint", "--line", "--panel-rgb",
                "--panel2-rgb", "--panel3-rgb", "--panel4-rgb", "--deep-rgb", "--deeper-rgb",
                "--halo-rgb", "--solid", "--solid2", "--solid3"}  # fmt: skip
    assert surfaces <= set(midnight) and surfaces <= set(dark)
    assert all(midnight[name] != dark[name] for name in surfaces)
    for accent in ("--warm", "--cool", "--good"):  # the page's colours stay the page's
        assert accent not in dark
    assert midnight["--bg"] == "#04070d"  # Midnight is the page as it always was


def test_the_surfaces_are_variables_not_midnights_numbers():
    css = _static("style.css")
    rules = css[css.index("\n}", css.index(":root {")) :]  # everything after the definitions
    rules = rules[: rules.index('html[data-theme="dark"] {')]
    for literal in ("rgba(4, 7, 13,", "rgba(10, 11, 22,", "rgba(12, 13, 26,", "rgba(14, 16, 30,",
                    "#0a0b17", "#11131a", "#0b0c18"):  # fmt: skip
        assert literal not in rules, literal


def test_the_voices_view_keeps_midnight_in_either_look():
    css = _static("style.css")
    pinned = _block(css, 'html[data-theme="dark"] #drawer[data-view="Voices"],\n'
                         'html[data-theme="dark"] .drawer:has(.voicelab)')  # fmt: skip
    midnight = _variables(_block(css, ":root"))
    kept = _variables(pinned)
    for name, value in kept.items():
        if name in midnight and not name.startswith("--glass"):
            assert value == midnight[name], name
    assert "color: #e9e6f2;" in pinned  # inherited text too, not only the variables
    assert "box.dataset.view = title;" in _static("views.js")  # marked before it loads


def test_the_look_is_set_before_the_page_is_drawn_and_kept_on_this_browser_only():
    loader = _static("load.js")
    assert loader.index("applyTheme(savedTheme());") < loader.index("const PAGE_PARTS = [")
    assert 'const THEMES = { midnight: "#04070d", dark: "#0b0b0c" };' in loader
    assert 'bar.setAttribute("content", THEMES[theme]);' in loader  # the browser's own bar
    menu = _static("menu.js")
    assert "localStorage.setItem(THEME_KEY, theme);" in menu
    assert 'if (theme === "midnight") localStorage.removeItem(THEME_KEY);' in menu
    page = _static("index.html")
    assert page.count('role="radio"') == 2 and 'role="radiogroup"' in page
    assert 'data-theme-pick="midnight"' in page and 'data-theme-pick="dark"' in page


def test_theme_is_a_colon_command_in_the_palette_and_help():
    views, menu = _static("views.js"), _static("menu.js")
    assert 'case "theme":' in views and "setTheme(wanted)" in views
    assert '{ line: ":theme dark",' in menu and '{ line: ":theme midnight",' in menu
    assert '[":theme dark | midnight",' in views


# ------------------------------------------------------------------ the box's button
def test_one_button_at_the_end_voice_while_empty_send_once_there_are_words():
    page = _static("index.html")
    row = page[page.index('id="mic"') - 200 : page.index('id="send"') + 200]
    assert row.index('id="mic"') < row.index('id="send"')  # both at the row's end, voice first
    assert '<use href="#i-arrow-up"></use>' in row
    app = _static("app.js")
    assert 'box.classList.toggle("typed"' in app and 'box.classList.toggle("voiced"' in app
    css = _static("style.css")
    assert ".box.voiced:not(.typed) .box-row .send { display: none; }" in css
    # a live microphone stays reachable while words are typed, so it can be stopped
    assert '.box.typed .box-row .mic:not([aria-pressed="true"])' in css
    assert "--send-bg: #e9e6f2; --send-fg: #04070d;" in css  # Midnight's: the page's own ink
    assert "--send-bg: #ececf1;" in _block(css, 'html[data-theme="dark"]')


def test_the_old_voice_word_and_the_orb_on_the_button_are_gone():
    css, page = _static("style.css"), _static("index.html")
    assert ".voice-word {" not in css and 'id="voice-word"' not in page
    assert ".mic.orbed" not in css and "wireVoiceWord" not in _static("app.js")
