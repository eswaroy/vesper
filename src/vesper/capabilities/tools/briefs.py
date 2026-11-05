"""``research.discover`` and ``research.project_context``: the two rule steps of
``research.brief`` (W10, documents/research-briefs.md). No model reads or ranks anything here.

**Discover** finds the evidence for a topic, bounded: one arXiv search (the topic as a phrase in
a title or an abstract, then, only if that finds nothing, every word, arXiv's three seconds
apart) and one OpenAlex search (published and indexed work, retracted work refused by the
service's own filter), each at most ``PER_SOURCE`` records, inside the window the words asked
for. Only the topic words leave, gate-checked at NORMAL: never the project, never the request.

Every record keeps its own dates (published, updated) and version (arXiv's vN) apart from the
day it was read (``retrieved``). Records that are one paper (an arXiv id, a DOI, a title:
``core/evidence.keys``) are merged, the published venue joined to the preprint. Then the rules
of quality, each said in the result, never silent:

- a record without an abstract has no passage to check a claim against: listed, not evidence;
- a record older than the window is stale: listed, not evidence;
- a record holding fewer than half of the topic's content words is off the topic: counted;
- primary sources only: arXiv's own record and OpenAlex's index of the published paper (the
  passage is the paper's own abstract). Publication counts and citation counts are never read as
  quality.

What was examined is said: each paper's abstract, never its full text. A source that does not
answer (arXiv's 429, a timeout) is reported by name and the others still count; no source at all
is a refusal with what was tried, never a brief from what a model knows.

**Project context** is the selected project's own constraints (W05 facts kept for that project)
and decisions (``project.log_decision``), read on this machine. It never leaves for a search.
An item the egress gate rated above NORMAL, or kept ``local_only``, is withheld from the brief's
prompt and counted. When nothing kept for the project shares a word with the topic, there is no
match, and the brief says so instead of forcing a comparison.
"""

import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

from vesper.capabilities.errors import CapabilityError, PreconditionError

PER_SOURCE = 10
MAX_EVIDENCE = 6
PASSAGE_CHARS = 1_400
MIN_PASSAGE_CHARS = 120
MIN_COVERAGE = 0.5
ARXIV = "https://export.arxiv.org/api/query"
OPENALEX = "https://api.openalex.org/works"
_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV_NS = "{http://arxiv.org/schemas/atom}"
MAX_ITEMS = 12  # project items given to a brief

# Seams for the tests and the acceptance harness: the stores, never the owner's.
projects_factory: Callable[[], Any] | None = None
facts_factory: Callable[[], Any] | None = None


def discover_egress(topic: str = "", **_: object) -> list[tuple[str, str]]:
    return [(f"the topic words {topic!r}", "export.arxiv.org, api.openalex.org")]


# ------------------------------------------------------------------ discover
def discover(
    topic: str,
    window_days: int = 0,
    client: Any = None,
    resolve: Any = None,
    pause: Any = None,
    today: str = "",
) -> dict[str, Any]:
    """The evidence for ``topic``, with what was searched, merged, left out and why."""
    import time

    from vesper.capabilities.tools import lookup
    from vesper.core import evidence

    words = " ".join(str(topic).split())
    if not words or not evidence.content(words):
        raise PreconditionError("say what the brief is about: a topic to search for")
    if len(words) > 200:
        raise PreconditionError("that topic is more than 200 characters; shorten it")
    lookup._check_words(words, "export.arxiv.org")  # noqa: SLF001 - every search's own check
    day = date.fromisoformat(today) if today else datetime.now(UTC).date()
    since = day - timedelta(days=int(window_days)) if window_days else None
    searched: list[dict[str, str]] = []
    records: list[dict[str, Any]] = []
    for name, search in (("arxiv", _arxiv), ("openalex", _openalex)):
        try:
            found, how = search(words, since, client, resolve, pause or time.sleep)
        except (CapabilityError, PreconditionError) as error:
            searched.append(
                {
                    "source": name,
                    "status": "unavailable",
                    "detail": " ".join(str(error).split())[:200],
                }
            )
            continue
        searched.append(
            {
                "source": name,
                "status": "ok" if found else "nothing found",
                "detail": f"{len(found)} record(s); {how}",
            }
        )
        records += found
    if all(s["status"] == "unavailable" for s in searched):
        raise PreconditionError(
            "no source answered, so there is no evidence and no brief: "
            + "; ".join(f"{s['source']}: {s['detail']}" for s in searched)
        )
    merged, duplicates = _merge(records)
    wanted = evidence.content(words)
    kept: list[dict[str, Any]] = []
    listed: list[dict[str, Any]] = []
    off_topic = 0
    for record in merged:
        have = evidence.content(f"{record['title']} {record.get('abstract', '')}")
        coverage = len(wanted & have) / len(wanted)
        if coverage < MIN_COVERAGE:
            off_topic += 1
            continue
        record["coverage"] = round(coverage, 2)
        published = record.get("published", "")
        if since is not None and not evidence.current(published, int(window_days), day):
            listed.append(
                _listed(
                    record,
                    f"older than the {window_days} days asked for"
                    if evidence.parse_date(published)
                    else "undated",
                )
            )
            continue
        if len(record.get("abstract", "")) < MIN_PASSAGE_CHARS:
            listed.append(_listed(record, "no abstract to check a claim against"))
            continue
        kept.append(record)
    kept = sorted(kept, key=lambda r: (r["coverage"], r.get("published", "")), reverse=True)
    beyond = kept[MAX_EVIDENCE:]
    kept = kept[:MAX_EVIDENCE]
    for record in beyond:
        listed.append(_listed(record, f"beyond the {MAX_EVIDENCE} most on-topic papers"))
    if not kept:
        raise PreconditionError(
            f"nothing found is usable evidence on {words!r}: "
            + _coverage_sentence(searched, len(merged), duplicates, off_topic, listed)
            + "; no brief is written from what a model knows"
        )
    evidence_rows = [_evidence(n, record, day) for n, record in enumerate(kept, start=1)]
    coverage = {
        "searched": searched,
        "records": len(records),
        "duplicates_merged": duplicates,
        "off_topic": off_topic,
        "listed_not_used": listed[:20],
        "listed_count": len(listed),
        "examined": "each paper's abstract only; no full text was read",
        "window_days": int(window_days),
        "retrieved": day.isoformat(),
    }
    said = (
        f"{len(evidence_rows)} paper(s) on {words!r} as evidence; "
        + _coverage_sentence(searched, len(merged), duplicates, off_topic, listed)
        + "."
    )
    return {
        "said": said,
        "count": len(evidence_rows),
        "evidence": evidence_rows,
        "coverage": coverage,
        "results": [_shown(e) for e in evidence_rows],
    }


def _coverage_sentence(
    searched: list[dict], merged: int, duplicates: int, off_topic: int, listed: list[dict]
) -> str:
    asked = ", ".join(f"{s['source']} {s['status']}" for s in searched)
    return (
        f"searched {asked}; {merged} distinct record(s) after {duplicates} duplicate(s) "
        f"merged; {off_topic} off the topic; {len(listed)} listed but not used"
    )


def _listed(record: dict[str, Any], why: str) -> dict[str, Any]:
    return {
        "title": record["title"],
        "url": record["url"],
        "published": record.get("published", ""),
        "why": why,
    }


def _evidence(number: int, record: dict[str, Any], day: date) -> dict[str, Any]:
    passage = " ".join(record.get("abstract", "").split())
    if len(passage) > PASSAGE_CHARS:
        passage = passage[:PASSAGE_CHARS].rsplit(" ", 1)[0] + " ..."
    return {
        "n": number,
        "title": record["title"],
        "authors": record.get("authors", ""),
        "published": record.get("published", ""),
        "updated": record.get("updated", ""),
        "version": record.get("version", ""),
        "kind": record.get("kind", "preprint"),
        "venue": record.get("venue", ""),
        "url": record["url"],
        "doi": record.get("doi", ""),
        "arxiv_id": record.get("arxiv_id", ""),
        "found_by": record.get("found_by", []),
        "passage": passage,
        "examined": "abstract",
        "retrieved": day.isoformat(),
    }


def _shown(row: dict[str, Any]) -> dict[str, Any]:
    dated = row["published"] or "undated"
    version = f", {row['version']}" if row["version"] else ""
    kind = row["kind"] + (f": {row['venue']}" if row["venue"] else "")
    return {
        "title": f"[{row['n']}] {row['title']}",
        "url": row["url"],
        "detail": f"{row['authors']} ({dated}{version}; {kind})",
    }


def _merge(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """One record per paper: the arXiv record's text and version, the published venue joined."""
    from vesper.core import evidence

    merged: list[dict[str, Any]] = []
    owners: dict[str, int] = {}
    duplicates = 0
    for record in records:
        found = {owners[k] for k in evidence.keys(record) if k in owners}
        if not found:
            owners.update({k: len(merged) for k in evidence.keys(record)})
            merged.append(dict(record, found_by=[record["source"]]))
            continue
        duplicates += 1
        into = merged[min(found)]
        if record["source"] not in into["found_by"]:
            into["found_by"].append(record["source"])
        for name in ("doi", "arxiv_id", "updated", "version"):
            if record.get(name) and not into.get(name):
                into[name] = record[name]
        if len(record.get("abstract", "")) > len(into.get("abstract", "")):
            into["abstract"] = record["abstract"]
        if record.get("kind") == "peer-reviewed":
            into["kind"], into["venue"] = "peer-reviewed", record.get("venue", "")
        owners.update({k: min(found) for k in evidence.keys(record)})
    return merged, duplicates


def _arxiv(
    words: str, since: date | None, client: Any, resolve: Any, pause: Callable[[float], None]
) -> tuple[list[dict[str, Any]], str]:
    from vesper.capabilities.tools import lookup

    terms = lookup._words(words)  # noqa: SLF001 - the search's own word reading
    phrase = " ".join(terms)
    # A window is kept by each paper's own date, after reading (``discover``): arXiv's own date
    # filter is twelve digits, which the egress gate reads as an identifier and refuses to send,
    # so with a window arXiv is asked for its newest first instead.
    order = "submittedDate" if since is not None else "relevance"
    found = _arxiv_feed(f'ti:"{phrase}" OR abs:"{phrase}"', client, resolve, order)
    how = "the topic as a phrase in a title or an abstract" + (", newest first" if since else "")
    if not found and len(terms) > 1:
        kept = [w for w in terms if w.lower() not in lookup._ARXIV_STOPWORDS] or terms  # noqa: SLF001
        pause(lookup.ARXIV_PAUSE_S)
        found = _arxiv_feed(" AND ".join(f"all:{w}" for w in kept), client, resolve, order)
        how = "every word of the topic"
    return found, how


def _arxiv_feed(
    terms: str, client: Any, resolve: Any, order: str = "relevance"
) -> list[dict[str, Any]]:
    from lxml import etree

    from vesper.capabilities.tools import lookup

    params = {
        "search_query": terms,
        "start": 0,
        "max_results": PER_SOURCE,
        "sortBy": order,
        "sortOrder": "descending",
    }
    body = lookup._fetch(
        f"{ARXIV}?{urlencode(params)}",
        "application/atom+xml",  # noqa: SLF001
        lookup._atom_only,
        client,
        resolve,
    )  # noqa: SLF001
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        feed = etree.fromstring(body, parser)
    except etree.XMLSyntaxError:
        raise CapabilityError("arXiv sent a feed that is not readable") from None
    found = []
    for entry in feed.findall(f"{_ATOM}entry"):
        title = " ".join((entry.findtext(f"{_ATOM}title") or "").split())
        link = (entry.findtext(f"{_ATOM}id") or "").strip().replace("http://", "https://", 1)
        if not title or title == "Error" or "/abs/" not in link:
            continue
        identifier = link.rsplit("/abs/", 1)[-1]
        version = re.search(r"v(\d+)$", identifier)
        authors = [
            " ".join((a.findtext(f"{_ATOM}name") or "").split())
            for a in entry.findall(f"{_ATOM}author")
        ]
        found.append(
            {
                "source": "arxiv",
                "title": title,
                "url": f"https://arxiv.org/abs/{identifier}",
                "arxiv_id": identifier,
                "version": f"v{version.group(1)}" if version else "",
                "published": (entry.findtext(f"{_ATOM}published") or "")[:10],
                "updated": (entry.findtext(f"{_ATOM}updated") or "")[:10],
                "doi": (entry.findtext(f"{_ARXIV_NS}doi") or "").strip(),
                "authors": _names(authors),
                "abstract": " ".join((entry.findtext(f"{_ATOM}summary") or "").split()),
                "kind": "preprint",
                "venue": "arXiv",
            }
        )
    return found


def _openalex(
    words: str, since: date | None, client: Any, resolve: Any, pause: Callable[[float], None]
) -> tuple[list[dict[str, Any]], str]:
    from vesper.capabilities.tools import lookup

    lookup._check_words(words, "api.openalex.org")  # noqa: SLF001
    filters = ["is_retracted:false"]
    if since is not None:
        filters.append(f"from_publication_date:{since.isoformat()}")
    params = {
        "search": words,
        "filter": ",".join(filters),
        "per-page": PER_SOURCE,
        "select": "id,doi,display_name,publication_date,updated_date,type,authorships,"
        "abstract_inverted_index,primary_location,locations,is_retracted",
    }
    body = lookup._fetch(
        f"{OPENALEX}?{urlencode(params)}",
        "application/json",  # noqa: SLF001
        lookup._json_only,
        client,
        resolve,
    )  # noqa: SLF001
    found = []
    for work in lookup._json(body, "OpenAlex").get("results") or []:  # noqa: SLF001
        title = " ".join(str(work.get("display_name") or "").split())
        if not title or work.get("is_retracted"):
            continue
        primary = work.get("primary_location") or {}
        source = primary.get("source") or {}
        venue = " ".join(str(source.get("display_name") or "").split())
        reviewed = source.get("type") in ("journal", "conference")
        arxiv_id = lookup._arxiv_id_of(work) or ""  # noqa: SLF001
        doi = str(work.get("doi") or "")
        url = (
            f"https://arxiv.org/abs/{arxiv_id}"
            if arxiv_id and not reviewed
            else doi or str(primary.get("landing_page_url") or "") or str(work.get("id"))
        )
        authors = [
            " ".join(str((a.get("author") or {}).get("display_name") or "").split())
            for a in work.get("authorships") or []
        ]
        found.append(
            {
                "source": "openalex",
                "title": title,
                "url": url,
                "arxiv_id": arxiv_id,
                "doi": doi,
                "published": str(work.get("publication_date") or "")[:10],
                "updated": str(work.get("updated_date") or "")[:10],
                "authors": _names([a for a in authors if a]),
                "abstract": lookup._abstract_text(work.get("abstract_inverted_index")),  # noqa: SLF001
                "kind": "peer-reviewed" if reviewed else "preprint",
                "venue": venue,
            }
        )
    return found, "OpenAlex's search, retracted work left out"


def _names(authors: list[str]) -> str:
    authors = [a for a in authors if a]
    return ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")


# ------------------------------------------------------------------ project context
def _projects() -> Any:
    if projects_factory is not None:
        return projects_factory()
    from vesper.memory import projects

    return projects.open_if_any(key=projects.store_key())


def _facts() -> Any:
    if facts_factory is not None:
        return facts_factory()
    from vesper.memory import facts

    return facts.open_if_any(key=facts.store_key())


def project_context(topic: str, project: str = "", compare: bool = True) -> dict[str, Any]:
    """The project's constraints and decisions that bear on ``topic``, labelled C1.., D1..: the
    whole of it as ``context`` (one artifact for the brief's model step), and said."""
    found = _context(topic, project, compare)
    return {
        "context": found,
        "said": found["said"],
        "project": found["project"],
        "match": found["match"],
    }


def _context(topic: str, project: str, compare: bool) -> dict[str, Any]:
    from vesper.core import evidence

    empty = {"project": "", "match": "none", "items": [], "withheld": 0, "considered": 0}
    if not compare:
        return empty | {"said": "No comparison with a project was asked for."}
    store = _projects()
    if store is None:
        return empty | {"said": "No project is kept, so nothing is compared."}
    with store:
        chosen = store.find(project) if project else store.active()
        if chosen is None:
            said = (
                f"No project called {project!r} is kept, so nothing is compared."
                if project
                else "No project is active (vesper project switch), so nothing is compared."
            )
            return empty | {"said": said}
        decisions = store.decisions(chosen.id)
    constraints = []
    facts = _facts()
    if facts is not None:
        with facts:
            constraints = [
                f for f in facts.current(project_id=chosen.id) if f.project_id == chosen.id
            ]
    wanted = evidence.content(topic) | evidence.content(chosen.name)
    items: list[dict[str, Any]] = []
    withheld = 0
    candidates = [("constraint", f.text, f.sensitivity, f.local_only) for f in constraints] + [
        ("decision", d.text, d.sensitivity, False) for d in decisions
    ]
    shared_any = any(wanted & evidence.content(text) for _, text, _, _ in candidates)
    for kind, text, sensitivity, local_only in candidates:
        bears = bool(wanted & evidence.content(text))
        if kind == "decision" and not bears:
            continue  # a decision about something else is not this topic's
        if kind == "constraint" and not shared_any:
            continue
        if sensitivity != "NORMAL" or local_only:
            withheld += 1
            continue
        items.append({"kind": kind, "text": " ".join(text.split())[:400]})
    for number, item in enumerate(items[:MAX_ITEMS], start=1):
        item["label"] = f"{'C' if item['kind'] == 'constraint' else 'D'}{number}"
    items = items[:MAX_ITEMS]
    considered = len(candidates)
    if not shared_any:
        said = (
            f"Nothing kept for the {chosen.name} project ({considered} constraint(s) and "
            f"decision(s)) shares a word with {topic!r}: no comparison is made."
        )
        return {
            "project": chosen.name,
            "match": "none",
            "items": [],
            "withheld": 0,
            "considered": considered,
            "said": said,
        }
    said = (
        f"{len(items)} item(s) kept for the {chosen.name} project bear on {topic!r}"
        + (f"; {withheld} private item(s) withheld from the brief" if withheld else "")
        + "."
    )
    return {
        "project": chosen.name,
        "match": "some",
        "items": items,
        "withheld": withheld,
        "considered": considered,
        "said": said,
    }
