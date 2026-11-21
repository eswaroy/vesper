"""Watching a page for a change or a price (2026-11-21; documents/browser-extension.md).

``web.watch`` reads the page once now (``web.get``: the egress gate on the address, public
addresses only, the page cut to its main text by the same cleaner ``web.fetch_clean`` uses) and
keeps a baseline: a hash of each line, and for a price the first amount written with a currency
on the page, said back so the owner can see what is followed. ``web.unwatch`` stops one;
``web.watches`` lists them. The attention source ``attention.pagewatch`` (off until enabled) reads
each again every half hour and says once when it changed, or when the price is below the
amount: "The price on amazon.in is now ₹52,999, below your ₹54,999." Never a logged-in page (the
browser's cookies are never used), never the page's words in a notice beyond its site and price.
"""

import hashlib
import re
import time
from typing import Any
from urllib.parse import urlsplit

from vesper.capabilities.errors import CapabilityError, PreconditionError

CHANGED_SHARE = 0.03  # at least this share of the lines differ (a clock or a counter is not news)
MIN_CHANGED_LINES = 2
# An amount: groups of digits split by "," "." or a no-break space (52,999; 1,23,456; 1.234,56;
# 12 500), and at most two decimals after the last "," or "." (9,99 is nine ninety-nine).
_PRICE = re.compile(
    r"(?P<cur>₹|Rs\.?|INR|US\$|\$|USD|€|EUR|£|GBP)\s?"
    r"(?P<amount>\d{1,3}(?:[,.\u00a0\u202f]\d{3}|,\d{2}(?=,\d))*(?:[.,]\d{1,2}(?!\d))?"
    r"|\d+(?:[.,]\d{1,2}(?!\d))?)",
)
_GROUPING = re.compile(r"[,.\u00a0\u202f]")
_SYMBOL = {"₹": "₹", "rs": "₹", "rs.": "₹", "inr": "₹", "$": "$", "us$": "$", "usd": "$",
           "€": "€", "eur": "€", "£": "£", "gbp": "£"}  # fmt: skip


def _host(url: str) -> str:
    return (urlsplit(url).hostname or url).removeprefix("www.")


def read(url: str, *, client: Any = None, resolve: Any = None) -> tuple[str, str]:
    """(title, main text) of the page at ``url``, through ``web.get`` and its cleaner."""
    from vesper.capabilities.tools import web

    owned = client is None
    client = client or web.open_client("text/html, text/plain;q=0.9, */*;q=0.1")
    try:
        fetched = web.get(client, url, resolve=resolve, check_type=web._check_type)
    finally:
        if owned:
            client.close()
    title, text = web._clean(fetched.body, fetched.content_type, fetched.url)
    if not text.strip():
        raise PreconditionError(f"{_host(url)} has no main text to watch (it may be built by "
                                "scripts in the browser, which vesper does not run)")  # fmt: skip
    return title, text


def lines_of(text: str) -> list[str]:
    """A short hash of each non-empty line, in order."""
    found = []
    for line in text.splitlines():
        flat = " ".join(line.split())
        if flat:
            found.append(hashlib.sha256(flat.encode("utf-8")).hexdigest()[:16])
    return found


def prices(text: str) -> list[tuple[str, float]]:
    """Every amount written with a currency, in the page's order: (symbol, value)."""
    found = []
    for match in _PRICE.finditer(text):
        amount = match.group("amount")
        decimal = re.search(r"[.,](\d{1,2})$", amount)
        whole = amount[: decimal.start()] if decimal else amount
        raw = _GROUPING.sub("", whole) + (f".{decimal.group(1)}" if decimal else "")
        try:
            found.append((_SYMBOL.get(match.group("cur").lower(), match.group("cur")), float(raw)))
        except ValueError:
            continue
    return found


def changed(before: list[str], after: list[str]) -> int:
    """How many lines are new or gone; 0 when the change is too small to be news."""
    added = len(set(after) - set(before))
    gone = len(set(before) - set(after))
    total = max(len(before), len(after), 1)
    moved = added + gone
    return moved if moved >= MIN_CHANGED_LINES and moved / total >= CHANGED_SHARE else 0


def _money(currency: str, value: float) -> str:
    return f"{currency}{value:,.2f}".replace(".00", "")


# ------------------------------------------------------------------ the capabilities
def watch(asked: str = "") -> dict[str, Any]:
    from vesper.core import watchwords
    from vesper.memory import pagewatch

    found = watchwords.watch_asked(asked)
    if found is None:
        raise PreconditionError('say the page\'s address and what to watch for: "watch '
                                'https://example.com/pricing for changes"')  # fmt: skip
    url = found["url"]
    title, text = read(url)
    lines = lines_of(text)
    price = None
    currency = found["currency"]
    if found["kind"] == "below":
        written = prices(text)
        if currency:
            written = [p for p in written if p[0] == currency] or written
        if not written:
            raise PreconditionError(f"I found no price written on {_host(url)}, so I cannot watch "
                                    "one there")  # fmt: skip
        currency, price = written[0][0], written[0][1]
    try:
        with pagewatch.WatchStore(key=pagewatch.store_key()) as store:
            kept = store.add(url, found["kind"], lines=lines, price=price,
                             threshold=found["threshold"], currency=currency or "")  # fmt: skip
    except ValueError as error:
        raise CapabilityError(str(error)) from None
    if kept.kind == "below":
        said = (f"Watching {_host(url)}: its first price is {_money(currency, price or 0)}; I'll "
                f"say when it is below {_money(currency, kept.threshold or 0)}.")  # fmt: skip
        if price is not None and kept.threshold is not None and price < kept.threshold:
            said += " It already is."
    else:
        said = f"Watching {_host(url)} ({len(lines)} lines): I'll say when it changes."
    said += (" Checked every half hour while vesper runs, once you switch on "
             "`vesper triggers enable attention.pagewatch`. "
             f'"stop watching {kept.id}" stops it.')  # fmt: skip
    return {"watching": url, "title": title, "kind": kept.kind, "watch_id": kept.id,
            "price": price, "threshold": kept.threshold, "currency": currency,
            "said": said}  # fmt: skip


def unwatch(asked: str = "") -> dict[str, Any]:
    from vesper.core import watchwords
    from vesper.memory import pagewatch

    which = watchwords.stop_asked(asked)
    if not which:
        raise PreconditionError('say which: "stop watching 2", or the page\'s address')
    store = pagewatch.open_if_any(key=pagewatch.store_key())
    if store is None:
        raise PreconditionError("no page is watched")
    with store:
        targets = ([store.get(int(which))] if which.isdigit()
                   else [w for w in store.watching() if w.url == which])  # fmt: skip
        targets = [w for w in targets if w is not None and w.state == "watching"]
        if not targets:
            raise PreconditionError(f"no page is watched as {which}: \"what pages am I watching\" "
                                    "lists them")  # fmt: skip
        for target in targets:
            store.stop(target.id)
        left = [w.describe() for w in store.watching()]
    return {"stopped": [t.url for t in targets], "watching": left,
            "said": f"Stopped watching {', '.join(_host(t.url) for t in targets)}."}  # fmt: skip


def watches(asked: str = "") -> dict[str, Any]:
    from vesper.memory import pagewatch

    store = pagewatch.open_if_any(key=pagewatch.store_key())
    found = []
    if store is not None:
        with store:
            found = store.watching()
    items = [f"{w.id}. {w.describe()}" for w in found]
    said = (f"Watching {len(found)} page{'s' if len(found) != 1 else ''}." if found
            else "No page is watched.")  # fmt: skip
    return {"watching": items, "count": len(found), "said": said}


def watch_egress(asked: str = "", **_: object) -> list[tuple[str, str]]:
    """What web.watch sends, and where: the page's address, to its site."""
    from vesper.core import watchwords

    found = watchwords.watch_asked(asked) or {}
    url = found.get("url") or "the page's address"
    return [(f"the address {url} (and any address it redirects to)", _host(url))]


# ------------------------------------------------------------------ read again later
def check(watch: Any, *, now: float | None = None, read_page: Any = None) -> dict[str, Any] | None:
    """What a due watch found: None when nothing to say; else {"kind", "host", ...} for a notice.
    Updates the store: when it was read, and after something was said, the new baseline."""
    from vesper.memory import pagewatch

    moment = time.time() if now is None else now
    try:
        _, text = (read_page or read)(watch.url)
    except (CapabilityError, PreconditionError):
        with pagewatch.WatchStore(key=pagewatch.store_key()) as store:
            store.checked(watch.id, now=moment)
        return None  # unreachable this time: tried again next round, never a false alarm
    lines = lines_of(text)
    found: dict[str, Any] | None = None
    if watch.kind == "below":
        written = [p for p in prices(text) if not watch.currency or p[0] == watch.currency]
        price = written[0][1] if written else None
        # Said once, as it crosses: it was at or above the amount when last read (or not read).
        was_above = watch.price is None or (watch.threshold is not None
                                            and watch.price >= watch.threshold)  # fmt: skip
        below = price is not None and watch.threshold is not None and price < watch.threshold
        if below and was_above:
            found = {"kind": "below", "host": _host(watch.url),
                     "price": _money(watch.currency, price),
                     "threshold": _money(watch.currency, watch.threshold)}  # fmt: skip
        with pagewatch.WatchStore(key=pagewatch.store_key()) as store:
            store.checked(watch.id, now=moment, said=found is not None, price=price)
        return found
    moved = changed(list(watch.lines), lines)
    if moved:
        found = {"kind": "change", "host": _host(watch.url), "lines": moved}
    with pagewatch.WatchStore(key=pagewatch.store_key()) as store:
        store.checked(watch.id, now=moment, said=found is not None,
                      lines=lines if found is not None else None)  # fmt: skip
    return found
