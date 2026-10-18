"""Keeping the reminders in step with Google Tasks, read by rules (2026-10-17, feature 9 of
documents/engineer-features.md).

A sync is asked with a verb that keeps two places in step (sync, push, copy, mirror, update,
bring, pull, import) and the words "Google Tasks", and either the verb is sync itself or the words
name the reminders: "sync my reminders with google tasks", "push my reminders to google tasks",
"bring my google tasks into my reminders", "sync google tasks". One task to add is not a sync
("add buy milk to google tasks": that is a reminder, then a sync), and a question about Google
Tasks is a question.
"""

import re

_SYNC_VERB = r"(?:sync|synchroni[sz]e|push|copy|mirror|update|bring|pull|import)"
_TASKS = r"google\s+tasks?(?:\s+list)?"
_SYNC = re.compile(
    rf"\b{_SYNC_VERB}\b.{{0,60}}?\b{_TASKS}\b|\b{_TASKS}\b.{{0,60}}?\b(?:sync|synchroni[sz]e|"
    r"in\s+step|up\s+to\s+date)\b",
    re.IGNORECASE | re.DOTALL,
)
_SYNC_ITSELF = re.compile(r"\b(?:sync|synchroni[sz]e|in\s+step)\b", re.IGNORECASE)
_REMINDERS = re.compile(r"\breminders?\b", re.IGNORECASE)
_QUESTION = re.compile(r"^\s*(?:how|what|why|which|is|are|does|can\s+google)\b", re.IGNORECASE)


_NAMED = re.compile(r"\bgoogle\s+tasks?\b", re.IGNORECASE)


def names_google_tasks(text: str) -> bool | None:
    """True when the words name Google Tasks ("add buy milk to google tasks"), else None."""
    return True if _NAMED.search(text) else None


def sync_asked(text: str) -> str | None:
    """The words that ask to keep the reminders and Google Tasks in step, or None."""
    if _QUESTION.search(text):
        return None
    found = _SYNC.search(text)
    if found is None or not (_SYNC_ITSELF.search(text) or _REMINDERS.search(text)):
        return None
    return " ".join(found.group(0).lower().split())[:80]
