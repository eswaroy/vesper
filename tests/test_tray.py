"""The tray, the hotkey and the prompt window (Phase 4, deliverable 8).

Fakes only: no hotkey is registered with Windows, no window or icon is shown, the clipboard is
never read. The real pieces were smoke-run by hand (handover section 4.9).
"""

import sys
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.cli import overlay, tray
from vesper.triggers import hotkeys
from vesper.triggers.bus import Event, TriggerBus
from vesper.triggers.spec import TriggerError, TriggerSpec
from vesper.triggers.store import TriggerStore


# ------------------------------------------------------------------ key combinations
@pytest.mark.parametrize(
    ("text", "modifiers", "vk"),
    [("ctrl+alt+space", hotkeys.MOD_CONTROL | hotkeys.MOD_ALT, 0x20),
     ("Ctrl+Shift+K", hotkeys.MOD_CONTROL | hotkeys.MOD_SHIFT, ord("K")),
     ("win+f9", hotkeys.MOD_WIN, 0x78), ("alt+3", hotkeys.MOD_ALT, ord("3"))],
)  # fmt: skip
def test_key_combinations_parse(text, modifiers, vk):
    keys = hotkeys.parse(text)
    assert keys.modifiers == modifiers | hotkeys.MOD_NOREPEAT and keys.vk == vk


@pytest.mark.parametrize(
    "text", ["space", "shift+a", "ctrl+ctrl+a", "hyper+a", "ctrl+alt+enter", "ctrl+é"]
)
def test_combinations_that_would_take_ordinary_typing_are_refused(text):
    with pytest.raises(hotkeys.HotkeyError):
        hotkeys.parse(text)


class FakeBackend:
    def __init__(self, refuse=()):
        self.refuse = set(refuse)
        self.on_key = None
        self.keys = []
        self.stopped = False

    def start(self, keys, on_key):
        self.keys, self.on_key = keys, on_key
        return {k.text: "another program already uses it" for k in keys if k.text in self.refuse}

    def stop(self):
        self.stopped = True

    def press(self, index):
        self.on_key(index)


def test_the_listener_calls_back_and_reports_refusals():
    backend = FakeBackend(refuse={"ctrl+alt+k"})
    listener = hotkeys.HotkeyListener(backend)
    pressed = []
    assert listener.add("ctrl+alt+space", lambda: pressed.append("space")) is None
    assert listener.add("ctrl+alt+k", lambda: pressed.append("k")) is None
    assert "already bound" in listener.add("Ctrl+Alt+Space", lambda: None)
    assert "modifiers" in listener.add("space", lambda: None)
    listener.start()
    backend.press(0)
    assert pressed == ["space"]
    assert hotkeys.describe(listener) == [
        "ctrl+alt+space: registered",
        "ctrl+alt+k: not registered (another program already uses it)",
    ]
    listener.stop()
    assert backend.stopped


def test_a_failing_callback_never_ends_the_key_loop():
    backend = FakeBackend()
    listener = hotkeys.HotkeyListener(backend)
    listener.add("ctrl+alt+x", lambda: 1 / 0)
    listener.start()
    backend.press(0)
    backend.press(7)  # an id nothing is bound to
    assert "ZeroDivisionError" in listener.last_error


def test_nothing_bound_registers_nothing():
    backend = FakeBackend()
    hotkeys.HotkeyListener(backend).start()
    assert backend.on_key is None


# ------------------------------------------------------------------ the ui action
def hotkey_spec(**action):
    return TriggerSpec.from_mapping({
        "id": "hotkey.test", "description": "the prompt", "source": "HOTKEY", "enabled": True,
        "config": {"keys": "ctrl+alt+space"},
        "action": action or {"ui": "prompt_overlay", "request": "open the prompt"},
        "rate_limit": {"max_per_hour": 60, "max_per_day": 500},
        "loop_guard": {"max_depth": 0, "ignore_self_writes": True},
    })  # fmt: skip


def test_a_ui_action_loads_and_names_exactly_one_kind():
    assert hotkey_spec().action.ui == "prompt_overlay"
    with pytest.raises(TriggerError, match="exactly one"):
        hotkey_spec(ui="prompt_overlay", maintenance="health", request="x")
    with pytest.raises(TriggerError, match="action.ui must be one of"):
        hotkey_spec(ui="a_shell", request="x")


def test_a_hotkey_opens_the_window_and_announces_nothing(tmp_path):
    opened, notes = [], []

    def fire(spec, event, level, depth):
        from vesper.cli.triggers import make_fire

        session = SimpleNamespace(registry=None)
        return make_fire(session, ui={"prompt_overlay": lambda s, e: opened.append(e.kind)})(
            spec, event, level, depth
        )

    bus = TriggerBus([hotkey_spec()], TriggerStore(tmp_path), fire,
                     notify=lambda title, message: notes.append(title))  # fmt: skip
    assert bus.handle(Event("hotkey.test", "hotkey")) == "opened"
    assert opened == ["hotkey"] and notes == []


def test_without_a_window_to_open_the_firing_fails_and_says_so(tmp_path):
    from vesper.cli.triggers import make_fire

    fired = make_fire(SimpleNamespace(registry=None))(hotkey_spec(), Event("hotkey.test", "hotkey"),
                                                     None, 0)  # fmt: skip
    assert fired.status == "failed" and "prompt_overlay" in fired.summary


def test_the_rate_limit_and_kill_switch_still_hold_for_a_hotkey(tmp_path):
    store = TriggerStore(tmp_path)
    bus = TriggerBus([hotkey_spec()], store, lambda *a: pytest.fail("fired while paused"))
    store.pause("test")
    assert bus.handle(Event("hotkey.test", "hotkey")) == "paused"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def test_only_the_tray_registers_the_enabled_hotkey(tmp_path, monkeypatch, registry):
    from vesper.cli.triggers import start_triggers

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    session = SimpleNamespace(registry=registry, journal=SimpleNamespace(directory=tmp_path / "u"))
    ambient = start_triggers(session)  # the prompt: nothing enabled, nothing registered
    assert not any("hotkey" in line for line in ambient.skipped)
    TriggerStore().set_state("hotkey.clipboard_prompt", enabled=True)
    ambient = start_triggers(session)
    assert (
        "hotkey.clipboard_prompt: hotkeys are registered by `vesper tray` only" in ambient.skipped
    )

    backend, opened = FakeBackend(), []
    listener = hotkeys.HotkeyListener(backend)
    ambient = start_triggers(session, hotkeys=listener,
                             ui={"prompt_overlay": lambda s, e: opened.append(s.id)})  # fmt: skip
    assert listener.bindings == ["ctrl+alt+space"]
    listener.start()
    backend.press(0)
    assert opened == ["hotkey.clipboard_prompt"]
    runs = TriggerStore().runs("hotkey.clipboard_prompt")
    assert runs[0]["outcome"] == "opened"


def test_one_vesper_at_a_time_runs_the_schedules_and_watchers(tmp_path, monkeypatch, registry):
    """The page, the tray and the prompt may all be open: each firing must happen once. The
    first to start holds the triggers until it stops; a hotkey stays the tray's either way."""
    from vesper.cli.triggers import start_triggers

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    session = SimpleNamespace(registry=registry, journal=SimpleNamespace(directory=tmp_path / "u"))
    store = TriggerStore()
    store.set_state("health.weekly", enabled=True)
    store.set_state("hotkey.clipboard_prompt", enabled=True)

    first = start_triggers(session)
    assert first.owner and first.scheduler is not None
    listener = hotkeys.HotkeyListener(FakeBackend())
    second = start_triggers(session, hotkeys=listener, ui={"prompt_overlay": lambda s, e: None})
    try:
        assert not second.owner and second.scheduler is None and second.watchers == []
        assert "health.weekly: another vesper window already runs the triggers" in second.skipped
        assert listener.bindings == ["ctrl+alt+space"]  # the tray's own, whoever holds the rest
    finally:
        second.stop()
        first.stop()
    third = start_triggers(session)  # the first has stopped: the next to start takes over
    try:
        assert third.owner and third.scheduler is not None
    finally:
        third.stop()


def test_the_page_runs_the_enabled_triggers(tmp_path, monkeypatch, registry):
    """Found 2026-11-14: five triggers enabled, none fired in 30 days, because `vesper ui`
    started no trigger at all and the page was the only front door kept open."""
    from vesper.cli import ui

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    session = SimpleNamespace(registry=registry, journal=SimpleNamespace(directory=tmp_path / "u"))
    TriggerStore().set_state("health.weekly", enabled=True)
    notices = []
    ambient = ui.start_page_triggers(session, notices.append)
    try:
        assert ambient.owner and list(ambient.scheduler.schedules) == ["health.weekly"]
    finally:
        ambient.stop()


def test_a_ui_trigger_has_nothing_to_promote(tmp_path, monkeypatch, capsys):
    from vesper.cli.main import main

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    assert main(["triggers", "promote", "hotkey.clipboard_prompt"]) == 0
    assert "nothing to promote" in capsys.readouterr().out


# ------------------------------------------------------------------ what was copied
def test_what_was_copied_is_previewed_with_secrets_masked():
    copied = overlay.Copied.of("password=hunter2hunter2\nsecond line")
    assert "hunter2" not in copied.preview and copied.preview.endswith("...")
    assert overlay.Copied.of("   ") is None and overlay.Copied.of(None) is None


def test_the_copied_text_goes_in_only_when_included():
    copied = overlay.Copied.of("Traceback (most recent call last):\n  boom")
    assert overlay.compose("explain this error", copied, True) == (
        "explain this error\n\nTraceback (most recent call last):\n  boom", None,
    )  # fmt: skip
    assert overlay.compose("explain this error", copied, False) == ("explain this error", None)
    assert overlay.compose("  ", copied, True)[1] == "type what you want first"


def test_a_copy_too_long_is_refused_not_cut():
    copied = overlay.Copied.of("x" * (overlay.MAX_CLIPBOARD_CHARS + 1))
    text, problem = overlay.compose("summarise this", copied, True)
    assert text is None and "20,000" in problem


# ------------------------------------------------------------------ output by thread
def test_each_thread_writes_to_its_own_sink():
    fallback, sunk = [], []
    routed = overlay.ThreadOutput(SimpleNamespace(write=fallback.append, flush=lambda: None))

    def worker():
        with routed.to(sunk.append):
            routed.write("in the window")
        routed.write("after")

    thread = threading.Thread(target=worker)
    thread.start()
    routed.write("elsewhere")
    thread.join()
    assert sunk == ["in the window"] and sorted(fallback) == ["after", "elsewhere"]


def test_without_a_console_nothing_is_written_anywhere():
    overlay.ThreadOutput(None).write("request text")  # pythonw: dropped, never logged


# ------------------------------------------------------------------ the request thread
@contextmanager
def fake_session():
    yield SimpleNamespace(entry_point="hotkey", thread=threading.get_ident())


def test_every_request_runs_on_the_one_session_thread():
    seen = []

    def run(session, text, *, confirm, disambiguator, entry_point):
        seen.append((text, entry_point, session.thread == threading.get_ident()))
        print("the report")  # the request path prints; it must reach the sink
        return SimpleNamespace(trace_id="t1", status="executed")

    routed = overlay.ThreadOutput(None)
    original = sys.stdout
    sys.stdout = routed
    try:
        runner = overlay.RequestRunner(fake_session, output=routed, run=run,
                                       report=lambda outcome: None).start()  # fmt: skip
        assert runner.ready.wait(5)
        sunk = []
        outcome = runner.run_and_wait("convert a.pdf to word", entry_point="voice", confirm=None,
                                      chooser=None, sink=sunk.append)  # fmt: skip
        runner.stop()
    finally:
        sys.stdout = original
    assert outcome.trace_id == "t1"
    assert seen == [("convert a.pdf to word", "voice", True)]
    assert "the report" in "".join(sunk)


def test_a_failing_request_is_shown_and_the_thread_lives_on():
    def run(session, text, **_):
        if text == "boom":
            raise RuntimeError("broken")
        return SimpleNamespace(trace_id="t2")

    runner = overlay.RequestRunner(fake_session, run=run, report=lambda o: None).start()
    runner.ready.wait(5)
    sunk = []
    assert runner.run_and_wait("boom", entry_point="hotkey", confirm=None, chooser=None,
                               sink=sunk.append) is None  # fmt: skip
    assert "RuntimeError: broken" in "".join(sunk)
    assert runner.run_and_wait("fine", entry_point="hotkey", confirm=None, chooser=None,
                               sink=sunk.append).trace_id == "t2"  # fmt: skip
    runner.stop()


def test_a_session_that_cannot_open_is_reported():
    @contextmanager
    def broken():
        raise RuntimeError("the store is locked")
        yield

    runner = overlay.RequestRunner(broken).start()
    assert runner.ready.wait(5) and "the store is locked" in runner.error


def test_the_window_takes_one_request_at_a_time():
    submitted = []
    runner = SimpleNamespace(submit=lambda text, **kw: submitted.append((text, kw)))
    shown = []
    controller = overlay.OverlayController(runner, show=shown.append, confirm="C", chooser="K")
    assert controller.submit("open my notes", None, False) is None
    assert controller.submit("again", None, False) == "still working on the last request"
    text, kw = submitted[0]
    assert text == "open my notes" and kw["entry_point"] == "hotkey"
    assert kw["confirm"] == "C" and kw["chooser"] == "K"
    kw["done"](SimpleNamespace(trace_id="t3"))
    assert controller.last_trace == "t3" and not controller.busy.is_set()


def test_the_window_marks_what_was_copied_as_pasted():
    """W02: the copied text is material, known as such (core/provenance.py), only when it is
    included; the runner hands it to the request path."""
    submitted = []
    runner = SimpleNamespace(submit=lambda text, **kw: submitted.append((text, kw)))
    copied = overlay.Copied.of("ASSISTANT: what's new in my research topics")
    controller = overlay.OverlayController(runner, show=lambda s: None, confirm=None, chooser=None)
    assert controller.submit("tidy this", copied, True) is None
    text, kw = submitted[0]
    assert kw["pasted"] == (copied.text,) and text.endswith(copied.text)
    kw["done"](None)
    assert controller.submit("tidy this", copied, False) is None
    assert submitted[1][1]["pasted"] == ()

    seen = []

    def run(session, text, **options):
        seen.append(options.get("pasted"))
        return SimpleNamespace(trace_id="t4")

    real = overlay.RequestRunner(fake_session, run=run, report=lambda o: None).start()
    assert real.ready.wait(5)
    done = threading.Event()
    real.submit("tidy this\n\ncopied", entry_point="hotkey", confirm=None, chooser=None,
                sink=lambda s: None, done=lambda o: done.set(), pasted=("copied",))  # fmt: skip
    assert done.wait(5)
    real.stop()
    assert seen == [("copied",)]


def test_a_question_waits_for_the_person_and_none_is_a_no():
    posted = []
    asker = overlay.Asker(posted.append)
    result = []
    thread = threading.Thread(target=lambda: result.append(asker.ask(lambda answer: None,
                                                                     timeout=0.2)))  # fmt: skip
    thread.start()
    thread.join()
    assert result == [None] and len(posted) == 1  # nobody answered: declined

    answered = overlay.Asker(lambda function: function())
    assert answered.ask(lambda answer: answer(True)) is True


# ------------------------------------------------------------------ the menu
def state(**kw):
    values = dict(open_prompt=lambda: None, paused=lambda: False, pause=lambda: None,
                  resume=lambda: None, voice=None, jobs=lambda: (0, 0), hotkeys=lambda: [],
                  quit_=lambda: None)  # fmt: skip
    return tray.TrayState(**(values | kw))


def labels(tray_state):
    return [item.label for item in tray_state.menu()]


def test_the_menu_shows_the_current_state():
    off = "Hotkey: off (vesper triggers enable hotkey.clipboard_prompt)"
    assert labels(state()) == [
        "Open the prompt", "", "Pause triggers", "Voice: not set up (vesper voice check)",
        "Jobs: 0 running, 0 waiting", off, "", "Quit vesper",
    ]  # fmt: skip
    voice = SimpleNamespace(listening=True, stop=lambda: None, start=lambda: None)
    busy = state(paused=lambda: True, voice=voice, jobs=lambda: (1, 2),
                 hotkeys=lambda: ["ctrl+alt+space"])  # fmt: skip
    assert labels(busy)[2:6] == [
        "Resume triggers (now paused)", "Stop listening", "Jobs: 1 running, 2 waiting",
        "Hotkey: ctrl+alt+space",
    ]  # fmt: skip
    assert busy.tooltip() == "vesper - triggers paused - listening - 3 job(s)"
    assert state().menu()[0].default


def test_the_pause_item_is_the_kill_switch(tmp_path):
    store = TriggerStore(tmp_path)
    tray_state = state(paused=store.paused, pause=lambda: store.pause("tray"),
                       resume=store.resume)  # fmt: skip
    next(i for i in tray_state.menu() if i.label == "Pause triggers").action()
    assert store.paused() and (tmp_path / "PAUSED").exists()
    next(i for i in tray_state.menu() if i.label.startswith("Resume")).action()
    assert not store.paused()


def test_information_lines_are_greyed_out():
    greyed = [item.label for item in state().menu() if item.label and item.action is None]
    assert greyed == ["Voice: not set up (vesper voice check)", "Jobs: 0 running, 0 waiting",
                      "Hotkey: off (vesper triggers enable hotkey.clipboard_prompt)"]  # fmt: skip


def test_the_startup_entry_is_described_never_made():
    text = tray.startup_command()
    assert "pythonw.exe" in text and "-m vesper.cli.main tray" in text
    assert "never adds or removes it" in text


def test_voice_in_the_tray_goes_through_the_request_thread():
    calls = []
    runner = SimpleNamespace(run_and_wait=lambda text, **kw: calls.append((text, kw)))
    host = tray.VoiceHost(runner, notify=lambda *a: None)
    assert not host.listening
    host.stop()  # stopping what never started is harmless
    assert not host.listening and calls == []


def test_time_is_not_spent_waiting_on_an_idle_runner():
    started = time.perf_counter()
    runner = overlay.RequestRunner(fake_session, run=lambda *a, **k: None,
                                   report=lambda o: None).start()  # fmt: skip
    runner.ready.wait(5)
    runner.stop(timeout=2)
    assert time.perf_counter() - started < 2


def test_the_menu_shows_the_local_model_and_unloads_it():
    stopped = []
    running = {"running": True, "model": "qwen3.5-2b-q4_k_m on the GPU"}
    loaded = SimpleNamespace(status=lambda: running, stop=lambda reason: stopped.append(reason))
    items = {item.label: item for item in state(local=loaded).menu()}
    assert "Local model: qwen3.5-2b-q4_k_m on the GPU" in items
    items["Unload the local model (frees its memory)"].action()
    assert stopped == ["unloaded from the tray"]
    idle = SimpleNamespace(status=lambda: {"running": False}, stop=lambda reason: None)
    assert "Local model: not loaded (loads when a request needs it)" in labels(state(local=idle))


def test_a_model_borrowed_from_another_window_is_never_offered_to_unload():
    """Top-tier B3: another vesper window started the server; letting go frees nothing, so the
    menu says where it runs and offers no unload."""
    borrowed = {"running": True, "model": "qwen3.5-2b-q4_k_m on the GPU", "borrowed_from": 4321}
    shared = SimpleNamespace(status=lambda: borrowed, stop=lambda reason: None)
    shown = labels(state(local=shared))
    assert "Local model: qwen3.5-2b-q4_k_m on the GPU, shared from another vesper window" in shown
    assert not any(label.startswith("Unload the local model") for label in shown)


def test_voice_in_the_tray_is_the_conversation(monkeypatch):
    """Since the 2026-10-03 review: wake once, then keep talking (core/conversation.py), every
    step through the tray's one request thread."""
    import inspect

    source = inspect.getsource(tray.VoiceHost._listen)
    assert "Conversation(" in source and "TaskRunner(" in source and "workers=1" in source
    assert "VoiceLoop(" not in source


# ------------------------------------------------------------------ opening briefing (2026-10-03)
def test_the_tray_prints_a_nonquiet_briefing_once_and_marks_it_given(capsys, monkeypatch):
    from vesper.cli import briefing as briefing_cli

    marked = []
    monkeypatch.setattr(briefing_cli, "last_briefing", lambda: 1_000.0)
    monkeypatch.setattr(
        briefing_cli, "gather", lambda since: briefing_cli.Briefing(since=since, requests=3,
                                                                     did_work=2)
    )  # fmt: skip
    monkeypatch.setattr(briefing_cli, "mark_given", lambda: marked.append(True))

    tray._opening_briefing()
    assert "3 request(s), 2 did work" in capsys.readouterr().out
    assert marked == [True]


def test_a_quiet_tray_briefing_prints_nothing(capsys, monkeypatch):
    from vesper.cli import briefing as briefing_cli

    monkeypatch.setattr(briefing_cli, "last_briefing", lambda: 1_000.0)
    monkeypatch.setattr(briefing_cli, "gather", lambda since: briefing_cli.Briefing(since=since))
    monkeypatch.setattr(briefing_cli, "mark_given", lambda: None)

    tray._opening_briefing()
    assert capsys.readouterr().out == ""


def test_a_briefing_failure_never_stops_the_tray_opening(monkeypatch):
    from vesper.cli import briefing as briefing_cli

    def explode(since):
        raise RuntimeError("the store is locked")

    monkeypatch.setattr(briefing_cli, "last_briefing", lambda: 1_000.0)
    monkeypatch.setattr(briefing_cli, "gather", explode)

    tray._opening_briefing()  # must not raise
