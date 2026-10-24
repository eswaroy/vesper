"""Sites by name: where "go to github", "open my youtube subscriptions" and "search amazon for
headphones" lead (2026-10-24, stage 1 of the task runner; documents/task-runner.md).

An address comes from one of three places, never a model's guess:

1. **the words**, written out ("github.com", "https://...": ``browserwords.site`` reads those);
2. **this catalogue**: official addresses, reviewed by hand, with each site's own search address
   and a few named pages ("github notifications", "youtube watch later", "new google doc");
3. **the owner's bookmarks** in Chrome, Edge, Comet and Brave, read on this machine only (their
   names and addresses, never the history), while ``vesper sites bookmarks`` is on (the owner's
   decision, delegated 2026-10-24: on).

A name must be the whole object of the words, matched exactly after folding case and punctuation
("claude.ai" = "claude ai"); two different addresses for one name are a question, never a pick.
The address is shown by the gate before anything opens (browser.open_url asks first).
"""

import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus, urlsplit


@dataclass(frozen=True, slots=True)
class Site:
    id: str
    names: tuple[str, ...]
    home: str
    search: str = ""  # the site's own search address, {} for the words
    pages: dict[str, str] = field(default_factory=dict)  # a named page -> its address
    tool: str = ""  # a vesper capability that searches it and lists results in vesper

    def search_address(self, words: str) -> str:
        """The site's search for the words; a path ({} after a slash) is quoted as a path."""
        path_style = re.search(r"/\{\}(?:$|[?#])", self.search) is not None
        return self.search.replace("{}", quote(words) if path_style else quote_plus(words))


def _s(id: str, names: str, home: str, search: str = "", pages: dict[str, str] | None = None,
       tool: str = "") -> Site:  # fmt: skip
    return Site(id, tuple(n.strip() for n in names.split("|")), home, search, pages or {}, tool)


_GH = "https://github.com"
_GM = "https://mail.google.com/mail/u/0/#"
_YT = "https://www.youtube.com"
# Official addresses only, each checked by hand. A name that two sites could own is left out
# (bookmarks may still name it for the owner). Searches open the site's own search page.
CATALOGUE: tuple[Site, ...] = (
    # ----- search engines and answers
    _s("google", "google|google search", "https://www.google.com",
       "https://www.google.com/search?q={}",
       {"images": "https://images.google.com", "news": "https://news.google.com",
        "account": "https://myaccount.google.com"}),
    _s("bing", "bing", "https://www.bing.com", "https://www.bing.com/search?q={}"),
    _s("duckduckgo", "duckduckgo|duck duck go|ddg", "https://duckduckgo.com",
       "https://duckduckgo.com/?q={}"),
    _s("google-images", "google images", "https://images.google.com",
       "https://www.google.com/search?tbm=isch&q={}"),
    _s("google-news", "google news", "https://news.google.com",
       "https://news.google.com/search?q={}"),
    _s("google-scholar", "google scholar|scholar", "https://scholar.google.com",
       "https://scholar.google.com/scholar?q={}"),
    _s("wolfram-alpha", "wolfram alpha|wolframalpha|wolfram", "https://www.wolframalpha.com",
       "https://www.wolframalpha.com/input?i={}"),
    _s("google-translate", "google translate|translate", "https://translate.google.com",
       "https://translate.google.com/?sl=auto&tl=en&op=translate&text={}"),
    # ----- AI
    _s("claude", "claude|claude ai|anthropic claude", "https://claude.ai",
       pages={"new chat": "https://claude.ai/new", "projects": "https://claude.ai/projects"}),
    _s("chatgpt", "chatgpt|chat gpt|openai chatgpt", "https://chatgpt.com"),
    _s("gemini", "gemini|google gemini", "https://gemini.google.com"),
    _s("perplexity", "perplexity|perplexity ai", "https://www.perplexity.ai"),
    _s("copilot", "copilot|microsoft copilot", "https://copilot.microsoft.com"),
    _s("ai-studio", "google ai studio|ai studio", "https://aistudio.google.com"),
    _s("anthropic-console", "anthropic console|claude console", "https://console.anthropic.com"),
    _s("openai-platform", "openai platform|openai api", "https://platform.openai.com"),
    _s("groq-console", "groq console|groq", "https://console.groq.com"),
    _s("huggingface", "hugging face|huggingface|hf", "https://huggingface.co",
       "https://huggingface.co/models?search={}",
       {"papers": "https://huggingface.co/papers", "datasets": "https://huggingface.co/datasets",
        "spaces": "https://huggingface.co/spaces", "models": "https://huggingface.co/models"},
       tool="hf.search"),
    _s("kaggle", "kaggle", "https://www.kaggle.com", "https://www.kaggle.com/search?q={}",
       {"notebooks": "https://www.kaggle.com/code", "datasets": "https://www.kaggle.com/datasets",
        "competitions": "https://www.kaggle.com/competitions"}),
    _s("colab", "colab|google colab|colaboratory", "https://colab.research.google.com"),
    _s("arxiv", "arxiv", "https://arxiv.org",
       "https://arxiv.org/search/?searchtype=all&query={}", tool="arxiv.search"),
    _s("semantic-scholar", "semantic scholar", "https://www.semanticscholar.org",
       "https://www.semanticscholar.org/search?q={}"),
    _s("overleaf", "overleaf", "https://www.overleaf.com",
       pages={"projects": "https://www.overleaf.com/project"}),
    # ----- code
    _s("github", "github|git hub", _GH, "https://github.com/search?q={}",
       {"notifications": f"{_GH}/notifications", "pull requests": f"{_GH}/pulls",
        "pulls": f"{_GH}/pulls", "issues": f"{_GH}/issues", "new repository": f"{_GH}/new",
        "new repo": f"{_GH}/new", "settings": f"{_GH}/settings/profile",
        "stars": f"{_GH}/stars", "explore": f"{_GH}/explore", "trending": f"{_GH}/trending",
        "codespaces": f"{_GH}/codespaces", "gists": "https://gist.github.com",
        "copilot": f"{_GH}/copilot", "marketplace": f"{_GH}/marketplace"},
       tool="gh.search_repos"),
    _s("gitlab", "gitlab|git lab", "https://gitlab.com", "https://gitlab.com/search?search={}"),
    _s("bitbucket", "bitbucket", "https://bitbucket.org"),
    _s("stackoverflow", "stack overflow|stackoverflow|so", "https://stackoverflow.com",
       "https://stackoverflow.com/search?q={}"),
    _s("pypi", "pypi|python package index", "https://pypi.org", "https://pypi.org/search/?q={}"),
    _s("npm", "npm|npmjs", "https://www.npmjs.com", "https://www.npmjs.com/search?q={}"),
    _s("python-docs", "python docs|python documentation", "https://docs.python.org/3/",
       "https://docs.python.org/3/search.html?q={}"),
    _s("mdn", "mdn|mdn web docs|mozilla developer network", "https://developer.mozilla.org",
       "https://developer.mozilla.org/en-US/search?q={}"),
    _s("pytorch", "pytorch|pytorch docs", "https://pytorch.org"),
    _s("docker-hub", "docker hub|dockerhub", "https://hub.docker.com",
       "https://hub.docker.com/search?q={}"),
    _s("leetcode", "leetcode|leet code", "https://leetcode.com",
       pages={"problems": "https://leetcode.com/problemset/"}),
    _s("hackerrank", "hackerrank|hacker rank", "https://www.hackerrank.com"),
    _s("codeforces", "codeforces", "https://codeforces.com"),
    _s("geeksforgeeks", "geeksforgeeks|geeks for geeks|gfg", "https://www.geeksforgeeks.org",
       "https://www.geeksforgeeks.org/search/?gq={}"),
    _s("w3schools", "w3schools|w3 schools", "https://www.w3schools.com"),
    _s("vercel", "vercel", "https://vercel.com/dashboard"),
    _s("netlify", "netlify", "https://app.netlify.com"),
    _s("aws-console", "aws console|aws|amazon web services", "https://console.aws.amazon.com"),
    _s("azure-portal", "azure portal|azure", "https://portal.azure.com"),
    _s("gcp-console", "google cloud console|gcp console|google cloud",
       "https://console.cloud.google.com"),
    _s("firebase", "firebase|firebase console", "https://console.firebase.google.com"),
    _s("tailscale", "tailscale|tailscale admin", "https://login.tailscale.com/admin"),
    _s("chrome-web-store", "chrome web store|chrome store", "https://chromewebstore.google.com",
       "https://chromewebstore.google.com/search/{}"),
    # ----- Google and Microsoft productivity
    _s("gmail", "gmail|google mail", "https://mail.google.com",
       pages={"inbox": f"{_GM}inbox", "sent": f"{_GM}sent", "drafts": f"{_GM}drafts",
              "starred": f"{_GM}starred", "spam": f"{_GM}spam"}, tool="gmail.search"),
    _s("google-drive", "google drive|drive", "https://drive.google.com/drive/my-drive",
       "https://drive.google.com/drive/search?q={}",
       {"shared with me": "https://drive.google.com/drive/shared-with-me",
        "recent": "https://drive.google.com/drive/recent",
        "starred": "https://drive.google.com/drive/starred"}),
    _s("google-docs", "google docs|docs", "https://docs.google.com/document/",
       pages={"new document": "https://docs.new", "new doc": "https://docs.new"}),
    _s("google-sheets", "google sheets|sheets", "https://docs.google.com/spreadsheets/",
       pages={"new spreadsheet": "https://sheets.new", "new sheet": "https://sheets.new"}),
    _s("google-slides", "google slides|slides", "https://docs.google.com/presentation/",
       pages={"new presentation": "https://slides.new", "new slides": "https://slides.new"}),
    _s("google-forms", "google forms", "https://docs.google.com/forms/",
       pages={"new form": "https://forms.new"}),
    _s("google-calendar", "google calendar", "https://calendar.google.com",
       pages={"new event": "https://cal.new"}),
    # Google's own shortcuts for a new, blank file (docs.new and its kin), by their plain names
    _s("new-google-doc", "new google doc|new google document|blank google doc", "https://docs.new"),
    _s("new-google-sheet", "new google sheet|new google spreadsheet|blank google sheet",
       "https://sheets.new"),
    _s("new-google-slides", "new google slides|new google presentation|new google slide deck",
       "https://slides.new"),
    _s("new-google-form", "new google form", "https://forms.new"),
    _s("new-google-meet", "new google meet|new meet link|new meeting link", "https://meet.new"),
    _s("google-meet", "google meet|meet", "https://meet.google.com",
       pages={"new meeting": "https://meet.new"}),
    _s("google-photos", "google photos", "https://photos.google.com"),
    _s("google-keep", "google keep|keep", "https://keep.google.com"),
    _s("google-maps", "google maps|maps", "https://www.google.com/maps",
       "https://www.google.com/maps/search/{}"),
    _s("google-flights", "google flights", "https://www.google.com/travel/flights"),
    _s("outlook", "outlook|outlook mail|hotmail", "https://outlook.live.com/mail/"),
    _s("office", "office|microsoft office|microsoft 365|office 365", "https://www.office.com"),
    _s("onedrive", "onedrive|one drive", "https://onedrive.live.com"),
    _s("dropbox", "dropbox", "https://www.dropbox.com/home"),
    _s("notion", "notion", "https://www.notion.so"),
    _s("trello", "trello", "https://trello.com"),
    _s("figma", "figma", "https://www.figma.com"),
    _s("canva", "canva", "https://www.canva.com"),
    _s("slack", "slack|slack web", "https://app.slack.com"),
    _s("discord", "discord|discord web", "https://discord.com/app"),
    _s("whatsapp-web", "whatsapp web|whatsapp", "https://web.whatsapp.com"),
    _s("telegram-web", "telegram web|telegram", "https://web.telegram.org"),
    # ----- social and media
    _s("youtube", "youtube|you tube|yt", _YT, "https://www.youtube.com/results?search_query={}",
       {"subscriptions": f"{_YT}/feed/subscriptions", "history": f"{_YT}/feed/history",
        "watch later": f"{_YT}/playlist?list=WL", "liked videos": f"{_YT}/playlist?list=LL",
        "library": f"{_YT}/feed/you", "shorts": f"{_YT}/shorts", "studio":
        "https://studio.youtube.com"}),  # fmt: skip
    _s("youtube-music", "youtube music|yt music", "https://music.youtube.com",
       "https://music.youtube.com/search?q={}"),
    _s("spotify-web", "spotify|spotify web|spotify web player", "https://open.spotify.com",
       "https://open.spotify.com/search/{}"),
    _s("netflix", "netflix", "https://www.netflix.com", "https://www.netflix.com/search?q={}"),
    _s("prime-video", "prime video|amazon prime video", "https://www.primevideo.com"),
    _s("hotstar", "hotstar|jiohotstar|jio hotstar|disney hotstar", "https://www.hotstar.com"),
    _s("twitch", "twitch", "https://www.twitch.tv"),
    _s("imdb", "imdb", "https://www.imdb.com", "https://www.imdb.com/find/?q={}"),
    _s("x", "x|twitter|x com", "https://x.com", "https://x.com/search?q={}",
       {"notifications": "https://x.com/notifications", "messages": "https://x.com/messages",
        "bookmarks": "https://x.com/i/bookmarks"}),
    _s("reddit", "reddit", "https://www.reddit.com", "https://www.reddit.com/search/?q={}"),
    _s("linkedin", "linkedin|linked in", "https://www.linkedin.com",
       "https://www.linkedin.com/search/results/all/?keywords={}",
       {"messages": "https://www.linkedin.com/messaging/",
        "jobs": "https://www.linkedin.com/jobs/",
        "notifications": "https://www.linkedin.com/notifications/",
        "network": "https://www.linkedin.com/mynetwork/"}),
    _s("instagram", "instagram|insta", "https://www.instagram.com"),
    _s("facebook", "facebook|fb", "https://www.facebook.com",
       "https://www.facebook.com/search/top?q={}"),
    _s("pinterest", "pinterest", "https://www.pinterest.com",
       "https://www.pinterest.com/search/pins/?q={}"),
    _s("quora", "quora", "https://www.quora.com", "https://www.quora.com/search?q={}"),
    _s("medium", "medium", "https://medium.com", "https://medium.com/search?q={}"),
    _s("wikipedia", "wikipedia|wiki", "https://en.wikipedia.org",
       "https://en.wikipedia.org/w/index.php?search={}", tool="reference.lookup"),
    _s("merriam-webster", "merriam webster|merriam-webster", "https://www.merriam-webster.com",
       "https://www.merriam-webster.com/dictionary/{}"),
    # ----- shopping, travel, food, money (India first: the owner's own)
    _s("amazon", "amazon|amazon india|amazon in", "https://www.amazon.in",
       "https://www.amazon.in/s?k={}",
       {"orders": "https://www.amazon.in/gp/css/order-history",
        "cart": "https://www.amazon.in/gp/cart/view.html"}),
    _s("amazon-com", "amazon com|amazon us", "https://www.amazon.com",
       "https://www.amazon.com/s?k={}"),
    _s("flipkart", "flipkart", "https://www.flipkart.com", "https://www.flipkart.com/search?q={}"),
    _s("myntra", "myntra", "https://www.myntra.com"),
    _s("ebay", "ebay", "https://www.ebay.com", "https://www.ebay.com/sch/i.html?_nkw={}"),
    _s("swiggy", "swiggy", "https://www.swiggy.com"),
    _s("zomato", "zomato", "https://www.zomato.com"),
    _s("irctc", "irctc", "https://www.irctc.co.in"),
    _s("makemytrip", "makemytrip|make my trip", "https://www.makemytrip.com"),
    _s("booking", "booking com|booking dot com", "https://www.booking.com"),
    _s("airbnb", "airbnb", "https://www.airbnb.com"),
    _s("bookmyshow", "bookmyshow|book my show", "https://in.bookmyshow.com"),
    _s("paypal", "paypal", "https://www.paypal.com"),
    _s("zerodha", "zerodha|kite|zerodha kite", "https://kite.zerodha.com"),
    _s("groww", "groww", "https://groww.in"),
    # ----- learning and news
    _s("coursera", "coursera", "https://www.coursera.org",
       "https://www.coursera.org/search?query={}"),
    _s("udemy", "udemy", "https://www.udemy.com", "https://www.udemy.com/courses/search/?q={}"),
    _s("khan-academy", "khan academy", "https://www.khanacademy.org"),
    _s("bbc-news", "bbc news|bbc", "https://www.bbc.com/news"),
    _s("the-hindu", "the hindu|hindu", "https://www.thehindu.com"),
    _s("ndtv", "ndtv", "https://www.ndtv.com"),
    _s("times-of-india", "times of india|toi", "https://timesofindia.indiatimes.com"),
    _s("reuters", "reuters", "https://www.reuters.com"),
    _s("cnn", "cnn", "https://www.cnn.com"),
    _s("desmos", "desmos|desmos calculator", "https://www.desmos.com/calculator"),
    _s("speedtest", "speedtest|speed test", "https://www.speedtest.net"),
)  # fmt: skip

_FOLD = re.compile(r"[^a-z0-9]+")


def fold(text: str) -> str:
    """Case, punctuation and spacing folded: "Claude.ai" and "claude ai" are one name."""
    return " ".join(_FOLD.sub(" ", text.lower()).split())


_BY_NAME: dict[str, list[Site]] = {}
for _site in CATALOGUE:
    for _name in _site.names:
        _BY_NAME.setdefault(fold(_name), []).append(_site)
SEARCHABLE = {name for name, found in _BY_NAME.items() if any(s.search for s in found)}


@dataclass(frozen=True, slots=True)
class Place:
    """Where a name leads: the address, what it is, and where the name came from."""

    address: str
    label: str  # "GitHub notifications", "your bookmark 'Kite'"
    source: str  # "catalogue" | "bookmark"
    site: Site | None = None


class Ambiguous(Exception):
    """Two different addresses for the same name: a question, never a pick."""

    def __init__(self, name: str, places: list[Place]):
        super().__init__(name)
        self.name, self.places = name, places


_FILLER_LEAD = re.compile(r"^(?:(?:my|our|the|a|an)\s+)+", re.IGNORECASE)
_FILLER_TAIL = re.compile(
    r"\s+(?:web\s*site|site|web\s*page|home\s*page|page|website|dot\s+com|tab)\s*$",
    re.IGNORECASE,
)


def _clean(words: str) -> str:
    words = " ".join(str(words or "").split()).strip(" .,;:!?\"'“”‘’")
    words = _FILLER_LEAD.sub("", words)
    words = _FILLER_TAIL.sub("", words)
    return words.strip()


def _label(site: Site) -> str:
    return site.names[0].title() if site.names[0].islower() else site.names[0]


def place(words: str, *, bookmarks: bool | None = None) -> Place | None:
    """The address a name leads to: a catalogued site, one of its named pages ("github
    notifications", "watch later on youtube"), or a bookmark. None when nothing is named that
    way; ``Ambiguous`` when two different addresses are."""
    name = _clean(words)
    key = fold(name)
    if not key:
        return None
    sites = _BY_NAME.get(key)
    if sites:
        return _one(name, [Place(s.home, _label(s), "catalogue", s) for s in sites])
    page = _page(key)
    if page is not None:
        return page
    if bookmarks is None:
        bookmarks = read_settings()["bookmarks"]
    if bookmarks:
        found = bookmarked(key)
        if found:
            return _one(name, found)
    return None


def _one(name: str, places: list[Place]) -> Place:
    unique = {p.address: p for p in places}
    if len(unique) > 1:
        raise Ambiguous(name, list(unique.values()))
    return next(iter(unique.values()))


def _page(key: str) -> Place | None:
    """ "github notifications", "notifications on github", "youtube's watch later"."""
    for site_key, sites in _BY_NAME.items():
        for site in sites:
            for page, address in site.pages.items():
                page_key = fold(page)
                if key in (f"{site_key} {page_key}", f"{page_key} on {site_key}",
                           f"{page_key} in {site_key}", f"{site_key} s {page_key}",
                           f"{page_key} of {site_key}"):  # fmt: skip
                    return Place(address, f"{_label(site)} {page}", "catalogue", site)
    return None


def searchable(words: str) -> Site | None:
    """The catalogued site a search names ("amazon", "stack overflow"), when it has one."""
    sites = _BY_NAME.get(fold(_clean(words)), [])
    found = [s for s in sites if s.search]
    return found[0] if len(found) == 1 else None


# ------------------------------------------------------------------ the owner's bookmarks
BROWSER_DATA = (
    ("Chrome", Path("Google") / "Chrome" / "User Data"),
    ("Edge", Path("Microsoft") / "Edge" / "User Data"),
    ("Comet", Path("Perplexity") / "Comet" / "User Data"),
    ("Brave", Path("BraveSoftware") / "Brave-Browser" / "User Data"),
)
_BOOKMARK_CACHE: dict[str, Any] = {"stamp": None, "names": {}}
_BOOKMARK_LOCK = threading.Lock()
_TITLE_SPLIT = re.compile(r"\s+[-|–—:·]\s+")


def bookmark_files(local_appdata: Path | None = None) -> list[tuple[str, Path]]:
    """Every profile's Bookmarks file of the Chromium browsers installed here."""
    base = local_appdata or Path(os.environ.get("LOCALAPPDATA", ""))
    found: list[tuple[str, Path]] = []
    if not str(base):
        return found
    for browser, data in BROWSER_DATA:
        root = base / data
        try:
            profiles = [p for p in root.iterdir() if p.is_dir()]
        except OSError:
            continue
        for profile in sorted(profiles):
            path = profile / "Bookmarks"
            if path.is_file():
                found.append((browser, path))
    return found


def _walk(node: dict[str, Any], out: list[tuple[str, str]]) -> None:
    if node.get("type") == "url":
        out.append((str(node.get("name") or ""), str(node.get("url") or "")))
    for child in node.get("children") or ():
        if isinstance(child, dict):
            _walk(child, out)


def _bookmark_names(files: list[tuple[str, Path]]) -> dict[str, list[Place]]:
    """name -> places. A bookmark is named by its title, the title's first part ("Kite -
    Zerodha" -> "kite"), and its site's own name ("netbanking.examplebank.com" ->
    "examplebank"). Only http(s) addresses; never a javascript: or file: one."""
    names: dict[str, list[Place]] = {}
    for _browser, path in files:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        marks: list[tuple[str, str]] = []
        for root in (document.get("roots") or {}).values():
            if isinstance(root, dict):
                _walk(root, marks)
        for title, address in marks:
            parts = urlsplit(address)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                continue
            label = f'your bookmark "{title.strip()[:60] or parts.hostname}"'
            keys = {fold(title)}
            first = _TITLE_SPLIT.split(title.strip())[0]
            keys.add(fold(first))
            host = parts.hostname.lower().removeprefix("www.")
            pieces = host.split(".")
            if len(pieces) >= 2:
                keys.add(fold(pieces[-2]))
            for key in keys:
                if key and len(key) >= 2:
                    names.setdefault(key, []).append(Place(address, label, "bookmark"))
    return names


def bookmarked(key: str, files: list[tuple[str, Path]] | None = None) -> list[Place]:
    """The bookmarks a folded name leads to (cached until a Bookmarks file changes)."""
    files = bookmark_files() if files is None else files
    stamp = tuple((str(p), p.stat().st_mtime_ns) for _, p in files if p.exists())
    with _BOOKMARK_LOCK:
        if _BOOKMARK_CACHE["stamp"] != stamp:
            _BOOKMARK_CACHE["names"] = _bookmark_names(files)
            _BOOKMARK_CACHE["stamp"] = stamp
        names = _BOOKMARK_CACHE["names"]
    found = names.get(key) or names.get(key.replace(" ", ""), [])
    return list(found)


# ------------------------------------------------------------------ the owner's switch
def default_dir() -> Path:
    from vesper.memory.traces import default_db_path

    return default_db_path().parent / "sites"


def read_settings(folder: Path | None = None) -> dict[str, Any]:
    """Whether bookmarks are read (on unless the owner said off). A file this code did not
    write is the default."""
    try:
        data = json.loads(((folder or default_dir()) / "settings.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {"bookmarks": True}
    return {"bookmarks": not (isinstance(data, dict) and data.get("bookmarks") is False)}


def write_settings(settings: dict[str, Any], folder: Path | None = None) -> None:
    folder = folder or default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "settings.json.tmp"
    temporary.write_text(json.dumps(settings, indent=1) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(folder / "settings.json")


__all__ = [
    "CATALOGUE", "SEARCHABLE", "Ambiguous", "Place", "Site", "bookmark_files", "bookmarked",
    "fold", "place", "read_settings", "searchable", "write_settings",
]  # fmt: skip
