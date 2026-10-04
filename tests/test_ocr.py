"""OCR as the screen route's fallback (Phase 5, deliverable 13): core/ocr.py, the Windows engine
(capabilities/actions/ocr.py), core/screen.py's reply-only rule and the request path.

Off by default; the setting is a temporary file (conftest). No real window is captured, no
PowerShell runs (subprocess is replaced), and providers are mocked: nothing leaves.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok
from test_desktop_ui import EXCEL, FakeDesktop
from test_interpreter import nothing, replies, request
from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import desktop
from vesper.capabilities.actions import ocr as windows_ocr
from vesper.capabilities.actions.desktop import Control
from vesper.capabilities.registry import Registry
from vesper.cli.main import main
from vesper.core import ocr, screen
from vesper.core.resolver import Resolver
from vesper.memory.traces import TraceStore, TraceWriter

LINES = ["Welcome to Paint.NET", "Open an image to begin"]


class ImageOnlyDesktop(FakeDesktop):
    """A window with no named control (a canvas, a game, a remote session) that can be captured."""

    def __init__(self):
        super().__init__(controls={EXCEL.handle: [Control("", "Pane")]})
        self.captured = []

    def capture(self, window):
        self.captured.append(window.handle)
        return b"\x89PNG fake"


@pytest.fixture
def image_only(monkeypatch):
    fake = ImageOnlyDesktop()
    monkeypatch.setattr(desktop, "backend", fake)
    monkeypatch.setattr(windows_ocr, "read_lines", lambda png: list(LINES))
    return fake


# ------------------------------------------------------------------ the setting
def test_off_by_default_and_reads_nothing_while_off(image_only):
    assert ocr.enabled() is None and ocr.status() == {}
    assert ocr.read_image(b"png") == [] and ocr.read_window(image_only, EXCEL) == []
    assert image_only.captured == []  # not even captured


def test_enable_records_the_engine_and_when_and_disable_turns_it_off():
    ocr.enable("windows")
    assert ocr.enabled() == "windows" and ocr.status()["enabled_at"] > 0
    assert ocr.disable() is True and ocr.enabled() is None and ocr.disable() is False


def test_an_unknown_engine_is_refused_and_an_unknown_setting_is_off():
    with pytest.raises(ValueError, match="windows"):
        ocr.enable("tesseract")
    ocr.settings_path().write_text(json.dumps({"engine": "granite"}), encoding="utf-8")
    assert ocr.enabled() is None
    ocr.settings_path().write_text("not json", encoding="utf-8")
    assert ocr.enabled() is None


def test_a_failing_engine_leaves_the_screen_unread(image_only, monkeypatch):
    ocr.enable("windows")

    def broken(png):
        raise windows_ocr.OcrError("Windows OCR failed (exit 1)")

    monkeypatch.setattr(windows_ocr, "read_lines", broken)
    assert ocr.read_window(image_only, EXCEL) == []


def test_at_most_a_window_of_lines(monkeypatch):
    ocr.enable("windows")
    monkeypatch.setattr(windows_ocr, "read_lines", lambda png: [f"line {n}" for n in range(500)])
    assert len(ocr.read_image(b"png")) == ocr.MAX_LINES


# ------------------------------------------------------------------ the Windows engine
def test_the_engine_passes_the_image_by_environment_and_returns_only_lines(monkeypatch, tmp_path):
    from vesper.core import binaries, paths

    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(binaries, "resolve_binary", lambda name: tmp_path / f"{name}.exe")
    seen = {}

    def run(argv, **kwargs):
        image = kwargs["env"]["VESPER_OCR_IMAGE"]
        seen.update(argv=argv, image=image, existed=Path(image).read_bytes())
        return SimpleNamespace(returncode=0, stdout="  File  \n\nEdit\r\nBlank workbook\n")

    monkeypatch.setattr(windows_ocr.subprocess, "run", run)
    assert windows_ocr.read_lines(b"\x89PNG data") == ["File", "Edit", "Blank workbook"]
    assert seen["existed"] == b"\x89PNG data"
    assert seen["argv"][-2:] == ["-EncodedCommand", windows_ocr.ENCODED]  # a fixed script
    assert str(tmp_path) in seen["image"] and not list((tmp_path / "ocr").iterdir())  # removed


def test_the_script_never_prints_where_a_word_is():
    for word in ("BoundingRect", ".X", ".Y", "Words"):
        assert word not in windows_ocr.SCRIPT


def test_a_failed_run_is_an_error_and_the_image_is_still_removed(monkeypatch, tmp_path):
    from vesper.core import binaries, paths

    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(binaries, "resolve_binary", lambda name: tmp_path / f"{name}.exe")
    monkeypatch.setattr(windows_ocr.subprocess, "run",
                        lambda argv, **kw: SimpleNamespace(returncode=1, stdout=""))  # fmt: skip
    with pytest.raises(windows_ocr.OcrError):
        windows_ocr.read_lines(b"png")
    assert not list((tmp_path / "ocr").iterdir())


# ------------------------------------------------------------------ the screen fallback
def test_a_window_with_named_controls_is_never_read_from_its_image(monkeypatch):
    ocr.enable("windows")
    fake = FakeDesktop()
    fake.capture = lambda window: pytest.fail("captured a window whose controls could be read")
    monkeypatch.setattr(desktop, "backend", fake)
    seen = screen.read_screen()
    assert seen.controls and seen.seen_text == () and not seen.read_from_image


def test_with_ocr_on_a_window_without_controls_is_read_from_its_image(image_only):
    ocr.enable("windows")
    seen = screen.read_screen()
    assert seen.controls == () and seen.seen_text == tuple(LINES) and seen.read_from_image
    listing = seen.listing()
    assert "not controls" in listing and "- Welcome to Paint.NET" in listing
    assert "1." not in listing  # nothing is numbered, so nothing can be named to click


def test_with_ocr_off_the_same_window_is_as_before(image_only):
    seen = screen.read_screen()
    assert seen.controls == () and seen.seen_text == () and image_only.captured == []


@pytest.mark.parametrize(
    "steps",
    [[{"click": 1}], [{"type": "Welcome"}], [{"key": "enter"}]],
)
def test_a_plan_from_the_image_may_only_reply(steps):
    seen = screen.Screen(EXCEL, (), tuple(LINES))
    plan, why = screen.parse(json.dumps({"steps": steps}), "Welcome open it", seen)
    assert plan is None and "reply" in why
    plan, why = screen.parse('{"reply": "Paint.NET is open, waiting for an image."}', "what is "
                             "this", seen)  # fmt: skip
    assert plan.reply.startswith("Paint.NET") and plan.steps == ()


# ------------------------------------------------------------------ on the request path
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def test_what_the_image_says_is_described_and_the_trace_counts_its_lines(world, registry,
                                                                        image_only):  # fmt: skip
    ocr.enable("windows")
    said = '{"reply": "Paint.NET is open on its welcome page."}'
    recorder = Recorder({GEMINI_HOST: replies('{"kind": "screen"}', said), GROQ_HOST: ok("{}")})
    outcome = request(world, registry, "can you see the screen", recorder,
                      screen_reader=screen.read_screen)  # fmt: skip
    assert outcome.status == "answered" and outcome.reply.startswith("Paint.NET")
    detail = world.store.get(outcome.trace_id)["decision_detail"]["screen"]
    assert detail == {"app": "excel", "controls": 0, "ocr_lines": 2, "steps": 0, "replied": True}
    sent = json.loads(recorder.requests[-1].content)["messages"][-1]["content"]
    assert "Welcome to Paint.NET" in sent and "not controls" in sent


def test_steps_from_the_image_are_never_carried_out(world, registry, image_only):
    ocr.enable("windows")
    steps = '{"steps": [{"key": "enter"}], "say": "Pressing Enter."}'
    recorder = Recorder({GEMINI_HOST: replies('{"kind": "screen"}', steps), GROQ_HOST: ok(steps)})
    asked = []
    outcome = request(world, registry, "press enter on the welcome page", recorder,
                      confirm=lambda gate: asked.append(gate) or True,
                      screen_reader=screen.read_screen)  # fmt: skip
    assert asked == [] and image_only.done == []  # nothing offered to the gate, nothing pressed
    assert outcome.resolution.capability is None or outcome.resolution.capability.id != "ui.act"
    assert outcome.reply.startswith("I couldn't work out what to do")


# ------------------------------------------------------------------ the command
def test_the_command_reports_turns_on_and_turns_off(capsys):
    assert main(["ocr"]) == 0 and "OCR is off" in capsys.readouterr().out
    assert main(["ocr", "enable", "windows"]) == 0 and ocr.enabled() == "windows"
    assert "nothing is clicked or typed" in capsys.readouterr().out
    assert main(["ocr"]) == 0 and "OCR is on (windows)" in capsys.readouterr().out
    assert main(["ocr", "disable"]) == 0 and ocr.enabled() is None
    assert "OCR is off." in capsys.readouterr().out
