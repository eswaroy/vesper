"""``browser.read_page``: the text of the page open in the owner's browser (2026-10-16, feature 7
of ``documents/jarvis-features.md``).

Read through Windows UI Automation (tier 3, ``capabilities/actions/desktop.py``): the browser's
own page document, as a screen reader gets it, and its address bar's value. Never a screenshot,
never the network: the page is read as the browser already shows it, so a page behind a sign-in
reads like any other, and nothing is fetched again.

Which window: the browser in front when it is one (Chrome, Edge, Firefox, Brave, Opera), else
the frontmost browser window; a browser the words name ("in Firefox") narrows it to that one.
The text is capped (``MAX_CHARACTERS``) and said to be cut when it is; credentials and identifiers
the egress gate rates CRITICAL are masked before it is returned (as ``gmail.read`` does): the
result is shown to the owner and kept in the encrypted trace store, and goes to no model.

In process (``sandbox: false``), as the ``ui.*`` actions are: UI Automation is COM in this
process's own apartment, and tests hand ``desktop.backend`` a fake. It writes no file.
"""

import re
from typing import Any

from vesper.capabilities.errors import PreconditionError

MAX_CHARACTERS = 20_000
EXCERPT = 600  # what the page view shows at once; the whole text is in ``text``
BROWSER_EXES = {"chrome.exe": "chrome", "msedge.exe": "edge", "firefox.exe": "firefox",
                "brave.exe": "brave", "opera.exe": "opera"}  # fmt: skip
_TITLE_SUFFIX = re.compile(
    r"\s+[-–—]\s+(?:Google Chrome|Microsoft​? Edge|Mozilla Firefox|Brave|Opera)"
    r"(?:\s+[-–—]\s+.*)?$|\s+and\s+\d+\s+more\s+pages?.*$",
    re.IGNORECASE,
)


def browser_window(desk: Any, browser: str = "default") -> Any:
    """The browser window to read: the one in front, else the frontmost browser window."""
    from vesper.capabilities.actions import desktop

    wanted = {exe for exe, key in BROWSER_EXES.items() if browser in ("default", key)}
    front = desktop.working_window("", desk)
    if front is not None and front.exe in wanted:
        return front
    for window in desk.windows():  # front to back
        if window.exe in wanted:
            return window
    which = "browser" if browser == "default" else browser.title()
    raise PreconditionError(f"no {which} window is open to read")


def _title(window: Any) -> str:
    return _TITLE_SUFFIX.sub("", window.title).strip()


def _excerpt(text: str) -> str:
    if len(text) <= EXCERPT:
        return text
    cut = text[:EXCERPT]
    end = max(cut.rfind(". "), cut.rfind("\n"))
    return (cut[: end + 1] if end > EXCERPT // 2 else cut.rsplit(" ", 1)[0]).rstrip() + " ..."


def read_page(browser: str = "default", asked: str = "") -> dict[str, Any]:
    """The page's title, address and text, read from the browser window. ``asked`` is the words
    that asked for it (the spec's words-only input): taken, never used. Without it, every real
    dispatch failed with a TypeError (found 2026-10-18, tests/test_handler_signatures.py)."""
    from vesper.capabilities.actions import desktop
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    desk = desktop.get()
    window = browser_window(desk, browser)
    reader = getattr(desk, "page_text", None)
    if reader is None:
        raise PreconditionError("pages cannot be read on this machine")
    try:
        text, address = reader(window, MAX_CHARACTERS + 1)
    except desktop.DesktopError as error:
        raise PreconditionError(str(error)) from None
    text = "\n".join(line.rstrip() for line in str(text or "").replace("\r", "\n").split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise PreconditionError(
            f"the page in {window.describe()} has no text to read (it may still be loading, or "
            "be a video or an image)"
        )
    cut = len(text) > MAX_CHARACTERS
    text = text[:MAX_CHARACTERS]
    masked = EgressGate(Redactor()).classify(text).mask_critical(text)
    return {
        "title": _title(window),
        "address": str(address or ""),
        "browser": BROWSER_EXES.get(window.exe, window.app),
        "excerpt": _excerpt(masked),
        "text": masked,
        "characters": len(masked),
        "words": len(masked.split()),
        "cut": cut,
    }
