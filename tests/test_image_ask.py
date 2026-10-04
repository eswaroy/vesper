"""image.ask (Phase 5, Revision 5): passive image Q&A. The image goes only to a model that reads
images, only after a yes, its path never leaves, and nothing ever acts on the answer."""

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.models import images
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.governor import IMAGE_TOKENS, estimate_input_tokens
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.provider_config import GEMINI, GROQ, LOCAL
from vesper.core.providers import ProviderError, images_in, message_text, stream_chat
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate


@pytest.fixture
def picture(tmp_path):
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=200, height=80)
    page.insert_text((10, 40), "Hello vesper", fontsize=18)
    path = tmp_path / "picture.png"
    page.get_pixmap(dpi=72).save(str(path))
    return path


def test_only_png_jpeg_and_webp_by_their_bytes(tmp_path, picture):
    assert images.media_type(picture.read_bytes()) == "image/png"
    assert images.media_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert images.media_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    fake = tmp_path / "fake.png"
    fake.write_text("not an image", encoding="utf-8")
    with pytest.raises(ValueError, match="not a PNG"):
        images.load(str(fake))


def test_the_path_never_leaves_only_the_file_name(picture):
    messages = images.ask_image.messages(
        {"image": str(picture), "question": f"what does {picture} say"}
    )
    sent = json.dumps(messages)
    assert str(picture.parent) not in sent and "what does picture.png say" in sent
    image = messages[1]["content"][1]["image_url"]["url"]
    assert image.startswith("data:image/png;base64,")
    assert base64.b64decode(image.split(",", 1)[1]) == picture.read_bytes()


def test_an_answer_with_coordinates_is_sent_back(picture):
    params = {"image": str(picture)}
    with pytest.raises(ValueError, match="coordinates"):
        images.ask_image.parse("Click the button at (120, 340).", params)
    with pytest.raises(ValueError, match="empty"):
        images.ask_image.parse("  ", params)
    assert images.ask_image.parse("It says Hello vesper.", params)["answer"] == (
        "It says Hello vesper."
    )


def test_the_egress_path_never_sends_an_image_to_a_model_that_cannot_read_it():
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "what is this"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]}]  # fmt: skip
    assert images_in(messages) == 1 and message_text(messages[0]) == "what is this"
    calls = Recorder({GROQ_HOST: ok("never")})
    for config in (GROQ, LOCAL):
        with pytest.raises(ProviderError, match="does not read images"):
            stream_chat(config, messages, api_key=None, gate=EgressGate(Redactor()),
                        client=calls.client(), on_text=lambda piece: None)  # fmt: skip
    assert calls.requests == []
    assert GEMINI.accepts_images and not GROQ.accepts_images and not LOCAL.accepts_images


def test_the_text_parts_still_pass_the_gate():
    from vesper.safety.sensitivity import EgressBlockedError

    messages = [{"role": "user", "content": [
        {"type": "text", "text": "my card is 4111 1111 1111 1111, what is this"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]}]  # fmt: skip
    with pytest.raises(EgressBlockedError):
        stream_chat(GEMINI, messages, api_key=None, gate=EgressGate(Redactor()),
                    client=Recorder({}).client(), on_text=lambda piece: None)  # fmt: skip


def test_an_image_costs_a_fixed_allowance_not_its_base64():
    huge = "A" * 1_000_000
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "hi"},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{huge}"}},
    ]}]  # fmt: skip
    assert estimate_input_tokens(messages) < IMAGE_TOKENS + 50


# ------------------------------------------------------------------ through run_request
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def ask(world, registry, text, recorder, *, confirm, cwd):
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    asked: list[object] = []

    def answer(gate):
        asked.append(gate)
        return confirm

    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=cwd, journal=journal,
            confirm=answer,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
        )  # fmt: skip
    world.writer.flush()
    return outcome, asked


def test_it_asks_first_and_sends_only_to_the_model_that_reads_images(world, registry, picture):
    calls = Recorder({GEMINI_HOST: ok("It says Hello vesper."), GROQ_HOST: ok("never")})
    outcome, asked = ask(world, registry, "read the text in picture.png", calls, confirm=True,
                         cwd=picture.parent)  # fmt: skip
    assert outcome.status == "executed" and outcome.resolution.capability.id == "image.ask"
    assert len(asked) == 1 and asked[0].sends  # the person was asked, shown what leaves
    assert calls.hosts() == [GEMINI_HOST]  # never Groq, never the local model
    assert str(picture.parent) not in calls.requests[0].content.decode()
    assert outcome.execution.result["answer"] == "It says Hello vesper."


def test_a_no_sends_nothing(world, registry, picture):
    calls = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    outcome, asked = ask(world, registry, "read the text in picture.png", calls, confirm=False,
                         cwd=picture.parent)  # fmt: skip
    assert outcome.status == "declined" and calls.requests == []


def test_nothing_acts_on_an_image_answer(registry):
    """Category E: no composite takes image.ask as a step, and the screen route never calls it."""
    for spec in registry.specs:
        assert all(step.capability != "image.ask" for step in spec.steps), spec.id
    screen = Path(__file__).parents[1] / "src" / "vesper" / "core" / "screen.py"
    assert "images" not in screen.read_text(encoding="utf-8")
    assert registry.get("image.ask").capability_class.value == "MODEL"
    assert any(
        rule.matches("click the button in shot.png")
        for rule in registry.get("image.ask").intent.anti_triggers
    )


@pytest.mark.parametrize(
    "question",
    [
        r"what does C:\Users\someone\Pictures\shot.png say",
        "what does c:/users/someone/pictures/shot.png say",
        "what does C:/Users/someone/Pictures/shot.png say",
        r"compare it with D:\old\earlier.jpg please",
        r"and \\nas\share\photos\team.webp too",
    ],
)
def test_no_way_of_writing_an_image_path_leaves(question):
    """Phase 5 review: only the exact normalised path was replaced before."""
    from vesper.capabilities.models.images import without_paths

    cleaned = without_paths(question, r"C:\Users\someone\Pictures\shot.png")
    assert "Users" not in cleaned and "users" not in cleaned and ":" not in cleaned.split()[2]
    assert "\\" not in cleaned and "/" not in cleaned
