"""Reading a request for the browser, by rules (2026-10-16, feature 7 of
documents/jarvis-features.md): which address to open, what to search for and where, and which
browser. No model, no disk: the resolver asks these within its budget (``intent.needs``).

Three things are read, and nothing is guessed:

- **an address to open** (``site``): written out (``https://...``, ``www.example.com``) or a
  plain domain ("youtube.com", "github.com/pallets/flask") after a verb that opens it: "open",
  "go to", "visit", "load", "pull up", "take me to". A bare word ("open youtube") is not an
  address: it may be an installed application (``app.open``), and vesper never makes up a
  domain. Only ``http`` and ``https`` are addresses here.
- **words to search for in the browser** (``search``): only when the words say the browser
  ("search for X in my browser", "google X in chrome", "open a google search for X") or a site
  whose results are watched or read there ("search youtube for X", "find X on youtube").
  "search the web for X" stays ``web.search``'s: its results come back to vesper as a list.
- **which browser** (``browser``): Chrome, Edge, Firefox, Brave or Opera when the words say "in
  Chrome" and so on, else the owner's default browser.
"""

import re
from dataclasses import dataclass
from urllib.parse import quote_plus, urlsplit

# The browsers a person names, and the catalog key each is opened by (capabilities/actions/apps.py).
BROWSERS = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "edge", "microsoft edge": "edge",
    "firefox": "firefox", "mozilla firefox": "firefox", "brave": "brave", "opera": "opera",
}  # fmt: skip
DEFAULT = "default"
_BROWSER_WORDS = (
    r"(?:(?:my|the|a|your)\s+)?(?:web\s+)?(?:browser|google\s+chrome|chrome|microsoft\s+edge"
    r"|edge|mozilla\s+firefox|firefox|brave|opera)(?:\s+browser)?"
)
_IN_BROWSER = r"(?:in|on|using|with|through)\s+" + _BROWSER_WORDS
# The same, with the browser's name captured: which one the words ask for.
BROWSER_CUE = re.compile(
    r"(?i)\b(?:in|on|using|with|through)\s+(?:(?:my|the|a|your)\s+)?(?:web\s+)?(?P<name>browser"
    r"|google\s+chrome|chrome|microsoft\s+edge|edge|mozilla\s+firefox|firefox|brave|opera)"
    r"(?:\s+browser)?\b"
)

# Search pages, by the name a person says. The words go in the address's query.
ENGINES = {
    "google": "https://www.google.com/search?q={}",
    "bing": "https://www.bing.com/search?q={}",
    "duckduckgo": "https://duckduckgo.com/?q={}",
    "youtube": "https://www.youtube.com/results?search_query={}",
}
_ENGINE = r"(?P<engine>google|bing|duck\s*duck\s*go|duckduckgo|youtube)"

# Top-level domains read as an address when written without https:// or www. Ones that are
# also common file types (.md, .py, .rs, .sh, .pl, .ps, .cs, .js) are left out on purpose:
# "open notes.md" is a file.
_TLDS = (
    "com|org|net|io|dev|ai|app|co|edu|gov|in|uk|us|me|tv|info|xyz|tech|site|blog|news|page|"
    "so|gg|ly|fm|to|ca|au|de|fr|jp|eu|nl|es|it|ch|se|no|fi|br|mx|nz|sg|ie|za|cloud|online|"
    "store|shop|wiki|art|design|today|world|live|studio|codes|run|build|link|social|space"
)
_ADDRESS = (
    r"(?:https?://[^\s<>\"']+"
    r"|www\.[^\s<>\"']+"
    r"|(?<![\w@.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:" + _TLDS + r")"
    r"(?![\w-])(?:[/?#][^\s<>\"']*)?)"
)
_OPENING = (
    r"(?:open(?:\s+up)?|go\s+to|goto|visit|load|pull\s+up|bring\s+up|take\s+me\s+to"
    r"|navigate\s+to|browse\s+to|head\s+to|show\s+me)"
)
_SITE = re.compile(
    r"(?i)^\s*" + _OPENING + r"\s+(?:the\s+)?(?:(?:web\s*)?(?:site|page|website|link|address|"
    r"url)\s+)?(?P<site>" + _ADDRESS + r")(?:\s+" + _IN_BROWSER + r")?(?:\s+(?:for\s+me|please))?"
    r"\s*[.!]?\s*$"
)
_TRAILING = ".,;:!?)]}'\""
MAX_ADDRESS = 2048

_SEARCH_VERB = r"(?:search(?:\s+for)?|look\s+up|google|find|look\s+for)"
_SEARCHES = (
    # "search for X in my browser", "google X in chrome"
    re.compile(r"(?i)^\s*" + _SEARCH_VERB + r"\s+(?P<q>.+?)\s+" + _IN_BROWSER + r"\s*[.!?]*\s*$"),
    # "in my browser, search for X"
    re.compile(
        r"(?i)^\s*(?:in|on)\s+"
        + _BROWSER_WORDS
        + r"\s*,?\s*"
        + _SEARCH_VERB
        + r"\s+(?P<q>.+?)\s*[.!?]*\s*$"
    ),  # fmt: skip
    # "open a google search for X (in chrome)", "bring up search results for X"
    re.compile(
        r"(?i)^\s*(?:open|bring\s+up|pull\s+up|show(?:\s+me)?|do|run|start)\s+"
        r"(?:an?\s+|the\s+)?(?:" + _ENGINE + r"\s+)?search(?:\s+results)?\s+"
        r"(?:for|about|on)\s+(?P<q>.+?)(?:\s+" + _IN_BROWSER + r")?\s*[.!?]*\s*$"
    ),  # fmt: skip
    # "search youtube for X", "search on youtube for X"
    re.compile(
        r"(?i)^\s*(?:search|look\s+up)\s+(?:on\s+)?(?P<engine>youtube)\s+(?:for\s+)?"
        r"(?P<q>.+?)\s*[.!?]*\s*$"
    ),  # fmt: skip
    # "find X on youtube", "look up X on youtube", "show me X on youtube"
    re.compile(
        r"(?i)^\s*(?:find|look\s+up|search\s+for|search|show(?:\s+me)?)\s+(?P<q>.+?)\s+"
        r"on\s+(?P<engine>youtube)\s*[.!?]*\s*$"
    ),  # fmt: skip
)
_SEARCH_IN = re.compile(r"(?i)\s+(?:on|in|using|with)\s+" + _ENGINE + r"\s*$")
_LEAD_ENGINE = re.compile(r"(?i)\s*(google|bing)\b")


@dataclass(frozen=True, slots=True)
class Search:
    query: str
    engine: str  # a key of ENGINES

    def address(self) -> str:
        return ENGINES[self.engine].format(quote_plus(self.query))


def site(text: str) -> str | None:
    """The address the request asks to open, ``https://`` added when it was written without
    one; None when the words do not ask to open an address."""
    found = _SITE.match(text)
    if found is None:
        return None
    address = found.group("site")
    while address and address[-1] in _TRAILING:
        address = address[:-1]
    if not address.lower().startswith(("http://", "https://")):
        address = f"https://{address}"
    return address if valid(address) is None else None


def valid(address: str) -> str | None:
    """None when ``address`` may be opened in a browser; else why not, in words."""
    if len(address) > MAX_ADDRESS:
        return f"the address is longer than {MAX_ADDRESS} characters"
    if any(ord(c) < 32 or c.isspace() for c in address):
        return "the address has spaces or control characters in it"
    try:
        parts = urlsplit(address)
        host = parts.hostname
        user = parts.username or parts.password
    except ValueError:
        return "it is not a web address"
    if parts.scheme.lower() not in ("http", "https"):
        return "only http and https addresses are opened in the browser"
    if not host:
        return "the address names no site"
    if user:
        return "the address carries a user name or password"
    return None


def search(text: str) -> Search | None:
    """What to search for in the browser, and where; None unless the words ask for that, and
    None for the owner's own things (files, mail, calendar, what they asked vesper): those never
    go to a search engine, as with ``web.search``."""
    from vesper.core.parameters import _GOOGLE_PRODUCT, _OWN_THINGS

    if _OWN_THINGS.search(text):
        return None
    if re.match(r"(?i)\s*google\s+" + _GOOGLE_PRODUCT, text):
        return None  # "google drive keeps logging me out in chrome" names a product, not a search
    for pattern in _SEARCHES:
        found = pattern.match(text)
        if found is None:
            continue
        query = found.group("q")
        engine = (found.groupdict().get("engine") or "").lower().replace(" ", "")
        if not engine:  # "look up X on bing in my browser"
            named = _SEARCH_IN.search(query)
            if named is not None:
                engine = named.group("engine").lower().replace(" ", "")
                query = query[: named.start()]
        if not engine:  # "google X in chrome": the verb says the engine
            lead = _LEAD_ENGINE.match(text)
            engine = lead.group(1).lower() if lead else ""
        query = re.sub(r"(?i)^(?:for|about)\s+", "", query)
        query = " ".join(query.strip(" .,;:!?\"'“”‘’").split())
        if not query:
            return None
        return Search(query[:500], engine or "google")
    return None


# "read the page in my browser", "what does this web page say", "read me the article I have
# open", "what's on this tab". A plain "the page" needs where it is ("in my browser", "I have
# open"): "read page 3" or "read the page" is a document's, never the browser's.
_PAGE_THING = (
    r"(?:(?:the|this|my|that|current)\s+)+(?P<thing>web\s*page|webpage|page|tab|website|site"
    r"|article)"
)
_PAGE_WHERE = (
    r"(?P<where>(?:that\s+is\s+|that'?s\s+|which\s+is\s+)?(?:open|up|in\s+front)"
    r"(?:\s+" + _IN_BROWSER + r")?"
    r"|(?:i\s+have|i'?ve\s+got|i'?m\s+on|i\s+am\s+on|i'?m\s+looking\s+at|i\s+am\s+looking\s+at"
    r"|i'?m\s+reading|i\s+am\s+reading)(?:\s+(?:open|up))?(?:\s+" + _IN_BROWSER + r")?"
    r"|" + _IN_BROWSER + r")"
)
_READ_PAGE = re.compile(
    r"(?i)^\s*(?:read(?:\s+me|\s+out|\s+aloud|\s+out\s+loud)?|what\s+does|what(?:'s|\s+is)\s+on"
    r"|tell\s+me\s+what(?:'s|\s+is)\s+on|get\s+(?:me\s+)?the\s+text\s+(?:of|from)"
    r"|copy\s+the\s+text\s+(?:of|from))\s+" + _PAGE_THING + r"(?:\s+" + _PAGE_WHERE + r")?"
    r"(?:\s+(?:say|says))?(?:\s+(?:to\s+me|for\s+me|please))?\s*[?.!]*\s*$"
)


def page(text: str) -> str | None:
    """The words that ask for the page open in the browser, or None."""
    found = _READ_PAGE.match(text)
    if found is None:
        return None
    if found.group("thing").lower() == "page" and not found.group("where"):
        return None
    return found.group(0).strip()


# "summarize the page in my browser", "tl;dr this article", "give me the gist of the tab I have
# open", "what is this web page about" (2026-10-18, the owner's decision 6(b): browser.summarize,
# read by the model on this machine only). The whole request, as for reading it: a plain "the
# page" needs where it is, and an address, a file or the inbox is never the page in the browser.
_SUMMARY_VERB = (
    r"(?:summari[sz]e|sum\s+up|recap|tl;?\s*dr|give\s+me\s+(?:a\s+|the\s+)?(?:quick\s+|short\s+"
    r"|brief\s+)?(?:summary|gist|tl;?\s*dr|rundown|overview|recap|key\s+points|main\s+points"
    r"|highlights|takeaways|short\s+version)\s+of|what\s+(?:is|'s|are)\s+(?:the\s+)?(?:gist"
    r"|main\s+points?|key\s+points|key\s+takeaways?|takeaways?)\s+(?:of|from|in))"
)
_SUMMARY_TAIL = (
    r"(?:\s+(?:for\s+me|please|briefly|quickly|in\s+(?:a\s+few|one|two|three|\d)\s+"
    r"(?:sentences?|lines?|points?|bullets?|words)))*\s*[?.!]*\s*$"
)
_SUMMARIZE_PAGE = re.compile(
    r"(?i)^\s*"
    + _SUMMARY_VERB
    + r"\s+"
    + _PAGE_THING
    + r"(?:\s+"
    + _PAGE_WHERE
    + r")?"
    + _SUMMARY_TAIL
)
_PAGE_ABOUT = re.compile(
    r"(?i)^\s*what(?:'s|\s+is)\s+" + _PAGE_THING + r"(?:\s+" + _PAGE_WHERE + r")?\s+(?:all\s+)?"
    r"about\s*[?.!]*\s*$"
)


def page_summary(text: str) -> str | None:
    """The words that ask for a summary of the page open in the browser, or None."""
    found = _SUMMARIZE_PAGE.match(text) or _PAGE_ABOUT.match(text)
    if found is None:
        return None
    if found.group("thing").lower() == "page" and not found.group("where"):
        return None
    return found.group(0).strip()


def browser(text: str) -> str:
    """The browser the words name in their last "in Chrome" / "in my browser" (a value of
    ``BROWSERS``), else ``DEFAULT``: the person's own default browser."""
    cues = list(BROWSER_CUE.finditer(text))
    if not cues:
        return DEFAULT
    name = " ".join(cues[-1].group("name").lower().split())
    return BROWSERS.get(name, DEFAULT)
