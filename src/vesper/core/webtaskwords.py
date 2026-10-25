"""A task in the browser, read from the words (2026-10-24, stage 3 of the task runner;
documents/task-runner.md): "go to amazon, search for a usb c hub and open the cheapest one".

Rules only. The words are a browser task when they say the web (a site vesper knows by name,
or the browser) and ask for at least two steps (an action verb, then a connector and another
action verb), and no one-step capability already reads them: a site opened, a site's own
search, the first result, or one step on the page. "open excel and select a blank workbook"
names no site: the app's steps, split as before (core/multitask.py).
"""

import re

_VERBS = (
    "go", "open", "visit", "search", "look", "find", "click", "press", "tap", "type", "enter",
    "add", "put", "select", "choose", "pick", "sign", "log", "fill", "scroll", "play", "watch",
    "read", "show", "check", "follow", "sort", "filter", "compare", "navigate", "take",
)  # fmt: skip
_STEP = re.compile(
    r"(?:^|,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+(?:then\s+)?|\s+then\s+|;\s*)"
    rf"(?:please\s+)?(?:{'|'.join(_VERBS)})\b",
    re.IGNORECASE,
)
_BROWSER = re.compile(
    r"\b(?:the\s+)?(?:browser|chrome|edge|comet|brave|web\s*site|website|web\s*page|online)\b",
    re.IGNORECASE,
)
_QUESTION = re.compile(r"^\s*(?:what|who|why|how|when|where|which|is|are|does|do|can|could)\b",
                       re.IGNORECASE)  # fmt: skip
_NOT_THE_WEB = re.compile(r"^\s*(?:please\s+)?(?:remind|email|mail|text|message|call)\b",
                          re.IGNORECASE)  # fmt: skip


def browser_task(text: str) -> str | None:
    """The task's words when they are several steps in the browser; else None."""
    from vesper.core import browserwords, pagewords, sites
    from vesper.core.parameters import courteous

    words = " ".join(courteous(str(text or "")).split()).strip(" .!?")
    if not words or _QUESTION.match(words) or _NOT_THE_WEB.match(words):
        return None
    if len(_STEP.findall(words)) < 2:
        return None
    if pagewords.page_step(words) is not None or browserwords.first_result(words) is not None:
        return None  # one step vesper already takes
    if browserwords.opened_then_searched(words) is not None:
        return None  # "open amazon and search for X" is the site's own search: one step
    from vesper.core import systemwords

    if systemwords.app_search(words) is not None:
        return None  # "open spotify and search for X" is the app's own search: one step
    if _BROWSER.search(words):
        return words
    folded = sites.fold(words)
    named = [name for name in sites._BY_NAME if len(name) > 2
             and re.search(rf"(?:^| ){re.escape(name)}(?: |$)", folded)]  # fmt: skip
    # A site that is also an application installed here ("open spotify and play lofi") is the
    # app's, as with one step (browserwords._installed: a browser's web-app shortcut is the site).
    web = [name for name in named if not browserwords._installed(name)]
    return words if web else None


__all__ = ["browser_task"]
