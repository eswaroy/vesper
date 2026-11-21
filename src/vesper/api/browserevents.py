"""What ``vesper ui`` does when the browser asks (2026-11-21; documents/browser-extension.md).

The handlers of ``core/browserinbox.EVENTS``, made for one running page (its port, its launch
keys, its trace writer). Each reads, keeps only what the owner's switches allow, or hands out a
one-time launch code; none starts work. Every event that keeps or warns writes one content-free
trace row (``maintenance.browser_*``): never a page's words, a title or an address.
"""

import time
import uuid
from collections.abc import Callable
from typing import Any

from vesper.core import browserprefs


def _masked(text: str) -> tuple[str, str]:
    """(words with CRITICAL values masked and secrets redacted, their sensitivity)."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    redactor = Redactor()
    verdict = EgressGate(redactor).classify(text)
    return redactor.redact(verdict.mask_critical(text)), str(verdict.level)


def _row(executed: str, detail: dict[str, Any], *, trace_id: str | None = None) -> Any:
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord, new_trace_id

    return TraceRecord(
        id=trace_id or new_trace_id(),
        entry_point="ui",  # vesper ui answered it; maintenance rows are never counted as asked
        raw_text=executed.split(".", 1)[1].replace("_", " "),  # never the page's words
        resolution_path=ResolutionPath.NONE,
        propensity=1.0,
        executed=executed,
        side_effect_level=SideEffectLevel.FILESYSTEM_READ,  # only vesper's own stores
        params_json=detail,
        outcome=Outcome.EXECUTED,
        decision_detail={"route_reason": "the browser extension asked"},
    )


def handlers(
    *,
    port: int,
    keys: Any,
    writer: Any = None,
    now: Callable[[], float] = time.time,
) -> dict[str, Callable[[dict[str, Any]], Any]]:
    """The inbox's handlers for the page served on ``port``."""

    def submit(record: Any) -> None:
        if writer is not None:
            writer.submit(record)

    def status(args: dict[str, Any]) -> dict[str, Any]:
        settings = browserprefs.read()
        return {"ui": True, "port": port, "page": f"http://127.0.0.1:{port}/",
                "settings": {**settings, "never": list(browserprefs.NEVER)}}  # fmt: skip

    def panel(args: dict[str, Any]) -> dict[str, Any]:
        # A one-time code for the side panel's page: the extension alone receives it, through the
        # key-locked bridge; it is spent by the first page that uses it.
        return {"url": f"http://127.0.0.1:{port}/panel#launch={keys.new_code()}"}

    def routine(args: dict[str, Any]) -> dict[str, Any]:
        from vesper.memory import routines

        steps = routines.from_watching(args.get("steps") or [])
        if not steps:
            raise ValueError("no click, typing or choice was noted")
        name = " ".join(str(args.get("name") or "watched routine").split())[:80]
        store = routines.RoutineStore(key=routines.store_key())
        try:
            kept = store.add(name, steps, source="watched")
        finally:
            store.close()
        submit(_row("maintenance.browser_routine", {"steps": len(steps)}))
        return {"id": kept.id, "name": kept.name, "steps": len(steps)}

    def read(args: dict[str, Any]) -> dict[str, Any]:
        from vesper.memory import browsing

        url = str(args.get("url") or "")[:2000]
        settings = browserprefs.read()
        if not url.startswith(("http://", "https://")) or not browserprefs.allowed(url, settings):
            return {"kept": False, "why": "browsing memory is off, or this site is not allowed"}
        text = str(args.get("text") or "")[: browsing.MAX_TEXT]
        if len(text) < 200:
            return {"kept": False, "why": "too little text to keep"}
        body, level = _masked(text)
        title, _ = _masked(str(args.get("title") or "")[:300])
        record = _row("maintenance.browsing_memory", {"chars": len(body), "sensitivity": level})
        with browsing.BrowsingStore(key=browsing.store_key()) as store:
            page_id, new = store.keep(url, browserprefs.site_of(url), title, body,
                                      sensitivity=level, trace_id=record.id, now=now())  # fmt: skip
        record.params_json["new"] = new
        submit(record)
        return {"kept": True, "id": page_id, "new": new}

    def warned(args: dict[str, Any]) -> dict[str, Any]:
        why = str(args.get("why") or "")
        if why not in ("lookalike", "form"):
            raise ValueError("not a warning the shield gives")
        kinds = sorted({str(k) for k in args.get("kinds") or []
                        if str(k) in ("card", "aadhaar", "pan", "key")})  # fmt: skip
        canary = bool(args.get("canary"))
        if canary:
            from vesper.safety import canaries

            canaries.sighted_in_browser(browserprefs.site_of(str(args.get("site") or "")))
        submit(_row("maintenance.browser_shield", {"why": why, "kinds": kinds, "canary": canary}))
        return {"recorded": True}

    def capture(args: dict[str, Any]) -> dict[str, Any]:
        from vesper.memory import inbox

        url = str(args.get("url") or "")[:2000]
        if not url.startswith(("http://", "https://")):
            raise ValueError("only a web page's address is kept from the browser")
        shared, level = _masked(str(args.get("text") or args.get("title") or "")[:20000])
        record = _row("maintenance.browser_capture", {"shared_chars": len(shared)})
        with inbox.InboxStore(key=inbox.store_key()) as store:
            item, _ = store.add(f"browser-{uuid.uuid4().hex}", "link", url, shared=shared,
                                device="browser", sensitivity=level,
                                trace_id=record.id)  # fmt: skip
        submit(record)
        return {"id": item.id}

    return {"status": status, "panel": panel, "routine": routine, "read": read, "warned": warned,
            "capture": capture}  # fmt: skip


def start(*, port: int, keys: Any, writer: Any = None) -> Any:
    """The inbox for this page, started; it serves nothing without the bridge key."""
    from vesper.api import browserhost
    from vesper.core.browserinbox import Inbox

    return Inbox(handlers(port=port, keys=keys, writer=writer), key=browserhost.bridge_key(),
                 settings=browserprefs.told).start()  # fmt: skip
