"""Read-only search and metadata: arXiv, Hugging Face and GitHub (Phase 3, plan Revision 4).

Five TOOLs the owner's wish list placed in Phase 3 (plan section 33, rev 4): ``arxiv.search``,
``hf.search``, ``hf.model_info``, ``gh.search_repos`` and ``gh.repo_info``. They read public
listings and change nothing anywhere; downloads and clones are Phase 4 jobs, never these.

Every request goes through ``web.get`` (``tools/web.py``): the whole address passes the egress
gate at NORMAL on every hop (a query carrying an email or a key never leaves), only public
addresses are fetched, bodies are capped, no cookies are kept, and the User-Agent names the
program and no contact. No account and no key: GitHub's unauthenticated search allows about ten
searches a minute and answers 403 past that, which is reported as such.

What leaves the machine is exactly the search words or the owner/name (``*_egress``); what
comes back is untrusted input: listed, never executed, never followed into an instruction
(plan section 33: "repository contents are untrusted").

Results share one shape so one check and one display serve all three searches:
``{"title", "url", "detail"}`` per item, plus a few fields of each source's own.
"""

import json
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import web

ARXIV = "https://export.arxiv.org/api/query"
HF_API = "https://huggingface.co/api/models"
GH_API = "https://api.github.com"
MAX_RESULTS = 25
MAX_JSON_BYTES = 2 * 1024 * 1024
_ATOM = "{http://www.w3.org/2005/Atom}"
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#.-]*")
_REPO_ID = re.compile(r"^[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}$")
# Weight formats, for the admission gate (plan section 28): safetensors only; pickle refused.
_FORMATS = {
    ".safetensors": "safetensors",
    ".gguf": "gguf",
    ".onnx": "onnx",
    ".bin": "pickle (pytorch .bin)",
    ".pt": "pickle (.pt)",
    ".pth": "pickle (.pth)",
    ".ckpt": "pickle (.ckpt)",
    ".h5": "keras h5",
}


# ------------------------------------------------------------------ what leaves the machine
def arxiv_egress(query: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the search words {query!r}", "export.arxiv.org")]


def hf_search_egress(query: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the search words {query!r}", "huggingface.co")]


def hf_info_egress(model: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the model id {model!r}", "huggingface.co")]


def gh_search_egress(query: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the search words {query!r}", "api.github.com")]


def gh_info_egress(repo: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the repository name {repo!r}", "api.github.com")]


# ------------------------------------------------------------------ plumbing
def _json_only(content_type: str, url: str) -> None:
    if content_type not in ("application/json", "application/vnd.github+json"):
        raise CapabilityError(f"{web._host(url)} sent {content_type or 'no stated type'}, not JSON")  # noqa: SLF001


def _atom_only(content_type: str, url: str) -> None:
    if content_type not in ("application/atom+xml", "application/xml", "text/xml"):
        raise CapabilityError(f"arXiv sent {content_type or 'no stated type'}, not a feed")


def _fetch(url: str, accept: str, check: Callable[[str, str], None], client, resolve) -> bytes:
    owned = client is None
    client = client or web.open_client(accept)
    try:
        return web.get(
            client, url, check_type=check, resolve=resolve, max_bytes=MAX_JSON_BYTES,
            what="listing",
        ).body  # fmt: skip
    except CapabilityError as error:
        if "api.github.com answered 403" in str(error):
            raise PreconditionError(
                "GitHub refused: its limit for searches without an account is about ten a "
                "minute; try again in a minute"
            ) from None
        raise
    finally:
        if owned:
            client.close()


def _json(body: bytes, source: str) -> Any:
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise CapabilityError(f"{source} sent a listing that is not readable JSON") from None


def _check_words(words: str, host: str) -> None:
    """The words as typed pass the egress gate before any are turned into an address.

    Turning a query into search terms splits "someone@example.com" into harmless-looking
    pieces the address check would not recognise, so the typed words are checked first.
    """
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

    try:
        EgressGate(Redactor()).check(words, destination=host, ceiling=Sensitivity.NORMAL)
    except EgressBlockedError as error:
        kinds = ", ".join(error.result.kinds) or "private details"
        raise PreconditionError(
            f"not sent to {host}: the words contain {kinds}; remove them and search again"
        ) from None


def _limit(max_results: int) -> int:
    if not 1 <= int(max_results) <= MAX_RESULTS:
        raise PreconditionError(f"ask for 1 to {MAX_RESULTS} results")
    return int(max_results)


def _words(query: str) -> list[str]:
    words = _WORD.findall(query)
    if not words:
        raise PreconditionError("the search has no words to look for")
    return words[:12]


def _results(query: str, source: str, items: list[dict[str, Any]], url: str) -> dict[str, Any]:
    return {"query": query, "source": source, "search_url": url, "count": len(items),
            "results": items}  # fmt: skip


def _short(text: str | None, width: int) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= width else flat[: width - 3] + "..."


# ------------------------------------------------------------------ arXiv
# arXiv's search engine drops these words, so requiring one ("all:is") matches nothing: "attention
# is all you need" found 0 papers (the owner's request, 2026-10-03).
_ARXIV_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "if", "in", "into", "is", "it",
    "no", "not", "of", "on", "or", "such", "that", "the", "their", "then", "there", "these",
    "they", "this", "to", "was", "will", "with",
})  # fmt: skip
ARXIV_PAUSE_S = 3.0  # arXiv asks programs for at most one request every three seconds


def arxiv_search(
    query: str, max_results: int = 10, client=None, resolve=None, pause: Any = None,
    order: str = "relevance",
) -> dict[str, Any]:  # fmt: skip
    """Papers on arXiv for ``query``, most relevant first (1.1.0, 2026-10-03), or the newest
    first when the words asked for recent work (``order`` "newest", 1.2.0, 2026-10-17: "the
    latest papers on speculative decoding" had come back most relevant first).

    First the words as a phrase in a title or an abstract: a paper named in full is found
    first ("attention is all you need" -> Attention Is All You Need), and a topic's phrase finds
    papers about it. Only when nothing has the phrase, a second request (after arXiv's three
    seconds) for every word but the ones arXiv ignores. ``matched`` says which it was."""
    import time

    if order not in ("relevance", "newest"):
        raise PreconditionError(f"{order!r} is not an order: relevance or newest")
    sort_by = "submittedDate" if order == "newest" else "relevance"
    _check_words(query, "export.arxiv.org")
    words = _words(query)
    phrase = " ".join(words)
    items, url = _arxiv_feed(f'ti:"{phrase}" OR abs:"{phrase}"', max_results, client, resolve,
                             sort_by)  # fmt: skip
    matched = "the words as a phrase, in a title or an abstract"
    if not items and len(words) > 1:
        kept = [word for word in words if word.lower() not in _ARXIV_STOPWORDS] or words
        (pause or time.sleep)(ARXIV_PAUSE_S)
        terms = " AND ".join(f"all:{word}" for word in kept)
        items, url = _arxiv_feed(terms, max_results, client, resolve, sort_by)
        matched = "every word: " + " ".join(kept)
    if order == "newest":
        matched += ", newest first"
    return _results(query, "arxiv", items, url) | {"matched": matched}


def _arxiv_feed(
    terms: str, max_results: int, client, resolve, sort_by: str = "relevance",
    abstracts: bool = False,
) -> tuple[list[dict[str, Any]], str]:  # fmt: skip
    """One arXiv API request: the papers in its feed, and the address asked. ``sort_by`` is
    arXiv's own: "relevance" or "submittedDate" (newest first). ``abstracts`` adds each paper's
    whole abstract (the research radar reads it; a search result keeps 300 characters)."""
    from lxml import etree

    params = {"search_query": terms, "start": 0, "max_results": _limit(max_results),
              "sortBy": sort_by, "sortOrder": "descending"}  # fmt: skip
    url = f"{ARXIV}?{urlencode(params)}"
    body = _fetch(url, "application/atom+xml", _atom_only, client, resolve)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        feed = etree.fromstring(body, parser)
    except etree.XMLSyntaxError:
        raise CapabilityError("arXiv sent a feed that is not readable") from None
    items = []
    for entry in feed.findall(f"{_ATOM}entry"):
        title = " ".join((entry.findtext(f"{_ATOM}title") or "").split())
        link = (entry.findtext(f"{_ATOM}id") or "").strip().replace("http://", "https://", 1)
        if not title or title == "Error" or not link:
            continue
        authors = [" ".join((a.findtext(f"{_ATOM}name") or "").split())
                   for a in entry.findall(f"{_ATOM}author")]  # fmt: skip
        published = (entry.findtext(f"{_ATOM}published") or "")[:10]
        names = ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")
        items.append({
            "title": title,
            "url": link,
            "detail": f"{names} ({published})",
            "arxiv_id": link.rsplit("/abs/", 1)[-1],
            "published": published,
            "summary": _short(entry.findtext(f"{_ATOM}summary"), 300),
        })  # fmt: skip
        if abstracts:
            items[-1]["abstract"] = " ".join((entry.findtext(f"{_ATOM}summary") or "").split())
    return items, url


# ------------------------------------------------------------------ Hugging Face
# The Hub's search matches model *names*: every word must be in the id. Words that only say
# what is being searched for are in no id, so "sentence embedding models" found nothing at all
# (Phase 3 audit, 2026-09-27); they are dropped. Nothing else is guessed.
_HF_FILLER = frozenset({
    "model", "models", "hugging", "face", "huggingface", "hf", "hub", "the", "a", "an", "for",
    "of", "on", "with", "and", "to", "that", "some", "any",
})  # fmt: skip
MAX_BACKOFF = 3  # further searches, each without the last word, when nothing matches all


def hf_search(query: str, max_results: int = 10, client=None, resolve=None) -> dict[str, Any]:
    """Models on the Hugging Face hub matching ``query``, most downloaded first.

    When no model name contains every word, the last word is left out and the search asked
    again (at most ``MAX_BACKOFF`` times); ``matched`` says which words the results match.
    """
    _check_words(query, "huggingface.co")
    words = [w for w in _words(query) if w.lower() not in _HF_FILLER] or _words(query)
    limit = _limit(max_results)
    owned = client is None
    client = client or web.open_client("application/json")
    try:
        for tries in range(MAX_BACKOFF + 1):
            params = {"search": " ".join(words), "limit": limit, "sort": "downloads",
                      "direction": -1}  # fmt: skip
            url = f"{HF_API}?{urlencode(params)}"
            data = _json(
                _fetch(url, "application/json", _json_only, client, resolve), "Hugging Face"
            )
            if not isinstance(data, list):
                raise CapabilityError("Hugging Face sent something other than a list of models")
            if data or len(words) == 1 or tries == MAX_BACKOFF:
                break
            words = words[:-1]
    finally:
        if owned:
            client.close()
    items = []
    for model in data:
        model_id = str(model.get("id") or model.get("modelId") or "")
        if not _REPO_ID.match(model_id):
            continue
        task = model.get("pipeline_tag") or "no task tag"
        items.append({
            "title": model_id,
            "url": f"https://huggingface.co/{model_id}",
            "detail": f"{task}; {model.get('downloads', 0):,} downloads, "
                      f"{model.get('likes', 0):,} likes",
            "task": model.get("pipeline_tag"),
            "library": model.get("library_name"),
            "downloads": int(model.get("downloads") or 0),
            "likes": int(model.get("likes") or 0),
        })  # fmt: skip
    return _results(query, "huggingface", items, url) | {"matched": " ".join(words)}


def hf_model_info(model: str, client=None, resolve=None) -> dict[str, Any]:
    """One model's card data: licence, task, downloads and the formats of its weights."""
    if not _REPO_ID.match(model):
        raise PreconditionError(f"{model!r} is not an owner/name model id")
    url = f"{HF_API}/{quote(model, safe='/')}"
    try:
        data = _json(_fetch(url, "application/json", _json_only, client, resolve), "Hugging Face")
    except CapabilityError as error:
        if "answered 404" in str(error) or "answered 401" in str(error):
            raise PreconditionError(f"Hugging Face has no public model {model}") from None
        raise
    files = [str(s.get("rfilename", "")) for s in data.get("siblings") or []]
    formats = sorted({kind for f in files for ending, kind in _FORMATS.items()
                      if f.lower().endswith(ending)})  # fmt: skip
    card = data.get("cardData") or {}
    licence = card.get("license") or next(
        (tag.split(":", 1)[1] for tag in data.get("tags") or [] if tag.startswith("license:")),
        None,
    )
    return {
        "id": data.get("id") or model,
        "url": f"https://huggingface.co/{data.get('id') or model}",
        "task": data.get("pipeline_tag"),
        "library": data.get("library_name"),
        "license": licence,
        "downloads": int(data.get("downloads") or 0),
        "likes": int(data.get("likes") or 0),
        "updated": (data.get("lastModified") or "")[:10],
        "revision": data.get("sha"),
        "gated": bool(data.get("gated")),
        "weight_formats": formats,
        "safetensors": "safetensors" in formats,
        "files": len(files),
    }


# ------------------------------------------------------------------ GitHub
_GH_ACCEPT = "application/vnd.github+json"


def gh_search_repos(query: str, max_results: int = 10, client=None, resolve=None) -> dict[str, Any]:
    """Public GitHub repositories matching ``query``, most starred first."""
    _check_words(query, "api.github.com")
    params = {"q": " ".join(_words(query)), "sort": "stars", "order": "desc",
              "per_page": _limit(max_results)}  # fmt: skip
    url = f"{GH_API}/search/repositories?{urlencode(params)}"
    data = _json(_fetch(url, _GH_ACCEPT, _json_only, client, resolve), "GitHub")
    items = []
    for repo in data.get("items") or []:
        name = str(repo.get("full_name") or "")
        if not _REPO_ID.match(name):
            continue
        language = repo.get("language") or "no main language"
        items.append({
            "title": name,
            "url": f"https://github.com/{name}",
            "detail": f"{repo.get('stargazers_count', 0):,} stars; {language}; "
                      f"{_short(repo.get('description'), 120)}",
            "stars": int(repo.get("stargazers_count") or 0),
            "language": repo.get("language"),
            "license": (repo.get("license") or {}).get("spdx_id"),
            "updated": (repo.get("pushed_at") or "")[:10],
        })  # fmt: skip
    return _results(query, "github", items, url)


def gh_repo_info(repo: str, client=None, resolve=None) -> dict[str, Any]:
    """One public repository's metadata. Nothing in it is run or followed."""
    if not _REPO_ID.match(repo):
        raise PreconditionError(f"{repo!r} is not an owner/name repository")
    url = f"{GH_API}/repos/{quote(repo, safe='/')}"
    try:
        data = _json(_fetch(url, _GH_ACCEPT, _json_only, client, resolve), "GitHub")
    except CapabilityError as error:
        if "answered 404" in str(error):
            raise PreconditionError(f"GitHub has no public repository {repo}") from None
        raise
    name = data.get("full_name") or repo
    return {
        "id": name,
        "url": f"https://github.com/{name}",
        "description": _short(data.get("description"), 300),
        "stars": int(data.get("stargazers_count") or 0),
        "forks": int(data.get("forks_count") or 0),
        "open_issues": int(data.get("open_issues_count") or 0),
        "language": data.get("language"),
        "license": (data.get("license") or {}).get("spdx_id"),
        "default_branch": data.get("default_branch"),
        "updated": (data.get("pushed_at") or "")[:10],
        "archived": bool(data.get("archived")),
        "topics": list(data.get("topics") or [])[:10],
    }


def gh_repo_facts(repo: str, client=None, resolve=None) -> dict[str, Any]:
    """What a clone's plan needs to know first (Phase 4, ``gh.clone``): the repository's real
    name, size, default branch and whether it is public. Same guarded fetch as ``gh_repo_info``."""
    if not _REPO_ID.match(repo):
        raise PreconditionError(f"{repo!r} is not an owner/name repository")
    url = f"{GH_API}/repos/{quote(repo, safe='/')}"
    try:
        data = _json(_fetch(url, _GH_ACCEPT, _json_only, client, resolve), "GitHub")
    except CapabilityError as error:
        if "answered 404" in str(error):
            raise PreconditionError(f"GitHub has no public repository {repo}") from None
        raise
    if data.get("private"):
        raise PreconditionError(f"{repo} is private; vesper clones public repositories only")
    return {
        "id": data.get("full_name") or repo,
        "size_kb": int(data.get("size") or 0),
        "default_branch": data.get("default_branch") or "",
    }
