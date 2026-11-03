"""Checks for ``gmail.*`` (2026-10-09). A check sends nothing: it holds a result to its own
promises (a listing no longer than asked, links into Gmail, no CRITICAL value left in what is
shown), reads the drafts store back, and compares a sent message with Google's own read-back.

Two goal checks (W01, ``verify/goal.py``), on whether the request a mail step served is met,
each found by W00's F4 trials passing every check above: ``mail_read_is_the_one_meant`` (the
newest of several matching messages may not be the one meant) and ``draft_attachment_holds``
(a draft that says something is attached, kept with nothing attached)."""

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from vesper.verify.contract import CheckContext, CheckResult, check
from vesper.verify.goal import Finding, GoalContext, goal_check


def open_drafts() -> Any:
    """The drafts store (the seam the tests replace)."""
    from vesper.memory.drafts import DraftStore, store_key

    return DraftStore(key=store_key())


def _in_gmail(url: Any) -> bool:
    parts = urlsplit(str(url or ""))
    return parts.scheme == "https" and parts.hostname == "mail.google.com"


def _critical(text: str) -> list[str]:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity

    result = EgressGate(Redactor()).classify(text)
    return list(result.kinds) if result.level is Sensitivity.CRITICAL else []


@check("mail_results_hold")
def mail_results_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """At most what was asked for, each a message with a subject and a link into Gmail, once,
    and nothing CRITICAL left in what is shown."""
    items = result.get("results")
    if not isinstance(items, list):
        return CheckResult.failed("results is not a list")
    problems = []
    if result.get("count") != len(items):
        problems.append(f"reports {result.get('count')} results, holds {len(items)}")
    if len(items) > int(params.get("max_results", 10)):
        problems.append(f"{len(items)} messages, more than asked for")
    ids = [item.get("id") for item in items if isinstance(item, Mapping)]
    if len(set(ids)) != len(ids):
        problems.append("a message is listed twice")
    for position, item in enumerate(items, start=1):
        if not isinstance(item, Mapping) or not str(item.get("title") or "").strip():
            problems.append(f"message {position} has no subject line")
        elif not _in_gmail(item.get("url")):
            problems.append(f"message {position} does not link into Gmail")
        elif kinds := _critical(f"{item.get('title')}\n{item.get('detail')}"):
            problems.append(f"message {position} shows {', '.join(kinds)} unmasked")
    if problems:
        return CheckResult.failed("; ".join(problems[:5]), repairable=False)
    return CheckResult.ok(f"{len(items)} message(s), each linked into Gmail, nothing CRITICAL")


@check("mail_message_holds")
def mail_message_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """One message, linked into Gmail, its headers present and nothing CRITICAL left."""
    problems = []
    if not str(result.get("id") or ""):
        problems.append("no message id")
    if not _in_gmail(result.get("link")):
        problems.append("no link into Gmail")
    if not isinstance(result.get("body"), str):
        problems.append("no text")
    shown = "\n".join(str(result.get(k) or "") for k in ("from", "to", "subject", "body"))
    if kinds := _critical(shown):
        problems.append(f"it shows {', '.join(kinds)} unmasked")
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok("one message, linked into Gmail, nothing CRITICAL shown")


@check("draft_is_kept")
def draft_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The draft is in the store, word for word, to the people asked."""
    draft_id = result.get("draft_id")
    if not isinstance(draft_id, int):
        return CheckResult.failed("the result names no draft")
    with open_drafts() as store:
        kept = store.get(draft_id)
    if kept is None:
        return CheckResult.failed(f"draft {draft_id} is not in the store")
    from vesper.memory.contacts import resolve_recipients

    wanted = resolve_recipients([str(a).strip().lower() for a in params.get("to") or []])
    problems = []
    if list(kept.to) != list(dict.fromkeys(wanted)):
        problems.append("it is not to the people asked")
    if kept.body != str(params.get("body") or "").strip():
        problems.append("its words are not the words asked for")
    if kept.status != "kept":
        problems.append(f"it is {kept.status}, not kept")
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok(f"draft {draft_id} is kept, word for word")


@check("mail_sent_as_confirmed")
def mail_sent_as_confirmed(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Gmail's own read-back: in Sent, with the subject and every recipient confirmed."""
    sent = result.get("sent")
    if not isinstance(sent, list) or len(sent) != 1 or not isinstance(sent[0], Mapping):
        return CheckResult.failed("the result does not hold exactly one sent message")
    message, confirmed = sent[0], sent[0].get("confirmed") or {}
    if confirmed.get("error"):
        return CheckResult.failed(f"Gmail could not be asked back: {confirmed['error']}")
    problems = []
    if "SENT" not in (confirmed.get("labels") or []):
        problems.append("Gmail does not list it as sent")
    if str(confirmed.get("subject") or "") != str(message.get("subject") or ""):
        problems.append("Gmail holds another subject than the one confirmed")
    from email.utils import getaddresses

    to = {a.lower() for _, a in getaddresses([str(confirmed.get("to") or "")])}
    wanted = {p.lower() for p in message.get("to") or []}
    if not wanted or to != wanted:
        problems.append("Gmail does not list exactly the confirmed recipients")
    if confirmed.get("cc") or confirmed.get("bcc"):
        problems.append("Gmail lists additional recipients that were not confirmed")
    if not re.fullmatch(r"[0-9a-f]{64}", str(message.get("body_sha256") or "")):
        problems.append("the result has no usable message-body evidence")
    else:
        if confirmed.get("body_sha256") != message["body_sha256"]:
            problems.append("Gmail holds different message words")
        if confirmed.get("message") != message.get("message"):
            problems.append("Gmail returned a different message ID")
        if confirmed.get("attachments") != message.get("attachments", []):
            problems.append("Gmail does not hold the exact selected attachments")
        if message.get("thread") and confirmed.get("thread") != message["thread"]:
            problems.append("Gmail placed the reply in a different thread")
        if params.get("body"):
            from vesper.capabilities.actions.gmail import body_digest

            if body_digest(str(params["body"]).strip()) != message["body_sha256"]:
                problems.append("the sent words are not the requested words")
            if " ".join(str(params.get("subject") or "").split()) != message.get("subject"):
                problems.append("the sent subject is not the requested subject")
        given_to = params.get("to") or []
        if (
            given_to
            and all(p != "me" and not p.startswith("contact:") for p in given_to)
            and {p.strip().lower() for p in given_to} != wanted
        ):
            problems.append("the sent recipients are not the requested recipients")
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok("Gmail lists it as sent, to everyone confirmed, with that subject")


# -------------------------------------------------- mail.compose / .revise / .show_draft
@check("email_text_is_usable")
def email_text_is_usable(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """A model's email (model.compose_email, model.revise_email), before it is kept: a one-line
    subject, a body of real words, within the store's sizes, and no email address in it (the
    model is told never to write one; an address it made up must never reach a draft). Every
    failure is repairable: told why, the model can fix it."""
    from vesper.core.eventwords import EMAIL
    from vesper.memory.drafts import MAX_BODY, MAX_SUBJECT

    subject, body = result.get("subject"), result.get("body")
    if not isinstance(subject, str) or not subject.strip() or "\n" in subject.strip():
        return CheckResult.failed("the subject must be one line of words", repairable=True)
    if not isinstance(body, str) or len(body.split()) < 3:
        return CheckResult.failed("the email has no body to speak of", repairable=True)
    if len(subject) > MAX_SUBJECT or len(body) > MAX_BODY:
        return CheckResult.failed(
            f"keep the subject under {MAX_SUBJECT} and the body under {MAX_BODY:,} characters",
            repairable=True,
        )
    if EMAIL.search(subject) or EMAIL.search(body):
        return CheckResult.failed("it contains an email address; write none", repairable=True)
    if body.lstrip().lower().startswith("subject:"):
        return CheckResult.failed('the body repeats a "Subject:" line', repairable=True)
    return CheckResult.ok("a one-line subject and a body of words, with no address in them")


@check("draft_is_as_shown")
def draft_is_as_shown(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """mail.show_draft: the draft shown is in the store, and every word of its body was shown."""
    number = result.get("draft_number")
    if not isinstance(number, int):
        return CheckResult.failed("the result names no draft")
    with open_drafts() as store:
        kept = store.get(number)
    if kept is None:
        return CheckResult.failed(f"draft {number} is not in the store")
    if kept.body not in str(result.get("done") or ""):
        return CheckResult.failed("the words shown are not the draft's words", repairable=False)
    return CheckResult.ok(f"draft {number} shown as kept")


@check("draft_change_is_kept")
def draft_change_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """mail.update_draft: the draft now holds exactly the changed words, and its earlier
    version is kept (``vesper drafts revert N``): a change that cannot be put back is not one."""
    number = result.get("draft_number")
    if not isinstance(number, int):
        return CheckResult.failed("the result names no draft")
    with open_drafts() as store:
        kept = store.get(number)
        versions = store.versions(number)
    if kept is None:
        return CheckResult.failed(f"draft {number} is not in the store")
    problems = []
    if kept.body != str(params.get("body") or "").strip():
        problems.append("its words are not the changed words")
    if kept.subject != " ".join(str(params.get("subject") or "").split()):
        problems.append("its subject is not the changed subject")
    if not versions:
        problems.append("its earlier version was not kept")
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok(f"draft {number} changed, its earlier version kept")


@check("email_is_grounded")
def email_is_grounded(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """A model's email names no time, day, date, number or person the person did not give:
    each must be in their words (``brief``; or the draft and the ``change``), else it is a
    [to fill in: ...] mark. Repairable: told which, the model can mark them. Found live
    2026-10-10, when the local model invented a doctor's name, a time and a signature."""
    from vesper.capabilities.models.mail import ungrounded

    own = [str(params.get(key) or "") for key in ("brief", "subject", "body", "change")]
    found = ungrounded(str(result.get("subject") or ""), str(result.get("body") or ""), *own)
    if found:
        named = ", ".join(f'"{item}"' for item in found[:6])
        return CheckResult.failed(
            f"it names {named}, which the person did not say: write [to fill in: ...] in "
            "place of each, and invent nothing",
            repairable=True,
        )
    return CheckResult.ok("every time, day, number and name in it is the person's own")


# ------------------------------------------------------------------ W01: goal checks
# gmail.read asks for at most 5 matches (tools/gmail._ids): 5 means "5 or more".
_READ_LIMIT = 5
# Words that say a file goes with the message. "PFA" is "please find attached".
_SAYS_ATTACHED = re.compile(
    r"\b(?:attached|attaching|attachments?|enclosed|enclosing|pfa)\b", re.IGNORECASE
)


@goal_check("mail_read_is_the_one_meant")
def mail_read_is_the_one_meant(
    result: Mapping[str, Any], params: Mapping[str, Any], context: GoalContext
) -> list[Finding]:
    """gmail.read: the newest message of several matching may not be the one meant. The words
    cannot tell which; "say more" can. A read from before the count was kept says nothing."""
    matched = result.get("matched")
    if not isinstance(matched, int) or isinstance(matched, bool) or matched < 1:
        return []
    label = "the message you meant"
    if matched == 1:
        return [Finding("mail_read_is_the_one_meant", label, True, "the only message matching")]
    many = f"{matched} or more" if matched >= _READ_LIMIT else str(matched)
    return [Finding("mail_read_is_the_one_meant", label, None,
                    f"{many} messages matched and the newest was read: say more to read "
                    "another")]  # fmt: skip


@goal_check("draft_attachment_holds")
def draft_attachment_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: GoalContext
) -> list[Finding]:
    """gmail.draft: a draft that says something is attached. A draft kept on this machine never
    carries a file, so what it says is not so; a draft that mentions none is not judged here."""
    if not _SAYS_ATTACHED.search(str(params.get("body") or "")):
        return []
    said = "the draft says something is attached; a draft vesper keeps has none"
    return [Finding("draft_attachment_holds", "the attachment the draft mentions", False, said)]
