"""Reading the trusted sources (2026-10-24; ``core/sources.py`` is the registry, and
documents/trusted-sources.md the record): one client per wired source, and ``reference.lookup``.

Each client takes the topic words and returns **excerpts**: ``{"source", "name", "title", "url",
"text"}``, the source's own words (never rewritten), a few hundred characters each. They are used
two ways: listed by ``reference.lookup`` (a TOOL, no model), and given to a model with numbered
citations by ``core/factual.py`` when a factual question is answered.

**What leaves.** The typed words pass the egress gate at NORMAL before they become an address
(``lookup._check_words``), and every hop again through ``web.get`` (public hosts only, capped
bodies, no cookies, no redirect off the host's own rules). Only the topic words go, only to the
source's own hosts (``sources.WIRED[...].hosts``). Wikimedia's hosts get the project's address in
the User-Agent, as Wikimedia's policy requires of programs (they refuse one without it); no other
host does.

**Within each source's terms.** SEP's robots rules allow its entries and contents, not its search,
and ask for 5 s between requests: its contents are matched here (kept on disk for 30 days) and one
entry is read, paced. NIST's table is read whole once and kept for 30 days. OEIS forbids programs
its search, so it is catalogued, not read. What comes back is untrusted text: shown and cited,
never followed as an instruction.
"""

import html
import json
import re
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import web

# Wikimedia's User-Agent policy requires a way to reach the program's author: the project's own
# address, sent to Wikimedia's hosts only (decided 2026-10-24, documents/trusted-sources.md).
WIKIMEDIA_CONTACT = "https://github.com/eswaroy/vesper"
EXCERPT_CHARS = 1200
CACHE_DAYS = 30
MAX_BODY = 2 * 1024 * 1024
SEP_PAUSE_S = 5.0  # plato.stanford.edu's robots.txt: crawl-delay 5
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]*")
_TAG = re.compile(r"<[^>]+>")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_STOP = frozenset({
    "a", "about", "according", "an", "and", "are", "at", "be", "been", "being", "by", "can",
    "check", "could", "define", "definition", "did", "do", "does", "explain", "find", "for",
    "from", "how", "in", "is", "it", "its", "look", "many", "me", "meaning", "much", "of", "on",
    "or", "please", "s", "said", "say", "says", "tell", "that", "the", "these", "this", "those",
    "to", "up", "value", "vesper", "was", "were", "what", "when", "where", "which", "who",
    "whom", "whose", "why", "with", "word", "would", "you",
})  # fmt: skip


# ------------------------------------------------------------------ what leaves the machine
def lookup_egress(query: str, source: str = "", **_: object) -> list[tuple[str, str]]:
    from vesper.core import sources

    asked = [source] if source else ["wikipedia", *sources.fields_asked(query)]
    hosts = sorted({host for name in asked for host in sources.BY_ID[name].hosts})
    return [(f"the words {query!r}", host) for host in hosts]


# ------------------------------------------------------------------ plumbing
def _clean(text: str) -> str:
    """Markup out, entities decoded, white space folded."""
    return " ".join(html.unescape(_TAG.sub(" ", text or "")).split())


def _clip(text: str, limit: int = EXCERPT_CHARS) -> str:
    """At most ``limit`` characters, cut at a sentence end where one is near."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    ends = [m.start() for m in _SENTENCE_END.finditer(cut)]
    if ends and ends[-1] > limit // 2:
        return cut[: ends[-1]].rstrip()
    return cut.rsplit(" ", 1)[0].rstrip(",;:") + " ..."


def _content_words(text: str) -> list[str]:
    return [w.lower().strip("'") for w in _WORD.findall(text) if w.lower() not in _STOP]


def _excerpt(source: str, title: str, url: str, text: str) -> dict[str, str]:
    from vesper.core.sources import BY_ID

    return {"source": source, "name": BY_ID[source].name, "title": title.strip(),
            "url": url, "text": _clip(text)}  # fmt: skip


def _client(accept: str, contact: bool = False, timeout_s: float | None = None):
    return web.open_client(accept, contact=WIKIMEDIA_CONTACT if contact else None,
                           timeout_s=timeout_s)  # fmt: skip


def _types(*allowed: str) -> Callable[[str, str], None]:
    def check(content_type: str, url: str) -> None:
        if content_type not in allowed:
            raise CapabilityError(
                f"{web._host(url)} sent {content_type or 'no stated type'}, not "  # noqa: SLF001
                f"{' or '.join(allowed)}"
            )

    return check


_JSON = _types("application/json", "application/problem+json")


def _get(url: str, *, accept: str, check, client, resolve, contact: bool = False,
         timeout_s: float | None = None, max_bytes: int = MAX_BODY) -> bytes:  # fmt: skip
    owned = client is None
    client = client or _client(accept, contact, timeout_s)
    try:
        return web.get(client, url, check_type=check, resolve=resolve, max_bytes=max_bytes,
                       what="reference").body  # fmt: skip
    finally:
        if owned:
            client.close()


def _json(body: bytes, source: str) -> Any:
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CapabilityError(f"{source} sent an answer that is not readable JSON") from None


def _gate(words: str, host: str) -> None:
    from vesper.capabilities.tools.lookup import _check_words

    _check_words(words, host)


def _not_found(error: CapabilityError) -> bool:
    return " answered 404 " in f" {error} "


def _cache_dir() -> Path:
    from vesper.core.sources import default_dir

    return default_dir()


def _cached(name: str, fetch: Callable[[], bytes], cache_dir: Path | None) -> bytes:
    """A whole public table, kept for ``CACHE_DAYS`` in vesper's own folder (never the owner's)."""
    folder = cache_dir or _cache_dir()
    path = folder / name
    try:
        if time.time() - path.stat().st_mtime < CACHE_DAYS * 86400:
            return path.read_bytes()
    except OSError:
        pass
    body = fetch()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_bytes(body)
        temporary.replace(path)
    except OSError:
        pass  # a cache that cannot be written only costs the next fetch
    return body


_PACE_LOCK = threading.Lock()
_LAST_REQUEST: dict[str, float] = {}


def _pace(host: str, gap_s: float, deadline: float | None) -> None:
    """Keep ``gap_s`` between requests to a host that asks for it; give up rather than wait
    past ``deadline`` (a monotonic time)."""
    with _PACE_LOCK:
        now = time.monotonic()
        start = max(now, _LAST_REQUEST.get(host, 0.0) + gap_s)
        if deadline is not None and start > deadline:
            raise CapabilityError(f"{host} asks for {gap_s:g} s between requests: not asked now")
        _LAST_REQUEST[host] = start
    if start > now:
        time.sleep(start - now)


# ------------------------------------------------------------------ Wikipedia
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"


def wikipedia(topic: str, *, limit: int = 2, client=None, resolve=None,
              timeout_s: float | None = None,
              deadline: float | None = None) -> list[dict]:  # fmt: skip
    """The openings of the articles Wikipedia's own search ranks first for the words."""
    words = " ".join(topic.split())
    if not words:
        return []
    _gate(words, "en.wikipedia.org")
    # The question's content words only (2026-10-24, measured): "element has the chemical symbol
    # W" found "List of chemical elements", the grammar steering the search; words stay as typed.
    searched = " ".join(w for w in words.split() if w.lower().strip("?.,!'\"") not in _STOP)
    query = {
        "action": "query", "generator": "search", "gsrsearch": searched or words,
        "gsrlimit": limit + 1,
        "gsrnamespace": 0, "prop": "extracts|info|pageprops", "exintro": 1, "explaintext": 1,
        "exlimit": limit + 1, "inprop": "url", "ppprop": "disambiguation", "redirects": 1,
        "format": "json", "formatversion": 2,
    }  # fmt: skip
    body = _get(f"{WIKIPEDIA_API}?{urlencode(query)}", accept="application/json", check=_JSON,
                client=client, resolve=resolve, contact=True, timeout_s=timeout_s)  # fmt: skip
    pages = (_json(body, "Wikipedia").get("query") or {}).get("pages") or []
    found = []
    for page in sorted(pages, key=lambda p: p.get("index", 99)):
        if "disambiguation" in (page.get("pageprops") or {}) or not page.get("extract"):
            continue
        url = page.get("fullurl") or (
            "https://en.wikipedia.org/wiki/" + quote(page["title"].replace(" ", "_"))
        )
        found.append(_excerpt("wikipedia", page["title"], url, page["extract"]))
        if len(found) == limit:
            break
    return found


# ------------------------------------------------------------------ Wiktionary
def wiktionary(topic: str, *, client=None, resolve=None, timeout_s: float | None = None,
               deadline: float | None = None) -> list[dict]:  # fmt: skip
    """English senses of one word or short phrase, as Wiktionary gives them."""
    word = _definition_word(topic)
    if not word:
        return []
    _gate(word, "en.wiktionary.org")
    url = "https://en.wiktionary.org/api/rest_v1/page/definition/" + quote(word.replace(" ", "_"))
    try:
        body = _get(url, accept="application/json", check=_JSON, client=client, resolve=resolve,
                    contact=True, timeout_s=timeout_s)  # fmt: skip
    except CapabilityError as error:
        if _not_found(error):
            return []
        raise
    senses = []
    for usage in _json(body, "Wiktionary").get("en") or []:
        part = usage.get("partOfSpeech") or ""
        meanings = [_clean(d.get("definition", "")) for d in usage.get("definitions") or []]
        meanings = [m for m in meanings if m][:3]
        if meanings:
            senses.append(f"({part.lower()}) " + " ".join(f"{n}. {m}" for n, m in
                                                          enumerate(meanings, 1)))  # fmt: skip
        if len(senses) == 3:
            break
    if not senses:
        return []
    page = "https://en.wiktionary.org/wiki/" + quote(word.replace(" ", "_"))
    return [_excerpt("wiktionary", word, page, " ".join(senses))]


_DEFINE_FRAME = re.compile(
    r"^\s*(?:(?:please\s+)?(?:define|look\s+up)\s+(?:the\s+(?:word|term)\s+)?"
    r"|(?:what\s+is\s+)?(?:the\s+)?(?:definition|meaning)\s+of\s+(?:the\s+(?:word|term)\s+)?"
    r"|what\s+does\s+(?:the\s+(?:word|term)\s+)?)",
    re.IGNORECASE,
)


def _definition_word(topic: str) -> str:
    """The word or short phrase a definition is asked of: at most three words, quotes off."""
    words = _DEFINE_FRAME.sub("", topic)
    words = re.sub(r"\s+(?:mean|means)\s*[?.!]*\s*$", "", words, flags=re.IGNORECASE)
    words = re.sub(r"\s+(?:in|on|from)\s+(?:the\s+)?(?:wiktionary|dictionary)\b.*$", "", words,
                   flags=re.IGNORECASE)  # fmt: skip
    words = words.strip(" \"'“”‘’?.!:")
    return words.lower() if 0 < len(words.split()) <= 3 else ""


# ------------------------------------------------------------------ NIST CODATA
NIST_TABLE = "https://physics.nist.gov/cuu/Constants/Table/allascii.txt"
NIST_PAGE = "https://physics.nist.gov/cuu/Constants/"
# Everyday names for constants whose CODATA name uses other words.
_CONSTANT_ALIASES = {
    "speed of light": "speed of light in vacuum",
    "gravitational constant": "newtonian constant of gravitation",
    "newton constant": "newtonian constant of gravitation",
    "newtonian constant": "newtonian constant of gravitation",
    "electron charge": "elementary charge",
    "charge of an electron": "elementary charge",
    "charge of the electron": "elementary charge",
    "avogadro number": "avogadro constant",
    "gas constant": "molar gas constant",
    "ideal gas constant": "molar gas constant",
    "permittivity of free space": "vacuum electric permittivity",
    "vacuum permittivity": "vacuum electric permittivity",
    "permeability of free space": "vacuum mag. permeability",
    "vacuum permeability": "vacuum mag. permeability",
    "standard gravity": "standard acceleration of gravity",
    "stefan boltzmann": "stefan-boltzmann constant",
    "atomic mass unit": "atomic mass constant",
    "reduced planck": "reduced planck constant",
}


def _codata_rows(text: str) -> list[tuple[str, str, str, str]]:
    """(quantity, value, uncertainty, unit) for every row of NIST's ASCII table."""
    rows = []
    started = False
    for line in text.splitlines():
        if line.startswith("-----"):
            started = True
            continue
        if not started or not line.strip():
            continue
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) < 3:
            continue
        quantity, value, uncertainty = parts[0], parts[1], parts[2]
        unit = parts[3] if len(parts) > 3 else ""
        rows.append((quantity, value, uncertainty, unit))
    return rows


def _tokens(text: str) -> list[str]:
    return [t.rstrip("s") if len(t) > 3 else t
            for t in re.findall(r"[a-z0-9]+", text.lower().replace("'s", ""))]  # fmt: skip


def _codata_match(topic: str, rows: list[tuple[str, str, str, str]]):
    """The constant the words name: every word of the name named, the fewest left over."""
    lowered = " ".join(_tokens(topic))
    for alias, name in sorted(_CONSTANT_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if " ".join(_tokens(alias)) in lowered:
            for row in rows:
                if row[0].lower() == name:
                    return row
    asked = set(_tokens(topic)) - {"the", "of", "in", "a", "an", "what", "is", "value",
                                   "constant", "nist", "codata", "exact"}  # fmt: skip
    best, best_key = None, None
    for row in rows:
        name = set(_tokens(row[0])) - {"of", "in", "the"}
        if not name or not name <= (asked | {"constant"}):
            continue
        key = (-len(name & asked), len(name))
        if best_key is None or key < best_key:
            best, best_key = row, key
    return best


def nist(topic: str, *, client=None, resolve=None, timeout_s: float | None = None,
         deadline: float | None = None, cache_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """The CODATA recommended value of the constant the words name."""
    if not topic.strip():
        return []

    def fetch() -> bytes:
        return _get(NIST_TABLE, accept="text/plain", check=_types("text/plain"), client=client,
                    resolve=resolve, timeout_s=timeout_s)  # fmt: skip

    table = _cached("codata.txt", fetch, cache_dir).decode("utf-8", errors="replace")
    row = _codata_match(topic, _codata_rows(table))
    if row is None:
        return []
    quantity, value, uncertainty, unit = row
    certainty = "exact" if "exact" in uncertainty else f"standard uncertainty {uncertainty}"
    text = (f"{quantity}: {value}{' ' + unit if unit else ''} ({certainty}), "
            "CODATA recommended value, NIST.")  # fmt: skip
    return [_excerpt("nist", quantity, NIST_PAGE, text)]


# ------------------------------------------------------------------ PubChem
PUBCHEM = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound"
_PROPERTIES = "Title,MolecularFormula,MolecularWeight,IUPACName,SMILES,XLogP,ExactMass"
_CHEM_FRAME = re.compile(
    r"\b(?:what(?:'s|\s+is|\s+are)?|the|give|me|tell|molecular\s+(?:weight|formula|mass)|molar\s+"
    r"mass|chemical\s+(?:formula|structure)|iupac\s+name|smiles|exact\s+mass|xlogp|structure"
    r"|formula|compound|of|for|in|on|pubchem|look\s+up|according\s+to|find|show)\b",
    re.IGNORECASE,
)


def _compound(topic: str) -> str:
    name = _CHEM_FRAME.sub(" ", topic)
    return " ".join(name.strip(" ?.!,'\"").split())


def pubchem(topic: str, *, client=None, resolve=None, timeout_s: float | None = None,
            deadline: float | None = None) -> list[dict]:  # fmt: skip
    """A compound's formula, weight, IUPAC name and a curated description."""
    name = _compound(topic)
    if not name or len(name.split()) > 5:
        return []
    _gate(name, "pubchem.ncbi.nlm.nih.gov")
    url = f"{PUBCHEM}/name/{quote(name)}/property/{_PROPERTIES}/JSON"
    try:
        body = _get(url, accept="application/json", check=_JSON, client=client, resolve=resolve,
                    timeout_s=timeout_s)  # fmt: skip
    except CapabilityError as error:
        if _not_found(error):
            return []
        raise
    rows = (_json(body, "PubChem").get("PropertyTable") or {}).get("Properties") or []
    if not rows:
        return []
    row = rows[0]
    cid = row.get("CID")
    facts = [f"{row.get('Title') or name} (PubChem CID {cid})"]
    for label, key, suffix in (("molecular formula", "MolecularFormula", ""),
                               ("molecular weight", "MolecularWeight", " g/mol"),
                               ("IUPAC name", "IUPACName", ""), ("SMILES", "SMILES", ""),
                               ("XLogP", "XLogP", ""),
                               ("exact mass", "ExactMass", " Da")):  # fmt: skip
        if row.get(key) not in (None, ""):
            facts.append(f"{label} {row[key]}{suffix}")
    text = "; ".join(facts) + "."
    description = _pubchem_description(cid, client, resolve, timeout_s)
    if description:
        text += " " + description
    page = f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"
    return [_excerpt("pubchem", str(row.get("Title") or name), page, text)]


def _pubchem_description(cid: Any, client, resolve, timeout_s) -> str:
    if not isinstance(cid, int):
        return ""
    try:
        body = _get(f"{PUBCHEM}/cid/{cid}/description/JSON", accept="application/json",
                    check=_JSON, client=client, resolve=resolve, timeout_s=timeout_s)  # fmt: skip
    except CapabilityError:
        return ""  # the facts above stand without it
    for item in (_json(body, "PubChem").get("InformationList") or {}).get("Information") or []:
        text = item.get("Description")
        if text:
            source = item.get("DescriptionSourceName")
            return f"{_clean(text)}{f' (description from {source})' if source else ''}"
    return ""


# ------------------------------------------------------------------ Stanford Encyclopedia
SEP_HOME = "https://plato.stanford.edu"
_SEP_LINK = re.compile(r'<a href="entries/([a-z0-9-]+)/?[^"]*">(.*?)</a>', re.DOTALL)
_PREAMBLE = re.compile(r'<div id="preamble">(.*?)</div>', re.DOTALL | re.IGNORECASE)
_H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.DOTALL | re.IGNORECASE)
_PHILOSOPHER_NAMES = frozenset({
    "kant", "plato", "aristotle", "socrates", "nietzsche", "hume", "descartes", "spinoza",
    "hegel", "wittgenstein", "kierkegaard", "sartre", "heidegger", "locke", "leibniz",
    "confucius", "laozi", "epicurus", "seneca", "rawls", "hobbes", "rousseau", "mill", "russell",
    "frege", "husserl", "aquinas", "augustine", "berkeley", "schopenhauer", "marx", "foucault",
})  # fmt: skip
_SEP_GENERIC = frozenset({"philosophy", "philosophical", "philosopher", "theory", "theories",
                          "view", "views", "idea", "ideas", "concept", "sep", "stanford",
                          "encyclopedia"})  # fmt: skip


def _sep_entries(contents: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    for slug, title in _SEP_LINK.findall(contents):
        entries.setdefault(slug, _clean(title))
    return entries


def _sep_match(topic: str, entries: dict[str, str]) -> tuple[str, str] | None:
    """The entry whose title and address hold the rarest of the words asked, the shortest such.

    Each word counts by how few titles hold it (a name like "kant" in a dozen, "stoicism" in
    one, a word in none the most). The entry must hold two thirds of what the words weigh,
    so one common word never picks an entry alone."""
    import math

    asked = {w for w in _tokens(" ".join(_content_words(topic))) if w not in _SEP_GENERIC}
    if not asked:
        return None
    words_of = {slug: set(_tokens(title)) | set(_tokens(slug.replace("-", " ")))
                for slug, title in entries.items()}  # fmt: skip
    holding = {w: sum(1 for words in words_of.values() if w in words) for w in asked}
    # A word no title holds weighs most: the SEP likely has no entry on it ("the trolley
    # problem" had found "frame problem" when such words counted for nothing).
    weight = {w: math.log((len(entries) + 1) / max(n, 1)) for w, n in holding.items()}
    total = sum(weight.values())
    # A philosopher named must be the entry's ("plato's theory of forms" had found "logical form").
    names = {w for w in asked if w in _PHILOSOPHER_NAMES and holding.get(w)}
    best, best_key = None, None
    for slug, words in words_of.items():
        if not names <= words:
            continue
        score = sum(weight[w] for w in weight if w in words)
        # Two thirds of what the words weigh, or, with a philosopher named, their name: the rest of
        # the words then only choose among that philosopher's entries.
        if score < (sum(weight[w] for w in names) if names else total * 2 / 3):
            continue
        key = (-round(score, 6), len(words), slug)
        if best_key is None or key < best_key:
            best, best_key = (slug, entries[slug]), key
    return best


def sep(topic: str, *, client=None, resolve=None, timeout_s: float | None = None,
        deadline: float | None = None, cache_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """The opening of the SEP entry whose title names the topic."""
    words = " ".join(topic.split())
    if not words:
        return []
    _gate(words, "plato.stanford.edu")

    def fetch() -> bytes:
        _pace("plato.stanford.edu", SEP_PAUSE_S, deadline)
        return _get(f"{SEP_HOME}/contents.html", accept="text/html", check=_types("text/html"),
                    client=client, resolve=resolve, timeout_s=timeout_s)  # fmt: skip

    contents = _cached("sep-contents.html", fetch, cache_dir).decode("utf-8", errors="replace")
    match = _sep_match(words, _sep_entries(contents))
    if match is None:
        return []
    slug, title = match
    page = f"{SEP_HOME}/entries/{slug}/"
    _pace("plato.stanford.edu", SEP_PAUSE_S, deadline)
    body = _get(page, accept="text/html", check=_types("text/html"), client=client,
                resolve=resolve, timeout_s=timeout_s).decode("utf-8", errors="replace")  # fmt: skip
    found = _PREAMBLE.search(body)
    if not found or not _clean(found.group(1)):
        return []
    heading = _H1.search(body)  # the entry's own title (the contents may split it)
    title = _clean(heading.group(1)) if heading and _clean(heading.group(1)) else title
    return [_excerpt("sep", title, page, _clean(found.group(1)))]


# ------------------------------------------------------------------ OpenAlex
OPENALEX = "https://api.openalex.org/works"
_SCHOLARLY_FRAME = frozenset({"paper", "papers", "study", "studies", "research", "journal",
                              "journals", "published", "literature", "scholarly", "article",
                              "articles", "openalex", "citation", "citations", "cited",
                              "peer-reviewed", "into", "recent"})  # fmt: skip


def _abstract(inverted: dict[str, list[int]] | None) -> str:
    if not inverted:
        return ""
    placed = sorted((at, word) for word, positions in inverted.items() for at in positions)
    return " ".join(word for _, word in placed)


def openalex(topic: str, *, limit: int = 3, client=None, resolve=None,
             timeout_s: float | None = None,
             deadline: float | None = None) -> list[dict]:  # fmt: skip
    """The scholarly works OpenAlex ranks first for the words: title, year, citations, abstract."""
    # "papers on X" asks for papers about X: the frame's words would steer the search itself
    # (found live: "What the papers say: ..." ranked first for "papers on protein folding").
    words = " ".join(w for w in _content_words(topic) if w not in _SCHOLARLY_FRAME)
    words = words or " ".join(topic.split())
    if not words:
        return []
    _gate(words, "api.openalex.org")
    query = {"search": words, "per-page": limit,
             "select": "id,display_name,publication_year,cited_by_count,doi,"
                       "abstract_inverted_index"}  # fmt: skip
    body = _get(f"{OPENALEX}?{urlencode(query)}", accept="application/json", check=_JSON,
                client=client, resolve=resolve, timeout_s=timeout_s)  # fmt: skip
    found = []
    for work in (_json(body, "OpenAlex").get("results") or [])[:limit]:
        title = _clean(work.get("display_name") or "")
        if not title:
            continue
        year, cited = work.get("publication_year"), work.get("cited_by_count")
        head = f"{title} ({year or 'year unknown'}; cited by {cited or 0})."
        url = work.get("doi") or work.get("id") or "https://openalex.org"
        abstract = _abstract(work.get("abstract_inverted_index"))
        found.append(_excerpt("openalex", title, url, f"{head} {abstract}"))
    return found


# ------------------------------------------------------------------ MedlinePlus
MEDLINEPLUS = "https://wsearch.nlm.nih.gov/ws/query"


def medlineplus(topic: str, *, limit: int = 1, client=None, resolve=None,
                timeout_s: float | None = None,
                deadline: float | None = None) -> list[dict]:  # fmt: skip
    """The health topic MedlinePlus ranks first: its title and summary, for the public."""
    from lxml import etree  # as arxiv.search: no entities resolved, nothing fetched

    words = " ".join(_content_words(topic)) or " ".join(topic.split())
    if not words:
        return []
    _gate(words, "wsearch.nlm.nih.gov")
    query = {"db": "healthTopics", "term": words, "retmax": limit}
    body = _get(f"{MEDLINEPLUS}?{urlencode(query)}", accept="text/xml",
                check=_types("text/xml", "application/xml"), client=client, resolve=resolve,
                timeout_s=timeout_s, max_bytes=1024 * 1024)  # fmt: skip
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        root = etree.fromstring(body, parser)
    except etree.XMLSyntaxError:
        raise CapabilityError("MedlinePlus sent an answer that is not readable XML") from None
    found = []
    for document in root.iter("document"):
        fields: dict[str, str] = {}
        for content in document.iter("content"):
            name = content.get("name") or ""
            if name in ("title", "FullSummary") and name not in fields:
                fields[name] = _clean("".join(content.itertext()))
        url = document.get("url") or ""
        if fields.get("title") and fields.get("FullSummary") and url.startswith("https://"):
            found.append(_excerpt("medlineplus", fields["title"], url, fields["FullSummary"]))
        if len(found) == limit:
            break
    return found


# ------------------------------------------------------------------ World Bank
WORLDBANK = "https://api.worldbank.org/v2"
INDICATORS = (
    (re.compile(r"\bgdp\s+per\s+capita\b", re.I), "NY.GDP.PCAP.CD"),
    (re.compile(r"\b(?:gdp|gross\s+domestic\s+product)\b", re.I), "NY.GDP.MKTP.CD"),
    (re.compile(r"\blife\s+expectancy\b", re.I), "SP.DYN.LE00.IN"),
    (re.compile(r"\binflation\b", re.I), "FP.CPI.TOTL.ZG"),
    (re.compile(r"\bunemployment\b", re.I), "SL.UEM.TOTL.ZS"),
    (re.compile(r"\bliteracy\s+rate\b", re.I), "SE.ADT.LITR.ZS"),
    (re.compile(r"\bpopulation\b", re.I), "SP.POP.TOTL"),
)
# Everyday names for countries the World Bank lists by their official ones.
COUNTRY_ALIASES = {
    "usa": "USA", "us": "USA", "u.s.": "USA", "america": "USA", "united states": "USA",
    "united states of america": "USA", "uk": "GBR", "britain": "GBR", "great britain": "GBR",
    "united kingdom": "GBR", "south korea": "KOR", "korea": "KOR", "north korea": "PRK",
    "russia": "RUS", "iran": "IRN", "egypt": "EGY", "vietnam": "VNM", "turkey": "TUR",
    "czech republic": "CZE", "venezuela": "VEN", "syria": "SYR", "laos": "LAO", "yemen": "YEM",
    "gambia": "GMB", "bahamas": "BHS", "slovakia": "SVK", "kyrgyzstan": "KGZ",
    "hong kong": "HKG", "macau": "MAC", "macao": "MAC", "ivory coast": "CIV",
    "democratic republic of the congo": "COD", "dr congo": "COD", "drc": "COD",
    "republic of the congo": "COG", "micronesia": "FSM", "st lucia": "LCA",
    "saint lucia": "LCA", "brunei": "BRN", "cape verde": "CPV", "east timor": "TLS",
}  # fmt: skip


def _country_names(listing: list[dict]) -> dict[str, str]:
    """name -> ISO3 for every real country (never a region or an income group)."""
    names: dict[str, str] = {}
    for country in listing:
        if (country.get("region") or {}).get("value", "").strip() == "Aggregates":
            continue
        code, name = country.get("id"), (country.get("name") or "").lower()
        if not code or not name:
            continue
        names[name] = code
        base = name.split(",")[0].strip()  # "korea, rep." -> "korea" (aliases decide the Koreas)
        names.setdefault(base, code)
    return names | COUNTRY_ALIASES


def _country(text: str, names: dict[str, str]) -> tuple[str, str] | None:
    """The longest country name the words hold, whole words only."""
    lowered = f" {' '.join(re.findall(r'[a-z.]+', text.lower()))} "
    for name in sorted(names, key=len, reverse=True):
        if len(name) > 1 and f" {name} " in lowered:
            return name, names[name]
    return None


def worldbank(topic: str, *, client=None, resolve=None, timeout_s: float | None = None,
              deadline: float | None = None,
              cache_dir: Path | None = None) -> list[dict]:  # fmt: skip
    """The most recent value of the statistic the words ask for, for the country they name."""
    indicator = next((code for pattern, code in INDICATORS if pattern.search(topic)), None)
    if indicator is None:
        return []

    def fetch() -> bytes:
        return _get(f"{WORLDBANK}/country?format=json&per_page=400", accept="application/json",
                    check=_JSON, client=client, resolve=resolve, timeout_s=timeout_s)  # fmt: skip

    listing = _json(_cached("worldbank-countries.json", fetch, cache_dir), "World Bank")
    countries = listing[1] if isinstance(listing, list) and len(listing) > 1 else []
    named = _country(topic, _country_names(countries or []))
    if named is None:
        return []
    _gate(named[0], "api.worldbank.org")
    url = f"{WORLDBANK}/country/{named[1]}/indicator/{indicator}?format=json&mrnev=1"
    data = _json(_get(url, accept="application/json", check=_JSON, client=client,
                      resolve=resolve, timeout_s=timeout_s), "World Bank")  # fmt: skip
    rows = data[1] if isinstance(data, list) and len(data) > 1 and data[1] else []
    if not rows or rows[0].get("value") is None:
        return []
    row = rows[0]
    label = (row.get("indicator") or {}).get("value") or indicator
    country = (row.get("country") or {}).get("value") or named[0].title()
    value = row["value"]
    shown = f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.2f}"
    page = (f"https://data.worldbank.org/indicator/{indicator}?locations="
            f"{(row.get('country') or {}).get('id') or named[1]}")  # fmt: skip
    text = f"{country}, {label}: {shown} in {row.get('date')} (World Bank, most recent value)."
    return [_excerpt("worldbank", f"{country}: {label}", page, text)]


# ------------------------------------------------------------------ all of them, at once
CLIENTS: dict[str, Callable[..., list[dict]]] = {
    "wikipedia": wikipedia, "wiktionary": wiktionary, "nist": nist, "pubchem": pubchem,
    "sep": sep, "openalex": openalex, "medlineplus": medlineplus, "worldbank": worldbank,
}  # fmt: skip


def gather(topic: str, chosen: Iterable[str], *, within_s: float | None = None,
           clients: dict[str, Callable[..., list[dict]]] | None = None,
           **seams: Any) -> tuple[list[dict], dict[str, dict]]:  # fmt: skip
    """Ask every chosen source at once; keep what arrives within ``within_s`` (None: wait).
    Returns the excerpts (in the order the sources were chosen) and, per source, how it went:
    ``{"ms", "excerpts"}`` or ``{"ms", "error"}`` (a kind, never the text)."""
    chosen = list(dict.fromkeys(chosen))
    clients = clients or CLIENTS
    deadline = time.monotonic() + within_s if within_s is not None else None
    report: dict[str, dict] = {}
    found: dict[str, list[dict]] = {}

    def ask(name: str) -> None:
        started = time.perf_counter()
        try:
            found[name] = clients[name](topic, timeout_s=within_s, deadline=deadline, **seams)
            report[name] = {"ms": round((time.perf_counter() - started) * 1000, 1),
                            "excerpts": len(found[name])}  # fmt: skip
        except (CapabilityError, PreconditionError) as error:
            report[name] = {"ms": round((time.perf_counter() - started) * 1000, 1),
                            "error": _kind(error)}  # fmt: skip

    pool = ThreadPoolExecutor(max_workers=max(1, len(chosen)), thread_name_prefix="sources")
    futures = [pool.submit(ask, name) for name in chosen if name in clients]
    wait(futures, timeout=within_s)
    pool.shutdown(wait=False, cancel_futures=True)
    for name in chosen:
        report.setdefault(name, {"error": "too slow" if name in clients else "not wired"})
    return [excerpt for name in chosen for excerpt in found.get(name, [])], report


def _kind(error: Exception) -> str:
    """What went wrong, as a few words without the request's own text."""
    text = str(error)
    if "not sent to" in text:
        return "refused by the egress gate"
    status = re.search(r"answered (\d{3})", text)
    if status:
        return f"answered {status.group(1)}"
    if "between requests" in text:
        return "paced: not asked now"
    return type(error).__name__


# ------------------------------------------------------------------ reference.lookup
def lookup(query: str, source: str = "", client=None, resolve=None) -> dict[str, Any]:
    """The TOOL: what the trusted sources say about the words, each with its link."""
    from vesper.core import sources

    words = " ".join(str(query or "").split())
    if not words:
        raise PreconditionError("say what to look up")
    on = sources.switched_on()
    if source:
        if source not in sources.LOOKUP_SOURCES:
            raise PreconditionError(f"{source} is not a source vesper reads")
        if source not in on:
            raise PreconditionError(
                f"{sources.BY_ID[source].name} is switched off (vesper sources on {source})"
            )
        chosen = [source]
    else:
        chosen = [name for name in ("wikipedia", *sources.fields_asked(words)) if name in on]
        if not chosen:
            raise PreconditionError("every trusted source is switched off (vesper sources)")
    seams = {k: v for k, v in (("client", client), ("resolve", resolve)) if v is not None}
    excerpts, report = gather(words, chosen, **seams)
    failed = [name for name, how in report.items() if "error" in how]
    results = [{"title": f"{e['name']}: {e['title']}", "url": e["url"], "detail": e["text"],
                "source": e["source"]} for e in excerpts]  # fmt: skip
    if excerpts:
        said = " ".join(f"{e['name']}, {e['title']}: {_clip(e['text'], 320)}"
                        for e in excerpts[:3])  # fmt: skip
    else:
        names = ", ".join(sources.BY_ID[name].name for name in chosen)
        said = f"Nothing in {names} matched {words!r}."
    if failed:
        missed = ", ".join(f"{sources.BY_ID[name].name} ({report[name]['error']})"
                           for name in failed)  # fmt: skip
        said += f" Not reached: {missed}."
    reached = {name: "error" not in how for name, how in report.items()}
    return {"query": words, "sources": chosen, "count": len(results), "results": results,
            "said": said, "reached": reached}  # fmt: skip


__all__ = [
    "CLIENTS", "WIKIMEDIA_CONTACT", "gather", "lookup", "lookup_egress", "medlineplus", "nist",
    "openalex", "pubchem", "sep", "wikipedia", "wiktionary", "worldbank",
]  # fmt: skip
