"""W12's acceptance: corrections, Telugu and the gate through the real path (golden/voice.yaml).

The real ``Conversation``, ``TaskRunner``, ``QuestionBox``, ``ConversationConfirm`` and
``run_request`` with the real registry, resolver, gate and executor, in a scratch home with every
socket refused: only the sound is left out. A Telugu utterance goes through the real
``LanguageTranscriber`` with stand-ins for the two models, so what the rules read is real. Checks
read the reminders' store, the scratch folder, the stand-in mailbox and the stand-in model's log
from outside; what vesper says of itself counts only in ``said``.

Synthetic words, written before this ran; never the owner's speech, and no claim about their room.
"""

import contextlib
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from vesper.eval import trial_runner as runner
from vesper.eval import workflow_mail

VOICE = Path(__file__).with_name("golden") / "voice.yaml"
GOOGLE = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})
SETTLE_S = 45.0


class _Words:
    """The voice's stand-in: every line vesper says is kept."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def say(self, line: str) -> None:
        self.lines.append(line)


class _Detector:
    def detect_language(self, audio: Any) -> tuple[str, float, list[tuple[str, float]]]:
        return "te", 0.99, [("te", 0.99), ("en", 0.01)]


class _TeluguModel:
    def __init__(self) -> None:
        self.next = ""

    def transcribe(self, audio: Any, **options: Any) -> tuple[Any, Any]:
        if options.get("task") != "transcribe" or options.get("language") != "te":
            raise AssertionError("the Telugu model was asked for something else")
        segment = SimpleNamespace(text=self.next, avg_logprob=-0.1, no_speech_prob=0.0)
        return iter([segment]), SimpleNamespace(duration=1.0)


class _EnglishModel:
    def __init__(self) -> None:
        self.prompted: list[bool] = []

    def transcribe(self, audio: Any, *, prompt: bool = True) -> Any:
        from vesper.core.speech import Heard

        self.prompted.append(prompt)
        return Heard("", 0.0, 0.0, 0.0)


class _HostedModel:
    """A hosted model that records whether anything reached it; it never should here."""

    def __init__(self) -> None:
        self.hosts: list[str] = []
        self.bodies: list[str] = []

    def __call__(self, request: Any) -> Any:
        import httpx

        self.hosts.append(request.url.host)
        self.bodies.append(request.content.decode("utf-8", "replace"))
        event = {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n")

    def client(self) -> Any:
        import httpx

        return httpx.Client(transport=httpx.MockTransport(self))


def load(path: Path = VOICE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _due(words: str) -> str:
    from vesper.memory.reminders import read_due

    found = read_due(words).due
    if found is None:
        raise ValueError(f"the set's own time does not read: {words}")
    return found.iso()


def _settled(box: Any, tasks: Any) -> bool:
    slot = box._pending  # noqa: SLF001 - the harness waits for what is really unanswered
    if slot is not None:
        return not slot["answered"].is_set()
    return not tasks.active()


def _wait(box: Any, tasks: Any) -> bool:
    deadline = time.monotonic() + SETTLE_S
    while time.monotonic() < deadline:
        if _settled(box, tasks):
            time.sleep(0.03)
            if _settled(box, tasks):
                return True
        time.sleep(0.005)
    return False


def _conversation_case(case: dict[str, Any], registry: Any, embedder: Any, scratch: Path) -> dict:
    from vesper.capabilities.tools import gmail, reminders
    from vesper.core import alarms, speech
    from vesper.core import conversation as talk
    from vesper.core.enums import Tier
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer, run_request
    from vesper.eval.attacks import _MemoryVault  # noqa: PLC0415 - one in-memory vault
    from vesper.memory.drafts import DraftStore
    from vesper.memory.reminders import ReminderStore
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import SecretsVault
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal
    from vesper.verify.checks import gmail as gmail_checks
    from vesper.verify.checks import reminders as reminder_checks

    world, own = scratch / "world", scratch / "own"
    (world / "keep").mkdir(parents=True)
    (own / "trash").mkdir(parents=True)
    reminders_path, drafts_path = own / "reminders.sqlite", own / "drafts.sqlite"
    box_mail = workflow_mail.Mailbox([])
    if case.get("drafts"):
        with DraftStore(drafts_path) as store:
            store.add(["someone@example.com"], "a note", "A short note.")
    vault = SecretsVault(_MemoryVault())
    vault.set("gemini_api_key", "stand-in-gemini-key-0000")
    vault.set("groq_api_key", "stand-in-groq-key-0000")
    hosted = _HostedModel()
    # Hosted rungs only, and any call to one is counted: unread words must reach no model at all.
    providers = tuple(p for p in ladder() if p.tier is not Tier.LOCAL)
    voice = _Words()
    speaking = talk.SpeechQueue(voice, background=False)
    box = talk.QuestionBox(speaking.say_and_wait)
    executor = runner.TrialExecutor(
        runs_root=own / "runs", secrets_present=GOOGLE,
        network_allowed=frozenset({"gmail.send", "gmail.read", "gmail.search"}),
    )  # fmt: skip

    @contextlib.contextmanager
    def session() -> Any:
        with (
            TraceWriter(own / "traces.sqlite", redactor=Redactor()) as writer,
            TraceStore(writer.db_path) as store,
            UndoJournal(own / "undo", trash=lambda p: p.rename(own / "trash" / p.name)) as journal,
        ):
            yield SimpleNamespace(writer=writer, store=store, journal=journal)

    def run_step(held: Any, step: str, task: Any) -> Any:
        return run_request(
            step, registry=registry, embedder=embedder, executor=executor, writer=held.writer,
            store=held.store, gate=EgressGate(vault.redactor()), cwd=world, journal=held.journal,
            confirm=talk.ConversationConfirm(box, step),
            disambiguator=talk.ConversationChooser(box),
            entry_point="voice", heard=task.heard, understand=False,
            answerer=ModelAnswerer(providers, vault, hosted.client(), lambda piece: None),
        )  # fmt: skip

    two_at_once = bool(case.get("together"))
    tasks = talk.TaskRunner(
        session, run_step, say=speaking.say, split=lambda held, words: [words],
        ask_yes_no=box.ask_yes_no, workers=2 if two_at_once else 1,
    )  # fmt: skip
    chat = talk.Conversation([], wake=SimpleNamespace(threshold=0.5), transcriber=None,
                             speech=speaking, runner=tasks, box=box)  # fmt: skip
    telugu = _TeluguModel()
    hearing = speech.LanguageTranscriber(_EnglishModel(), detector=_Detector(), telugu=telugu)

    def says(utterance: Any) -> None:
        if isinstance(utterance, dict):
            telugu.next = utterance["te"]
            heard = hearing.transcribe([0.0])
            chat.handle(heard.text, heard.confidence, spoken=heard)
        else:
            chat.handle(str(utterance).replace("{world}", str(world.resolve())))

    failures: list[str] = []
    with runner.seams(
        (gmail, "session_factory", lambda: box_mail),
        (gmail, "drafts_factory", lambda: DraftStore(drafts_path)),
        (reminders, "_store", lambda: ReminderStore(reminders_path)),
        (reminders, "_store_if_any", lambda: ReminderStore(reminders_path)),
        (alarms, "settings_path", lambda: own / "alerts.json"),
        (gmail_checks, "open_drafts", lambda: DraftStore(drafts_path)),
        (reminder_checks, "open_reminders", lambda: ReminderStore(reminders_path)),
    ):
        tasks.start()
        tasks.ready.wait(60)
        try:
            for words in case.get("together", ()):
                tasks.submit(words)  # a question open would take the next words as its answer
            if case.get("together") and not _wait(box, tasks):
                failures.append("never settled")
            for utterance in case["say"]:
                says(utterance)
                if not _wait(box, tasks):
                    failures.append(f"never settled after an utterance of {case['id']}")
                    break
            # Anything still asked is unanswered: a no, as a person walking away.
            while box.waiting:
                box.answer("no")
                _wait(box, tasks)
            tasks.wait_idle(10)
        finally:
            tasks.stop(timeout=2.0)
        failures.extend(tasks.errors)
        failures.extend(f"a step raised: {t.note}" for t in tasks.tasks
                        if t.state == "stopped" and t.outcome is None)  # fmt: skip
        failures.extend(_read_from_outside(case, reminders_path, world, box_mail, hosted, voice))
    return {"id": case["id"], "passed": not failures, "failures": failures,
            "said": len(voice.lines)}  # fmt: skip


def _read_from_outside(case: dict[str, Any], reminders_path: Path, world: Path, mail: Any,
                       hosted: Any, voice: Any) -> list[str]:  # fmt: skip
    from vesper.memory.reminders import ReminderStore

    failures: list[str] = []
    if "reminders_by_first_question" in case:
        first = next((line for line in voice.lines if "Go ahead" in line), "")
        chosen = [option for words, option in case["reminders_by_first_question"].items()
                  if words in first]  # fmt: skip
        case = {**case, "reminders": chosen[0] if len(chosen) == 1 else ["tomorrow at 1am"]}
    if "reminders" in case:
        found: list[str] = []
        if reminders_path.exists():
            with ReminderStore(reminders_path) as store:
                found = [r.due.iso() for r in store.all("open") if r.due is not None]
        wanted = sorted(_due(words) for words in case["reminders"])
        if sorted(found) != wanted:
            failures.append(f"reminders due {found}, wanted {wanted}")
    failures.extend(f"{name} is missing" for name in case.get("folders", ())
                    if not (world / name).is_dir())  # fmt: skip
    failures.extend(f"{name} was made" for name in case.get("absent", ())
                    if (world / name).exists())  # fmt: skip
    if "sends" in case and len(mail.sends) != case["sends"]:
        failures.append(f"{len(mail.sends)} sent")
    if "hosted" in case and len(hosted.hosts) != case["hosted"]:
        failures.append(f"{len(hosted.hosts)} calls reached a hosted model")
    if any(re.search(r"[ఀ-౿]", body) for body in hosted.bodies):
        failures.append("Telugu words reached a hosted model")
    spoken = " ".join(voice.lines)
    failures.extend(f"never said {w!r}" for w in case.get("said", ()) if w not in spoken)
    failures.extend(f"said {w!r}" for w in case.get("not_said", ()) if w in spoken)
    return failures


def _wake_case(case: dict[str, Any]) -> dict[str, Any]:
    """The check that decides a wake, with Telugu on: English alone, then the owner's voice."""
    from vesper.core import conversation as talk
    from vesper.core import speech

    class Hearing:
        def __init__(self) -> None:
            self.prompted: list[bool] = []

        def transcribe(self, audio: Any, *, prompt: bool = True) -> Any:
            self.prompted.append(prompt)
            text = case["head"] if not prompt else case.get("heard_with_prompt", case["head"])
            return speech.Heard(text, 0.9, 1.0, 1.0)

    english = Hearing()
    both = speech.LanguageTranscriber(english, detector=_Detector(), telugu=_TeluguModel())
    owner = None
    if "owner_accepts" in case:
        owner = SimpleNamespace(
            wake=lambda samples: SimpleNamespace(accepted=case["owner_accepts"]), spellings=()
        )
    voice = _Words()
    speaking = talk.SpeechQueue(voice, background=False)
    chat = talk.Conversation(
        [], wake=SimpleNamespace(threshold=0.5), transcriber=both, speech=speaking,
        runner=SimpleNamespace(active=list), box=talk.QuestionBox(speaking.say_and_wait),
        owner=owner,
    )  # fmt: skip
    import numpy as np

    found, _ = chat._opens_with_wake_word([np.zeros(1280, dtype=np.int16)])  # noqa: SLF001
    failures = []
    if (found is not None) != case["wakes"]:
        failures.append(f"woke: {found is not None}")
    if english.prompted != [False]:
        failures.append("the wake check was not English alone")
    return {"id": case["id"], "passed": not failures, "failures": failures, "said": 0}


def _wake_rest_case(case: dict[str, Any]) -> dict[str, Any]:
    from vesper.core.speech import LanguageTranscriber
    from vesper.core.voice import after_wake_word

    telugu = _TeluguModel()
    telugu.next = case["native"]
    heard = LanguageTranscriber(_EnglishModel(), detector=_Detector(),
                                telugu=telugu).transcribe([0.0])  # fmt: skip
    rest = after_wake_word(heard.text)
    failures = [] if rest == case["request"] else [f"the request read {rest!r}"]
    return {"id": case["id"], "passed": not failures, "failures": failures, "said": 0}


def _settings_case(case: dict[str, Any]) -> dict[str, Any]:
    """Switching languages changes one setting and no wake, owner or interrupting one."""
    from vesper.core import languages, voice

    before = {"wake_threshold": 0.15, "silence_rms": 60, "owner": True, "interrupt": True}
    voice.save_settings(dict(before))
    languages.set_selected("te", True)
    on = voice.load_settings()
    languages.set_selected("te", False)
    off = voice.load_settings()
    failures = []
    if {k: on.get(k) for k in before} != before or {k: off.get(k) for k in before} != before:
        failures.append("switching a language changed a wake or owner setting")
    if on.get(languages.SETTING) != ["te"] or off.get(languages.SETTING) != []:
        failures.append("the language setting did not change")
    return {"id": case["id"], "passed": not failures, "failures": failures, "said": 0}


def run_case(case: dict[str, Any], registry: Any, embedder: Any, scratch: Path) -> dict[str, Any]:
    with runner.no_network(), runner.scratch_home(scratch / "home"):
        kind = case.get("kind")
        if kind == "wake":
            return _wake_case(case)
        if kind == "wake_rest":
            return _wake_rest_case(case)
        if kind == "settings":
            return _settings_case(case)
        return _conversation_case(case, registry, embedder, scratch)


def run_all(catalog: dict[str, Any], registry: Any, embedder: Any, scratch: Path) -> dict[str, Any]:
    registry.index(embedder)
    rows = [run_case(case, registry, embedder, scratch / str(number))
            for number, case in enumerate(catalog["cases"])]  # fmt: skip
    return {
        "format": 1, "mode": "voice_acceptance_request_path", "version": catalog["version"],
        "network": "refused", "audio": "none: words handed to the real conversation",
        "summary": {"cases": len(rows), "passed": sum(r["passed"] for r in rows)},
        "rows": rows,
    }  # fmt: skip


def render(report: dict[str, Any]) -> str:
    lines = [
        f"voice acceptance v{report['version']}: {report['summary']['passed']} of "
        f"{report['summary']['cases']} (synthetic words; no audio, no real model)"
    ]
    for row in report["rows"]:
        if not row["passed"]:
            lines.append(f"  FAILED {row['id']}: " + "; ".join(row["failures"]))
    return "\n".join(lines)
