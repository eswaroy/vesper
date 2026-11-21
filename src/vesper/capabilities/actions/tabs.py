"""The browser's tabs, tidied or opened again (2026-11-21; documents/browser-extension.md).

``browser.tabs_tidy``: close duplicate tabs (the same address twice: the one in front most
recently stays), close a site's tabs, or group the tabs by site. ``browser.tabs_open``: open a set
of tabs saved by name (``browser.tabs_save``). Both read the browser's own list through the bridge
(``core/browserbridge``) to plan, show every tab at the gate, and make each change through the
undo journal's remote table (service ``browser``), written before the change: ``vesper undo``
opens a closed tab again, ungroups a group, and closes a tab it opened, each only while the
browser is connected and the tab is as vesper left it. Never a pinned tab, a private window's,
vesper's own page or a browser page.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError

SERVICE = "your browser"
JOURNAL = "browser"  # the undo journal's service key (safety/undo.SERVICE_NAMES)
COLOURS = ("blue", "green", "purple", "orange", "cyan", "pink", "yellow", "red", "grey")
MAX_CHANGES = 60
# The journal's remote table names four operations (safety/undo.py's CHECK); a tab change is
# written as the one it is (as gtasks does): opening creates a tab, closing cancels one, and
# grouping updates them. The reverser reads these names back.
JOURNALLED = {"open": "create", "close": "cancel", "group": "update"}


def _web(tab: dict[str, Any]) -> bool:
    url = str(tab.get("url") or "")
    host = urlsplit(url).hostname or ""
    return url.startswith(("http://", "https://")) and host not in ("127.0.0.1", "localhost")


def _same(url: str) -> str:
    """An address without its fragment: two tabs at one page are duplicates."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path or "/", parts.query, ""))


def _site(url: str) -> str:
    from vesper.core import browserprefs

    return browserprefs.registrable(urlsplit(url).hostname or "")


@dataclass(frozen=True, slots=True)
class TabChange:
    operation: str  # close | group | open
    tabs: tuple[int, ...]
    urls: tuple[str, ...]
    titles: tuple[str, ...]
    label: str = ""  # a group's name: the site
    service: str = SERVICE
    # For a close: how many tabs at that page stay open after the plan (a duplicate's twin, a
    # pinned copy) and how many this plan closes. Undo reopens while fewer than both together
    # are open, so the page gets back the tabs it had, never more.
    left_open: int = 0
    closed_with: int = 1

    @property
    def target(self) -> Path:
        return Path(SERVICE)

    def describe(self) -> str:
        if self.operation == "close":
            return f"close the tab '{self.titles[0] or self.urls[0]}' ({self.urls[0]})"
        if self.operation == "group":
            return f"group {len(self.tabs)} tabs of {self.label} together"
        return f"open {self.urls[0]} in a new tab"

    @property
    def undo(self) -> str:
        return {"close": "vesper undo opens it again", "group": "vesper undo ungroups them",
                "open": "vesper undo closes it"}[self.operation]  # fmt: skip

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": SERVICE, "tabs": len(self.tabs)}


@dataclass(slots=True)
class TabPlan:
    changes: list[TabChange] = field(default_factory=list)
    asked: str = ""
    left: int = 0  # changes past MAX_CHANGES, left for the next tidy (closes come first)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: counts by kind, never an address or a title."""
        counts: dict[str, int] = defaultdict(int)
        for change in self.changes:
            counts[change.operation] += 1
        return {"tabs": {"asked": self.asked, "changes": dict(counts)}}


def _bridge() -> Any:
    from vesper.core import browserbridge

    try:
        return browserbridge.connect()
    except browserbridge.BridgeError as error:
        raise PlanError(str(error)) from None


def _tabs() -> list[dict[str, Any]]:
    from vesper.core import browserbridge

    with _bridge() as bridge:
        try:
            found = bridge.ask("tabs")
        except browserbridge.BridgeError as error:
            raise PlanError(f"the browser did not list its tabs: {error}") from None
    return [t for t in found or [] if isinstance(t, dict) and _web(t) and not t.get("incognito")]


# ------------------------------------------------------------------ planning
def plan_tidy(asked: dict[str, str], tabs: list[dict[str, Any]]) -> TabPlan:
    """The changes "close duplicates", "close a site's tabs", "group by site" or "tidy" (the
    first and the third) make to ``tabs`` (the browser's list). Pure: tests hand the list in."""
    op = asked.get("op", "")
    plan = TabPlan(asked=op)
    loose = [t for t in tabs if not t.get("pinned")]
    closing: set[int] = set()
    if op in ("duplicates", "tidy"):
        seen: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for tab in loose:
            seen[_same(tab["url"])].append(tab)
        for group in seen.values():
            if len(group) < 2:
                continue
            keep = max(group, key=lambda t: (bool(t.get("active")), float(t.get("last") or 0)))
            for tab in group:
                if tab is not keep:
                    closing.add(int(tab["tab"]))
                    plan.changes.append(TabChange("close", (int(tab["tab"]),), (tab["url"],),
                                                  (str(tab.get("title") or ""),)))  # fmt: skip
    if op == "close_site":
        wanted = asked.get("site", "").lower()
        for tab in loose:
            host = (urlsplit(tab["url"]).hostname or "").lower()
            site = _site(tab["url"])
            if (
                wanted in (host, site)
                or host.endswith("." + wanted)
                or site.split(".")[0] == wanted
            ):
                plan.changes.append(TabChange("close", (int(tab["tab"]),), (tab["url"],),
                                              (str(tab.get("title") or ""),)))  # fmt: skip
        if not plan.changes:
            raise PlanError(f"no tab of {wanted} is open (pinned tabs are left alone)")
    if op in ("group", "tidy"):
        by_site: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
        for tab in loose:
            if int(tab["tab"]) in closing or int(tab.get("group", -1)) != -1:
                continue
            by_site[(int(tab.get("window") or 0), _site(tab["url"]))].append(tab)
        for (_, site), group in sorted(by_site.items(), key=lambda kv: kv[0][1]):
            if len(group) >= 2:
                plan.changes.append(TabChange(
                    "group", tuple(int(t["tab"]) for t in group), tuple(t["url"] for t in group),
                    tuple(str(t.get("title") or "") for t in group), label=site))  # fmt: skip
    if not plan.changes:
        raise PlanError({"duplicates": "no tab is open twice", "group": "no site has two loose "
                         "tabs to group", "tidy": "nothing to tidy: no tab is open twice and no "
                         "site has two loose tabs"}.get(op, "nothing to change"))  # fmt: skip
    if len(plan.changes) > MAX_CHANGES:
        # At most MAX_CHANGES at once, each shown at the gate: the rest wait for the next tidy.
        plan.left = len(plan.changes) - MAX_CHANGES
        plan.changes = plan.changes[:MAX_CHANGES]
    return _counted(plan, tabs)


def _counted(plan: TabPlan, tabs: list[dict[str, Any]]) -> TabPlan:
    """Each close carries how many tabs at its page stay open and how many the plan closes."""
    open_now = Counter(_same(t["url"]) for t in tabs)
    closing = Counter(_same(c.urls[0]) for c in plan.changes if c.operation == "close")
    plan.changes = [
        replace(c, left_open=open_now[_same(c.urls[0])] - closing[_same(c.urls[0])],
                closed_with=closing[_same(c.urls[0])])
        if c.operation == "close" else c
        for c in plan.changes
    ]  # fmt: skip
    return plan


# ------------------------------------------------------------------ applying
def _apply(plan: TabPlan, journal: Any, trace_id: str) -> dict[str, Any]:
    from vesper.core import browserbridge

    applied: list[dict[str, Any]] = []
    with _bridge() as bridge:
        for index, change in enumerate(plan.changes):
            if change.operation == "close":
                prior = {
                    "url": change.urls[0],
                    "title": change.titles[0],
                    "left_open": change.left_open,
                    "closed_with": change.closed_with,
                }

                def call(change: TabChange = change) -> dict[str, Any]:
                    closed = bridge.ask("close", tabs=list(change.tabs)).get("closed") or []
                    if not closed:
                        raise CapabilityError("the tab was already closed")
                    return {"resource": f"tab:{change.tabs[0]}", "url": change.urls[0]}

                resource = f"tab:{change.tabs[0]}"
            elif change.operation == "group":
                prior = {"tabs": list(change.tabs), "urls": list(change.urls)}

                colour = COLOURS[index % len(COLOURS)]

                def call(change: TabChange = change, colour: str = colour) -> dict[str, Any]:
                    done = bridge.ask("group", tabs=list(change.tabs), title=change.label,
                                      color=colour)  # fmt: skip
                    return {"resource": f"group:{done.get('group')}", "tabs": list(change.tabs)}

                resource = "group"
            else:  # open
                prior = {"url": change.urls[0]}

                def call(change: TabChange = change) -> dict[str, Any]:
                    opened = bridge.ask("open", url=change.urls[0], new_tab=True, trace=trace_id)
                    return {"resource": f"tab:{opened.get('tab')}", "url": opened.get("url")}

                resource = change.urls[0]
            try:
                entry = journal.remote(trace_id, service=JOURNAL,
                                       operation=JOURNALLED[change.operation],
                                       resource=resource, summary=change.describe(),
                                       prior_state=prior, call=call)  # fmt: skip
            except browserbridge.BridgeError as error:
                raise CapabilityError(f"the browser refused: {error}") from None
            applied.append({"operation": change.operation, "undo_id": entry.id,
                            "status": entry.status, "reversible": entry.reversible,
                            "tabs": len(change.tabs)})  # fmt: skip
    counts: dict[str, int] = defaultdict(int)
    for change in plan.changes:
        counts[change.operation] += 1
    verbs = (("close", "closed"), ("open", "opened"))
    said = "; ".join(f"{verb} {counts.get(op, 0)} tab{'s' if counts.get(op) != 1 else ''}"
                     for op, verb in verbs if counts.get(op))  # fmt: skip
    groups = counts.get("group", 0)
    if groups:
        said = "; ".join(filter(None, [said, f"made {groups} group{'s' if groups != 1 else ''}"]))
    done = f"{said[0].upper()}{said[1:]}. vesper undo takes it back."
    if plan.left:
        done += f" {plan.left} more change{'s' if plan.left != 1 else ''} next time: ask again."
    return {"done": done, "applied": applied, "planned": len(plan.changes),
            "counts": dict(counts), "left": plan.left}  # fmt: skip


class TidyTabs:
    """browser.tabs_tidy: calling plans; ``apply`` makes exactly that plan, once."""

    def __call__(self, asked: str = "") -> TabPlan:
        return self.plan(asked)

    def plan(self, asked: str = "") -> TabPlan:
        from vesper.core import tabwords

        found = tabwords.tidy_asked(asked)
        if found is None:
            raise PlanError('say what to do with the tabs: "close my duplicate tabs", "group my '
                            'tabs by site", "close all the youtube tabs"')  # fmt: skip
        return plan_tidy(found, _tabs())

    def apply(self, plan: TabPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        return _apply(plan, journal, trace_id)


class OpenTabSet:
    """browser.tabs_open: the saved set, each tab asked about at the gate, opened once."""

    def __call__(self, asked: str = "") -> TabPlan:
        return self.plan(asked)

    def plan(self, asked: str = "") -> TabPlan:
        from vesper.core import tabwords
        from vesper.memory import tabsets

        name = tabwords.open_asked(asked) or ""
        store = tabsets.open_if_any(key=tabsets.store_key())
        found = None
        if store is not None:
            with store:
                found = store.get(name)
                names = store.names()
        if found is None:
            known = ", ".join(names) if store is not None and names else "none yet"
            raise PlanError(f"no set of tabs is saved as '{name}' (saved: {known}); "
                            '"save my tabs as <name>" keeps the open ones')  # fmt: skip
        plan = TabPlan(asked="open")
        for tab in found.tabs:
            plan.changes.append(TabChange("open", (), (tab["url"],), (tab.get("title") or "",)))
        return plan

    def apply(self, plan: TabPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        return _apply(plan, journal, trace_id)


def open_egress(asked: str = "", **_: object) -> list[tuple[str, str]]:
    """What browser.tabs_open sends, and where: the browser loads each saved address."""
    return [("the saved tabs' addresses, loaded by your browser", "the sites the saved tabs name")]


tidy_tabs = TidyTabs()
open_tab_set = OpenTabSet()


# ------------------------------------------------------------------ vesper undo
class Reverser:
    """Takes back a tab change, only while the browser is connected and the tab is as left."""

    def describe(self, entry: Any) -> str:
        said = {"cancel": "open the tab again", "update": "ungroup the tabs",
                "create": "close the tab it opened"}  # fmt: skip
        return said.get(entry.operation, "take it back")

    def _tabs_now(self) -> list[dict[str, Any]]:
        from vesper.core import browserbridge

        try:
            with browserbridge.connect() as bridge:
                return list(bridge.ask("tabs") or [])
        except browserbridge.BridgeError as error:
            raise CapabilityError(f"the browser is not connected ({error})") from None

    def check(self, entry: Any) -> str:
        now = self._tabs_now()
        after = entry.after_state or {}
        if entry.operation == "cancel":  # a tab vesper closed
            prior = entry.prior_state or {}
            url = prior.get("url", "")
            had = int(prior.get("left_open", 0)) + int(prior.get("closed_with", 1))
            if sum(_same(t.get("url", "")) == _same(url) for t in now) >= had:
                return "that page is open again already"
            return ""
        if entry.operation == "update":  # tabs vesper grouped
            ids = {int(t) for t in after.get("tabs") or []}
            if not any(int(t.get("tab", -1)) in ids for t in now):
                return "those tabs are closed"
            return ""
        tab = str(after.get("resource") or "").removeprefix("tab:")
        match = next((t for t in now if str(t.get("tab")) == tab), None)
        if match is None:
            return "the tab it opened is closed already"
        if _same(match.get("url", "")) != _same(str(after.get("url") or "")):
            return "that tab has moved on to another page; it is left open"
        return ""

    def reverse(self, entry: Any) -> dict[str, Any] | None:
        from vesper.core import browserbridge

        after = entry.after_state or {}
        with browserbridge.connect() as bridge:
            if entry.operation == "cancel":
                bridge.ask("open", url=(entry.prior_state or {})["url"], new_tab=True)
            elif entry.operation == "update":
                bridge.ask("ungroup", tabs=list(after.get("tabs") or []))
            else:
                bridge.ask("close", tabs=[int(str(after.get("resource")).removeprefix("tab:"))])
        return None


def reverser() -> Reverser:
    return Reverser()
