"""Checks for sorting the inbox (2026-10-17, feature 9 of the engineer features): ``gmail.unread``,
``model.triage_mail`` and ``reminders.from_mail``.

Re-derived, never trusted: the fetched messages are numbered in order and cut to the local model's
budget; every action item kept names a message that was read, and its deadline is written in it;
every reminder said to be made is in the store with the action item's words.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("unread_holds")
def unread_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gmail.unread: numbered 1..n in order, each a mail or a newsletter, cut to its budget."""
    from vesper.capabilities.tools.mailtriage import MAIL_CHARS, MAX_MESSAGES, NEWSLETTER_CHARS

    messages = result.get("messages") or []
    if len(messages) != result.get("count") or len(messages) > MAX_MESSAGES:
        return CheckResult.failed("the messages and their count do not agree")
    for number, message in enumerate(messages, start=1):
        if not isinstance(message, Mapping) or message.get("n") != number:
            return CheckResult.failed("the messages are not numbered in order")
        kind = message.get("kind")
        if kind not in ("mail", "newsletter"):
            return CheckResult.failed(f"message {number} is neither a mail nor a newsletter")
        cap = NEWSLETTER_CHARS if kind == "newsletter" else MAIL_CHARS
        # masking can lengthen a span ("[PII:payment_card]"), never by more than a few dozen
        if len(str(message.get("text") or "")) > cap + 200:
            return CheckResult.failed(f"message {number}'s text is past its budget")
    return CheckResult.ok(f"{len(messages)} message(s), numbered, within the budget")


@check("triage_holds")
def triage_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """model.triage_mail: each kept action item names a mail that was read, its deadline is
    written there, and the items are numbered 1..n."""
    messages = {int(m["n"]): m for m in params.get("messages") or [] if isinstance(m, Mapping)}
    items = result.get("items") or []
    for number, item in enumerate(items, start=1):
        if not isinstance(item, Mapping) or item.get("item") != number:
            return CheckResult.failed("the action items are not numbered in order")
        message = messages.get(int(item.get("n") or 0))
        if message is None or message.get("kind") != "mail":
            return CheckResult.failed(f"action item {number} names no mail that was read")
        due = str(item.get("due") or "")
        source = f"{message.get('subject', '')} {message.get('text', '')}".lower()
        if due and due.lower() not in source:
            return CheckResult.failed(f"action item {number}'s deadline is not in its message",
                                      repairable=True)  # fmt: skip
    if len(result.get("action_items") or []) != len(items):
        return CheckResult.failed("the action items said and kept do not agree")
    return CheckResult.ok(f"{len(items)} action item(s), each in its own message")


@check("reminders_from_mail_hold")
def reminders_from_mail_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """reminders.from_mail: every reminder said to be made is in the store, open, as said."""
    from vesper.capabilities.tools import mailtriage

    made = result.get("reminders") or []
    ids = result.get("reminder_ids") or []
    if [r.get("id") for r in made] != ids:
        return CheckResult.failed("the reminders said and their numbers do not agree")
    store = mailtriage._reminders()
    try:
        for reminder in made:
            kept = store.get(int(reminder["id"]))
            if kept is None or kept.text != reminder.get("text") or kept.status != "open":
                return CheckResult.failed(f"reminder {reminder['id']} is not kept as said")
    finally:
        store.close()
    return CheckResult.ok(f"{len(made)} reminder(s) kept, read back")
