"""browser.tabs_save: the open tabs, kept under a name (2026-11-21; documents/browser-extension.md).

The window in front (the one whose tab was in front last), web pages only: never vesper's own
page, a browser page or a private window's. Kept in vesper's own store (memory/tabsets.py); the
same name again keeps the newest. "open my <name> tabs" (browser.tabs_open) opens them again.
"""

from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError


def save(asked: str = "") -> dict[str, Any]:
    from vesper.capabilities.actions.tabs import _web
    from vesper.core import browserbridge, tabwords
    from vesper.memory import tabsets

    name = tabwords.save_asked(asked)
    if not name:
        raise PreconditionError('say the name to keep them under: "save my tabs as atlas research"')
    try:
        with browserbridge.connect() as bridge:
            tabs = list(bridge.ask("tabs") or [])
    except browserbridge.BridgeError as error:
        raise PreconditionError(str(error)) from None
    web = [t for t in tabs if isinstance(t, dict) and _web(t) and not t.get("incognito")]
    if not web:
        raise PreconditionError("no web page is open to save")
    front = max(web, key=lambda t: float(t.get("last") or 0))
    window = [t for t in web if t.get("window") == front.get("window")]
    window.sort(key=lambda t: int(t.get("index") or 0))
    try:
        with tabsets.TabSetStore(key=tabsets.store_key()) as store:
            kept, replaced = store.save(name, window)
    except ValueError as error:
        raise CapabilityError(str(error)) from None
    count = len(kept.tabs)
    said = (f"Saved {count} tab{'s' if count != 1 else ''} as '{kept.name}'"
            + (" (in place of the set saved under that name before)" if replaced else "")
            + f'. "open my {kept.name} tabs" opens them again.')  # fmt: skip
    return {"saved": kept.name, "tabs": [t["title"] or t["url"] for t in kept.tabs],
            "replaced": replaced, "tabset_id": kept.id, "said": said}  # fmt: skip
