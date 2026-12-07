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
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

HOW_TO_CONFIRM = "Reply yes to go ahead, or no."
HOW_TO_CHOOSE = "Reply with its number, or no."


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


@dataclass(frozen=True, slots=True)
class Inbound:
    """One admitted message from the owner."""

    words: str


@dataclass(frozen=True, slots=True)
class Reply:
    words: str
    trace_id: str = ""
    withheld: str = ""  # why the answer stayed on the laptop; "" when ``words`` is the answer


Ask = Callable[[Question], str | None]  # the owner's answer, or None when none came


class ChatChannel(Protocol):
    entry_point: str  # a row of safety/confirm.SURFACES
    max_chars: int  # a reply is cut here; the rest is on the laptop

    def ask(self, question: Question) -> str | None: ...


# ------------------------------------------------------------------ one message
def handle(session: Any, inbound: Inbound, channel: ChatChannel) -> Reply:
    """One message, on the session thread: the request, then the reply that may be sent."""
    from vesper.cli.request import run_in_session
    from vesper.cli.session import model_answerer

    outcome = run_in_session(
        session, inbound.words, entry_point=channel.entry_point, confirm=Confirm(channel.ask),
        disambiguator=Choose(channel.ask), answerer=model_answerer(session, lambda _p: None),
        progress=lambda *_a, **_k: None,
    )  # fmt: skip
    words = reply_text(outcome, channel.max_chars)
    with contextlib.suppress(Exception):
        session.writer.flush()
    row = None
    with contextlib.suppress(Exception):
        row = session.store.get(outcome.trace_id)
    why = share(row, words, session.gate)
    if why:
        short = outcome.trace_id[:8]
        words = f"The answer stays on the laptop: {why} (vesper trace {short})."
    return Reply(words, trace_id=outcome.trace_id, withheld=why)


# ------------------------------------------------------------------ what is sent back
def share(row: dict[str, Any] | None, reply: str, gate: Any) -> str:
    """Why ``reply`` must stay on the laptop, or "" when it may be sent."""
    from vesper.safety.sensitivity import Sensitivity, exceeds

    if row is not None:
        level = str(row.get("sensitivity") or "NORMAL").rsplit(".", 1)[-1].upper()
        if level != "NORMAL":
            return "it was about a private matter"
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
    try:
        found = gate.classify(reply)
    except Exception:  # noqa: BLE001 - unreadable is private
        return "it could not be checked"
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
    if not text:
        text = spoken_reply(outcome)
    text = text.replace("on screen", "on the laptop").replace("is on screen", "is on the laptop")
    if len(text) > max_chars:
        short = str(getattr(outcome, "trace_id", ""))[:8]
        text = text[:max_chars].rsplit(" ", 1)[0] + f" ... (the rest: vesper trace {short})"
    return text


def _headline(outcome: Any) -> str:
    """The page's own headline for what ran ("Made the folder ..."), or ""."""
    try:
        from vesper.api.present import present

        return str(present(outcome).get("headline") or "")
    except Exception:  # noqa: BLE001 - a stand-in outcome: the voice's words instead
        return ""


# ------------------------------------------------------------------ the questions
def plan_question(gate: Any) -> Question:
    """The gate's question: the page's own title and plan rows (``api/present``), the way back,
    and how to answer."""
    from vesper.api.present import gate_view

    choices = (Choice("Go ahead", "yes"), Choice("No", "no"))
    try:
        view = gate_view(gate)
    except Exception:  # noqa: BLE001 - a stand-in gate: its plan in a sentence
        from vesper.core.conversation import spoken_plan

        words = spoken_plan(gate)
        return Question(words, f"{words} {HOW_TO_CONFIRM}", choices)
    lines = [view.get("title") or view.get("headline") or f"Run {view['capability']}?"]
    shown = [f"{label} {item}" for label, item in view["rows"] if label not in ("undo", "cost")]
    lines.extend(shown[:6])
    if len(shown) > 6:
        lines.append(f"and {len(shown) - 6} more (on the laptop)")
    if view.get("reasons"):
        lines.append(f"It asks because {view['reasons'][0]}.")
    if gate.undo:
        lines.append(f"Undo: {gate.undo}.")
    words = "\n".join(lines)
    return Question(words, f"{words}\n{HOW_TO_CONFIRM}", choices)


class Confirm:
    """The gate's question, put to the owner on the channel; anything but a yes is a no."""

    def __init__(self, ask: Ask) -> None:
        self.ask = ask

    def __call__(self, gate: Any) -> bool | None:
        from vesper.core.voice import yes_or_no

        if getattr(gate, "always", False):
            return None  # settle declines it first (the channel's surface); never confirmed here
        answer = self.ask(plan_question(gate))
        return False if answer is None else yes_or_no(answer) is True


class Choose:
    """Two capabilities too close to call: the top three, and a number back."""

    def __init__(self, ask: Ask) -> None:
        from vesper.core.enums import ResolutionPath

        self.ask = ask
        self.path = ResolutionPath.CLARIFY

    def choose(self, text: str, candidates: Any) -> Any:
        from vesper.core.voice import number

        shortlist = list(candidates[:3])
        offered = [(str(i), m.spec.intent.description) for i, m in enumerate(shortlist, 1)]
        words = f"Which one: {'; '.join(f'{i}. {what}' for i, what in offered)}?"
        choices = (*(Choice(what, i) for i, what in offered), Choice("None of these", "no"))
        answer = self.ask(Question(words, f"{words} {HOW_TO_CHOOSE}", choices))
        picked = number(answer or "", len(shortlist))
        return shortlist[picked - 1] if picked is not None else None
