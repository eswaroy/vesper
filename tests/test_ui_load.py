"""The page's parts arrive whole, through the owner's tailnet too (2026-11-15).

Found on the owner's phone: after pairing, the page said "Not connected" and never connected. The
phone reaches the page through `tailscale serve`, over HTTP/2, so it asks for all of the page's
scripts at once; measured from this laptop through the tailnet address, Tailscale's hop to
127.0.0.1 answered 502 for 2 to 5 of the page's 16 scripts in each round, a different few each
time, and for none of 8 or fewer at once (12 at once: 4 of 72; 16: 14 of 96). A stand-in server
showed the lost requests never reached it. The page had grown from 9 scripts to 16 that day.
When a lost script was one `begin()` calls into (menu.js), `begin()` stopped before `listen()`,
and the bar kept its first words.

So the page loads one script, load.js, which fetches its parts a few at a time ahead, runs them
in their order (each its own script, as before), asks again for one that did not arrive, starts
the page only when every part has run, and says so when a part never arrives. A read that
Tailscale drops is asked for once more; a post never is (it may start work).

The scripts are read as text, as the page's other tests read them; the behaviour was checked in
headless Chrome through the tailnet address."""

import re
from pathlib import Path

from vesper.api.server import STATIC

# The order the page's scripts always ran in: app.js before the parts that add to its HANDLERS
# at load time (views.js, voice.js, talk.js), orb.js last (it wires itself as it loads);
# canvas.js (2026-11-22) only defines what app.js draws with.
PARTS = ["spiral", "queue", "rich", "canvas", "app", "views", "voicelab", "phoneviews", "today",
         "evidence",
         "workbench", "history", "shell", "spaces", "github", "menu", "voice", "talk", "orb",
         "inpanel"]  # fmt: skip
NOT_PARTS = {"load.js", "capture.js", "sw.js", "voice-worklet.js"}  # other pages, workers


def _static(name: str) -> str:
    return (Path(STATIC) / name).read_text(encoding="utf-8")


def _between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin + len(start))]


def _parts() -> list[str]:
    listed = _between(_static("load.js"), "const PAGE_PARTS = [", "];")
    return re.findall(r'"(\w+)"', listed)


def test_the_page_asks_for_one_script_and_it_loads_the_rest():
    page = _static("index.html")
    scripts = [line.strip() for line in page.splitlines() if "<script" in line]
    assert scripts == ['<script src="/static/load.js" defer></script>']


def test_every_part_is_listed_once_in_the_order_it_always_ran():
    assert _parts() == PARTS
    on_disk = {p.name for p in Path(STATIC).glob("*.js")} - NOT_PARTS
    assert on_disk == {f"{name}.js" for name in PARTS}  # a new script must be listed to run


def test_parts_are_fetched_a_few_at_a_time_and_asked_for_again():
    loader = _static("load.js")
    at_once = int(re.search(r"const PARTS_AT_ONCE = (\d+);", loader).group(1))
    assert 1 < at_once <= 6  # 8 at once never failed through the tailnet; 12 did
    tries = int(re.search(r"const PART_TRIES = (\d+);", loader).group(1))
    assert tries >= 3
    ahead = _between(loader, "async function fetchAhead(", "\n}")
    assert 'link.rel = "preload"' in ahead and 'link.as = "script"' in ahead
    # Asked again under a fresh address, so no cache hands back the answer that failed
    assert "attempt < PART_TRIES" in ahead and "partAddress(name, attempt)" in ahead
    assert "?try=" in _between(loader, "function partAddress(", "\n}")
    # A fetch ahead that never answers counts as lost (it runs nothing, so asking again is safe)
    assert "await settle(link, PART_WAIT_MS)" in ahead
    pool = _between(loader, "function fetchAll()", "\n}")
    assert "running < PARTS_AT_ONCE" in pool


def test_parts_run_one_after_another_and_the_page_starts_after_the_last():
    loader = _static("load.js")
    run = _between(loader, "async function runPart(", "\n}")
    assert "script.async = false;" in run and "attempt < PART_TRIES" in run
    # Never a time limit on a script: one that answered late would run twice
    assert "await settle(script)" in run and "PART_WAIT_MS" not in run
    page = _between(loader, "async function loadPage()", "\n}")
    assert "for (const [i, name] of PAGE_PARTS.entries())" in page
    assert "if (!(await runPart(name, await fetched[i])))" in page
    assert page.rstrip().endswith("start(); // app.js: the page itself")
    assert page.index("notLoaded(name)") < page.index("start();")


def test_a_part_that_never_arrives_is_said_and_nothing_starts_half_way():
    loader = _static("load.js")
    said = _between(loader, "function notLoaded(name)", "\n}")
    assert "did not load" in said and "reload" in said
    assert '"link-state"' in said and "textContent" in said and "innerHTML" not in loader
    waited = _between(loader, "function settle(element, wait)", "\n}")
    assert "if (wait) " in waited and "setTimeout(" in waited


def test_app_js_no_longer_starts_itself():
    assert 'addEventListener("DOMContentLoaded", start)' not in _static("app.js")
    assert "loadPage();" in _static("load.js")


def test_a_dropped_read_is_asked_for_once_more_and_a_post_never():
    app = _static("app.js")
    read = _between(app, "async function get(path)", "\n}")
    assert "DROPPED.has(reply.status)" in read and "attempt < 2" in read
    assert "const DROPPED = new Set([502, 503, 504]);" in app
    post = _between(app, "async function call(path, body)", "\n}")
    assert "DROPPED" not in post and "attempt" not in post  # a post may start work
