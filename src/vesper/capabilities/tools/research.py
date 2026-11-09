"""``research.digest``, ``research.follow``, ``research.unfollow``, ``research.topics``: the
research radar (2026-10-17, feature 2 of the engineer features; documents/engineer-features.md
section 2).

**What is followed** (``memory/research.py``): topics, as the owner says them ("speculative
decoding"), and GitHub repositories whose releases they watch (owner/name), written only when
they ask. A topic is sent to arXiv as a search, so it passes the egress gate at NORMAL before it
is kept, and again before every search.

**The digest** reads three public sources, at most once every ``LISTING_TTL_S`` (the listing is
kept in the store, so the morning briefing and a question share one fetch):

- arXiv: one request for the newest papers in its AI and machine-learning categories whose
  abstract holds every word of a followed topic (``arxiv_terms``), newest first;
- Hugging Face's daily papers, the community's picks (each an arXiv paper): one request, nothing
  of the owner's in it; a pick is kept when its title or abstract holds every word of a followed
  topic (``matches``: the same rule, applied here);
- GitHub: one request per watched repository for its latest releases (drafts left out).

**Which papers count is decided by words, never by an embedding.** On golden/research.yaml, bge-
small's similarity between a topic and a paper could not tell them apart: at the threshold where
nine in ten shown were right it kept 16% of the right papers (``vesper eval --research``). A
topic's words in the paper's own abstract is arXiv's own rule, deterministic, and the owner can
see why each paper was shown (the topic it matched).

Only what the owner has not been shown is listed: papers from the last ``PAPER_DAYS`` days,
releases from the last ``RELEASE_DAYS``; after a digest what it listed is marked seen. A source
that cannot be read is said and the others are still given. Nothing goes to a model; no paper is
downloaded (``paper.fetch``/``paper.download`` do that, when asked).
"""

import hashlib
import re
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.errors import CapabilityError, PreconditionError

HF_DAILY = "https://huggingface.co/api/daily_papers"
GH_API = "https://api.github.com"
# arXiv's AI and machine-learning categories: a topic like "diffusion" is not a physics paper here.
AI_CATEGORIES = ("cs.AI", "cs.CL", "cs.CV", "cs.LG", "cs.IR", "cs.NE", "cs.RO", "cs.SE",
                 "cs.DC", "stat.ML")  # fmt: skip
ARXIV_RESULTS = 25  # the newest 25 that match (arxiv.search's own cap)
HF_RESULTS = 60  # about a week of the daily list (100 was 590 KB)
RELEASES_EACH = 5
PAPER_DAYS = 7
RELEASE_DAYS = 30
LISTING_TTL_S = 6 * 3600
SHOWN_PAPERS = 15
SHOWN_RELEASES = 10
SAID_TITLES = 3
# Every word of a topic must be in a paper's abstract. Measured on golden/research.yaml: topics
# of two words found 14 of their 16 papers, of three 8 of 15, of four or more 10 of 31.
LONG_TOPIC_WORDS = 3
LONG_TOPIC_NOTE = (
    "A paper is shown when its abstract holds every word of the topic, so a topic of two or three "
    'words catches the most; separate alternatives with commas ("RLHF, preference '
    'optimization") and either one counts.'
)

_REPO = re.compile(r"[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}")
_GH_ACCEPT = "application/vnd.github+json"

# Seams for the tests: an HTTP client per call, and the address resolver.
client_factory: Any = None
resolver: Any = None


# ------------------------------------------------------------------ the word rule
_STOPWORDS = frozenset({
    "a", "an", "the", "of", "for", "in", "on", "and", "or", "to", "with", "via", "by", "from",
    "at", "as", "is", "are", "its", "their", "into", "about", "using", "based",
})  # fmt: skip
_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def _stem(word: str) -> str:
    """Plural to singular, enough for a topic's words: "models" -> "model", "LLMs" -> "llm"."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def words(text: str) -> set[str]:
    """A text's words as the rule compares them: lower case, hyphens apart, singular."""
    return {_stem(w) for w in _TOKEN.findall(text.lower().replace("-", " "))}


def alternatives(topic: str) -> list[list[str]]:
    """A topic's alternatives, each its content words. Commas, slashes and "or" separate
    alternatives ("RAG, retrieval-augmented generation"); "and" does not ("efficient inference
    and serving" asks for both)."""
    found = []
    for piece in re.split(r"\s*(?:,|/|\bor\b)\s*", topic, flags=re.IGNORECASE):
        tokens = _TOKEN.findall(piece.lower().replace("-", " "))
        content = [w for w in tokens if w not in _STOPWORDS]
        if content:
            found.append(content)
    return found


def matches(topic: str, have: set[str]) -> bool:
    """Every word of one of the topic's alternatives is among ``have`` (``words`` of a text)."""
    return any(all(_stem(w) in have for w in alternative) for alternative in alternatives(topic))


def arxiv_terms(topics: Iterable[str]) -> str:
    """One arXiv search for every followed topic: an abstract holding all of an alternative's
    words, in the AI and machine-learning categories."""
    groups = []
    for topic in topics:
        for alternative in alternatives(topic):
            group = " AND ".join(f"abs:{word}" for word in alternative)
            groups.append(f"({group})" if len(alternative) > 1 else group)
    groups = list(dict.fromkeys(groups))
    categories = " OR ".join(f"cat:{c}" for c in AI_CATEGORIES)
    return f"({' OR '.join(groups)}) AND ({categories})"


# ------------------------------------------------------------------ the three sources
def _client(accept: str) -> Any:
    if client_factory is not None:
        return client_factory(accept)
    from vesper.capabilities.tools import web

    return web.open_client(accept)


def _get(url: str, accept: str, check: Callable[[str, str], None]) -> bytes:
    from vesper.capabilities.tools import lookup

    client = _client(accept)
    try:
        return lookup._fetch(url, accept, check, client, resolver)  # noqa: SLF001 - one fetch path
    finally:
        client.close()


def fetch_arxiv(topics: list[str]) -> list[dict[str, Any]]:
    from vesper.capabilities.tools import lookup

    for topic in topics:  # the words as typed, before any becomes an address
        lookup._check_words(topic, "export.arxiv.org")  # noqa: SLF001
    client = _client("application/atom+xml")
    try:
        found, _ = lookup._arxiv_feed(  # noqa: SLF001 - arxiv.search's own reader
            arxiv_terms(topics), ARXIV_RESULTS, client, resolver, sort_by="submittedDate",
            abstracts=True,
        )  # fmt: skip
    finally:
        client.close()
    items = []
    for paper in found:
        arxiv_id = re.sub(r"v\d+$", "", paper["arxiv_id"])
        topic, in_title = _topic_of(topics, paper["title"], paper.get("abstract") or "")
        items.append({
            "kind": "paper", "key": f"arxiv:{arxiv_id}", "title": paper["title"],
            "url": f"https://arxiv.org/abs/{arxiv_id}",
            "authors": paper["detail"].rsplit(" (", 1)[0], "published": paper["published"],
            "topic": topic or "", "title_match": in_title, "upvotes": 0, "via": "arxiv",
        })  # fmt: skip
    return items


def _topic_of(topics: list[str], title: str, rest: str) -> tuple[str | None, bool]:
    """(the first followed topic the paper holds, whether its title alone holds one). A title
    that holds a topic's words is the surest match: those come first in a digest (2026-10-17: a
    live look found a well-upvoted paper whose abstract held "mixture" and "experts" apart)."""
    in_title = next((t for t in topics if matches(t, words(title))), None)
    if in_title is not None:
        return in_title, True
    return next((t for t in topics if matches(t, words(f"{title} {rest}"))), None), False


def fetch_daily(topics: list[str]) -> list[dict[str, Any]]:
    """Hugging Face's daily papers that hold a followed topic's words."""
    import json

    from vesper.capabilities.tools import lookup

    body = _get(f"{HF_DAILY}?{urlencode({'limit': HF_RESULTS})}", "application/json",
                lookup._json_only)  # noqa: SLF001  # fmt: skip
    try:
        listed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CapabilityError("Hugging Face sent a list that is not readable") from None
    items = []
    for entry in listed if isinstance(listed, list) else []:
        paper = entry.get("paper") if isinstance(entry, dict) else None
        if not isinstance(paper, dict) or not isinstance(paper.get("id"), str):
            continue
        title = " ".join(str(paper.get("title") or entry.get("title") or "").split())
        # The paper's own title and abstract, as arXiv matches: never Hugging Face's
        # model-written keywords or summary
        topic, in_title = _topic_of(topics, title, str(paper.get("summary") or ""))
        if not title or topic is None:
            continue
        authors = [a.get("name", "") for a in paper.get("authors") or [] if isinstance(a, dict)]
        named = ", ".join(a for a in authors[:3] if a) + (" et al." if len(authors) > 3 else "")
        listed_on = str(paper.get("submittedOnDailyAt") or entry.get("publishedAt") or "")[:10]
        items.append({
            "kind": "paper", "key": f"arxiv:{paper['id']}", "title": title,
            "url": f"https://huggingface.co/papers/{quote(paper['id'])}", "authors": named,
            "published": listed_on, "topic": topic, "title_match": in_title,
            "via": "huggingface", "upvotes": int(paper.get("upvotes") or 0),
        })  # fmt: skip
    return items


def fetch_releases(repo: str) -> list[dict[str, Any]]:
    import json

    from vesper.capabilities.tools import lookup

    if not _REPO.fullmatch(repo):
        raise PreconditionError(f"{repo} is not a repository written as owner/name")
    url = f"{GH_API}/repos/{repo}/releases?{urlencode({'per_page': RELEASES_EACH})}"
    try:
        body = _get(url, _GH_ACCEPT, lookup._json_only)  # noqa: SLF001
    except PreconditionError:  # lookup's 403 message speaks of searches: say it for releases
        raise PreconditionError(
            "GitHub refused: its limit without an account is 60 requests an hour"
        ) from None
    try:
        listed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CapabilityError(f"GitHub sent {repo}'s releases unreadably") from None
    items = []
    for release in listed if isinstance(listed, list) else []:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        tag = str(release.get("tag_name") or "").strip()
        link = str(release.get("html_url") or "")
        if not tag or not link.startswith("https://github.com/"):
            continue
        items.append({
            "kind": "release", "key": f"release:{repo.lower()}@{tag}", "repo": repo, "tag": tag,
            "title": f"{repo} {tag}", "name": " ".join(str(release.get("name") or "").split()),
            "url": link, "published": str(release.get("published_at") or "")[:10],
            "prerelease": bool(release.get("prerelease")),
        })  # fmt: skip
    return items


def fetch_all(topics: list[str], repos: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """(the listing, what could not be read and why). The sources are read at once; one that
    fails is said, never fatal."""
    jobs: dict[str, Callable[[], list[dict[str, Any]]]] = {}
    if topics:
        jobs["arXiv"] = lambda: fetch_arxiv(topics)
        jobs["Hugging Face's daily papers"] = lambda: fetch_daily(topics)
    for repo in repos:
        jobs[f"{repo}'s releases"] = lambda repo=repo: fetch_releases(repo)
    items: list[dict[str, Any]] = []
    problems: list[str] = []
    if not jobs:
        return items, problems
    with ThreadPoolExecutor(max_workers=min(4, len(jobs))) as pool:
        futures = {name: pool.submit(job) for name, job in jobs.items()}
        for name, future in futures.items():
            try:
                items.extend(future.result())
            except PreconditionError as error:
                problems.append(f"{name}: {error}")
            except CapabilityError as error:
                problems.append(f"{name} could not be read ({error})")
            except Exception as error:  # noqa: BLE001 - one source's fault is said, the rest given
                problems.append(f"{name} could not be read ({type(error).__name__})")
    merged: dict[str, dict[str, Any]] = {}
    for item in items:  # a paper on both lists: Hugging Face's upvotes, arXiv's authors
        earlier = merged.get(item["key"])
        if earlier is None:
            merged[item["key"]] = item
        elif item["via"] == "huggingface" or earlier["via"] == "huggingface":
            arxiv_one = earlier if earlier["via"] == "arxiv" else item
            hf_one = item if item["via"] == "huggingface" else earlier
            merged[item["key"]] = {
                **hf_one, "authors": arxiv_one["authors"] or hf_one["authors"],
                "published": arxiv_one["published"], "via": "both",
                "topic": arxiv_one["topic"] or hf_one["topic"],
                "title_match": bool(arxiv_one.get("title_match") or hf_one.get("title_match")),
            }  # fmt: skip
    return list(merged.values()), problems


# ------------------------------------------------------------------ the listing, kept a while
def _follows_hash(follows: list[Any]) -> str:
    joined = "\n".join(sorted(f"{f.kind}:{f.value.casefold()}" for f in follows))
    return hashlib.sha256(joined.encode()).hexdigest()[:16]


def listing(store: Any, follows: list[Any], *, now: float | None = None,
            fetch: Callable[..., tuple[list[dict[str, Any]], list[str]]] | None = None
            ) -> dict[str, Any]:  # fmt: skip
    """The fetched listing: the one kept when it is younger than ``LISTING_TTL_S`` and was
    fetched for the same follows, else fetched now and kept."""
    now = time.time() if now is None else now
    kept = store.state("listing")
    digest = _follows_hash(follows)
    if (isinstance(kept, dict) and kept.get("follows") == digest
            and now - float(kept.get("fetched_at") or 0) < LISTING_TTL_S):  # fmt: skip
        return kept
    topics = [f.value for f in follows if f.kind == "topic"]
    repos = [f.value for f in follows if f.kind == "repo"]
    items, problems = (fetch or fetch_all)(topics, repos)
    fresh = {"fetched_at": now, "follows": digest, "items": items, "problems": problems}
    if items or not problems:  # a listing every source failed for is not kept
        store.set_state("listing", fresh)
    return fresh


def _recent(item: dict[str, Any], now: float) -> bool:
    days = RELEASE_DAYS if item["kind"] == "release" else PAPER_DAYS
    try:
        published = datetime.fromisoformat(item["published"]).replace(tzinfo=UTC)
    except (KeyError, ValueError):
        return False
    return published >= datetime.fromtimestamp(now, UTC) - timedelta(days=days + 1)


def new_items(store: Any, items: list[dict[str, Any]], now: float) -> tuple[list, list]:
    """(papers, releases) not shown before and recent enough. Papers whose title holds a followed
    topic first; within each, the community's picks (most upvoted), then the newest."""
    recent = [i for i in items if _recent(i, now)]
    unseen = store.unseen(i["key"] for i in recent)
    fresh = [i for i in recent if i["key"] in unseen]
    papers = sorted((i for i in fresh if i["kind"] == "paper"), key=lambda i: i["published"],
                    reverse=True)  # fmt: skip
    papers.sort(key=lambda i: -int(i.get("upvotes") or 0))  # stable: newest first within
    papers.sort(key=lambda i: not i.get("title_match"))  # the surest first: the title holds it
    releases = sorted((i for i in fresh if i["kind"] == "release"),
                      key=lambda i: i["published"], reverse=True)  # fmt: skip
    return papers, releases


# ------------------------------------------------------------------ what is shown and said
def _paper_row(item: dict[str, Any]) -> dict[str, Any]:
    parts = [p for p in (item.get("authors"), item.get("published")) if p]
    detail = "; ".join(parts)
    if item.get("topic"):
        detail += f"; on {item['topic']}"
    if item.get("upvotes"):
        detail += f"; {item['upvotes']} upvotes on Hugging Face"
    return {"title": item["title"], "url": item["url"], "detail": detail, "key": item["key"]}


def _release_row(item: dict[str, Any]) -> dict[str, Any]:
    detail = f"released {item['published']}" if item.get("published") else "released"
    if item.get("name") and item["name"] != item["tag"]:
        detail = f"{item['name']}; {detail}"
    if item.get("prerelease"):
        detail += "; a pre-release"
    return {"title": item["title"], "url": item["url"], "detail": detail, "key": item["key"]}


def _since(store: Any, now: float) -> str:
    last = store.state("last_digest_at")
    if isinstance(last, int | float) and now - last < PAPER_DAYS * 86_400:
        return f"since {datetime.fromtimestamp(last):%A}"
    return f"in the last {PAPER_DAYS} days"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" + ("" if number == 1 else "s")


def digest(asked: str = "") -> dict[str, Any]:
    """New papers on the followed topics and new releases of the watched repositories."""
    now = time.time()
    with _store() as store:
        follows = store.follows()
        if not follows:
            raise PreconditionError(
                'you follow no research topics yet: say "follow papers on <a topic>", or '
                '"watch releases of <owner/name>"'
            )
        found = listing(store, follows, now=now)
        papers, releases = new_items(store, found["items"], now)
        since = _since(store, now)
        shown_papers, shown_releases = papers[:SHOWN_PAPERS], releases[:SHOWN_RELEASES]
        store.mark_seen([i["key"] for i in shown_papers + shown_releases], at=now)
        store.set_state("last_digest_at", now)
    topics = [f.value for f in follows if f.kind == "topic"]
    repos = [f.value for f in follows if f.kind == "repo"]
    problems = list(found.get("problems") or [])
    note = _note(len(papers), len(releases), since, topics, repos, problems)
    return {"since": since, "papers": [_paper_row(i) for i in shown_papers],
            "releases": [_release_row(i) for i in shown_releases],
            "count": len(shown_papers) + len(shown_releases), "more": max(0, len(papers)
            - len(shown_papers)) + max(0, len(releases) - len(shown_releases)),
            "topics": topics, "repos": repos, "problems": problems, "note": note,
            "proposals": (proposals := _library_proposals(shown_papers)),
            "said": _said(shown_papers, shown_releases, since)
            + (f" To keep one: {proposals[0]}." if proposals else "")}  # fmt: skip


def _library_proposals(papers: list[dict[str, Any]]) -> list[str]:
    """What to add to the library, as the words that add it. P12. It adds nothing itself."""
    from pathlib import Path as _Path

    from vesper.memory.knowledge import store as library

    if not _Path(library.default_path()).is_file():
        return []
    found = (_ARXIV_ID.search(str(item.get("url", ""))) for item in papers)
    return [f"add arXiv {match[1]} to my library" for match in found if match][:3]


_ARXIV_ID = re.compile(r"arxiv\.org/abs/(\d{4}\.\d{4,5})")


def _note(papers: int, releases: int, since: str, topics: list[str], repos: list[str],
          problems: list[str]) -> str:  # fmt: skip
    followed = []
    if topics:
        followed.append(_count(len(topics), "topic"))
    if repos:
        followed.append(_count(len(repos), "repository"))
    new = []
    if topics:
        new.append(_count(papers, "new paper"))
    if repos:
        new.append(_count(releases, "new release"))
    text = f"Following {' and '.join(followed)}; {since}: {' and '.join(new)}."
    if problems:
        text += " Not read: " + "; ".join(problems) + "."
    return text


def _said(papers: list[dict[str, Any]], releases: list[dict[str, Any]], since: str) -> str:
    if not papers and not releases:
        return f"Nothing new on your research radar {since}."
    parts = []
    if papers:
        titles = [p["title"].rstrip(".") for p in papers[:SAID_TITLES]]
        lead = f"{_count(len(papers), 'new paper')} {since}"
        parts.append(f"{lead[0].upper()}{lead[1:]}: " + "; ".join(titles) + ".")
    for release in releases[:SAID_TITLES]:
        parts.append(f"{release['repo']} released {release['tag']}.")
    return " ".join(parts)


# ------------------------------------------------------------------ following
def _store() -> Any:
    from vesper.memory.research import ResearchStore, store_key

    return ResearchStore(key=store_key())


def _check_topic(topic: str) -> None:
    """A topic leaves the machine as an arXiv search: NORMAL only, as the gate reads it."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    found = EgressGate(Redactor()).classify(topic)
    if exceeds(found.level, Sensitivity.NORMAL):
        kinds = ", ".join(sorted(set(found.kinds))) or "private details"
        raise PreconditionError(f"a followed topic is sent to arXiv as a search, and this one "
                                f"holds {kinds}: not followed")  # fmt: skip


def _kind_of(value: str) -> str:
    return "repo" if _REPO.fullmatch(value) else "topic"


def follow(follow: str = "", asked: str = "") -> dict[str, Any]:
    """Follow a topic's papers, or a repository's releases."""
    from vesper.memory.research import MAX_FOLLOWS

    value = " ".join(str(follow or "").split()).strip(" .,;:!?\"'")
    if not value:
        raise PreconditionError('say what to follow: "follow papers on <a topic>" or "watch '
                                'releases of <owner/name>"')  # fmt: skip
    kind = _kind_of(value)
    if kind == "topic":
        if not alternatives(value):
            raise PreconditionError(f'"{value}" has no words a paper could hold')
        _check_topic(value)
    with _store() as store:
        if store.find(kind, value) is None and len(store.follows()) >= MAX_FOLLOWS:
            raise PreconditionError(f"{MAX_FOLLOWS} topics and repositories are followed "
                                    "already: stop following one first")  # fmt: skip
        kept, new = store.follow(kind, value)
        following = [f.said() for f in store.follows()]
    said = f"Following {kept.said()}." if new else f"You already follow {kept.said()}."
    result: dict[str, Any] = {"followed": kept.said(), "following": following, "new": new,
                              "said": said}  # fmt: skip
    if kind == "topic" and any(len(a) > LONG_TOPIC_WORDS for a in alternatives(value)):
        result["note"] = LONG_TOPIC_NOTE
    if new:  # forgetting a request that followed nothing new must leave the follow alone
        result["follow_id"] = kept.id
    return result


def unfollow(follow: str = "", asked: str = "") -> dict[str, Any]:
    """Stop following a topic or a repository's releases."""
    value = " ".join(str(follow or "").split()).strip(" .,;:!?\"'")
    with _store() as store:
        follows = store.follows()
        chosen = _which(value, follows)
        store.unfollow(chosen.id)
        following = [f.said() for f in store.follows()]
    return {"unfollowed": chosen.said(), "following": following,
            "said": f"No longer following {chosen.said()}."}  # fmt: skip


def _which(value: str, follows: list[Any]) -> Any:
    """The follow the words name: exactly, else the only one holding all their words. Two or
    none is a question, never a pick."""
    from vesper.memory.research import normal

    listed = "; ".join(f.said() for f in follows) or "nothing yet"
    if not value:
        raise PreconditionError(f"say which to stop following (you follow: {listed})")
    exact = [f for f in follows if normal(f.value) == normal(value)]
    if exact:
        return exact[0]
    wanted = words(value)
    close = [f for f in follows if f.kind == "topic" and wanted and wanted <= words(f.value)]
    if len(close) == 1:
        return close[0]
    if len(close) > 1:
        raise PreconditionError(f'"{value}" could be {" or ".join(f.said() for f in close)}: '
                                "say which")  # fmt: skip
    raise PreconditionError(f'you do not follow "{value}" (you follow: {listed})')


def topics(asked: str = "") -> dict[str, Any]:
    """What is followed, and when the last digest was given."""
    from vesper.memory.research import open_if_any, store_key

    store = open_if_any(key=store_key())
    follows, last = [], None
    if store is not None:
        with store:
            follows = store.follows()
            last = store.state("last_digest_at")
    following = [f.said() for f in follows]
    if not following:
        said = 'You follow no research topics yet. Say "follow papers on" a topic to start.'
    else:
        said = "You follow " + "; ".join(following) + "."
    when = (f"{datetime.fromtimestamp(last):%A %d %B, %H:%M}" if isinstance(last, int | float)
            else "never")  # fmt: skip
    return {"following": following, "count": len(following), "last_digest": when, "said": said}


# ------------------------------------------------------------------ the morning briefing
def morning_line(*, now: float | None = None, store_factory: Callable[[], Any] | None = None,
                 fetch: Callable[..., Any] | None = None) -> str:  # fmt: skip
    """For the morning briefing: how many new papers and releases there are, never which, and
    nothing marked seen (the digest, asked, shows them). "" when nothing is followed or new, or
    the sources cannot be read."""
    from vesper.memory.research import open_if_any, store_key

    now = time.time() if now is None else now
    try:
        store = (store_factory or (lambda: open_if_any(key=store_key())))()
        if store is None:
            return ""
        with store:
            follows = store.follows()
            if not follows:
                return ""
            found = listing(store, follows, now=now, fetch=fetch)
            papers, releases = new_items(store, found["items"], now)
    except Exception:  # noqa: BLE001 - the briefing is given without it
        return ""
    new = []
    if papers:
        new.append(_count(len(papers), "new paper"))
    if releases:
        new.append(_count(len(releases), "new release"))
    return f"On your research radar: {' and '.join(new)}." if new else ""


def research_egress(**_: object) -> list[tuple[str, str]]:
    return [
        ("the topics you follow, as one arXiv search", "export.arxiv.org"),
        ("a request for the latest daily papers (nothing of yours)", "huggingface.co"),
        ("the names of the repositories whose releases you watch", "api.github.com"),
    ]
