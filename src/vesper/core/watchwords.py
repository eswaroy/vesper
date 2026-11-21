"""Watching a page, in the owner's words (2026-11-21; documents/browser-extension.md). Rules only.

"watch https://example.com/pricing for changes", "tell me when https://... changes", "tell me when
the price on https://... drops below 500", "watch the price of https://... until it is under
$40"; "stop watching 3", "stop watching https://..."; "what pages am I watching". The page is
always an address written in the words (the popup and the menu write it in for "this page"):
never a guess, never the owner's files or mail.
"""

import re

_AMOUNT = (
    r"(?P<cur>₹|rs\.?|inr|\$|usd|€|eur|£|gbp)?\s?(?P<amount>\d[\d,]*(?:\.\d{1,2})?)"
    r"\s?(?P<cur2>inr|usd|eur|gbp|rupees|dollars|euros|pounds)?"
)
_BELOW = re.compile(
    rf"\b(?:drops?|falls?|goes|gets|comes)\s+(?:down\s+)?(?:below|under|beneath|to\s+less\s+than)\s+{_AMOUNT}"
    rf"|\b(?:is|becomes|reaches)\s+(?:below|under|less\s+than)\s+{_AMOUNT.replace('?P<', '?P<b_')}"
    rf"|\bbelow\s+{_AMOUNT.replace('?P<', '?P<c_')}",
    re.IGNORECASE,
)
_WATCH = re.compile(
    r"^\s*(?:watch|monitor|track|keep\s+(?:an\s+)?eye\s+on|keep\s+watching)\b"
    r"|^\s*(?:tell|let|ping|alert|notify)\s+me\s+(?:know\s+)?(?:when|if|once)\b",
    re.IGNORECASE,
)
# "watch https://example.com": the address alone, nothing else asked
_BARE = re.compile(r"^\s*(?:watch|monitor|track|keep\s+(?:an\s+)?eye\s+on)\s+\S+\s*[.!]*\s*$",
                   re.IGNORECASE)  # fmt: skip
_CHANGE = re.compile(r"\b(?:change[sd]?|changes|updated?|updates|anything\s+new|is\s+different)\b",
                     re.IGNORECASE)  # fmt: skip
_PRICE = re.compile(r"\b(?:price|cost|costs|priced)\b", re.IGNORECASE)
_STOP = re.compile(
    r"^\s*(?:stop|quit|cancel|end)\s+(?:watching|monitoring|tracking)\s+(?:page\s+|watch\s+)?"
    r"(?:(?:number\s+)?#?(?P<number>\d{1,4})|(?P<rest>\S.*?))\s*[.!]*\s*$"
    r"|^\s*(?:unwatch|remove\s+the\s+watch\s+on)\s+(?:(?:number\s+)?#?(?P<number2>\d{1,4})|"
    r"(?P<rest2>\S.*?))\s*[.!]*\s*$",
    re.IGNORECASE,
)
_LIST = re.compile(
    r"^\s*(?:what|which)\s+(?:pages?|sites?|websites?)\s+(?:am\s+i|are\s+you|is\s+vesper)\s+"
    r"(?:watching|monitoring|tracking)\b"
    r"|^\s*(?:show|list)\s+(?:me\s+)?(?:my\s+|the\s+)?(?:watched|monitored|tracked)\s+(?:pages?|sites?)\b"
    r"|^\s*(?:my\s+)?(?:watched|monitored)\s+pages?\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_CURRENCY = {"₹": "₹", "rs": "₹", "rs.": "₹", "inr": "₹", "rupees": "₹", "$": "$", "usd": "$",
             "dollars": "$", "€": "€", "eur": "€", "euros": "€", "£": "£", "gbp": "£",
             "pounds": "£"}  # fmt: skip


def _url(text: str) -> str | None:
    from vesper.core.parameters import _urls_in

    found = _urls_in(text)
    return found[0] if len(found) == 1 else None


def watch_asked(text: str) -> dict | None:
    """{"url", "kind": "change"|"below", "threshold", "currency"} when the words ask to watch one
    written address; None otherwise."""
    words = " ".join(text.split())
    if not _WATCH.search(words) or _STOP.match(words):
        return None
    url = _url(words)
    if url is None:
        return None
    below = _BELOW.search(words)
    if below is not None and _PRICE.search(words):
        groups = {k.split("_")[-1]: v for k, v in below.groupdict().items() if v}
        amount = float(groups["amount"].replace(",", ""))
        currency = _CURRENCY.get((groups.get("cur") or groups.get("cur2") or "").lower(), "")
        return {"url": url, "kind": "below", "threshold": amount, "currency": currency}
    if _CHANGE.search(words) or _BARE.match(words):
        return {"url": url, "kind": "change", "threshold": None, "currency": ""}
    return None


def stop_asked(text: str) -> str | None:
    """Which watch to stop: its number, or an address; None when the words ask nothing of it."""
    found = _STOP.match(" ".join(text.split()))
    if not found:
        return None
    number = found.group("number") or found.group("number2")
    if number:
        return number
    rest = found.group("rest") or found.group("rest2") or ""
    url = _url(rest)
    return url


def list_asked(text: str) -> str | None:
    return "watching" if _LIST.match(" ".join(text.split())) else None
