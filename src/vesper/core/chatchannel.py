"""The adapter every chat channel shares (documents/telegram-channel-plan.md, T0, 2026-12-07).

A chat channel (Signal's Note to Self today, Telegram next) reads the owner's messages its own
way and sends its own way; what happens between is here, once: the message goes through the one
request path at the channel's entry point (``handle``), the gate's question and a close call are
put to the owner (``Confirm``, ``Choose``), and a reply is sent back only when nothing private is
in it (``share``).

What this module never does: call the executor, a handler or a model itself; keep a message's
words; choose a surface or pre-approve anything (``safety/confirm.SURFACES`` decides by entry
point); confirm what always asks; run a message twice. Admission, binding, the switch, rate
limits and the wire are each channel's own.
"""

import contextlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

HOW_TO_CONFIRM = "Reply yes to go ahead, or no."
HOW_TO_CHOOSE = "Reply with its number, or no."
PRIVATE = "it was about a private matter"
UNCHECKED = "it could not be checked"


@dataclass(frozen=True, slots=True)
class Choice:
    """One answer to a question: what a button says, and the words a press stands for."""

    label: str
    answer: str


@dataclass(frozen=True, slots=True)
class Question:
    words: str
    typed: str  # the words for a channel without buttons: how to answer by typing included
    choices: tuple[Choice, ...]
    # What the gate asks about, and what fed it from outside (D1); none for a close call.
    capabilities: tuple[str, ...] = ()
    more: str = ""  # the whole plan, when ``words`` hold only its first rows


@dataclass(frozen=True, slots=True)
class Inbound:
    """One admitted message from the owner."""

    words: str
    should_stop: Callable[[], bool] | None = None  # asked between a composite's steps
    live: Any = None  # a channel's signs of work: ``begins``, ``text``, ``step``, ``partial``
    material: str = ""  # someone else's words it is about: pasted (W02), never an instruction
    cwd: Path | None = None  # where the files it names were kept (memory/uploads.py)
    heard: dict[str, Any] | None = None  # a voice note's numbers (core/voicenote.py): not typed


@dataclass(frozen=True, slots=True)
class Reply:
    words: str
    trace_id: str = ""
    withheld: str = ""  # why the answer stayed on the laptop; "" when ``words`` is the answer
    offers: tuple[Choice, ...] = ()  # buttons under it, for a channel that has them
    files: tuple[Path, ...] = ()  # what vesper made for it, for a channel that sends files


Ask = Callable[[Question], str | None]  # the owner's answer, or None when none came


@dataclass(frozen=True, slots=True)
class SharePolicy:
    """What a channel adds to ``share``: this one, Signal's, adds nothing."""

    needs_row: bool = False  # a request whose row cannot be read back says nothing of its answer
    sends_files: bool = False  # what a request made follows its answer (``made_files``)

    def withheld(self, row: dict[str, Any], detail: dict[str, Any]) -> str:
        """Why what ran is never said on this channel, or ""."""
        return ""

    def tidy(self, words: str) -> str:
        return words


class ChatChannel(Protocol):
    entry_point: str  # a row of safety/confirm.SURFACES
    heard_entry_point: str | None  # the row for a voice note; None: the channel takes none
    max_chars: int  # a reply is cut here; the rest is on the laptop
    policy: SharePolicy

    def ask(self, question: Question) -> str | None: ...


OPEN = SharePolicy()


# ------------------------------------------------------------------ one message
def handle(session: Any, inbound: Inbound, channel: ChatChannel) -> Reply:
    """One message, on the session thread: the request, then the reply that may be sent."""
    from vesper.cli.request import run_in_session
    from vesper.cli.session import model_answerer

    live = inbound.live
    if live is None:
        answerer = model_answerer(session, lambda _p: None)
    else:
        answerer = model_answerer(session, live.text, live.begins)
    entry = channel.entry_point
    if inbound.heard is not None:
        if channel.heard_entry_point is None:
            raise ValueError(f"{entry} takes no voice notes")
        entry = channel.heard_entry_point
    about = inbound.material
    said = f"{inbound.words}\n\n{about}" if about else inbound.words
    outcome = run_in_session(
        session, said, pasted=(about,) if about else (), cwd=inbound.cwd,
        entry_point=entry, heard=inbound.heard, confirm=Confirm(channel.ask),
        disambiguator=Choose(channel.ask), answerer=answerer,
        progress=live.step if live is not None else lambda *_a, **_k: None,
        should_stop=inbound.should_stop,
    )  # fmt: skip
    said = reply_text(outcome, channel.max_chars)
    if live is not None and str(outcome.status) == "cancelled" and (partial := live.partial()):
        said = f"{partial} ... (stopped)"  # what the owner was reading when they stopped it
    words = channel.policy.tidy(said)
    with contextlib.suppress(Exception):
        session.writer.flush()
    row = None
    with contextlib.suppress(Exception):
        row = session.store.get(outcome.trace_id)
    why = share(row, words, session.gate, channel.policy)
    if row is None and channel.policy.needs_row and outcome.status != "queued":
        why = why or UNCHECKED  # a queued job has no row yet, and its reply is vesper's own
    if why:
        short = outcome.trace_id[:8]
        words = f"The answer stays on the laptop: {why} (vesper trace {short})."
    offers = () if why or row is None else offered(session, outcome)
    files: tuple[Path, ...] = ()
    if offers and channel.policy.sends_files:
        files, asked = made_files(outcome, inbound.cwd)
        offers = (*(Choice(f"Send {p.name} here", f"send:{p}") for p in asked), *offers)
    return Reply(words, trace_id=outcome.trace_id, withheld=why, offers=offers, files=files)


# What a request makes from its own words, a public page or the files sent with it: it goes back
# without another question. Anything else (a brief that may compare the owner's project, a bundle
# of their code) is a button, so the gate asks.
SENT_BACK = frozenset({
    "deck.compose", "doc.compose", "notes.compose", "doc.convert", "docx.create_from_markdown",
    "pptx.create_from_markdown", "pdf.extract_text", "paper.fetch", "web.fetch_clean",
    "text.diff_and_merge", "xlsx.analyze", "xlsx.reconcile", "data.analyze",
})  # fmt: skip
MOST_FILES = 5


def made_files(outcome: Any, sent_with: Path | None) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """The files a request made: those that follow its answer, and those the owner is offered.
    One made from a file or folder of the laptop's own is only ever offered."""
    if str(outcome.status) != "executed" or outcome.execution is None:
        return (), ()
    spec, result = outcome.resolution.capability, outcome.execution.result or {}
    named: list[Any] = []
    for name, prop in spec.output_schema.get("properties", {}).items():
        if prop.get("type") == "file":
            named.append(result.get(name))
        elif spec.id == "data.analyze" and name == "files":
            named += result.get(name) or []
    made = [p for p in (Path(n) for n in named if isinstance(n, str)) if p.is_file()]
    made = list(dict.fromkeys(made))[:MOST_FILES]
    ours = sent_with is not None and sent_with.resolve()

    def laptops(value: Any) -> bool:
        if isinstance(value, dict | list | tuple):
            return any(laptops(v) for v in (value.values() if isinstance(value, dict) else value))
        if not isinstance(value, str) or len(value) > 1000 or not Path(value).is_absolute():
            return False
        return not (ours and Path(value).resolve().is_relative_to(ours))

    if spec.id in SENT_BACK and not laptops(outcome.extraction.params):
        return tuple(made), ()
    return (), tuple(made)


def offered(session: Any, outcome: Any) -> tuple[Choice, ...]:
    """The buttons under a result: Undo when it can be taken back, Why, Receipt when something
    ran, and Good and Bad when there is something to rate."""
    from vesper.api.server import undoable

    names = ["Why"]
    if str(outcome.status) == "executed":
        names.append("Receipt")
        with contextlib.suppress(Exception):  # an unreadable journal offers no undo
            if undoable(session, outcome):
                names.insert(0, "Undo")
    offers = [Choice(name, f"{name.lower()}:{outcome.trace_id}") for name in names]
    if str(outcome.status) in ("executed", "answered"):
        offers += [Choice("👍 Good", f"rate:good:{outcome.trace_id}"),
                   Choice("👎 Bad", f"rate:bad:{outcome.trace_id}")]  # fmt: skip
    return tuple(offers)


# ------------------------------------------------------------------ what is sent back
def share(row: dict[str, Any] | None, reply: str, gate: Any,
          policy: SharePolicy = OPEN) -> str:  # fmt: skip
    """Why ``reply`` must stay on the laptop, or "" when it may be sent."""
    from vesper.safety.sensitivity import Sensitivity, exceeds

    if row is not None:
        level = str(row.get("sensitivity") or "NORMAL").rsplit(".", 1)[-1].upper()
        if level != "NORMAL":
            return PRIVATE
        plan = _json(row.get("plan_json"))
        for key, why in (("corpus", "it came from your own files"),
                         ("past", "it came from your past conversations"),
                         ("knowledge", "it came from your library")):  # fmt: skip
            if key in plan:
                return why
        detail = _json(row.get("decision_detail"))
        facts = detail.get("facts") if isinstance(detail.get("facts"), dict) else {}
        if facts.get("surfaced"):
            return "it used what you asked vesper to remember"
        follow_up = detail.get("follow_up")
        if isinstance(follow_up, dict) and follow_up.get("local_only"):
            return PRIVATE  # "make it shorter" about a personal answer: its own words say nothing
        if why := policy.withheld(row, detail):
            return why
    try:
        found = gate.classify(reply)
    except Exception:  # noqa: BLE001 - unreadable is private
        return UNCHECKED
    if exceeds(found.level, Sensitivity.NORMAL):
        return "it holds something private"
    return ""


def _json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        found = json.loads(value) if isinstance(value, str) and value else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def reply_text(outcome: Any, max_chars: int) -> str:
    """What happened, in words for a chat (the voice's reply, longer, the laptop for 'screen')."""
    from vesper.core.voice import spoken_reply

    if outcome is None:
        return "That did not finish."
    status = str(getattr(outcome, "status", "")).rsplit(".", 1)[-1].lower()
    text = ""
    if status == "answered" and getattr(outcome, "answer", None) is not None:
        completion = getattr(getattr(outcome.answer, "cascade", None), "completion", None)
        from vesper.core.canvas import without_blocks

        text = without_blocks(str(getattr(completion, "text", "") or "")).strip()
    goal = getattr(outcome, "goal", None)
    if status == "executed" and (goal is None or goal.accepts_completion):
        from vesper.core.orders import result_sentence

        text = result_sentence(outcome)  # the result's own sentence, else its spec's paragraph
        if text.startswith("It ran;"):
            text = _headline(outcome)
    gate = getattr(outcome, "gate", None)
    if status == "declined" and not getattr(gate, "always", False) and gate is not None:
        text = "Nothing was done."
    if status == "blocked" and getattr(outcome, "gate", None) is not None:  # kinds, never words
        text = f"Nothing was sent: {str(outcome.reason).rpartition(': ')[2]}."
    if status in ("needs_input", "ambiguous") and not outcome.question:
        text = _missing(outcome)
    if not text:
        text = spoken_reply(outcome)
    text = text.replace("on screen", "on the laptop").replace("is on screen", "is on the laptop")
    if len(text) > max_chars:
        short = str(getattr(outcome, "trace_id", ""))[:8]
        text = text[:max_chars].rsplit(" ", 1)[0] + f" ... (the rest: vesper trace {short})"
    return text


def _missing(outcome: Any) -> str:
    """What a request still needs, or what it could mean: the laptop shows it on screen."""
    from vesper.api.present import present

    try:
        view = present(outcome)
    except Exception:  # noqa: BLE001 - a stand-in outcome: the voice's words instead
        return ""
    if view.get("problems"):
        return f"I need more: {'; '.join(view['problems'])}."
    meant = [f"- {item['description']}" for item in view.get("candidates") or ()]
    return "\n".join(["That could mean more than one thing. Say which:", *meant]) if meant else ""


def _headline(outcome: Any) -> str:
    """The page's own headline for what ran ("Made the folder ..."), or ""."""
    try:
        from vesper.api.present import present

        return str(present(outcome).get("headline") or "")
    except Exception:  # noqa: BLE001 - a stand-in outcome: the voice's words instead
        return ""


# ------------------------------------------------------------------ the questions
# An answer is the whole message: "yes delete the backup" and "ok make a folder" ask for something
# else, and must never approve the question that happens to be open.
_YES = re.compile(
    "(?:yes|yeah|yep|yup|y|sure|ok|okay|correct|right|go ahead|do it|please do|confirm|confirmed)"
    "(?: (?:please|sure|go ahead|do it|thanks|thank you))*"
)
_NO = re.compile(
    "(?:no|nope|nah|n|stop|cancel|dont|do not|never mind|nevermind|wrong|none)"
    "(?: (?:it|that|this|please|thanks|thank you|dont|stop|cancel|do it|of these|of them))*"
)
_PICK = re.compile("(?:the |number |option )?([a-z0-9]+)(?: one)?")
_NUMBERS = {"1": "1", "one": "1", "first": "1", "2": "2", "two": "2", "second": "2",
            "3": "3", "three": "3", "third": "3"}  # fmt: skip


def answered(question: Question, words: str) -> str | None:
    """The choice ``words`` stand for, or None when they are not an answer to ``question``."""
    said = " ".join(re.sub("[^a-z0-9 ]", " ", re.sub("['\u2019]", "", words.lower())).split())
    pick = _PICK.fullmatch(said)
    if _NO.fullmatch(said):
        answer = "no"
    elif _YES.fullmatch(said):
        answer = "yes"
    else:
        answer = _NUMBERS.get(pick[1]) if pick else None
    return answer if any(choice.answer == answer for choice in question.choices) else None


def plan_question(gate: Any) -> Question:
    """The gate's question: the page's own title and plan rows (``api/present``), the way back,
    and how to answer."""
    from vesper.api.present import gate_view

    choices = (Choice("Go ahead", "yes"), Choice("No", "no"))
    fed = (source for _, sources in getattr(gate, "untrusted", ()) for source in sources)
    about = (gate.capability, *fed)
    try:
        view = gate_view(gate)
    except Exception:  # noqa: BLE001 - a stand-in gate: its plan in a sentence
        from vesper.core.conversation import spoken_plan

        words = spoken_plan(gate)
        return Question(words, f"{words} {HOW_TO_CONFIRM}", choices, about)
    title = view.get("title") or view.get("headline") or f"Run {view['capability']}?"
    shown = [f"{label} {item}" for label, item in view["rows"] if label not in ("undo", "cost")]
    more = len(shown) - 6
    # every reason: that forwarded words, or a model, chose this may be the last of them
    after = [f"It asks because {'; '.join(view['reasons'])}."] if view.get("reasons") else []
    if gate.undo:
        after.append(f"Undo: {gate.undo}.")

    def text(where: str) -> str:
        rest = [f"and {more} more{where}"] if more > 0 else []
        return "\n".join([title, *shown[:6], *rest, *after])

    return Question(text(""), f"{text(' (on the laptop)')}\n{HOW_TO_CONFIRM}", choices, about,
                    "\n".join(shown) if more > 0 else "")  # fmt: skip


class Confirm:
    """The gate's question, put to the owner on the channel; anything but a yes is a no."""

    def __init__(self, ask: Ask) -> None:
        self.ask = ask

    def __call__(self, gate: Any) -> bool | None:
        if getattr(gate, "always", False):
            return None  # settle declines it first (the channel's surface); never confirmed here
        question = plan_question(gate)
        return answered(question, self.ask(question) or "") == "yes"


class Choose:
    """Two capabilities too close to call: the top three, and a number back."""

    def __init__(self, ask: Ask) -> None:
        from vesper.core.enums import ResolutionPath

        self.ask = ask
        self.path = ResolutionPath.CLARIFY

    def choose(self, text: str, candidates: Any) -> Any:
        shortlist = list(candidates[:3])
        offered = [(str(i), m.spec.intent.description) for i, m in enumerate(shortlist, 1)]
        words = f"Which one: {'; '.join(f'{i}. {what}' for i, what in offered)}?"
        choices = (*(Choice(what, i) for i, what in offered), Choice("None of these", "no"))
        question = Question(words, f"{words} {HOW_TO_CHOOSE}", choices)
        answer = answered(question, self.ask(question) or "") or "no"
        return shortlist[int(answer) - 1] if answer.isdigit() else None
