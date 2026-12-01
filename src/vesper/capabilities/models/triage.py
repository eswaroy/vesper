"""``model.triage_mail``: the owner's unread mail read by the model on this machine only
(2026-10-17, feature 9 of documents/engineer-features.md). A step of ``gmail.triage``.

**Local only, whatever the mail's sensitivity** (the owner's rule for this feature): the handler
is ``local_only``, so the executor offers it the local rung alone (``core/executor.py``), and
without one nothing is read. A newsletter's words included: no mail of the owner's goes to a
hosted model from here.

**One call over every message fetched**: what each mail asks the owner to do (an action item, with
its deadline exactly as written) and two sentences on what each newsletter says. Which messages
are newsletters is decided before, by their headers (``gmail.unread``), never by the model.

**Grounded or dropped** (``read_answer``): an action item's words must mostly be its message's own
and every capitalised name in it must be there; its deadline must be written in the message; every
number in a summary must be in its newsletter. What is not is left out and counted (``dropped``):
the model is small, and a suggestion it made up must never become a reminder.
"""

import json
import re
from collections.abc import Mapping
from typing import Any

from vesper.capabilities.errors import PreconditionError

# triage-2 (2026-10-17, measured on golden/mail_triage.yaml): an action names what to do and for
# whom, with an example of each kind of message; triage-1's answers were often one bare verb
# ("review"), which the grounding rightly drops as no reminder.
PROMPT_VERSION = "triage-2"
MAX_SUMMARY = 400
MAX_ACTION = 200
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]*")
_NUMBER = re.compile(r"\d[\d,.:]*\d|\d")
_COMMON = frozenset({
    "a", "an", "the", "to", "of", "for", "and", "or", "in", "on", "at", "by", "with", "from",
    "about", "your", "you", "me", "my", "our", "us", "we", "it", "this", "that", "these",
    "those", "be", "is", "are", "was", "were", "please", "can", "could", "would", "will",
    "should", "do", "does", "did", "have", "has", "had", "get", "got", "make", "made", "send",
    "sent", "reply", "respond", "review", "check", "look", "let", "know", "i",
})  # fmt: skip

_SYSTEM = (
    "You sort the owner's unread mail. Each message has a number and a kind, newsletter or mail.\n"
    'For a newsletter, write only "summary": two plain sentences on what it says.\n'
    'For a mail, write "action": the one thing it asks the owner to do, as a full instruction '
    "that says what to do and for whom, in the message's own words, or null when it asks "
    'nothing of them; and "due": the deadline as the message writes it, or null.\n'
    "Never add a name, number, date or deadline the message does not hold.\n"
    "Example: [1] mail from Sam: Venue / Could you confirm the venue by Friday? gives "
    '{"n": 1, "action": "Confirm the venue for Sam", "due": "by Friday"}; [2] mail from Ana: '
    'Thanks / Thanks for yesterday! gives {"n": 2, "action": null, "due": null}; [3] '
    'newsletter gives {"n": 3, "summary": "..."}.\n'
    'Answer with JSON only: {"items": [...]}, one item for every message.'
)


class TriageMail:
    """One call to the local model over every message ``gmail.unread`` fetched."""

    local_only = True  # the executor asks the rung on this machine alone
    max_tokens = 700

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        listed = [
            f"[{m['n']}] {m['kind']} from {m['from']}: {m['subject']}\n{m['text']}"
            for m in params.get("messages") or []
        ]
        if not listed:
            raise PreconditionError("there is no unread mail in your inbox")
        return [{"role": "system", "content": _SYSTEM},
                {"role": "user", "content": "\n\n".join(listed)}]  # fmt: skip

    schema_name = "sorted_mail"

    def schema(self, params: Mapping[str, Any]) -> dict[str, Any]:
        """The answer's shape as a JSON schema (top-tier B4), which the local rung's grammar
        holds it to: an object of "items", one per message, a newsletter's a summary and a
        mail's an action and a deadline (or null), numbered only as the messages are."""
        messages = list(params.get("messages") or [])
        numbers = {kind: [int(m["n"]) for m in messages if m["kind"] == kind]
                   for kind in ("newsletter", "mail")}  # fmt: skip
        kinds: list[dict[str, Any]] = []
        if numbers["newsletter"]:
            kinds.append({
                "type": "object",
                "properties": {"n": {"enum": numbers["newsletter"]},
                               "summary": {"type": "string", "minLength": 1}},
                "required": ["n", "summary"], "additionalProperties": False,
            })  # fmt: skip
        if numbers["mail"]:
            kinds.append({
                "type": "object",
                "properties": {"n": {"enum": numbers["mail"]},
                               "action": {"type": ["string", "null"]},
                               "due": {"type": ["string", "null"]}},
                "required": ["n", "action", "due"], "additionalProperties": False,
            })  # fmt: skip
        return {
            "type": "object",
            "properties": {"items": {"type": "array", "items": {"anyOf": kinds},
                                     "minItems": len(messages), "maxItems": len(messages)}},
            "required": ["items"], "additionalProperties": False,
        }  # fmt: skip

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        messages = list(params.get("messages") or [])
        found = read_answer(text, messages)
        found["more"] = bool(params.get("more"))
        if found["more"]:
            found["said"] += " Older unread mail was not read: only the newest is."
        return found


triage_mail = TriageMail()


def _json(text: str) -> Any:
    """The answer's JSON: an object holding "items", or the bare list of items the local model
    often writes instead (measured on golden/mail_triage.yaml: 7 of 9 answers under triage-2),
    inside a code fence or not."""
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON in the answer")
    start = min(starts)
    end = text.rfind("]" if text[start] == "[" else "}")
    if end <= start:
        raise ValueError("the answer's JSON is not closed")
    try:
        found = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        raise ValueError("the answer's JSON cannot be read") from None
    return {"items": found} if isinstance(found, list) else found


def _content(words: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(words) if w.lower() not in _COMMON and len(w) > 2}


def grounded_action(action: str, message_text: str, sender: str = "") -> bool:
    """Most of the action's own words are in the message's subject or body, and every name in it
    is there or the sender's (a name the model made up is not). The sender vouches for a name
    only, never for what is asked: "Send Priya the slides" from Priya's thank-you is not grounded,
    and an action whose only word is its sender's name says nothing to do."""
    have = _content(message_text)
    senders = _content(sender)
    names = {w.lower() for w in _WORD.findall(action)[1:] if w[:1].isupper()}
    if any(name not in have and name not in senders and name not in _COMMON for name in names):
        return False
    wanted = _content(action) - (senders - have)  # words only the sender holds do not count
    if not wanted:
        return False
    return len(wanted & have) >= max(1, round(0.5 * len(wanted)))


def grounded_due(due: str, message_text: str) -> bool:
    return bool(due) and due.lower() in message_text.lower()


# A mail that asks something has the form of a request: a question, a polite ask, or an
# imperative opening a sentence. One that says no answer is needed asks nothing. Measured on
# golden/mail_triage.yaml (2026-10-17): every ask there has one of these forms, and the local
# model gave 4 action items in 18 readings of mails that asked nothing ("View your monthly
# statement" from "your statement is now available").
_ASKING = re.compile(
    r"\?|\b(?:please|kindly|could\s+you|can\s+you|would\s+you|will\s+you|let\s+me\s+know|"
    r"need\s+you\s+to|we\s+need\s+(?:you|your)|make\s+sure|don'?t\s+forget|remember\s+to|"
    r"reminder\s+to|be\s+able\s+to|(?:i|we)'?d\s+appreciate|would\s+appreciate|it\s+would\s+be\s+"
    r"great\s+if|action\s+(?:required|needed)|rsvp|(?:reply|respond)\s+by|your\s+(?:feedback|"
    r"input|approval|signature|response|answer|thoughts)\s+(?:on|by|before|is\s+needed))\b"
    r"|(?:^|[.!;:]\s+)(?:send|call|reply|respond|review|sign|pay|submit|complete|fill|book|"
    r"confirm|approve|update|share|forward|schedule|register|renew|return|join|bring|read|check|"
    r"change|reset|verify|upload|choose|pick|vote|prepare|finish|order|cancel|contact)\b",
    re.IGNORECASE,
)
_NOTHING_ASKED = re.compile(
    r"\bno\s+(?:need\s+to\s+(?:reply|respond|do\s+anything)|action\s+(?:is\s+)?(?:needed|"
    r"required)|reply\s+(?:is\s+)?(?:needed|required))\b",
    re.IGNORECASE,
)


def asks_something(message_text: str) -> bool:
    """Does the mail ask its reader for anything, by its form? (A rule, not the model's say.)"""
    return bool(_ASKING.search(message_text)) and not _NOTHING_ASKED.search(message_text)


def due_from_action(action: str, message_text: str) -> str:
    """The deadline the model wrote into the action instead of "due" ("Book a slot before
    October 30"): the phrase the reminders' rules read as a day, only when the mail holds it."""
    from vesper.memory.reminders import read_due

    reading = read_due(action)
    for start, end in reading.spans:
        phrase = " ".join(action[start:end].split())
        if phrase and phrase.lower() in message_text.lower():
            return phrase
    return ""


def grounded_summary(summary: str, message_text: str) -> bool:
    return all(number in message_text for number in _NUMBER.findall(summary))


def read_answer(text: str, messages: list[Mapping[str, Any]]) -> dict[str, Any]:
    """The model's answer, kept only where grounded in its message; what was dropped, counted."""
    data = _json(text)
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError('the answer has no "items" list')
    by_number = {int(m["n"]): m for m in messages}
    seen: set[int] = set()
    newsletters: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    dropped = 0
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("n"), int):
            continue
        number = item["n"]
        message = by_number.get(number)
        if message is None or number in seen:
            continue
        seen.add(number)
        source = f"{message['subject']} {message['text']}"
        if message["kind"] == "newsletter":
            summary = " ".join(str(item.get("summary") or "").split())[:MAX_SUMMARY]
            if summary and grounded_summary(summary, source):
                newsletters.append({"n": number, "from": message["from"],
                                    "subject": message["subject"], "summary": summary})  # fmt: skip
            elif summary:
                dropped += 1
            continue
        action = " ".join(str(item.get("action") or "").split())[:MAX_ACTION]
        if not action or action.lower() in ("null", "none", "n/a"):
            continue
        if not asks_something(source) or not grounded_action(
            action, source, sender=str(message.get("from") or "")
        ):
            dropped += 1  # a mail that asks nothing, or words that are not the mail's
            continue
        due = " ".join(str(item.get("due") or "").split())
        due = due if grounded_due(due, source) else due_from_action(action, source)
        actions.append({
            "n": number, "action": action, "due": due,
            "from": message["from"], "subject": message["subject"],
            "link": message.get("link", ""),
        })  # fmt: skip
    return assemble(messages, newsletters, actions, dropped)


def assemble(messages: list[Mapping[str, Any]], newsletters: list[dict[str, Any]],
             actions: list[dict[str, Any]], dropped: int) -> dict[str, Any]:  # fmt: skip
    """gmail.triage's result: numbered action items, newsletter summaries, the rest counted."""
    for number, action in enumerate(actions, start=1):
        action["item"] = number
    letters = sum(1 for m in messages if m["kind"] == "newsletter")
    others = len(messages) - letters - len(actions)
    said = (f"{len(messages)} unread: {len(actions)} asking something of you, {letters} "
            f"newsletter{'s' if letters != 1 else ''}, {max(0, others)} other")  # fmt: skip
    said += "." if not dropped else f"; {dropped} suggestion(s) left out: not in their message."
    if actions:
        said += ' Say "make reminders from the action items" to keep them.'
    listed = [f"{a['item']}. {a['action']}" + (f" ({a['due']})" if a["due"] else "")
              + f" - {a['from']}: {a['subject']}" for a in actions]  # fmt: skip
    summaries = [f"{n['from']}: {n['subject']} - {n['summary']}" for n in newsletters]
    return {"said": said, "action_items": listed, "newsletters": summaries, "items": actions,
            "others": max(0, others), "dropped": dropped}  # fmt: skip
