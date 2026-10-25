"""``browser.open_url`` and ``browser.search``: the owner's browser, opened on an address or on a
search (2026-10-16, feature 7 of ``documents/jarvis-features.md``).

Tier 1, the smallest thing that works: the shell's own "open" for an ``http(s)`` address (the
owner's default browser), or one named browser's program with the address as its only argument
(an argument list, never a shell string). Nothing is clicked or typed in the browser here.
Acting inside a page is the screen route's (``core/screen.py`` -> ``ui.act``): it asks before
every step, and a press that may publish or send (a "Post" or "Send" button, Enter after typing
in a browser or a chat app) is irreversible there, so nothing pre-approves it and a spoken yes
does not either (``ui.publishing``).

What leaves the machine is the address, through the owner's browser: it is shown before
anything opens (``egress``), and nothing carrying a credential is opened (the egress gate's
address check, at the HIGH ceiling: the owner's own browser, never a key or a password). Search
words pass the gate at NORMAL, as ``web.search``'s do: personal words never go to a search
engine through vesper. Only addresses the person wrote are opened, and only the search page of
the engine they named (Google unless they said Bing, DuckDuckGo or YouTube): vesper never makes
up an address.

APP_STATE: a browser window opens, nothing on disk changes, and vesper cannot close it; the gate
says so. CONFIRM (an APP_STATE capability may never be AUTO).
"""

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import browserwords

# The program each browser is, as the registry's App Paths names it.
PROGRAMS = {"chrome": "chrome", "edge": "msedge", "firefox": "firefox", "brave": "brave",
            "opera": "opera"}  # fmt: skip
LABELS = {"chrome": "Chrome", "edge": "Edge", "firefox": "Firefox", "brave": "Brave",
          "opera": "Opera", browserwords.DEFAULT: "your default browser"}  # fmt: skip


@dataclass(frozen=True, slots=True)
class BrowserChange:
    """What the gate shows. ``open``: its own line, with no undo promised."""

    operation: str
    text: str

    def describe(self) -> str:
        return self.text

    def as_dict(self) -> dict[str, str]:
        return {"operation": self.operation, "target": self.text}


@dataclass(slots=True)
class BrowserPlan:
    """The one address that will be opened, and by which program. Nothing has opened."""

    address: str
    browser: str
    program: Path | None  # None: the shell's own open, which uses the default browser
    changes: list[BrowserChange] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"browser": {"opens": self.address, "with": self.browser}}


def host(address: str) -> str:
    return (urlsplit(address).hostname or "").lower()


def _program(browser: str) -> Path | None:
    """The named browser's program from Windows' own records; None for the default browser.
    A browser the owner told vesper to forget, or one that is not installed, is refused."""
    if browser == browserwords.DEFAULT:
        return None
    if browser not in PROGRAMS:
        raise PlanError(f"{browser} is not a browser vesper knows: Chrome, Edge, Firefox, "
                        "Brave or Opera, or your default browser")  # fmt: skip
    from vesper.capabilities.actions import apps

    key = apps.resolve_application_name(PROGRAMS[browser])
    label = LABELS[browser]
    if key is not None and key in apps.forgotten_apps():
        raise PlanError(f"you asked me to forget {label}; say to add it back to undo that")
    program = apps.application_path(key) if key is not None else None
    if program is None:
        raise PlanError(
            f"{label} is not installed on this machine (Windows lists no {PROGRAMS[browser]}"
            '.exe); say "in my browser" for your default one'
        )
    return program


def _check_address(address: str) -> None:
    """Only an ``http(s)`` address, and none that carries a credential (the gate's address
    check at the HIGH ceiling: the owner's own browser takes their own address)."""
    why = browserwords.valid(address)
    if why is not None:
        raise PlanError(f"{address[:120]} cannot be opened: {why}")
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import (
        EgressBlockedError,
        EgressGate,
        Sensitivity,
        address_refusal,
    )

    try:
        EgressGate(Redactor()).check_address(address, destination=host(address),
                                             ceiling=Sensitivity.HIGH)  # fmt: skip
    except EgressBlockedError as error:
        raise PlanError(address_refusal(error.result, "the address")) from None


def plan_open_url(url: str = "", browser: str = browserwords.DEFAULT) -> BrowserPlan:
    url = str(url or "").strip()
    if not url:
        raise PlanError("say which address to open, like youtube.com or https://example.com")
    _check_address(url)
    program = _program(browser)
    plan = BrowserPlan(url, browser, program, params={"url": url, "browser": browser})
    plan.changes.append(BrowserChange("open", f"{url} in {LABELS[browser]}"))
    return plan


def _check_words(query: str, destination: str) -> None:
    """The search words leave for the search engine: only NORMAL ones (as ``web.search``)."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

    try:
        EgressGate(Redactor()).check(query, destination=destination,
                                     ceiling=Sensitivity.NORMAL)  # fmt: skip
    except EgressBlockedError as error:
        kinds = ", ".join(sorted({f.kind for f in error.result.findings})) or "personal words"
        raise PlanError(
            f"the words look personal ({kinds}), so vesper does not send them to a search "
            "engine; search for them yourself if you want to"
        ) from None


def plan_search(query: str = "", engine: str = "google",
                browser: str = browserwords.DEFAULT) -> BrowserPlan:  # fmt: skip
    query = " ".join(str(query or "").split())
    if not query:
        raise PlanError("say what to search for")
    try:
        address = browserwords.Search(query, engine).address()
    except ValueError:
        raise PlanError(
            f"{engine} is not a search vesper opens: Google, Bing, DuckDuckGo, YouTube, or a "
            "site vesper knows by name (vesper sites)"
        ) from None
    _check_words(query, host(address))
    _check_address(address)
    program = _program(browser)
    plan = BrowserPlan(address, browser, program,
                       params={"query": query, "engine": engine, "browser": browser})  # fmt: skip
    where = browserwords.engine_label(engine)
    plan.changes.append(BrowserChange("open", f'a {where} search for "{query}" in '
                                              f"{LABELS[browser]}"))  # fmt: skip
    return plan


def plan_open_result(query: str = "", browser: str = browserwords.DEFAULT,
                     search: Any = None) -> BrowserPlan:  # fmt: skip
    """The first web result for the words, found by the web search (``web.search``'s own call:
    the words through the gate at NORMAL, the key from the vault) and opened directly. Nothing
    is clicked; the gate shows the exact address before it opens."""
    query = " ".join(str(query or "").split())
    if not query:
        raise PlanError("say what to search for")
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.tools.websearch import web_search

    try:
        listing = (search or web_search)(query, max_results=3)
    except PreconditionError as error:
        raise PlanError(str(error)) from None
    results = listing.get("results") or []
    if not results:
        raise PlanError(f'the web search found nothing for "{query}"')
    first = results[0]
    address = str(first.get("url") or "")
    _check_address(address)
    program = _program(browser)
    plan = BrowserPlan(address, browser, program,
                       params={"query": query, "browser": browser, "address": address})  # fmt: skip
    title = " ".join(str(first.get("title") or host(address)).split())[:90]
    plan.changes.append(BrowserChange("open", f'{address} ("{title}", the first web result for '
                                              f'"{query}") in {LABELS[browser]}'))  # fmt: skip
    return plan


def _launch(address: str, program: Path | None) -> None:
    if program is not None:
        subprocess.Popen([str(program), address])  # noqa: S603  a browser from App Paths; an argument list, never a shell string
    else:
        os.startfile(address)  # noqa: S606  the shell's own open of a checked http(s) address: the default browser


class _Opening:
    """An ACTION handler: calling it plans; ``apply`` opens that plan, checked again first."""

    def __call__(self, **params: Any) -> BrowserPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> BrowserPlan:
        raise NotImplementedError

    def apply(self, plan: BrowserPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        """Open exactly the plan. Nothing is journalled: nothing on disk changes, and vesper
        cannot close a browser window."""
        change = plan.changes[0].as_dict()
        try:
            again = self.plan(**plan.params)  # the browser may have gone since the person's yes
            if again.address != plan.address:
                raise PlanError("the address changed since it was confirmed")
            _launch(plan.address, again.program)
        except (PlanError, OSError) as error:
            return {"planned": 1, "opened": [], "skipped": [{**change, "reason": str(error)}]}
        done = {**change, "address": plan.address, "with": LABELS[plan.browser]}
        return {"planned": 1, "opened": [done], "skipped": []}


class OpenUrlAction(_Opening):
    def plan(self, **params: Any) -> BrowserPlan:
        return plan_open_url(**params)


class SearchAction(_Opening):
    def plan(self, **params: Any) -> BrowserPlan:
        return plan_search(**params)


class OpenResultAction(_Opening):
    """``browser.open_result``: the confirmed address is opened as it was planned (the web
    search is not asked again: its ranking may have changed since the person's yes)."""

    search: Any = None  # tests replace the web search

    def plan(self, **params: Any) -> BrowserPlan:
        if params.get("address"):  # applying the confirmed plan: that address, checked again
            address = str(params["address"])
            _check_address(address)
            browser = params.get("browser", browserwords.DEFAULT)
            return BrowserPlan(address, browser, _program(browser), params=dict(params))
        return plan_open_result(params.get("query", ""), params.get("browser",
                                browserwords.DEFAULT), search=self.search)  # fmt: skip


def open_url_egress(url: str = "", browser: str = browserwords.DEFAULT,
                    **_: object) -> list[tuple[str, str]]:  # fmt: skip
    """What ``browser.open_url`` sends, and where, for the gate to show."""
    return [(f"the address {url}, opened by {LABELS.get(browser, 'your browser')}", host(url))]


def search_egress(query: str = "", engine: str = "google", browser: str = browserwords.DEFAULT,
                  **_: object) -> list[tuple[str, str]]:  # fmt: skip
    """What ``browser.search`` sends, and where: the words, to the engine's site."""
    try:
        address = browserwords.Search(query or "x", engine).address()
    except ValueError:
        address = browserwords.ENGINES["google"]
    return [(f'the words "{query}", searched by {LABELS.get(browser, "your browser")}',
             host(address))]  # fmt: skip


def open_result_egress(query: str = "", browser: str = browserwords.DEFAULT,
                       **_: object) -> list[tuple[str, str]]:  # fmt: skip
    """What ``browser.open_result`` sends: the words to the web search, then the first result's
    address through the browser (shown by the gate once found)."""
    from vesper.capabilities.tools.websearch import HOST

    return [(f'the search words "{query}"', HOST),
            (f"the first result's address, opened by {LABELS.get(browser, 'your browser')}",
             "the result's site")]  # fmt: skip


open_url = OpenUrlAction()
search = SearchAction()
open_result = OpenResultAction()
