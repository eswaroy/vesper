"""Checks for ``gmail.*`` (2026-10-09). A check sends nothing: it holds a result to its own
promises (a listing no longer than asked, links into Gmail, no CRITICAL value left in what is
shown), reads the drafts store back, and compares a sent message with Google's own read-back."""

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from vesper.verify.contract import CheckContext, CheckResult, check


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
    wanted = [str(a).strip().lower() for a in params.get("to") or []]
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
    to = str(confirmed.get("to") or "").lower()
    missing = [person for person in message.get("to") or [] if person.lower() not in to]
    if missing:
        problems.append(f"Gmail does not list {', '.join(missing)} as recipients")
    if problems:
        return CheckResult.failed("; ".join(problems), repairable=False)
    return CheckResult.ok("Gmail lists it as sent, to everyone confirmed, with that subject")
