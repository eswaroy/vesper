"""``vesper ui``'s server, page and request path (2026-10-04, documents/ui-frontend-decision.md).

What these hold: the page is reachable only from 127.0.0.1 and only with this run's token; a
request from the page runs on the one session thread through the same ``run_request``, gates and
trace as the terminal; the page is told what the terminal would print (the same headline for
every status, the gate row for row); every output ``display`` has exactly one renderer on the
page and no capability has its own; nothing on the page reaches anything but 127.0.0.1.
No browser, network, microphone, real store or real file of the owner's is touched.
"""

import contextlib
import http.client
import io
import json
import queue
import re
import shutil
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_request_path import RAISED, RealisticEmbedder
from test_tool_doc_convert import needs_office
from vesper.api import access
from vesper.api import server as server_module
from vesper.api.access import Keys, refusal
from vesper.api.events import EventHub
from vesper.api.present import gate_view, present
from vesper.api.runner import PageChooser, PageConfirm, SessionThread
from vesper.api.server import STATIC, App, PageServer, load_static
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import SCHEMA_DISPLAYS
from vesper.cli import main as cli_main
from vesper.cli.overlay import ThreadOutput
from vesper.cli.request import _report, print_gate
from vesper.cli.session import Session
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

FIXTURES = Path(__file__).parent / "fixtures"
PORT = 50123


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def work(tmp_path, monkeypatch):
    shutil.copy(FIXTURES / "three_page.pdf", tmp_path / "report.pdf")
    monkeypatch.chdir(tmp_path)  # a file named without its folder is looked for here
    return tmp_path


def headers(**extra):
    base = {"host": f"127.0.0.1:{PORT}"}
    return base | {key.replace("_", "-"): value for key, value in extra.items()}


# ------------------------------------------------------------------ who may use it
def test_a_launch_code_works_once_and_only_its_own():
    keys = Keys()
    code = keys.new_code()
    assert keys.redeem("not-the-code") is None
    assert keys.redeem(code) == keys.token
    assert keys.redeem(code) is None  # spent: a launch address in history is useless
    second = keys.new_code()
    assert keys.redeem(second) == keys.token and second != code


def test_the_api_needs_this_runs_token_and_the_pages_own_files_do_not():
    keys = Keys()
    assert refusal("/", headers(), keys, PORT) is None
    assert refusal("/static/app.js", headers(), keys, PORT) is None
    assert refusal("/api/launch", headers(), keys, PORT) is None  # the code is checked there
    assert refusal("/api/state", headers(), keys, PORT)[0] == 401
    wrong = {access.TOKEN_HEADER: "a-guess"}
    assert refusal("/api/state", headers() | wrong, keys, PORT)[0] == 401
    right = {access.TOKEN_HEADER: keys.token}
    assert refusal("/api/state", headers() | right, keys, PORT) is None
    assert refusal("/api/events", headers() | right, keys, PORT) is None


@pytest.mark.parametrize(
    "sent",
    [
        {"host": "evil.example:50123"},  # DNS rebinding: another site's name pointed here
        {"host": "localhost:50123"},  # only the exact address the page was opened at
        {"host": "127.0.0.1:50124"},
        {},  # no Host at all
    ],
)
def test_any_other_host_is_refused_even_with_the_token(sent):
    keys = Keys()
    assert refusal("/api/state", sent | {access.TOKEN_HEADER: keys.token}, keys, PORT)[0] == 403


@pytest.mark.parametrize(
    "sent",
    [
        {"origin": "https://evil.example"},
        {"origin": "null"},
        {"origin": f"http://localhost:{PORT}"},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
    ],
)
def test_a_call_from_another_site_is_refused_even_with_the_token(sent):
    keys = Keys()
    assert refusal("/api/request", headers(**{}) | sent | {access.TOKEN_HEADER: keys.token},
                   keys, PORT)[0] == 403  # fmt: skip


# ------------------------------------------------------------------ the event hub
def test_every_page_gets_every_event_and_a_question_waits_for_its_answer():
    hub = EventHub()
    first, second = hub.subscribe(), hub.subscribe()
    hub.publish({"type": "text", "piece": "hi"})
    assert first.get_nowait()["piece"] == second.get_nowait()["piece"] == "hi"
    box = {}
    asking = threading.Thread(target=lambda: box.update(answer=hub.ask("confirm", {"rid": "r"})))
    asking.start()
    question = first.get(timeout=2)
    assert question["type"] == "question" and question["kind"] == "confirm"
    assert hub.answer(question["id"], True) is True
    assert hub.answer(question["id"], False) is False  # the first answer settles it
    asking.join(2)
    assert box["answer"] is True
    assert first.get(timeout=2) == {"type": "question_closed", "id": question["id"]}


def test_a_page_that_reloads_mid_question_is_asked_again():
    hub = EventHub()
    hub.subscribe()
    threading.Thread(
        target=lambda: hub.ask("confirm", {"rid": "r"}, timeout=3), daemon=True
    ).start()
    deadline = time.monotonic() + 2
    while not hub.open_questions() and time.monotonic() < deadline:
        time.sleep(0.01)
    reloaded = hub.subscribe()
    assert reloaded.get_nowait()["kind"] == "confirm"


def test_a_question_nobody_can_answer_is_declined_never_assumed(monkeypatch):
    from vesper.api import events

    monkeypatch.setattr(events, "NOBODY_THERE_S", 0.3)
    hub = EventHub()  # no page connected at all
    started = time.monotonic()
    assert hub.ask("confirm", {"rid": "r"}) is None
    assert time.monotonic() - started < 3
    page = hub.subscribe()
    assert hub.ask("confirm", {"rid": "r"}, timeout=0.3) is None  # a page there, no answer
    assert page.get_nowait()["type"] == "question"


def test_the_page_confirms_only_with_an_explicit_go_ahead():
    gate = SimpleNamespace(capability="x.y", reasons=("x.y asks first",), reads=(), opens=(),
                           acts=(), writes=(), sends=(), undo="u", cost="c", required=True,
                           always=False, reversible=True, level="FILESYSTEM_WRITE")  # fmt: skip
    for given, expected in ((True, True), (False, False), ("yes", False), (1, False),
                            (None, None)):  # fmt: skip
        hub = EventHub()
        page = hub.subscribe()
        confirm = PageConfirm(hub, "r1", heard="convert it")
        threading.Thread(target=lambda p=page, g=given, h=hub: h.answer(p.get(timeout=2)["id"], g),
                         daemon=True).start()  # fmt: skip
        if given is None:
            hub.answer = lambda *_: True  # nobody's answer arrives
            from vesper.api import events

            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(events, "ANSWER_TIMEOUT_S", 0.2)
                assert hub.ask("confirm", {}, timeout=0.2) is None
            continue
        assert confirm(gate) is expected


def test_the_page_picks_one_of_the_three_or_none():
    shortlist = [SimpleNamespace(spec=SimpleNamespace(id=f"c.{n}", intent=SimpleNamespace(
        description=f"does {n}")), score=0.8 - n / 100) for n in range(4)]  # fmt: skip
    for given, expected in ((1, shortlist[1]), (True, None), (7, None), ("0", None), (None, None)):
        hub = EventHub()
        page = hub.subscribe()
        threading.Thread(target=lambda p=page, g=given, h=hub: h.answer(p.get(timeout=2)["id"], g),
                         daemon=True).start()  # fmt: skip
        chosen = PageChooser(hub, "r1").choose("words", shortlist)
        assert chosen is expected
        assert len(page.queue) <= 1  # the question showed three, never four


# ------------------------------------------------------------------ the session thread
@contextlib.contextmanager
def thread_session():
    yield SimpleNamespace(entry_point="ui", thread=threading.get_ident())


def test_calls_run_on_the_one_session_thread_and_the_trays_requests_still_do():
    routed = ThreadOutput(None)
    seen = []

    def run(session, text, *, confirm, disambiguator, entry_point):
        seen.append(session.thread == threading.get_ident())
        return SimpleNamespace(trace_id="t1", status="executed")

    runner = SessionThread(thread_session, output=routed, run=run,
                           report=lambda outcome: None).start()  # fmt: skip
    try:
        assert runner.ready.wait(5)
        assert runner.call(lambda s: s.thread == threading.get_ident()) is True
        with pytest.raises(ValueError, match="kept"):
            runner.call(lambda s: (_ for _ in ()).throw(ValueError("kept")))
        printed = []
        original = sys.stdout
        sys.stdout = routed
        try:
            runner.call(lambda s: print("from the call"), sink=printed.append)
        finally:
            sys.stdout = original
        assert "from the call" in "".join(printed)
        outcome = runner.run_and_wait("open excel", entry_point="voice", confirm=None,
                                      chooser=None, sink=lambda _: None)  # fmt: skip
        assert outcome.trace_id == "t1" and seen == [True]
        assert runner.call(lambda s: "still alive") == "still alive"  # an error did not stop it
    finally:
        runner.stop()


# ------------------------------------------------------------------ what the page is told
def _outcomes(registry, tmp_path, work):
    """Real outcomes for the statuses the deterministic embedder reaches."""
    shown = {}
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
    ):

        def ask(text, **options):
            asked = []
            outcome = run_request(
                text, registry=registry, embedder=RealisticEmbedder(),
                executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
                gate=EgressGate(Redactor()), cwd=work,
                confirm=lambda gate: asked.append(gate) or options.get("answer", False),
                dry_run=options.get("dry_run", False),
            )  # fmt: skip
            return outcome, asked

        shown["executed"] = ask("convert report.pdf to word")
        shown["declined"] = ask(RAISED)
        shown["dry_run"] = ask("convert report.pdf to word", dry_run=True)
        shown["no_capability"] = ask("book a table at an italian restaurant")
        shown["needs_input"] = ask("convert missing.pdf to word")
    return shown


def _terminal(outcome, monkeypatch):
    """What the terminal prints, as at an interactive console (where the page's person, like
    the terminal's, was there to be asked)."""
    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        _report(outcome, SimpleNamespace(dry_run=False, out=None, yes=False, text=[]))
    return out.getvalue() + err.getvalue()


@needs_office
def test_the_page_says_what_the_terminal_says_for_every_status(
    registry, tmp_path, work, monkeypatch
):
    for status, (outcome, _) in _outcomes(registry, tmp_path, work).items():
        assert outcome.status == status
        view = present(outcome)
        printed = _terminal(outcome, monkeypatch)
        assert view["headline"] in printed, status
        # The page adds one line the terminal does not print: a decline's recorded reason (for
        # a spoken request, "send it typed"). Everything the terminal says, the page says.
        detail = None if status == "declined" else view.get("detail")
        for line in [detail, view.get("note"), *view.get("problems", [])]:
            if line:
                assert line in printed, (status, line)
        for candidate in view.get("candidates", []):
            assert candidate["id"] in printed
        assert view["trace"] == outcome.trace_id


def test_the_gate_is_shown_row_for_row_as_the_terminal_prints_it(registry, tmp_path, work):
    _, asked = _outcomes(registry, tmp_path, work)["declined"]
    gate = asked[0]
    view = gate_view(gate)
    printed = io.StringIO()
    print_gate(gate, file=printed)
    lines = printed.getvalue().splitlines()
    assert lines[0] == view["headline"]
    assert [f"  - {r}" for r in view["reasons"]] == lines[1 : 1 + len(view["reasons"])]
    assert [f"  {label:7} {text}" for label, text in view["rows"]] == lines[
        1 + len(view["reasons"]) :
    ]
    assert view["always"] is True


@pytest.mark.parametrize("display", sorted(SCHEMA_DISPLAYS))
def test_every_display_has_one_renderer_on_the_page_and_in_the_presenter(display):
    from vesper.api import present as presenting

    script = (STATIC / "app.js").read_text(encoding="utf-8")
    block = script[
        script.index("const DISPLAYS = {") : script.index(
            "\n};", script.index("const DISPLAYS = {")
        )
    ]
    assert f"\n  {display}: " in block, f"app.js has no renderer for display {display!r}"
    samples = {
        "changes": [{"operation": "mkdir", "target": "C:/x/new"}],
        "files": ["C:/x/a.txt", "C:/x/b.txt"],
        "lines": [{"path": "C:/x/a.txt", "line": 3, "text": " found "}],
        "grid": [[1, None, "a"]],
    }
    value = samples.get(display, [{"title": "t"}])
    shaped = presenting._field(display, value)
    assert "value" in shaped
    json.dumps(shaped)  # it travels to the page as JSON


def test_no_capability_has_a_view_of_its_own_on_the_page(registry):
    """Invariant 4: the page renders by display, never by capability id or class."""
    script = "\n".join(p.read_text(encoding="utf-8") for p in sorted(STATIC.glob("*.js")))
    for spec in registry.specs:
        assert f'"{spec.id}"' not in script and f"'{spec.id}'" not in script, spec.id
    for name in ("TOOL", "ACTION", "MODEL", "COMPOSITE"):
        assert f'"{name}"' not in script


def test_the_page_loads_nothing_from_anywhere_else_and_never_the_browsers_speech():
    """Audio and text never leave the machine: no outside address, no browser speech API."""
    for path in STATIC.rglob("*"):
        if path.is_file() and path.suffix in {".html", ".js", ".css", ".svg"}:
            text = path.read_text(encoding="utf-8")
            # The SVG namespace is a name, not an address loaded (canvas.js draws its charts with
            # createElementNS, 2026-11-22): that exact string, and nothing else, is set aside.
            text = text.replace('"http://www.w3.org/2000/svg"', '"svg-namespace"')
            for banned in ("http://", "https://", "//cdn", "SpeechRecognition", "webkitSpeech",
                           "speechSynthesis", "SpeechSynthesis", "innerHTML", "eval("):  # fmt: skip
                if banned == "http://" and path.suffix == ".svg":
                    continue  # the SVG namespace is a name, not an address loaded
                assert banned not in text, f"{path.name} contains {banned}"


def test_the_sky_is_only_drawing_and_is_drawn_before_the_page_runs():
    """spiral.js reads nothing and sends nothing; it keeps still for reduced motion and draws
    at most 30 frames a second (measured: the handover, 4.3)."""
    loader = (STATIC / "load.js").read_text(encoding="utf-8")  # the page's parts, in order
    assert loader.index('"spiral"') < loader.index('"app"')
    sky = (STATIC / "spiral.js").read_text(encoding="utf-8")
    for sends in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "EventSource",
                  "localStorage", "sessionStorage", "getUserMedia"):  # fmt: skip
        assert sends not in sky, sends
    assert "prefers-reduced-motion" in sky and "FRAME_MS = 1000 / 30" in sky


def test_the_spiral_turns_as_one_shape_so_its_arms_last():
    """The first sky turned each star at a speed set by its radius; that winds a spiral into an
    even disc (photographed: arms gone 30 s after the page opened; handover 4.11). The arms now
    share one angle, integrated frame by frame, so a change of speed never jumps them."""
    sky = (STATIC / "spiral.js").read_text(encoding="utf-8")
    assert "uniform float u_spin;" in sky and "a_place.y + u_spin" in sky
    assert "spin += " in sky  # integrated, not time multiplied by a speed that changes
    assert "omega" not in sky and "/ (0.16 + r)" not in sky  # no speed per radius


def test_the_galaxy_rolls_with_the_conversation_and_back():
    """The owner's 3D sky (2026-10-09, handover 4.12): the galaxy rolls about the screen's
    horizontal axis by how far the conversation is scrolled, never by time, so scrolling back
    returns it exactly; with reduced motion it never rolls. The browser measures the rest
    (the roll against scrollTop / R, there and back)."""
    sky = (STATIC / "spiral.js").read_text(encoding="utf-8")
    assert 'getElementById("transcript")' in sky and "transcript.scrollTop" in sky
    assert "{ passive: true }" in sky  # reading the scroll never slows it
    assert "uniform float u_roll;" in sky and 'u("u_roll"), roll' in sky
    assert "roll = scrolled / " in sky  # position, like a ball under the page
    assert "if (transcript && !reduced)" in sky  # reduced motion: no listener, no roll
    assert "u_time" not in sky.split("roll = scrolled / ")[1].split("\n")[0]


def test_only_the_pages_own_files_are_served():
    files = load_static()
    assert set(files) >= {"/", "/static/index.html", "/static/app.js", "/static/style.css"}
    # W13: the phone's service worker, capture box and manifest answer at the top, as they must
    top = {"/", "/sw.js", "/capture", "/manifest.webmanifest", "/panel"}  # /panel: the side panel
    assert all(key in top or key.startswith("/static/") for key in files)
    assert files["/static/app.js"][1].startswith("text/javascript")


# ------------------------------------------------------------------ the server, on a real socket
class Inline:
    """A session thread that runs each call at once on its own thread (the server tests)."""

    def __init__(self, session):
        self.session = session

    def submit_call(self, function, *, sink=None):
        threading.Thread(target=function, args=(self.session,), daemon=True).start()


@pytest.fixture
def served():
    hub, keys = EventHub(), Keys()

    def run(session, text, **options):
        return SimpleNamespace(
            trace_id="0123456789abcdef", status="answered", reply=f"heard {text}",
            route=SimpleNamespace(reason="a rule"), resolution=None,
        )  # fmt: skip

    app = App(hub=hub, keys=keys, runner=Inline(SimpleNamespace(vault=None)), cwd=Path.cwd(),
              run=run)  # fmt: skip
    server = PageServer(app).start()
    try:
        yield app, server
    finally:
        server.stop()


def _call(server, method, path, body=None, *, token=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    sent = {"Host": host or f"127.0.0.1:{server.port}"}
    if token:
        sent[access.TOKEN_HEADER] = token
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        sent["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=sent)
    reply = conn.getresponse()
    data = reply.read()
    conn.close()
    return reply, data


def test_a_refused_post_never_leaves_its_body_on_the_connection(served):
    # 2026-11-27, found live: a stale page's presence beacon (an old token) was refused without
    # its body being read; the connection stayed open, and the next request on it was parsed from
    # the body's bytes ("Unsupported method ('{\"page\": ...}GET')"), so the page would not load
    app, server = served
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    host = {"Host": f"127.0.0.1:{server.port}"}
    payload = json.dumps({"page": "391027bc9acbd57aa8302584", "here": True}).encode()
    conn.request("POST", "/api/presence", body=payload,
                 headers={**host, access.TOKEN_HEADER: "an-old-token",
                          "Content-Type": "application/json"})  # fmt: skip
    refused = conn.getresponse()
    refused.read()
    assert refused.status == 401
    try:
        conn.request("GET", "/", headers=host)
        page = conn.getresponse()
        page.read()
        assert page.status == 200
    except (http.client.RemoteDisconnected, ConnectionError):
        pass  # the server closed the connection instead: as good, the next request is clean
    finally:
        conn.close()


def test_the_server_listens_on_127_0_0_1_only(served):
    app, server = served
    assert server._server.server_address[0] == "127.0.0.1"  # noqa: SLF001
    try:
        address = socket.gethostbyname(socket.gethostname())
    except OSError:
        address = "127.0.0.1"
    if address.startswith("127."):
        pytest.skip("this machine has no other address to try from")
    with pytest.raises(OSError), socket.create_connection((address, server.port), timeout=2):
        pass  # from this machine's network address, nothing is listening


def test_the_page_is_served_with_its_protections(served):
    app, server = served
    reply, body = _call(server, "GET", "/")
    assert reply.status == 200 and b"<title>vesper</title>" in body
    assert "default-src 'none'" in reply.getheader("Content-Security-Policy")
    assert reply.getheader("X-Frame-Options") == "DENY"
    assert reply.getheader("Referrer-Policy") == "no-referrer"
    assert _call(server, "GET", "/static/../server.py")[0].status == 404
    assert _call(server, "GET", "/", host="evil.example")[0].status == 403


def test_a_page_trades_its_code_for_the_token_and_then_talks(served):
    app, server = served
    assert _call(server, "GET", "/api/state")[0].status == 401
    code = app.keys.new_code()
    reply, body = _call(server, "POST", "/api/launch", {"code": code})
    token = json.loads(body)["token"]
    assert reply.status == 200 and token == app.keys.token
    assert _call(server, "POST", "/api/launch", {"code": code})[0].status == 403
    reply, body = _call(server, "GET", "/api/state", token=token)
    assert reply.status == 200 and json.loads(body)["cwd"] == str(Path.cwd())


def test_the_receipt_is_behind_the_token_like_every_view(served):
    """W02: GET /api/receipt reaches views.receipt only with the page's token."""
    app, server = served
    assert _call(server, "GET", "/api/receipt?trace=0123")[0].status == 401
    reply, body = _call(server, "GET", "/api/receipt?trace=zz", token=app.keys.token)
    assert reply.status == 400 and "trace id" in json.loads(body)["error"]


def test_what_the_box_saw_pasted_reaches_the_request_path(served):
    """W02: the page's paste events, as run_request's ``pasted``: only what is still in the
    words, never shown as a switch, and a value that is not a list of texts refused."""
    app, server = served
    seen: queue.Queue = queue.Queue()
    answered = app._run  # noqa: SLF001 - the fixture's stand-in, wrapped to see its options

    def run(session, text, **options):
        seen.put(options)
        return answered(session, text, **options)

    app._run = run  # noqa: SLF001 - as above
    token = app.keys.token
    body = {"text": "tidy this: the copied words", "pasted": ["the copied words", "since deleted"]}
    assert _call(server, "POST", "/api/request", body, token=token)[0].status == 202
    options = seen.get(timeout=10)
    assert options["pasted"] == ("the copied words",)
    for wrong in ("the copied words", [1], ["x"] * 21):
        bad = {"text": "tidy this", "pasted": wrong}
        assert _call(server, "POST", "/api/request", bad, token=token)[0].status == 400
    assert server_module._shown({"pasted": ("x",), "fresh": True}) == {"fresh": True}


def test_the_box_keeps_what_was_pasted_and_sends_what_is_still_there():
    """The page reads the clipboard only in its box's paste event, and clears what it kept once
    the request is sent (a refused send keeps the words, and their marks)."""
    page = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'words.addEventListener("paste", (event) => {' in page
    assert 'event.clipboardData.getData("text")' in page
    # The paste event's own data, nowhere else: every read sits inside the box's paste handler
    # (a pasted file is attached there too, 2026-11-15).
    handler = page.index('words.addEventListener("paste", (event) => {')
    end = page.index("\n  });", handler)
    assert page.count("clipboardData") == page[handler:end].count("clipboardData") == 4
    assert "clipboard.read" not in page  # the Copy button only writes: the page never reads it
    assert "const pasted = state.pasted.filter((span) => text.includes(span.trim()));" in page
    assert "      pasted,\n      attached:" in page
    sent = page[page.index('let reply = await call("/api/request", body);') :]
    assert sent.index("state.pasted = []") > sent.index("if (!reply.ok)")


def test_a_request_from_the_page_streams_its_events_and_result(served):
    app, server = served
    events: queue.Queue = queue.Queue()

    def stream():
        conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
        sent = {"Host": f"127.0.0.1:{server.port}", access.TOKEN_HEADER: app.keys.token}
        conn.request("GET", "/api/events", headers=sent)
        reply = conn.getresponse()
        # The stream ends when the test's server stops: that is not a failure of this test.
        with contextlib.suppress(OSError, http.client.HTTPException):
            for line in reply:
                events.put(json.loads(line))

    threading.Thread(target=stream, daemon=True).start()
    assert events.get(timeout=5)["type"] == "hello"
    reply, body = _call(server, "POST", "/api/request", {"text": "what can you do"},
                        token=app.keys.token)  # fmt: skip
    assert reply.status == 202
    rid = json.loads(body)["rid"]
    seen = {}
    deadline = time.monotonic() + 5
    while "result" not in seen and time.monotonic() < deadline:
        event = events.get(timeout=5)
        seen[event["type"]] = event
    assert seen["request"]["rid"] == rid and seen["request"]["text"] == "what can you do"
    assert seen["result"]["rid"] == rid and seen["result"]["text"] == "heard what can you do"


def test_a_request_the_page_cannot_send_is_refused_and_says_why(served):
    app, server = served
    token = app.keys.token
    assert _call(server, "POST", "/api/request", {"text": "  "}, token=token)[0].status == 400
    huge = {"text": "x" * 100_001}
    assert _call(server, "POST", "/api/request", huge, token=token)[0].status == 413
    assert _call(server, "POST", "/api/request", ["not", "an", "object"],
                 token=token)[0].status == 400  # fmt: skip
    assert _call(server, "POST", "/api/answer", {"id": "q99", "value": True},
                 token=token)[0].status == 409  # fmt: skip
    with pytest.raises(ValueError):
        app.submit({"text": "hi"}, entry_point="cli")


def test_out_is_read_against_the_folder_vesper_ui_started_in(tmp_path):
    app = App(hub=EventHub(), keys=Keys(), runner=None, cwd=tmp_path, static={})
    assert app._folder("reports") == (tmp_path / "reports").resolve()  # noqa: SLF001
    assert app._folder(str(tmp_path / "x")) == (tmp_path / "x").resolve()  # noqa: SLF001
    assert app._folder("  ") is None and app._folder(None) is None  # noqa: SLF001


# ------------------------------------------------------------------ end to end, a real request
@pytest.fixture
def page(registry, tmp_path, work):
    """The real path: a session opened on the session thread, the App, a page's event queue."""
    store_path = tmp_path / "traces.sqlite"

    @contextlib.contextmanager
    def open_page_session():
        with (
            TraceWriter(store_path, redactor=Redactor()) as writer,
            TraceStore(writer.db_path) as store,
            UndoJournal(tmp_path / "undo") as journal,
        ):
            yield Session(registry, RealisticEmbedder(), Executor(runs_root=tmp_path / "runs"),
                          writer, store, EgressGate(Redactor()), journal, None, "ui")  # fmt: skip

    hub = EventHub()
    runner = SessionThread(open_page_session).start()
    assert runner.ready.wait(10) and runner.error is None
    app = App(hub=hub, keys=Keys(), runner=runner, cwd=work, static={})
    events = hub.subscribe()
    try:
        yield app, events, runner, store_path
    finally:
        runner.stop()


def _until_result(events, answer=None):
    """Read the page's events to the result, answering any question with ``answer``."""
    asked = []
    while True:
        event = events.get(timeout=30)
        if event["type"] == "question":
            asked.append(event)
            answer(event)
        if event["type"] == "result":
            return event, asked


def _row(runner, trace):
    def read(session):
        session.writer.flush()
        return session.store.get(trace)

    return runner.call(read)


@needs_office
def test_a_typed_page_request_runs_through_the_gate_into_the_trace(page):
    app, events, runner, _ = page
    status, body = app.submit({"text": "convert report.pdf to word"})
    assert status == 202
    result, asked = _until_result(events)
    assert result["kind"] == "done" and asked == []  # a plain conversion asks nobody
    assert result["files"] and result["files"][0].endswith(".docx")
    row = _row(runner, result["trace"])
    assert row["entry_point"] == "ui" and row["matched_capability"] == "doc.convert"


def test_the_page_is_asked_what_always_asks_and_its_no_runs_nothing(page):
    app, events, runner, _ = page
    app.submit({"text": RAISED})
    result, asked = _until_result(events, lambda q: app.hub.answer(q["id"], False))
    assert len(asked) == 1 and asked[0]["kind"] == "confirm" and asked[0]["gate"]["always"]
    assert result["status"] == "declined" and (app.cwd / "report.pdf").exists()
    gate = _row(runner, result["trace"])["side_effect_detail"]["gate"]
    assert gate["surface"] == "window" and gate["answer"] == "rejected"


@needs_office
def test_a_spoken_page_request_shows_what_was_heard_and_never_runs_what_always_asks(page):
    app, events, runner, _ = page
    app.submit({"text": "convert report.pdf to word"}, entry_point="ui_voice",
               heard="convert report.pdf to word")  # fmt: skip
    result, asked = _until_result(events, lambda q: app.hub.answer(q["id"], True))
    assert result["kind"] == "done" and len(asked) == 1  # spoken: every dispatch asks
    assert asked[0]["heard"] == "convert report.pdf to word"
    app.submit({"text": RAISED}, entry_point="ui_voice", heard=RAISED)
    result, asked = _until_result(events, lambda q: app.hub.answer(q["id"], True))
    assert asked == [] and result["status"] == "declined"  # never even asked
    assert result["retype"] == RAISED  # one click puts the words in the box, to send typed
    row = _row(runner, result["trace"])
    assert row["entry_point"] == "ui_voice"
    assert row["side_effect_detail"]["gate"]["answer"] == "not_by_voice"


def test_a_dry_run_from_the_page_shows_the_plan_and_runs_nothing(page):
    app, events, runner, _ = page
    app.submit({"text": RAISED, "dry_run": True})
    result, asked = _until_result(events)
    assert result["kind"] == "dry_run" and asked == []
    assert result["gate"]["always"] and (app.cwd / "report.pdf").exists()


# ------------------------------------------------------------------ the command
def test_the_page_keeps_one_port_so_the_browser_keeps_its_microphone_permission():
    """47613 by default; taken, any free port (said); a port asked for is that port or nothing."""
    from vesper.cli import ui as ui_cli

    tried = []

    class Fake:
        def __init__(self, app, *, port):
            tried.append(port)
            if port == ui_cli.DEFAULT_PORT and app == "taken":
                raise OSError("in use")
            self.port = port

        def start(self):
            return self

    assert ui_cli._serve(Fake, "free", None).port == ui_cli.DEFAULT_PORT  # noqa: SLF001
    assert ui_cli._serve(Fake, "taken", None).port == 0  # noqa: SLF001
    assert tried == [ui_cli.DEFAULT_PORT, ui_cli.DEFAULT_PORT, 0]
    assert ui_cli._serve(Fake, "free", 8765).port == 8765  # noqa: SLF001
    with pytest.raises(OSError):
        ui_cli._serve(Fake, "taken", ui_cli.DEFAULT_PORT)  # noqa: SLF001


def test_vesper_ui_is_a_command_and_a_quoted_request_starting_with_ui_is_still_a_request():
    parser = cli_main.build_parser()
    assert not cli_main._is_bare_request(parser, ["ui"])  # noqa: SLF001
    assert not cli_main._is_bare_request(parser, ["ui", "--no-browser"])  # noqa: SLF001
    assert cli_main._is_bare_request(parser, ["ui something to do"])  # noqa: SLF001
    args = parser.parse_args(["ui", "--no-browser", "--port", "8765"])
    assert args.no_browser and args.port == 8765


def test_a_model_picked_on_the_page_reaches_the_request_and_its_trace(page):
    """The picker's choice (refinement 4.2) is run_request's ``model``, recorded on the request's
    own row. This session has no vault, so the pick cannot be asked, and says so."""
    app, events, runner, _ = page
    app.submit({"text": "what is the capital of france", "model": "groq"})
    result, asked = _until_result(events)
    choice = _row(runner, result["trace"])["decision_detail"]["model_choice"]
    assert choice["picked"] == "groq" and choice["by"] == "person" and asked == []
    assert "you picked" in (choice["refused"] or "")


# ------------------------------------------------------------------ on a phone (2026-10-19)
def _phone_rules() -> str:
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    return css[css.index("the page on a phone (2026-10-19)") :]


def _between(text: str, start: str, end: str) -> str:
    first = text.index(start)
    return text[first : text.index(end, first)]


def test_the_page_reaches_under_a_phones_notch_and_keeps_its_parts_clear_of_it():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert ('content="width=device-width, initial-scale=1, viewport-fit=cover, '
            'interactive-widget=resizes-content"') in page  # fmt: skip
    rules = _phone_rules()
    for part in ("padding-top: max(12px, env(safe-area-inset-top, 0px))",
                 "bottom: calc(22px + var(--kb, 0px) + env(safe-area-inset-bottom, 0px))",
                 "height: 100dvh"):  # fmt: skip
        assert part in rules


def test_the_box_rides_above_the_on_screen_keyboard():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    keyboard = _between(app, "function wireKeyboard()", "\n}")
    assert "window.visualViewport" in keyboard and '"--kb"' in keyboard
    assert "wireKeyboard();" in app


def test_on_a_phone_every_target_is_44_px_and_a_view_fills_the_screen():
    phone = _phone_rules()
    phone = phone[phone.index("@media (max-width: 640px), (pointer: coarse)") :]
    assert ".box button { width: 44px; height: 44px;" in phone
    assert ".box select.model { display: none; }" in phone  # the picker is in the menu
    assert ".drawer .close { width: 44px; height: 44px; }" in phone
    assert "min-height: 44px" in phone and "button.copy" in phone and "button.link" in phone
    assert "table.rows tr:has(th) { display: none; }" in phone
    assert "table.rows td[data-label]::before { content: attr(data-label);" in phone
    views = (STATIC / "views.js").read_text(encoding="utf-8")
    assert "function labelTables(" in views and "cell.dataset.label = heads[i]" in views
    assert 'el("button", "back", "‹ Menu")' in views and "openMenu();" in views
    assert 'id="settings-back"' in (STATIC / "index.html").read_text(encoding="utf-8")


def test_a_question_on_a_phone_puts_its_safe_answer_last_nearest_the_thumb():
    rules = _phone_rules()
    assert ".sheet .buttons { flex-direction: column; align-items: stretch; }" in rules
    assert ".sheet .buttons .safe { order: 99; }" in rules
    assert 'safe.classList.add("safe")' in (STATIC / "app.js").read_text(encoding="utf-8")


def test_the_model_picker_is_in_the_phones_menu():
    menu = (STATIC / "menu.js").read_text(encoding="utf-8")
    assert 'picker.id = "menu-model"' in menu and "setModel(picker.value, true)" in menu
    assert "loadModels().then(fill)" in menu


def test_a_phone_draws_a_lighter_sky_decided_as_the_page_loads():
    sky = (STATIC / "spiral.js").read_text(encoding="utf-8")
    assert "const LIGHT =" in sky and "LIGHT_FRAME_MS = 1000 / 20" in sky
    assert "FRAME_MS = 1000 / 30" in sky  # the laptop's sky is unchanged
    assert "points(LIGHT ? COUNTS_LIGHT : COUNTS)" in sky


# ------------------------------------------------------------------ the orb (2026-10-19)
# Decision 15, the owner's pick: the galaxy glass with the four dots (static/orb.js).
# Since 2026-11-22 (the owner: "as Claude's or ChatGPT's box works") the box's button is the voice
# button, five bars that move with the voice, and the orb shows only above the box, larger.
def test_the_voice_button_has_five_bars_and_the_orb_grows_above_the_box_while_talking():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "&#127908;" not in page and "\U0001f3a4" not in page  # the microphone character
    button = _between(page, 'id="mic"', "</button>")
    assert 'aria-label="Voice"' in button and 'aria-pressed="false" hidden>' in button
    assert button.count("<i></i>") == 5 and 'class="bars" aria-hidden="true"' in button
    assert '<div class="orb-big" id="orb-big" hidden aria-hidden="true"></div>' in page
    loader = (STATIC / "load.js").read_text(encoding="utf-8")  # the page's parts, in order
    parts = re.findall(r'"(\w+)"', _between(loader, "const PAGE_PARTS = [", "];"))
    assert parts[-3:] == ["talk", "orb", "inpanel"]  # the side panel's part runs last
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "if (window.vesperOrb) window.vesperOrb.seen(event);" in _between(
        app, "function dispatch(event)", "\n}")  # fmt: skip
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    assert "makeOrb(host, 38)" not in orb and 'makeOrb($("orb-big"), 96)' in orb
    assert '$("mic").style.setProperty("--lv"' in orb  # the bars follow the microphone's level
    assert '$("orb-big").hidden = now !== "listening" && now !== "speaking";' in orb


def test_the_orb_has_every_state_of_decision_15_and_reads_them_from_the_page():
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    looks = _between(orb, "const ORB_LOOK = {", "\n};")
    for state in ("ready", "standby", "loading", "listening", "working", "speaking", "question",
                  "failed"):  # fmt: skip
        assert f"\n  {state}: {{" in looks, state
    now = _between(orb, "function orbNow()", "\n}")
    assert now.index('"question"') < now.index('"speaking"') < now.index('"listening"')
    assert 'event.type === "voice_level"' in orb and 'event.type === "speaking"' in orb


def test_the_orb_draws_only_while_it_moves_and_never_faster_than_the_sky():
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    assert "const ORB_FRAME_MS = 1000 / 30;" in orb and "ORB_LIGHT_FRAME_MS = 1000 / 20;" in orb
    assert "ORB_AWAY_MS = 1000 / 15;" in orb
    frame = _between(orb, "function orbFrame(now)", "\n}")
    assert "if (!moving.length || document.hidden) return;" in frame  # still: the loop stops
    assert 'matchMedia("(prefers-reduced-motion: reduce)")' in orb
    assert "!ORB_REDUCED && !ORB_LOOK[o.state].still" in orb  # reduced motion: colour only
    assert 'document.addEventListener("visibilitychange", orbWake);' in orb
    # Drawn once per size, then reused: the galaxy and the glass's inside.
    assert "ORB_TEX.has(key)" in _between(orb, "function orbGalaxy(px)", "\n}")
    assert "ORB_TEX.has(key)" in _between(orb, "function orbShell(px, detail)", "\n}")


# ------------------------------------------------------------------ files for a request
@pytest.fixture
def attaching():
    """A served page whose request path records what it was given (no session, no model)."""
    hub, keys, ran = EventHub(), Keys(), []
    done = threading.Event()

    def run(session, text, **options):
        ran.append((text, options))
        done.set()
        return SimpleNamespace(
            trace_id="feedfacefeedface", status="answered", reply="ok",
            route=SimpleNamespace(reason="a rule"), resolution=None,
        )  # fmt: skip

    app = App(hub=hub, keys=keys, runner=Inline(SimpleNamespace(vault=None)), cwd=Path.cwd(),
              run=run)  # fmt: skip
    server = PageServer(app).start()
    try:
        yield app, server, ran, done
    finally:
        server.stop()


def _post_file(server, token, name, data, batch=""):
    from urllib.parse import urlencode

    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    query = urlencode({"name": name, **({"batch": batch} if batch else {})})
    sent = {"Host": f"127.0.0.1:{server.port}", "Content-Type": "application/octet-stream"}
    if token:
        sent[access.TOKEN_HEADER] = token
    conn.request("POST", f"/api/attach?{query}", body=data, headers=sent)
    reply = conn.getresponse()
    body = json.loads(reply.read() or b"{}")
    conn.close()
    return reply.status, body


def test_a_file_dropped_on_the_page_is_named_in_the_request_and_read_where_it_was_kept(attaching):
    from vesper.memory import uploads

    app, server, ran, done = attaching
    token = app.keys.token
    status, first = _post_file(server, token, "C:/Users/someone/sales.csv", b"region,amount\n")
    assert status == 200 and first["name"] == "sales.csv" and first["kind"] == "data"
    status, second = _post_file(server, token, "notes.md", b"# hi", batch=first["batch"])
    assert status == 200 and second["batch"] == first["batch"]
    events = app.hub.subscribe()
    attached = {"batch": first["batch"], "names": ["sales.csv"]}
    reply, body = _call(server, "POST", "/api/request",
                        {"text": "what columns does this have", "attached": attached},
                        token=token)  # fmt: skip
    assert reply.status == 202 and done.wait(5)
    text, options = ran[0]
    assert text == "what columns does sales.csv have"  # named where the words pointed
    assert options["cwd"] == uploads.batch_dir(first["batch"])  # and read from where it is kept
    shown = next(e for e in iter(lambda: events.get(timeout=5), None) if e["type"] == "request")
    assert shown["attached"] == ["sales.csv"] and "cwd" not in shown["options"]
    # The batch names the request that used it (for forget and purge), once the request ends.
    links = uploads.batch_dir(first["batch"]) / uploads.LINKS
    deadline = time.time() + 5
    while time.time() < deadline and not links.exists():
        time.sleep(0.05)
    assert json.loads(links.read_text("utf-8")) == {"requests": ["feedfacefeedface"]}


def test_files_alone_are_a_request_and_what_was_not_handed_is_refused(attaching):
    app, server, ran, done = attaching
    token = app.keys.token
    _, kept = _post_file(server, token, "report.pdf", b"%PDF-1.7 x")
    batch = kept["batch"]
    for attached, why in [
        ({"batch": batch, "names": ["other.pdf"]}, "not a file this page was handed"),
        ({"batch": "../../data", "names": ["report.pdf"]}, "not a batch"),
        ({"batch": batch, "names": "report.pdf"}, "a batch and its names"),
        ({"batch": batch, "names": [f"f{i}.md" for i in range(11)]}, "at most 10 files"),
    ]:
        reply, body = _call(server, "POST", "/api/request", {"text": "summarize it",
                            "attached": attached}, token=token)  # fmt: skip
        assert reply.status == 400 and why in json.loads(body)["error"]
    assert ran == []
    reply, _ = _call(server, "POST", "/api/request",
                     {"text": "", "attached": {"batch": batch, "names": ["report.pdf"]}},
                     token=token)  # fmt: skip
    assert reply.status == 202 and done.wait(5) and ran[0][0] == "report.pdf"


def test_a_file_needs_the_pages_token_and_a_kind_vesper_reads(attaching, monkeypatch):
    from vesper.memory import uploads

    app, server, _, _ = attaching
    assert _post_file(server, None, "report.pdf", b"%PDF-1.7 x")[0] == 401
    status, body = _post_file(server, app.keys.token, "setup.exe", b"MZ" + bytes(8))
    assert status == 400 and "Windows program" in body["error"]
    status, body = _post_file(server, app.keys.token, "report.pdf", b"not a pdf")
    assert status == 400 and "not a PDF by its bytes" in body["error"]
    trashed: list[str] = []
    monkeypatch.setattr(uploads, "_trash", trashed.append)  # never the real Recycle Bin
    _, kept = _post_file(server, app.keys.token, "notes.md", b"# hi")
    reply, _ = _call(server, "POST", "/api/attach/remove",
                     {"batch": kept["batch"], "name": "notes.md"},
                     token=app.keys.token)  # fmt: skip
    assert reply.status == 200 and trashed == [str(uploads.batch_dir(kept["batch"]) / "notes.md")]


def test_the_page_offers_files_by_button_drop_and_paste():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'id="attach-button"' in page and 'id="attach-input"' in page and 'id="attached"' in page
    assert 'document.addEventListener("drop"' in script
    assert "event.clipboardData.files" in script
    # bytes go only to this page's own server, with the page's token
    assert "fetch(`/api/attach?${query}`" in script and '"X-Vesper-Token": state.token' in script


# ------------------------------------------------------------------ the Voices view (2026-11-21)
def test_a_voice_sample_comes_back_as_a_wav_and_choosing_one_is_saved(served, monkeypatch):
    """GET /api/voices, POST /api/voices/sample (a WAV, not JSON) and POST /api/voices/use, each
    behind the page's token. The engines are stand-ins: no sound, no model, nothing fetched."""
    import numpy as np

    from vesper.core import voices, voiceshelf

    class Engine:
        rate, pause_s = 16000, 0.1

        def synthesize(self, text):
            return np.zeros(800, dtype=np.float32)

    monkeypatch.setattr(voiceshelf, "installed_windows", lambda now=None: ["ravi", "hazel"])
    monkeypatch.setattr(voices, "problems", lambda voice, deep=True: [])
    monkeypatch.setattr(voices, "engine", lambda voice: Engine())
    voiceshelf._samples.clear()
    app, server = served
    token = app.keys.token
    assert _call(server, "POST", "/api/voices/sample", {"voice": "windows:ravi"})[0].status == 401
    reply, body = _call(server, "GET", "/api/voices", token=token)
    assert reply.status == 200 and len(json.loads(body)["voices"]) == 12
    reply, body = _call(
        server, "POST", "/api/voices/sample", {"voice": "windows:ravi"}, token=token
    )
    assert reply.status == 200 and reply.getheader("Content-Type") == "audio/wav"
    assert body[:4] == b"RIFF" and body[8:12] == b"WAVE" and reply.getheader("X-Voice-Parts") == "2"
    reply, body = _call(server, "POST", "/api/voices/sample", {"voice": "windows:ravi", "part": 1},
                        token=token)  # fmt: skip
    assert reply.status == 200 and body[:4] == b"RIFF"
    asked = {"voice": "windows:ravi", "part": "1"}
    reply, body = _call(server, "POST", "/api/voices/sample", asked, token=token)
    assert reply.status == 400
    asked = {"voice": "windows:ravi", "text": "నమస్కారం"}
    reply, body = _call(server, "POST", "/api/voices/sample", asked, token=token)
    assert reply.status == 400 and "reads English" in json.loads(body)["error"]
    reply, body = _call(server, "POST", "/api/voices/use", {"voice": "windows:hazel"}, token=token)
    assert reply.status == 200 and json.loads(body)["voice"] == "windows:hazel"
    assert voices.chosen() == "windows:hazel" and app.voice.speaker._stale  # noqa: SLF001
    reply, body = _call(server, "POST", "/api/voices/use", {"voice": "https://x"}, token=token)
    assert reply.status == 400


def test_a_refused_posts_body_is_read_before_the_connection_closes(attaching):
    """Found by the full suite (2026-11-28): a post refused on its headers was answered and closed
    before its body arrived (http.client sends the two apart; under load the server answered in
    between), the late body met a closed socket, Windows reset the connection and the reset
    discarded the 401 not yet read (25 of 300 refused posts under load). Fails if the server
    closes without waiting for the body: here the body is sent only after the server has had
    time to answer and close, and the 401 is read only after any reset would have arrived."""
    import socket
    import time

    _, server, _, _ = attaching
    body = b"%PDF-1.7 x"
    with socket.create_connection(("127.0.0.1", server.port), timeout=10) as raw:
        crlf = b"\r\n"
        raw.sendall(
            b"POST /api/attach?name=report.pdf HTTP/1.1" + crlf
            + f"Host: 127.0.0.1:{server.port}".encode() + crlf
            + b"Content-Type: application/octet-stream" + crlf
            + f"Content-Length: {len(body)}".encode() + crlf + crlf
        )  # fmt: skip
        time.sleep(0.5)  # the headers alone: time for the server to answer (and, unfixed, close)
        raw.sendall(body)
        time.sleep(0.5)  # a reset, if the late body met a closed socket, has landed by now
        answer = b""
        while True:
            piece = raw.recv(4096)
            if not piece:
                break
            answer += piece
    assert answer.split(crlf, 1)[0].endswith(b"401 Unauthorized")
