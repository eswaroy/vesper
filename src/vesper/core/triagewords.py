"""Sorting the inbox, and keeping what it found, read by rules (2026-10-17, feature 9 of
documents/engineer-features.md).

- **Sorting** (``gmail.triage``): sort, triage, go through or summarise the owner's inbox, unread
  mail or newsletters, or ask for the action items in their mail: "sort my inbox", "triage my
  email", "summarize my newsletters", "any action items in my inbox". Never files, folders or a
  page, never a search ("search my email for ..."), never sorting by a column ("sort my emails by
  date": a mail program's view, which vesper does not change).
- **Keeping its action items** (``reminders.from_mail``): reminders and action items together, or
  reminders from the mail or the triage: "make reminders from the action items", "turn action
  items 1 and 3 into reminders". The numbers said, else all of them.
"""

import re

_MAILBOX = (
    r"(?:my\s+|the\s+)?(?:inbox|unread\s+(?:e-?mails?|mails?|messages)|e-?mails?|mails?|gmail|"
    r"newsletters)"
)
_TRIAGE = re.compile(
    r"\b(?:sort|triage|go\s+through|summari[sz]e|skim)\s+(?:through\s+)?" + _MAILBOX + r"\b"
    r"|\baction\s+items?\s+(?:in|from)\s+" + _MAILBOX + r"\b"
    r"|\b(?:check|scan)\s+(?:my\s+)?(?:inbox|e-?mails?|mails?)\s+for\s+action\s+items?\b"
    r"|\bwhat\s+do\s+i\s+need\s+to\s+do\s+(?:from|in|about)\s+" + _MAILBOX + r"\b",
    re.IGNORECASE,
)
_NOT_TRIAGE = re.compile(
    r"\b(?:files?|folders?|downloads?|desktop|documents?|photos?|pictures?|search|"
    r"by\s+(?:date|sender|size|name|subject))\b|\bthis\s+(?:article|page|pdf|paper|email|mail)\b",
    re.IGNORECASE,
)
_FROM_MAIL = re.compile(
    r"\b(?:reminders?|remind)\b.*\baction\s+items?\b|\baction\s+items?\b.*\b(?:reminders?|remind)\b"
    r"|\breminders?\b.*\bfrom\s+(?:my\s+|the\s+)?(?:e-?mails?|mails?|inbox|triage)\b",
    re.IGNORECASE | re.DOTALL,
)
_NUMBERS = re.compile(r"\b(?:action\s+)?items?\s+((?:\d{1,2}\s*(?:,|and|&|\s)\s*)*\d{1,2})\b",
                      re.IGNORECASE)  # fmt: skip


def triage_asked(text: str) -> str | None:
    """The words that ask to sort the owner's inbox, or None."""
    if _NOT_TRIAGE.search(text):
        return None
    found = _TRIAGE.search(text)
    return " ".join(found.group(0).lower().split()) if found else None


def from_mail_asked(text: str) -> str | None:
    """The words that ask to keep the last triage's action items as reminders, or None."""
    found = _FROM_MAIL.search(text)
    return " ".join(found.group(0).lower().split())[:80] if found else None


def items(text: str) -> str | None:
    """The numbers said, as "1,3" for "action items 1 and 3"; None for all of them."""
    found = _NUMBERS.search(text)
    if found is None:
        return None
    numbers = sorted({int(n) for n in re.findall(r"\d{1,2}", found.group(1)) if int(n) > 0})
    return ",".join(map(str, numbers)) or None
