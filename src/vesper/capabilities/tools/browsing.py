"""browser.recall: a page the owner read, found again (2026-11-21; documents/browser-extension.md).

Reads browsing memory (memory/browsing.py: on this machine, encrypted, only pages of sites the
owner allowed while it was switched on): the words asked about by FTS5, within the days the
request names ("last week", "yesterday"), newest first among equals. It lists the pages, their
site, when, and the line that matched; no model reads them and nothing is sent.
"""

import time
from datetime import datetime
from typing import Any

from vesper.capabilities.errors import PreconditionError

SHOWN = 5


def _when(ts: float, now: float) -> str:
    days = int((now - ts) // 86400)
    stamp = datetime.fromtimestamp(ts)
    if days <= 0:
        return f"today {stamp:%H:%M}"
    if days == 1:
        return f"yesterday {stamp:%H:%M}"
    if days < 7:
        return f"{stamp:%A} {stamp:%H:%M}"
    return f"{stamp:%d %b}"


def recall(asked: str = "") -> dict[str, Any]:
    from vesper.core import browserprefs, browsingwords
    from vesper.memory import browsing
    from vesper.memory import recall as dates

    found = browsingwords.asked(asked)
    if found is None:
        raise PreconditionError(
            'ask for a page you read: "the article I read about LoRA last week"'
        )
    store = browsing.open_if_any(key=browsing.store_key())
    if store is None:
        on = browserprefs.read()["memory"]
        why = ("nothing is kept yet: a page is kept after 20 seconds of reading on a site you "
               "allowed" if on else "browsing memory is off: `vesper browser memory on`, then "
               "`vesper browser memory allow <site>`")  # fmt: skip
        return {"found": [], "said": f"I have no pages to look in: {why}."}
    now = time.time()
    window = dates.window(asked, datetime.fromtimestamp(now))
    since, until = window if window else (None, None)
    with store:
        pages = store.find(found["words"], since=since, until=until, limit=SHOWN)
    if not pages:
        about = f" about {found['topic']}" if found["topic"] else ""
        when = " then" if window else ""
        return {"found": [], "said": f"I found no page you read{about}{when}."}
    items = [f"{p.title or p.url} ({p.site}, {_when(p.read_at, now)}) {p.url}" for p in pages]
    lines = [p.snippet for p in pages if p.snippet and p.sensitivity == "NORMAL"]
    count = len(pages)
    newest = pages[0].title or pages[0].site
    said = f"{count} page{'s' if count != 1 else ''} you read: the newest is {newest}."
    return {"found": items, "matched": lines[:SHOWN], "count": count,
            "page_ids": [p.id for p in pages], "said": said}  # fmt: skip
