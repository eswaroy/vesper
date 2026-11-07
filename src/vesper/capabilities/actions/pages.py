"""``browser.act``: one step on the web page in front, through vesper's extension (2026-10-24,
stage 2 of the task runner; documents/task-runner.md).

The words are read by rules (``core/pagewords.py``); this handler finds what they name on the
page itself, through the browser bridge (``core/browserbridge.py``), as an ACTION in two phases:

- **plan (read-only)**: the page the person was on (the most recently used web tab, never
  vesper's own page), then the exact element, result, tab or move: "open the 2nd result,
  'Sign in - Claude' (https://claude.ai/), from 'claude ai - Search' in Chrome". Two things that
  fit are a question; a password, code or card field, a "prove you are human" page, and a result
  pointing into the local network are refused; typed words pass the egress gate at NORMAL (the
  page's scripts can send them as they are typed);
- **apply**: the same element must still be there with the same name (else nothing is pressed),
  then the extension acts on it by its number, and the tab is read back.

Nothing on disk changes and vesper cannot take a click back: APP_STATE, CONFIRM, and the gate
says so. A press on a Post/Send/Buy-like control, or Enter in a field that is not a search, is
IRREVERSIBLE (``ui.publishing``, the never-auto-post rule): always asked, never by voice.
"""

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.actions.ui import UiChange, publishing
from vesper.core import browserbridge, pagewords

connect: Any = None  # tests replace it: (prefer) -> a bridge with ask() and close()

LABELS = {"default": "your browser", "chrome": "Chrome", "edge": "Edge", "comet": "Comet",
          "brave": "Brave"}  # fmt: skip
EXES = {"chrome": "chrome.exe", "edge": "msedge.exe", "comet": "comet.exe", "brave": "brave.exe"}
STEPS = ("result", "click", "type", "tab", "back", "forward", "scroll")
_TEXT_ROLES = ("textbox", "searchbox", "combobox")
_SENDS = "pressing Enter after typing here may send it, and that cannot be taken back"


@dataclass(slots=True)
class PagePlan:
    """The one step, exactly as the gate shows it, and the command that makes it."""

    changes: list[UiChange] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    browser: str = "default"
    tab: int = 0
    command: str = ""
    args: dict[str, Any] = field(default_factory=dict)
    expect: dict[str, Any] = field(default_factory=dict)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"page": [c.as_dict() for c in self.changes], "step": self.params.get("step")}


def _open(browser: str) -> Any:
    if browser in ("firefox", "opera"):
        raise PlanError(f"vesper's extension runs in Chrome, Edge, Comet and Brave, not "
                        f"{browser.title()}")  # fmt: skip
    try:
        return (connect or browserbridge.connect)(
            prefer=None if browser in ("", "default") else browser
        )
    except browserbridge.BridgeError as error:
        raise PlanError(str(error)) from None


def host(address: str) -> str:
    return (urlsplit(str(address or "")).hostname or "").lower().removeprefix("www.")


def _own_page(tab: dict[str, Any]) -> bool:
    """vesper's own page, where the person may be typing this very request."""
    return host(tab.get("url", "")) in ("127.0.0.1", "localhost") and (
        str(tab.get("title", "")).strip().lower() == "vesper"
    )


def _web_tabs(tabs: Any) -> list[dict[str, Any]]:
    found = [t for t in (tabs if isinstance(tabs, list) else []) if isinstance(t, dict)]
    web = [t for t in found if str(t.get("url", "")).startswith(("http://", "https://"))]
    return [t for t in web if not _own_page(t)]


def _page_tab(tabs: Any, site: str) -> dict[str, Any]:
    """The page the person was on: the most recently used web tab (of the site said)."""
    pages = _web_tabs(tabs)
    if site:
        on_site = [t for t in pages if _on_site(t, site)]
        if not on_site:
            raise PlanError(f"no {_site_label(site)} page is open in the browser")
        pages = on_site
    if not pages:
        raise PlanError("no web page is open in the browser (vesper's own page does not count)")
    return max(pages, key=lambda t: (float(t.get("last") or 0), bool(t.get("active"))))


def _site_hosts(site: str) -> set[str]:
    from vesper.core import sites

    found = next((s for s in sites.CATALOGUE if s.id == site), None)
    if found is None:
        return set()
    return {host(found.home)} | {host(address) for address in found.pages.values()}


def _on_site(tab: dict[str, Any], site: str) -> bool:
    at = host(tab.get("url", ""))
    return any(at == h or at.endswith("." + h) for h in _site_hosts(site) if h)


def _site_label(site: str) -> str:
    from vesper.core import sites

    found = next((s for s in sites.CATALOGUE if s.id == site), None)
    return found.names[0] if found else site


def _fold(text: str) -> str:
    from vesper.core import sites

    return sites.fold(str(text or ""))


def _place(n: int) -> str:
    if n == -1:
        return "last"
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _clip(text: str, limit: int = 80) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _element(elements: list[dict[str, Any]], target: str, where: str, *,
             holds_text: bool = False) -> dict[str, Any]:  # fmt: skip
    """The one element the words name: its name exactly, else the words as whole words in it.
    The same thing twice (a header's and a footer's "Pricing") is one; two different ones are a
    question; none is said, with nothing guessed."""
    want = _fold(target)
    named = [e for e in elements if isinstance(e, dict) and e.get("name")]
    if holds_text:
        named = [e for e in named if "input" in e
                 or (e.get("role") in _TEXT_ROLES and "options" not in e)]  # fmt: skip
    found = [e for e in named if _fold(e["name"]) == want]
    if not found and want:
        words = re.compile(rf"(?:^| ){re.escape(want)}(?: |$)")
        found = [e for e in named if words.search(_fold(e["name"]))]
    if not found:
        kind = "field" if holds_text else "nothing"
        raise PlanError(f"{'no field' if holds_text else kind} called '{target}' is on {where}"
                        if holds_text else f"nothing called '{target}' is on {where}")  # fmt: skip
    distinct = list(dict.fromkeys((e.get("role"), e["name"], e.get("url", "")) for e in found))
    if len(distinct) > 1:
        options = ", ".join(f"'{name}' ({role})" for role, name, _ in distinct[:3])
        raise PlanError(f"{len(distinct)} things on {where} fit '{target}': {options}; say which")
    chosen = found[0]
    if chosen.get("disabled"):
        raise PlanError(f"'{chosen['name']}' is greyed out on {where}")
    return chosen


def _gate_words(text: str, where: str) -> None:
    """Typed words reach the site (a page's scripts can send them as they are typed): only
    NORMAL ones, as every search vesper makes."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

    try:
        EgressGate(Redactor()).check(text, destination=where, ceiling=Sensitivity.NORMAL)
    except EgressBlockedError as error:
        kinds = ", ".join(sorted({f.kind for f in error.result.findings})) or "personal words"
        raise PlanError(f"the words look personal ({kinds}), so vesper does not type them into a "
                        "web page: type them yourself if you want to") from None  # fmt: skip


def _page_supplied(address: str) -> None:
    """A result's address comes from the page: it must be one a browser may open, and never
    this machine or the local network (a results page pointing at the router is not a result)."""
    from vesper.capabilities.actions.browser import _check_address

    _check_address(address)
    name = urlsplit(address).hostname or ""
    try:
        local = not ipaddress.ip_address(name.strip("[]")).is_global
    except ValueError:
        local = name == "localhost" or name.endswith((".local", ".localhost", ".internal", ".lan"))
    if local:
        raise PlanError(f"the result points into this computer or the local network ({name}), "
                        "so vesper does not open it")  # fmt: skip


def plan_step(step: str = "", target: str = "", n: int = 0, text: str = "", submit: bool = False,
              direction: str = "down", site: str = "", browser: str = "default",
              new_tab: bool = False) -> PagePlan:  # fmt: skip
    if step not in STEPS:
        raise PlanError("say the step: open a result, click or type on the page, switch tab, "
                        "go back or scroll")  # fmt: skip
    params = {"step": step, "target": target, "n": n, "text": text, "submit": submit,
              "direction": direction, "site": site, "browser": browser,
              "new_tab": new_tab}  # fmt: skip
    bridge = _open(browser)
    where = "the page"
    try:
        tabs = bridge.ask("tabs")
        if step == "tab":
            return _plan_tab(bridge, tabs, target, params)
        tab = _page_tab(tabs, site)
        plan = PagePlan(params=params, browser=browser, tab=int(tab["tab"]))
        where = host(tab.get("url", "")) or "the page"
        label = LABELS.get(browser, "your browser")
        if step in ("back", "forward"):
            plan.command, plan.args = step, {"tab": plan.tab}
            plan.expect = {"from": tab.get("url", "")}
            way = "back to the previous page" if step == "back" else "forward a page"
            title = _clip(tab.get("title"), 60)
            plan.changes.append(
                UiChange("key", f"go {way} in the tab '{title}' ({where}) in {label}")
            )
            return plan
        if step == "scroll":
            plan.command = "act"
            plan.args = {"tab": plan.tab, "command": {"kind": "scroll", "direction": direction}}
            way = {"top": "to the top", "bottom": "to the bottom"}.get(direction, direction)
            plan.changes.append(UiChange("key", f"scroll {way} on {where} in {label}"))
            return plan
        page = bridge.ask("snapshot", tab=plan.tab, limit=300) or {}
    except browserbridge.BridgeError as error:
        raise PlanError(browserbridge.refusal(error, where)) from None
    finally:
        bridge.close()
    where = host(page.get("url") or "") or where  # the page as read now, newer than the tabs
    if page.get("challenge"):
        raise PlanError(f"{where} asks you to prove you are a person: that is yours to answer")
    if step == "result":
        return _plan_result(plan, page, tab, n, new_tab, where, label)
    if step == "click":
        chosen = _element(page.get("elements") or [], target, where)
        exe = EXES.get(browser, "chrome.exe")
        why = publishing([{"op": "click", "target": chosen["name"]}], exe)[0]
        link = f", a link to {_clip(chosen['url'])}" if chosen.get("url") else ""
        plan.command = "act"
        # The element as the gate shows it: the page script refuses one changed since (W02).
        seen = browserbridge.expectation(chosen)
        plan.args = {"tab": plan.tab,
                     "command": {"kind": "click", "id": chosen["id"], "expect": seen}}  # fmt: skip
        plan.expect = {"id": chosen["id"], "role": chosen.get("role"), "name": chosen["name"]}
        plan.changes.append(UiChange("click", f"click '{_clip(chosen['name'])}' "
                                              f"({chosen.get('role')}{link}) on {where} in "
                                              f"{label}", why))  # fmt: skip
        return plan
    chosen = _element(page.get("elements") or [], target, where, holds_text=True)
    if chosen.get("secret"):
        raise PlanError(f"'{chosen['name']}' is a {chosen['secret']} field: that is yours to "
                        "fill in")  # fmt: skip
    if not str(text or "").strip():
        raise PlanError("say what to type, in so many words")
    _gate_words(text, where)
    searchy = (chosen.get("role") == "searchbox" or chosen.get("input") == "search"
               or "search" in _fold(chosen["name"]).split())  # fmt: skip
    why = _SENDS if submit and not searchy else ""
    plan.command = "act"
    seen = browserbridge.expectation(chosen)  # the page script refuses it changed (W02)
    plan.args = {"tab": plan.tab, "command": {"kind": "type", "id": chosen["id"], "text": text,
                                              "submit": bool(submit), "expect": seen}}  # fmt: skip
    plan.expect = {"id": chosen["id"], "role": chosen.get("role"), "name": chosen["name"]}
    sent = " and send it" if submit else ""
    plan.changes.append(UiChange("type", f"type '{_clip(text)}' into '{_clip(chosen['name'])}' "
                                         f"on {where}{sent} in {label}", why))  # fmt: skip
    return plan


def _plan_result(plan: PagePlan, page: dict[str, Any], tab: dict[str, Any], n: int,
                 new_tab: bool, where: str, label: str) -> PagePlan:  # fmt: skip
    results = [r for r in (page.get("results") or []) if isinstance(r, dict) and r.get("url")]
    if not results:
        raise PlanError(f"{where} shows no search results vesper can read")
    if n > len(results) or n == 0:
        raise PlanError(f"{where} shows {len(results)} results, not a {_place(n)}")
    chosen = results[n - 1] if n > 0 else results[-1]
    address = str(chosen["url"])
    _page_supplied(address)
    plan.command = "open"
    plan.args = {"url": address, "new_tab": bool(new_tab), "tab": plan.tab}
    plan.expect = {"host": host(address), "page": tab.get("url", "")}
    in_tab = " in a new tab" if new_tab else ""
    title, page = _clip(chosen.get("title"), 70), _clip(tab.get("title"), 60)
    plan.changes.append(UiChange("click", f"open the {_place(n)} result, '{title}' "
                                          f"({_clip(address, 100)}), from '{page}'{in_tab} in "
                                          f"{label}"))  # fmt: skip
    return plan


def _plan_tab(bridge: Any, tabs: Any, target: str, params: dict[str, Any]) -> PagePlan:
    """A tab by its name: its title holds the words, or it is on the site they name."""
    from vesper.core import sites

    pages = _web_tabs(tabs)
    want = _fold(target)
    if want == pagewords.OTHER_TAB:
        # "The other tab" means one thing only when two are open: the one the person is not on.
        if len(pages) != 2:
            raise PlanError(f"{len(pages)} tabs are open; say which one by its name")
        current = _page_tab(tabs, "")
        found = [t for t in pages if t.get("tab") != current.get("tab")]
        return _switch_to(bridge, found[0], params)
    named = sites._BY_NAME.get(want) or []
    found = [t for t in pages
             if want and (re.search(rf"(?:^| ){re.escape(want)}(?: |$)", _fold(t.get("title", "")))
                          or any(_on_site(t, s.id) for s in named))]  # fmt: skip
    if not found:
        raise PlanError(f"no tab called '{target}' is open in the browser")
    if len(found) > 1:
        titles = ", ".join(f"'{_clip(t.get('title'), 50)}'" for t in found[:3])
        raise PlanError(f"{len(found)} tabs fit '{target}': {titles}; say more of its name")
    return _switch_to(bridge, found[0], params)


def _switch_to(bridge: Any, chosen: dict[str, Any], params: dict[str, Any]) -> PagePlan:
    plan = PagePlan(params=params, browser=params["browser"], tab=int(chosen["tab"]))
    plan.command, plan.args = "activate", {"tab": plan.tab}
    plan.expect = {"tab": plan.tab}
    label = LABELS.get(params["browser"], "your browser")
    title, at = _clip(chosen.get("title"), 60), host(chosen.get("url", ""))
    plan.changes.append(UiChange("click", f"switch to the tab '{title}' ({at}) in {label}"))
    bridge.close()
    return plan


class PageAction:
    """An ACTION handler: calling it plans; ``apply`` makes exactly that plan."""

    def __call__(self, **params: Any) -> PagePlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> PagePlan:
        return plan_step(**params)

    def apply(self, plan: PagePlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        """The confirmed step, only on the page as it was confirmed. Nothing is journalled:
        nothing on disk changes, and vesper cannot take a click back."""
        change = plan.changes[0].as_dict()

        def skipped(reason: str) -> dict[str, Any]:
            return {"planned": 1, "done": [], "skipped": [{**change, "reason": reason}],
                    "said": f"Not done: {reason}."}  # fmt: skip

        try:
            bridge = _open(plan.browser)
        except PlanError as error:
            return skipped(str(error))
        try:
            if plan.expect.get("id") is not None:  # click, type: the same element, still
                page = bridge.ask("snapshot", tab=plan.tab, limit=300) or {}
                same = next((e for e in page.get("elements") or []
                             if e.get("id") == plan.expect["id"]), None)  # fmt: skip
                if same is None or (same.get("name"), same.get("role")) != (
                        plan.expect["name"], plan.expect["role"]):  # fmt: skip
                    return skipped("the page changed since you said yes, so nothing was pressed")
            elif plan.expect.get("page"):  # a result: still on the results page planned
                now = next((t for t in bridge.ask("tabs") or []
                            if t.get("tab") == plan.tab), None)  # fmt: skip
                if now is None or now.get("url") != plan.expect["page"]:
                    return skipped("the results page changed since you said yes, so nothing "
                                   "was opened")  # fmt: skip
            reply = bridge.ask(plan.command, **plan.args)
        except browserbridge.BridgeError as error:
            return skipped(str(error))
        finally:
            bridge.close()
        if isinstance(reply, dict) and reply.get("ok") is False:
            return skipped(str(reply.get("error") or "the page refused"))
        now = reply.get("after") or reply if isinstance(reply, dict) else {}
        done = {**change, "step": plan.params.get("step"), "tab": plan.tab,
                "expect": plan.expect, "now": {"tab": now.get("tab", plan.tab),
                                               "url": now.get("url", ""),
                                               "title": now.get("title", "")}}  # fmt: skip
        said = change["target"].split(" in your browser")[0].split(" in Chrome")[0]
        return {"planned": 1, "done": [done], "skipped": [], "said": f"Done: {said}."}


def act_egress(step: str = "", text: str = "", site: str = "", **_: object
               ) -> list[tuple[str, str]]:  # fmt: skip
    """What ``browser.act`` sends, and where: typed words reach the page's site; any other
    step sends nothing of the person's (the browser loads what the page links to)."""
    if step == "type" and text:
        return [(f'the words "{text}", typed into the page', _site_label(site) if site
                 else "the site open in the browser")]  # fmt: skip
    return []


act = PageAction()
