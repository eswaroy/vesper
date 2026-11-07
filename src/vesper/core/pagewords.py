"""One step on the web page in front, read from the words (2026-10-24, stage 2 of the task
runner; documents/task-runner.md): "open the second result", "switch to the gmail tab", "click
the pricing link", "type usb hub into the search box on amazon", "scroll down the page".

Rules only, no model. A step is read only when the words are unmistakably about a web page:

- a result by its place needs nothing more ("open the second result": results are a page's);
- a tab by name ends with "tab" and names a site vesper knows ("switch to the gmail tab"), or
  says the browser ("the inbox tab in chrome"): "go to the insert tab" is Word's ribbon;
- going back or forward, scrolling, clicking and typing need the page in the words: "on the
  page", "on this site", "in chrome", "on amazon" (a site vesper knows by name), or for a click
  "the X link". A bare "click sign in" or "scroll down" is the app in front's (``ui.click`` and
  the screen route): the words alone cannot say which application is meant, and vesper never
  guesses it is the browser.

``browser.act`` plans the step against the page itself (core/browserbridge.py): the gate shows
the exact element, address or tab, and two that fit are a question.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PageStep:
    kind: str  # result | click | type | tab | back | forward | scroll
    target: str = ""  # an element's or a tab's name, as said
    n: int = 0  # a result's place, 1 for the first, -1 for the last
    text: str = ""  # what to type, exactly as said
    submit: bool = False  # send the form once typed
    direction: str = ""  # up | down | top | bottom
    site: str = ""  # a catalogued site's id the words name ("on amazon")
    browser: str = ""  # chrome | edge | comet | brave | firefox | opera, when said
    new_tab: bool = False


_PLACES = {
    "first": 1, "1st": 1, "top": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4,
    "4th": 4, "fifth": 5, "5th": 5, "sixth": 6, "6th": 6, "seventh": 7, "7th": 7, "eighth": 8,
    "8th": 8, "ninth": 9, "9th": 9, "tenth": 10, "10th": 10, "last": -1,
}  # fmt: skip
_BROWSERS = {"chrome": "chrome", "google chrome": "chrome", "edge": "edge",
             "microsoft edge": "edge", "comet": "comet", "brave": "brave",
             "firefox": "firefox", "opera": "opera"}  # fmt: skip

_END = re.compile(r"[\s,.!?]+$")
_TAIL_COURTESY = re.compile(r"[,\s]+(?:please|for\s+me|thanks|thank\s+you)$", re.IGNORECASE)
_NEW_TAB = re.compile(r"\s+in\s+a\s+new\s+tab$", re.IGNORECASE)
_SUBMIT = re.compile(
    r"\s+and\s+(?:(?:press|hit)\s+(?:enter|return)|search|submit(?:\s+it)?|send(?:\s+it)?|go)$",
    re.IGNORECASE,
)
# The page is said at the end ("click sign in on the page"): the last on/in/of, never the first
# ("sign in" is not a site).
_CONTEXT = re.compile(
    r"^(?P<core>.+)\s+(?P<prep>on|in|of)\s+(?:(?P<page>(?:the|this|that)\s+(?:page|web\s*page|site|website"
    r"|browser|tab))|(?P<browser>(?:google\s+)?chrome|(?:microsoft\s+)?edge|comet|brave|firefox"
    r"|opera)|(?P<site>[a-z0-9][a-z0-9 .'&-]{0,40}?))$",
    re.IGNORECASE,
)

_RESULT = re.compile(
    r"^(?:open|click(?:\s+on)?|go\s+to|visit|follow|take\s+me\s+to|show\s+me|select|choose|pick)"
    r"\s+(?:the\s+)?(?:(?P<place>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth"
    r"|tenth|last|top|\d{1,2}(?:st|nd|rd|th))\s+(?:search\s+)?(?:result|link|hit)"
    r"|(?:search\s+)?(?:result|link)\s+(?:number\s+|no\.?\s*|#\s*)?(?P<number>\d{1,2}))$",
    re.IGNORECASE,
)
OTHER_TAB = "other"  # W12: "no, the other tab"; settled against the tabs that are open
_TAB = re.compile(
    r"^(?:switch|go|change|move|jump|flip)\s+(?:back\s+|over\s+)?to\s+(?:the\s+|my\s+)?"
    r"(?P<name>.+?)\s+tab$",
    re.IGNORECASE,
)
_BACK = re.compile(
    r"^(?:(?:go|navigate|take\s+me)\s+)?(?P<way>back|forward)(?P<page>\s+(?:a|one)\s+page"
    r"|\s+to\s+the\s+(?:previous|next)\s+page)?$",
    re.IGNORECASE,
)
_PREVIOUS = re.compile(r"^(?:go\s+to\s+(?:the\s+)?)?previous\s+page$", re.IGNORECASE)
_SCROLL = re.compile(
    r"^scroll\s+(?:(?P<way>up|down)(?:\s+(?:a\s+(?:bit|little)|a\s+lot|more|some))?"
    r"|to\s+the\s+(?P<end>top|bottom))(?P<page>\s+(?:of\s+)?the\s+page)?$",
    re.IGNORECASE,
)
_CLICK = re.compile(r"^(?:click|press|tap|hit)\s+(?:on\s+)?(?:the\s+)?(?P<name>.+)$", re.IGNORECASE)
_TYPE = re.compile(r"^(?:type|enter|write|put|fill\s+in)\s+(?P<rest>.+)$", re.IGNORECASE)
_ROLE_WORD = re.compile(r"\s+(?:button|link|tab|icon|menu|option|checkbox|check\s*box)$",
                        re.IGNORECASE)  # fmt: skip
_FIELD_WORD = re.compile(r"\s+(?:box|field|bar|input|area|text\s*box)$", re.IGNORECASE)
_QUOTED = re.compile(r"^[\"'“‘](?P<inner>.+)[\"'”’]$")


def page_step(text: str) -> PageStep | None:
    """The one step on a web page the words ask for; None when they ask for something else, or
    do not say it is the browser's page."""
    from vesper.core.parameters import courteous

    words = _END.sub("", " ".join(courteous(str(text or "")).split()))
    words = _END.sub("", _TAIL_COURTESY.sub("", words))
    if not words:
        return None
    new_tab = bool(_NEW_TAB.search(words))
    words = _NEW_TAB.sub("", words)
    submit = bool(_SUBMIT.search(words))
    words = _SUBMIT.sub("", words)
    paged, site, browser = False, "", ""
    found = _CONTEXT.match(words)
    if found is not None:
        if found["page"] or found["browser"]:
            paged = True
            browser = _BROWSERS.get(" ".join((found["browser"] or "").lower().split()), "")
        elif found["prep"].lower() == "on":
            site = _site_named(found["site"])
            paged = bool(site)
        if paged:
            words = found["core"]
    return _step(words, paged=paged, site=site, browser=browser, submit=submit,
                 new_tab=new_tab)  # fmt: skip


def _step(words: str, *, paged: bool, site: str, browser: str, submit: bool,
          new_tab: bool) -> PageStep | None:  # fmt: skip
    where = {"site": site, "browser": browser}
    found = _RESULT.match(words)
    if found:
        place = (found["place"] or "").lower()
        n = _PLACES.get(place) or int(re.sub(r"\D", "", place or found["number"] or "0") or 0)
        return PageStep("result", n=n, new_tab=new_tab, **where) if n else None
    found = _TAB.match(words)
    if found:  # "go to the insert tab" is Word's ribbon: the browser's only when a site is named
        name = _plain(found["name"])
        known = paged or _site_named(name) or name.lower() == OTHER_TAB
        return PageStep("tab", target=name, **where) if known else None
    found = _BACK.match(words)
    if found and (paged or found["page"]):
        return PageStep(found["way"].lower(), **where)
    if _PREVIOUS.match(words):
        return PageStep("back", **where)
    found = _SCROLL.match(words)
    if found and (paged or found["page"]):
        way = (found["way"] or found["end"]).lower()
        return PageStep("scroll", direction=way, **where)
    found = _CLICK.match(words)
    if found:
        name = found["name"]
        linked = re.search(r"\s+link$", name, re.IGNORECASE) is not None
        if paged or linked:
            target = _plain(_ROLE_WORD.sub("", name))
            return PageStep("click", target=target, **where) if target else None
        return None
    found = _TYPE.match(words)
    if found and paged:
        rest = found["rest"]
        cut = _field_cut(rest)
        if cut is None:
            return None
        said, name = rest[: cut[0]].strip(), rest[cut[1] :].strip()
        quoted = _QUOTED.match(said)
        said = quoted["inner"] if quoted else said
        target = _plain(_FIELD_WORD.sub("", re.sub(r"^(?:the|my)\s+", "", name, flags=re.I)))
        if said and target:
            return PageStep("type", target=target, text=said, submit=submit, **where)
    return None


def _field_cut(rest: str) -> tuple[int, int] | None:
    """Where the words to type end and the field's name begins: the last " into ", else the
    last " in " (so "made in india in the search box" types "made in india")."""
    for joint in (" into ", " in to ", " in "):
        at = rest.lower().rfind(joint)
        if at > 0:
            return at, at + len(joint)
    return None


def _plain(name: str) -> str:
    return " ".join(re.sub(r"^(?:the|my)\s+", "", name.strip(), flags=re.I).lower().split())


def _site_named(name: str) -> str:
    """A catalogued site's id when ``name`` is one of its names ("amazon", "stack overflow")."""
    from vesper.core import sites

    found = sites._BY_NAME.get(sites.fold(name))
    return found[0].id if found and len({s.id for s in found}) == 1 else ""


__all__ = ["PageStep", "page_step"]
