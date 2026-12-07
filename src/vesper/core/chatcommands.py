"""The words that are commands in a chat channel, and what a button under a result does
(documents/telegram-channel-plan.md, section 7, T2).

A command is the whole message ("undo", "/undo"); everything else is a request. Each function here
runs on the session thread and gives back a ``chatchannel.Reply``: its words passed the share rule,
its ``offers`` are buttons. ``undo`` always asks first. An explanation, a receipt and the undo list
show what a request was about, so they are held to a stricter rule than its reply (``private``): a
declined request's reply is vesper's own sentence, its receipt is not.
"""

import re
import time
from typing import Any

from vesper.core import chatchannel
from vesper.core.chatchannel import Choice, Question, Reply

COMMANDS = {
    "help": "what I can do here, and what stays on the laptop",
    "status": "what is running",
    "stop": "stop the running request after its current step",
    "undo": "the last changes that can be taken back",
    "why": "how the last request was decided",
    "receipt": "what the last request did, sent and cost",
    "new": "start a new conversation",
    "briefing": "your day",
    "mode": "the current mode, and the others",
    "lock": "switch this channel off; only the laptop turns it back on",
}
_SLASH_ONLY = {"why"}  # "why" alone is a follow-up to the answer just given
_COMMAND = re.compile(r"(/?)([a-z]+)(?:@\w+)?")
HELP = (
    "Ask me anything, as you would on the laptop.\n"
    + "\n".join(f"/{name}: {what}" for name, what in COMMANDS.items())
    + "\nMail, contacts, what is on the screen and private answers stay on the laptop, and what "
    "cannot be undone is only confirmed there."
)
NEW = "start a new conversation"  # core/past.py's own words for it
LISTED = 5
_LABEL = 60


def parse(words: str) -> str | None:
    """The command ``words`` are, or None."""
    found = _COMMAND.fullmatch(words.strip().lower())
    if found is None or found[2] not in COMMANDS or (found[2] in _SLASH_ONLY and not found[1]):
        return None
    return found[2]


# ------------------------------------------------------------------ what may be shown
def private(session: Any, trace_id: str, words: str, policy: Any) -> str:
    """Why ``words`` about the request ``trace_id`` stay on the laptop, or ""."""
    row = session.store.get(trace_id)
    if row is None:
        return chatchannel.UNCHECKED
    about = row.get("executed") or row.get("matched_capability")
    return chatchannel.share(row | {"outcome": "executed", "executed": about}, words, session.gate,
                             policy)  # fmt: skip


def _about(session: Any, trace_id: str, words: str, policy: Any) -> Reply:
    words = policy.tidy(words)
    if why := private(session, trace_id, words, policy):
        return Reply(f"That stays on the laptop: {why} (vesper trace {trace_id[:8]}).",
                     trace_id, why)  # fmt: skip
    return Reply(words, trace_id)


def _newest(session: Any, trace_id: str) -> str:
    session.writer.flush()
    if trace_id:
        return trace_id
    rows = [session.store.latest_request(entry) for entry in ("telegram", "telegram_voice")]
    newest = max((row for row in rows if row), key=lambda row: row["ts"], default=None)
    return str(newest["id"]) if newest else ""


NOTHING_YET = Reply("Nothing has been asked here yet.")


def why(session: Any, trace_id: str, policy: Any) -> Reply:
    """How a request was decided, from its stored row: what was chosen, why, the question and its
    answer, the checks and the time."""
    trace_id = _newest(session, trace_id)
    row = session.store.get(trace_id) if trace_id else None
    if row is None:
        return NOTHING_YET
    detail = row.get("decision_detail") or {}
    gate = (row.get("side_effect_detail") or {}).get("gate")
    lines = [f"Ran: {row.get('executed') or 'nothing'} ({row.get('outcome') or 'unknown'})"]
    if detail.get("reason"):
        lines.append(f"Because: {detail['reason']}")
    if row.get("route"):
        lines.append(f"Route: {row['route']}")
    if isinstance(gate, dict) and gate.get("required") and gate.get("answer") != "not_asked":
        lines.append(f"Your answer to the question: {gate['answer']}")
    if row.get("verifier_score") is not None:
        lines.append(f"Checks: score {row['verifier_score']:.2f}")
    if row.get("latency_ms_total") is not None:
        lines.append(f"Took: {row['latency_ms_total']} ms")
    lines.append(f"The rest: vesper trace {trace_id[:8]}")
    return _about(session, trace_id, "\n".join(lines), policy)


def receipt(session: Any, trace_id: str, policy: Any) -> Reply:
    """``vesper trace ID --receipt``: what ran, what changed, what left, the way back."""
    from vesper.cli.trace import open_read_only
    from vesper.memory import explorer
    from vesper.memory import receipt as receipts

    trace_id = _newest(session, trace_id)
    row = session.store.get(trace_id) if trace_id else None
    if row is None:
        return NOTHING_YET
    effects = receipts.journal_effects(session.journal.directory / "journal.sqlite", trace_id)
    conn = open_read_only(session.store.db_path)
    try:
        lines = receipts.render(explorer.tree(conn, explorer.find(conn, trace_id)), effects or [])
    finally:
        conn.close()
    return _about(session, trace_id, "\n".join(lines), policy)


# ------------------------------------------------------------------ taking back
def undo_list(session: Any, policy: Any) -> Reply:
    """The newest changes that can be taken back, a button each; a private one is only counted."""
    from vesper.cli.undo import _what

    session.writer.flush()
    offers, hidden = [], 0
    for trace_id in session.journal.undoable(limit=LISTED):
        what = policy.tidy(_what(session.journal, trace_id, width=_LABEL))
        if private(session, trace_id, what, policy):
            hidden += 1
        else:
            offers.append(Choice(f"Undo: {what}", f"undo:{trace_id}"))
    if not offers and not hidden:
        return Reply("There is nothing to undo.")
    words = "Which one? I ask before taking it back." if offers else "Nothing I can show here."
    if hidden:
        words += f" {hidden} private, on the laptop: vesper undo --list."
    return Reply(words, offers=tuple(offers))


def undo(session: Any, trace_id: str, ask: chatchannel.Ask, policy: Any) -> Reply:
    """Take one request's changes back, after the owner's yes to exactly what would happen."""
    from vesper.core.orchestrator import run_undo

    session.writer.flush()
    steps = session.journal.plan(trace_id)
    possible = [step for step in steps if step.possible]
    if not possible:
        return Reply("Nothing left to undo there.")
    when = time.strftime("%H:%M on %d %b", time.localtime(steps[-1].entry.ts))
    shown = [f"{step.action}: {step.entry.where}" for step in possible]
    lines = [f"Undo this, from {when}?", *shown[:6]]
    if len(shown) > 6:
        lines.append(f"and {len(shown) - 6} more")
    if len(steps) > len(possible):
        lines.append(f"{len(steps) - len(possible)} cannot be taken back and stay as they are.")
    asked = _about(session, trace_id, "\n".join(lines), policy)
    if asked.withheld:
        return asked
    row = session.store.get(trace_id) or {}
    about = str(row.get("executed") or "").split("@")[0]
    question = Question(
        asked.words, f"{asked.words}\n{chatchannel.HOW_TO_CONFIRM}",
        (Choice("Go ahead", "yes"), Choice("No", "no")), (about,),
        more="\n".join(shown) if len(shown) > 6 else "",
    )  # fmt: skip

    def confirm(plan: Any) -> bool:
        return chatchannel.answered(question, ask(question) or "") == "yes"

    outcome = run_undo([trace_id], journal=session.journal, writer=session.writer,
                       text=f"vesper undo --trace {trace_id[:8]}", confirm=confirm,
                       entry_point="telegram")  # fmt: skip
    if outcome.status in ("declined", "nothing"):
        return Reply("Nothing was changed.", outcome.trace_id)
    done = len(outcome.results) - len(outcome.left)
    words = f"Undone: {done} of {len(outcome.results)}."
    for result in outcome.left[:3]:
        words += f"\nLeft as it is: {result.step.entry.where} ({result.reason})"
    return _about(session, trace_id, words, policy)


# ------------------------------------------------------------------ the rest
def briefing(session: Any, policy: Any) -> Reply:
    """The morning briefing, read now. It is one text over the calendar, the reminders and the
    project, so a family the owner keeps off this channel keeps all of it on the laptop."""
    from vesper.core import alarms

    for capability in ("gcal.free_slots", "reminders.list", "project.standup"):
        if why := policy.family(capability):
            return Reply(f"The briefing stays on the laptop: {why}.", withheld=why)
    words = policy.tidy(alarms.give_briefing(session.writer, entry_point="telegram"))
    if why := chatchannel.share(None, words, session.gate, policy):
        return Reply(f"The briefing stays on the laptop: {why}.", withheld=why)
    return Reply(words)


def mode(session: Any, policy: Any) -> Reply:
    """The current mode; each button is the words that switch, through the request path."""
    from vesper.core import modes

    now = modes.for_entry("telegram")
    offers = [Choice(f"Switch to {name}", f"say:switch to {name} mode")
              for name in modes.modes() if now is None or name != now.name]  # fmt: skip
    if now is not None:
        offers.append(Choice("No mode", f"say:switch off {now.name} mode"))
    return Reply(f"Mode: {now.name if now else 'none'}.", offers=tuple(offers[:8]))
