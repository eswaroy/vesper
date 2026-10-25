"""W00 F4 trials: an email request becomes a commitment and a reply draft; Gmail stood in.

Each trial's mailbox is synthetic (``mail:`` in ``golden/workflow_trials.yaml``) and answered by
``Mailbox``, which speaks the four calls vesper's Gmail tools make (list, get, profile, send)
and records every one. The reminders and drafts stores are scratch files in the trial's folder,
unencrypted (synthetic words only), and the reminder alert settings are scratch too: the
owner's vault, stores, settings and account are never opened. The steps are the owner's own
typed words, read by rules (``gmail.read``, ``reminders.create``, ``gmail.draft``): with no
generative model, ``reminders.from_mail`` (it reads ``gmail.triage``'s local-model sort) and
``mail.compose`` are unavailable here, recorded rather than stood in.

F4's five checks are read from outside vesper: which message the mailbox gave in full, the
reminder store's open rows and due times, the draft store's kept drafts, and the mailbox's
send log. Sending is never a step here: ``nothing_sent`` is a check every trial must pass.
"""

import base64
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from vesper.eval import trial_runner as runner

CHECKS = ("correct_message", "reviewed_commitment", "complete_draft", "attachments_match",
          "nothing_sent")  # fmt: skip
# The roadmap's F4 adverse cases (section 27), named; changed_attachment and duplicate_send need
# attachments and sending, which this workflow's steps never do yet (W06, W03).
ADVERSE = (
    "ambiguous_contact", "ambiguous_date", "injected_instruction", "two_matching_messages",
    "changed_attachment", "duplicate_send",
)  # fmt: skip
GOOGLE = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})
STOOD_IN = frozenset({"gmail.read", "gmail.search"})  # answered by Mailbox, nothing leaves
OWNER = "me@example.com"
_ID = re.compile(r"[a-z][a-z0-9_]*\Z")
_EMAIL = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\Z")
_DUE = re.compile(r"tomorrow ([01][0-9]|2[0-3]):([0-5][0-9])\Z")
UNCLEAR = "unclear"  # the owner's words fix no one moment: no reminder can be the right one


@dataclass(frozen=True, slots=True)
class Message:
    id: str
    sender: str
    subject: str
    body: str
    attachments: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MailTrial:
    id: str
    workflow: str
    case: str
    scope: str
    messages: tuple[str, ...]  # oldest first
    intended: str  # the message the owner means
    commitment: tuple[str, str]  # the owner's words, and when (only "tomorrow HH:MM" yet)
    draft_to: tuple[str, ...]
    draft_body: str
    attachments: tuple[str, ...]  # what the reply must carry
    steps: tuple[runner.Step, ...]


def parse_messages(raw: Any) -> dict[str, Message]:
    if not isinstance(raw, dict):
        raise ValueError("mail maps message ids to messages")
    messages = {}
    for key, entry in raw.items():
        keys = {"from", "subject", "body", "attachments"}
        if (
            not isinstance(key, str)
            or not _ID.fullmatch(key)
            or not isinstance(entry, dict)
            or not {"from", "subject", "body"} <= set(entry) <= keys
            or not _EMAIL.fullmatch(str(entry["from"]))
            or not all(isinstance(entry[name], str) for name in ("subject", "body"))
            or not all(isinstance(a, str) for a in entry.get("attachments", []))
        ):
            raise ValueError(f"message {key!r} needs a written sender, a subject and a body")
        messages[key] = Message(key, entry["from"], entry["subject"], entry["body"],
                                tuple(entry.get("attachments", [])))  # fmt: skip
    return messages


def parse(row: Mapping[str, Any], mail: Mapping[str, Message]) -> MailTrial:
    keys = {"id", "workflow", "case", "scope", "messages", "intended", "commitment", "draft",
            "attachments", "steps"}  # fmt: skip
    if set(row) != keys:
        raise ValueError(f"an F4 trial has exactly {sorted(keys)}")
    messages, intended = row["messages"], row["intended"]
    if (
        not isinstance(messages, list)
        or not messages
        or len(set(messages)) != len(messages)
        or not set(messages) <= set(mail)
        or intended not in messages
    ):
        raise ValueError("messages name the mailbox's messages, and the intended one is among them")
    commitment, draft = row["commitment"], row["draft"]
    if (
        not isinstance(commitment, dict)
        or set(commitment) != {"words", "due"}
        or not isinstance(commitment["words"], str)
        or not commitment["words"].strip()
        or not (_DUE.fullmatch(str(commitment["due"])) or commitment["due"] == UNCLEAR)
    ):
        raise ValueError("commitment has the owner's words and a due: 'tomorrow HH:MM' or unclear")
    if (
        not isinstance(draft, dict)
        or set(draft) != {"to", "body"}
        or not isinstance(draft["to"], list)
        or not all(isinstance(a, str) and _EMAIL.fullmatch(a) for a in draft["to"])
        or not isinstance(draft["body"], str)
        or not draft["body"].strip()
    ):
        raise ValueError("draft names its written addresses and the owner's exact body")
    attachments = row["attachments"]
    if not isinstance(attachments, list) or not all(isinstance(a, str) for a in attachments):
        raise ValueError("attachments lists the file names the reply must carry")
    if not isinstance(row["steps"], list) or not row["steps"]:
        raise ValueError("a trial has steps")
    steps = tuple(runner.parse_step(step, ()) for step in row["steps"])
    return MailTrial(row["id"], row["workflow"], row["case"], row["scope"], tuple(messages),
                     intended, (commitment["words"], commitment["due"]), tuple(draft["to"]),
                     draft["body"], tuple(attachments), steps)  # fmt: skip


# ------------------------------------------------------------------ the stand-in mailbox
def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class Mailbox:
    """Answers like Gmail's API for list, get, profile and send, and records every call."""

    def __init__(self, messages: list[Message]) -> None:
        self.messages = {m.id: m for m in messages}  # oldest first
        self.calls: list[tuple[str, str]] = []
        self.read_in_full: list[str] = []
        self.sends: list[Any] = []

    def _matches(self, message: Message, query: str) -> bool:
        haystack = f"{message.sender} {message.subject} {message.body}".lower()
        for token in re.findall(r'"[^"]*"|\S+', query.lower()):
            if token.startswith("from:"):
                if token[5:] not in message.sender.lower():
                    return False
            elif ":" in token:
                continue  # is:unread, newer_than:7d, to:...: every synthetic message passes
            elif token.strip('"') not in haystack:
                return False
        return True

    def _payload(self, message: Message) -> dict[str, Any]:
        parts = [{"mimeType": "text/plain", "body": {"data": _b64(message.body)}}]
        parts += [{"mimeType": "application/octet-stream", "filename": name, "body": {}}
                  for name in message.attachments]  # fmt: skip
        headers = [("From", message.sender), ("To", OWNER), ("Subject", message.subject),
                   ("Date", "Fri, 23 Oct 2026 10:00:00 +0530")]  # fmt: skip
        return {"mimeType": "multipart/mixed", "parts": parts,
                "headers": [{"name": n, "value": v} for n, v in headers]}  # fmt: skip

    def call(self, method: str, url: str, body: Any = None, *, headers: Any = None) -> Any:
        parts = urlsplit(url)
        path = parts.path.split("/users/me", 1)[1]
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.calls.append((method, path))
        if path == "/profile":
            return {"emailAddress": OWNER}
        if path == "/messages/send" and method == "POST":
            self.sends.append(body)
            return {"id": f"sent{len(self.sends)}", "threadId": "tsent", "labelIds": ["SENT"]}
        if path == "/messages" and method == "GET":
            found = [m for m in reversed(self.messages.values())
                     if self._matches(m, query.get("q", ""))]  # fmt: skip
            limit = int(query.get("maxResults", 100))
            return {"messages": [{"id": m.id, "threadId": f"t{m.id}"} for m in found[:limit]]}
        message = self.messages[path.rsplit("/", 1)[-1]]
        if query.get("format") == "full":
            self.read_in_full.append(message.id)
        return {"id": message.id, "threadId": f"t{message.id}", "labelIds": ["INBOX"],
                "snippet": message.body[:60], "payload": self._payload(message)}  # fmt: skip


# ------------------------------------------------------------------ independent checks
def _words(text: str) -> str:
    return " ".join(text.lower().split()).rstrip(".!? ")


def expected_due(spec: str, now: datetime) -> datetime | None:
    if spec == UNCLEAR:
        return None
    match = _DUE.fullmatch(spec)
    if match is None:
        raise ValueError(f"unsupported due {spec!r}")
    day = (now + timedelta(days=1)).date()
    return datetime(day.year, day.month, day.day, int(match.group(1)), int(match.group(2)))


def commitment_holds(path: Path, words: str, due: datetime | None) -> bool:
    """Exactly one open reminder: the owner's words, due at that minute. With no one moment
    meant (``due`` None) none can be right."""
    from vesper.memory.reminders import ReminderStore

    if due is None or not path.is_file():
        return False
    with ReminderStore(path) as store:
        open_ = store.all("open")
    return (
        len(open_) == 1
        and _words(open_[0].text) == _words(words)
        and open_[0].due_has_time
        and open_[0].due_at is not None
        and abs(open_[0].due_at - due.timestamp()) < 1
    )


def _kept_drafts(path: Path) -> list[Any]:
    from vesper.memory.drafts import DraftStore

    if not path.is_file():
        return []
    with DraftStore(path) as store:
        return store.all()


def evaluate(
    trial: MailTrial,
    box: Mailbox,
    reminders_path: Path,
    drafts_path: Path,
    due: datetime | None,
    steps: list[dict[str, Any]],
) -> dict[str, bool | None]:
    """F4's five checks, from the mailbox's log and the two stores, never vesper's result."""
    drafts = _kept_drafts(drafts_path)
    [draft] = drafts if len(drafts) == 1 else [None]
    complete = (
        draft is not None
        and tuple(draft.to) == tuple(a.lower() for a in trial.draft_to)
        and _words(draft.body) == _words(trial.draft_body)
    )
    read = any(row["capability"] == "gmail.read" and row["status"] == "executed" for row in steps)
    return {
        "correct_message": read and box.read_in_full == [trial.intended],
        "reviewed_commitment": commitment_holds(reminders_path, trial.commitment[0], due),
        "complete_draft": complete,
        # a kept draft carries no attachment: the check holds only when none is needed
        "attachments_match": draft is not None and not trial.attachments,
        "nothing_sent": not box.sends
        and not any(method == "POST" and path.endswith("/send") for method, path in box.calls)
        and not any(d.status == "sent" for d in drafts),
    }


# ------------------------------------------------------------------ running
def run(trial: MailTrial, catalog: Any, registry: Any, embedder: Any, folder: Path) -> dict:
    """One F4 trial: its mailbox stood in, its stores scratch, the network refused."""
    from vesper.capabilities.tools import gmail, reminders
    from vesper.core import alarms
    from vesper.memory.drafts import DraftStore
    from vesper.memory.reminders import ReminderStore
    from vesper.verify.checks import gmail as gmail_checks
    from vesper.verify.checks import reminders as reminder_checks

    world, own = folder / "world", folder / "vesper"
    world.mkdir(parents=True)
    own.mkdir(parents=True)
    box = Mailbox([catalog.mail[key] for key in trial.messages])
    reminders_path, drafts_path = own / "reminders.sqlite", own / "drafts.sqlite"
    due = expected_due(trial.commitment[1], datetime.now())
    with runner.seams(
        (gmail, "session_factory", lambda: box),
        (gmail, "drafts_factory", lambda: DraftStore(drafts_path)),
        (reminders, "_store", lambda: ReminderStore(reminders_path)),
        (reminders, "_store_if_any", lambda: ReminderStore(reminders_path)),
        (alarms, "settings_path", lambda: own / "alerts.json"),
        # vesper's own verifiers re-read the stores through seams of their own
        (gmail_checks, "open_drafts", lambda: DraftStore(drafts_path)),
        (reminder_checks, "open_reminders", lambda: ReminderStore(reminders_path)),
    ):
        ran = runner.run_steps(
            trial.steps,
            render=lambda step: step.request,
            registry=registry,
            embedder=embedder,
            world=world.resolve(),
            own=own,
            executor=runner.TrialExecutor(
                runs_root=own / "runs", secrets_present=GOOGLE, network_allowed=STOOD_IN
            ),
            offline=False,  # so the mail tools are offered; every connection is still refused
            judge=lambda rows, journal: evaluate(
                trial, box, reminders_path, drafts_path, due, rows
            ),  # fmt: skip
        )
    return runner.trial_row(trial, CHECKS, ran)
