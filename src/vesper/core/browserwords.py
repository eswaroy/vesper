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
from typing import Any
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
    engine: str  # a key of ENGINES, or a catalogued site's id (core/sites.py) with a search

    def address(self) -> str:
        if self.engine in ENGINES:
            return ENGINES[self.engine].format(quote_plus(self.query))
        return engine_site(self.engine).search_address(self.query)


def engine_site(engine: str) -> Any:
    """The catalogued site whose own search ``engine`` names; ValueError for any other."""
    from vesper.core import sites

    for site in sites.CATALOGUE:
        if site.id == engine and site.search:
            return site
    raise ValueError(f"{engine} has no search vesper opens")


def engine_label(engine: str) -> str:
    if engine in ENGINES:
        named = {"youtube": "YouTube", "duckduckgo": "DuckDuckGo"}
        return named.get(engine, engine.title())
    site = engine_site(engine)
    return site.names[0].title() if site.names[0].islower() else site.names[0]


# A site's own search, named (2026-10-24): "search amazon for headphones", "find a usb hub on
# flipkart", "look up asyncio on stack overflow". A site with its own capability in vesper
# (GitHub, Hugging Face, arXiv, Wikipedia, Gmail: ``sites.Site.tool``) keeps it unless the words
# say the browser; a bare "search for X" opens the default engine (the owner's choice, delegated).
_SITE_SEARCHES = (
    re.compile(r"(?i)^\s*(?:search|look\s+up|look\s+for|find)\s+(?:on\s+|in\s+)?(?P<site>.+?)"
               r"\s+for\s+(?P<q>.+?)\s*[.!?]*\s*$"),
    re.compile(r"(?i)^\s*(?:search(?:\s+for)?|look\s+up|look\s+for|find|show\s+me)\s+(?P<q>.+?)"
               r"\s+(?:on|in|at|from)\s+(?P<site>.+?)\s*[.!?]*\s*$"),
)  # fmt: skip
# "open amazon and search for X" (2026-10-25): opening the site is the search's own first part,
# so it is the site's search, one step, with no model.
_OPEN_THEN_SEARCH = re.compile(
    r"(?i)^\s*(?:open|go\s+to|visit|head\s+to|navigate\s+to)\s+(?P<site>.+?)\s*"
    r"(?:,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+(?:then\s+)?|\s+then\s+)"
    r"(?:search(?:\s+for)?|look\s+(?:up|for)|find)\s+(?P<q>.+?)\s*[.!?]*\s*$"
)
_SITE_SEARCHES = (*_SITE_SEARCHES, _OPEN_THEN_SEARCH)
# A step after the search ("... then sort by price"): a task of several steps, not one search.
_ANOTHER_STEP = re.compile(
    r"(?i)(?:,|\s+and|\s+then)\s+(?:then\s+)?(?:sort|filter|open|click|add|play|watch|select"
    r"|choose|scroll|show|read|check|compare|type|go|buy|subscribe|follow)\b"
)
_BARE_SEARCH = re.compile(r"(?i)^\s*(?:search(?:\s+for)?|search\s+up)\s+(?P<q>.+?)\s*[.!?]*\s*$")
# Searches vesper's own capabilities make, or the web listed in vesper: never the browser's bare
# search ("search the web for X" is web.search's; papers, repositories, models have their own).
_NOT_BARE = re.compile(
    r"(?i)^(?:the\s+)?(?:web|internet|online|net)\b|\b(?:papers?|arxiv|repos?|repositor(?:y|ies)"
    r"|hugging\s*face|models?|datasets?|files?|folders?|documents?|e-?mails?|mails?|inbox|notes?"
    r"|reminders?|tasks?|calendar|events?|meetings?|wikipedia|my|our)\b"
)
_POLITE = re.compile(
    r"(?i)^\s*(?:(?:hey\s+)?vesper[,\s]+)?(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:please\s+)?"
)


_OWN_TOOL = Search("", "")  # a site vesper searches itself was named: not the browser's
# What a thing is called is what to search for (2026-10-25: "open arxiv and search for paper
# called attention is all you need"): "a paper called X", "the song named X" search for X.
_CALLED = re.compile(
    r"(?i)^(?:the\s+|a\s+|an\s+)?(?:paper|article|book|video|song|movie|film|show|series|repo"
    r"|repository|project|model|dataset|product|item|app|game|course|podcast|album|playlist"
    r"|channel|post|page)s?\s+(?:called|named|titled|entitled)\s+"
)


def _apps_own_search(text: str) -> bool:
    from vesper.core import systemwords

    return systemwords.app_search(text) is not None


def opened_then_searched(text: str) -> Search | None:
    """ "open amazon and search for X" as the site's own search; None for any other shape, a
    site without its own search, or another step after the search (browser.task's)."""
    found = _site_search(text, bool(BROWSER_CUE.search(text)), (_OPEN_THEN_SEARCH,))
    return None if found is None or found is _OWN_TOOL else found


def _site_search(text: str, cue: bool, patterns: tuple[Any, ...] = ()) -> Search | None:
    """The named site's own search; ``_OWN_TOOL`` when the site has a capability of its own in
    vesper and the browser was not said ("search github for X" is gh.search_repos's)."""
    from vesper.core import sites

    for pattern in patterns or _SITE_SEARCHES:
        found = pattern.match(BROWSER_CUE.sub("", text).strip())
        if found is None:
            continue
        if pattern is _OPEN_THEN_SEARCH and not cue and _apps_own_search(text):
            continue  # "open spotify and search for X" is the app's own search (app.search)
        site = sites.searchable(found.group("site"))
        if site is None:
            continue
        # "search arxiv for X" is vesper's own search (arxiv.search); "open arxiv and search for
        # X" says the browser by its opening verb (2026-10-25): the site's own search page.
        if site.tool and not cue and pattern is not _OPEN_THEN_SEARCH:
            return _OWN_TOOL
        query = " ".join(found.group("q").strip(" .,;:!?\"'“”‘’").split())
        query = _CALLED.sub("", re.sub(r"(?i)^(?:for|about)\s+", "", query))
        if _ANOTHER_STEP.search(query):
            return None  # the search is only one of several steps: browser.task's
        if query:
            return Search(query[:500], site.id)
    return None


def site(text: str) -> str | None:
    """The address the request asks to open, ``https://`` added when it was written without
    one, or the address a named site leads to (``core/sites.py``, 2026-10-24: "go to github",
    "open my youtube subscriptions"); None when the words do not ask to open one. Two
    addresses for one name raise ``sites.Ambiguous`` (a question, never a pick)."""
    found = _SITE.match(text)
    if found is None:
        named = place(text)
        return named.address if named is not None else None
    address = found.group("site")
    while address and address[-1] in _TRAILING:
        address = address[:-1]
    if not address.lower().startswith(("http://", "https://")):
        address = f"https://{address}"
    return address if valid(address) is None else None


# "go to github", "open my github notifications on chrome", "take me to the claude website":
# the opening verb, a name (core/sites.py), and nothing else but where.
_NAMED = re.compile(
    r"(?i)^\s*" + _OPENING + r"\s+(?P<name>.+?)(?:\s+" + _IN_BROWSER + r")?"
    r"(?:\s+(?:for\s+me|please))?\s*[.!]?\s*$"
)
_SAID_SITE = re.compile(
    r"(?i)\b(?:web\s*site|site|web\s*page|home\s*page|in\s+(?:my|the|a)\s+(?:web\s+)?browser"
    r"|on\s+(?:my|the|a)?\s*(?:web\s+)?browser|in\s+(?:chrome|edge|firefox|brave|opera)"
    r"|on\s+(?:chrome|edge|firefox|brave|opera))\b"
)
_NOT_A_SITE = re.compile(r"(?i)\.(?:\w{1,5})\s*$|[\\/:]|\bfiles?\b|\bfolders?\b|\bdocuments?\b")
_GOING = re.compile(
    r"(?i)^\s*(?:go\s+to|goto|visit|take\s+me\s+to|navigate\s+to|browse\s+to|head\s+to)\b"
)


def place(text: str) -> Any:
    """The named site the words ask to open (``sites.Place``), or None. An application installed
    by that name is ``app.open``'s unless the words say a site or a browser ("open spotify" is
    the app; "open the spotify website" is the site)."""
    from vesper.core import sites

    found = _NAMED.match(text)
    if found is None:
        return None
    name = found.group("name")
    if _NOT_A_SITE.search(name):
        return None
    named = sites.place(name)
    if named is None:
        return None
    # "go to youtube", "visit amazon": only ever somewhere to go. "open youtube" may be the app
    # installed by that name (a web app's shortcut too), unless the words say a site or browser.
    if _GOING.match(text) is None and not _SAID_SITE.search(text) and _installed(name):
        return None
    return named


def _installed(name: str) -> bool:
    """An application installed by that name, other than a browser's web app (a "Chrome Apps"
    shortcut to chrome_proxy.exe is the website itself: the site opens instead). A Store app
    counts (2026-10-25: WhatsApp or Netflix from the Store opens the app, never its website)."""
    try:
        from vesper.capabilities.actions import apps

        key = apps.resolve_application_name(name)
        if key is None:
            return False
        found = apps.installed_applications().get(key)
        if getattr(found, "kind", "desktop") == "web_app":
            return False
        executable = str(getattr(found, "executable", "") or "").lower()
        shortcut = str(getattr(found, "shortcut", "") or "").lower()
        web_app = executable.endswith(("chrome_proxy.exe", "msedge_proxy.exe")) or any(
            folder in shortcut for folder in ("\\chrome apps\\", "\\edge apps\\")
        )
        return not web_app
    except Exception:  # noqa: BLE001 - no app catalog (tests, a machine without one): not an app
        return False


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
    text = _POLITE.sub("", text, count=1)
    cue = BROWSER_CUE.search(text) is not None
    named = _site_search(text, cue)
    if named is _OWN_TOOL:
        return None
    if named is not None:
        return named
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
    return _bare_search(text)


def _bare_search(text: str) -> Search | None:
    """ "search for claude ai", "search up the eclipse tonight": the owner's default engine in
    the default browser (2026-10-24, the owner's choice, delegated). Never the web listed in
    vesper ("search the web for X" is web.search's), never what has its own search."""
    from vesper.core.parameters import web_query

    found = _BARE_SEARCH.match(text)
    if found is None or web_query(text) is not None:
        return None
    query = " ".join(found.group("q").strip(" .,;:!?\"'“”‘’").split())
    if not query or _NOT_BARE.search(query) or first_result(text) is not None:
        return None
    return Search(query[:500], "google")


# "search claude ai and open the first link", "open the top result for rust lifetimes", "go to
# the first result for pytorch docs" (2026-10-24): the first result, opened directly
# (browser.open_result: the web search finds it; nothing is clicked).
_FIRST = r"(?:first|top|1st)\s+(?:search\s+)?(?:result|link|hit|one|website|site|page)"
_FIRST_RESULTS = (
    re.compile(r"(?i)^\s*(?:search(?:\s+for)?|google|look\s+up|find)\s+(?P<q>.+?)\s*,?\s+and\s+"
               r"(?:then\s+)?(?:open|click|go\s+to|visit|take\s+me\s+to)\s+(?:on\s+)?(?:the\s+)?"
               + _FIRST + r"\b.*$"),
    re.compile(r"(?i)^\s*(?:open|click|go\s+to|visit|take\s+me\s+to|show\s+me|load)\s+(?:the\s+)?"
               + _FIRST + r"\s+(?:for|about|on|of)\s+(?P<q>.+?)\s*[.!?]*\s*$"),
)  # fmt: skip
_ON_ENGINE = re.compile(r"(?i)\s+(?:on|in|using|with)\s+(?:google|bing|duck\s*duck\s*go|the\s+web"
                        r"|the\s+internet|my\s+browser|the\s+browser|chrome|edge)\s*$")  # fmt: skip


def first_result(text: str) -> str | None:
    """The words whose first web result the request asks to open, or None."""
    from vesper.core.parameters import _OWN_THINGS

    if _OWN_THINGS.search(text):
        return None
    text = _POLITE.sub("", text, count=1)
    for pattern in _FIRST_RESULTS:
        found = pattern.match(text)
        if found is None:
            continue
        query = _ON_ENGINE.sub("", found.group("q"))
        query = " ".join(query.strip(" .,;:!?\"'“”‘’").split())
        return query[:400] or None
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
