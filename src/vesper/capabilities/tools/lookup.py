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
from vesper.capabilities.tools import licences, web

ARXIV = "https://export.arxiv.org/api/query"
HF_API = "https://huggingface.co/api/models"
HF_DATASETS_API = "https://huggingface.co/api/datasets"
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
    return [(f"the search words {query!r}", "export.arxiv.org"),
            ("the same words, only if arXiv refuses", "api.openalex.org")]  # fmt: skip


def hf_search_egress(query: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the search words {query!r}", "huggingface.co")]


def hf_info_egress(model: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the model id {model!r}", "huggingface.co")]


def hf_dataset_egress(dataset: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the dataset id {dataset!r}", "huggingface.co")]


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


def _fetch(url: str, accept: str, check: Callable[[str, str], None], client, resolve,
           max_bytes: int = MAX_JSON_BYTES) -> bytes:  # fmt: skip
    owned = client is None
    client = client or web.open_client(accept)
    try:
        return web.get(
            client, url, check_type=check, resolve=resolve, max_bytes=max_bytes,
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
    try:
        items, url = _arxiv_feed(f'ti:"{phrase}" OR abs:"{phrase}"', max_results, client,
                                 resolve, sort_by)  # fmt: skip
        matched = "the words as a phrase, in a title or an abstract"
        if not items and len(words) > 1:
            kept = [word for word in words if word.lower() not in _ARXIV_STOPWORDS] or words
            (pause or time.sleep)(ARXIV_PAUSE_S)
            terms = " AND ".join(f"all:{word}" for word in kept)
            items, url = _arxiv_feed(terms, max_results, client, resolve, sort_by)
            matched = "every word: " + " ".join(kept)
    except CapabilityError as error:
        refused = _arxiv_refused(error)
        if refused is None:
            raise
        items, url = _openalex_arxiv(phrase, max_results, client, resolve, order, refused)
        matched = (f"arXiv refused vesper just now ({refused}), so these arXiv papers come from "
                   "OpenAlex, which indexes them")  # fmt: skip
    if order == "newest":
        matched += ", newest first"
    return _results(query, "arxiv", items, url) | {"matched": matched}


# When export.arxiv.org will not answer (2026-10-25: 429 to the owner's first request and to every
# one after; 16 s for one 429 fourteen minutes later, no Retry-After: a refusal of this network,
# not of vesper's pace, so asking again soon would not help). Its papers are then found through
# OpenAlex, which indexes arXiv: S4306400194 is "arXiv (Cornell University)" there, 1.48 million
# works, each with its arXiv address (checked live: "attention is all you need" -> 1706.03762).
OPENALEX_WORKS = "https://api.openalex.org/works"
OPENALEX_ARXIV = "S4306400194"
_ARXIV_REFUSAL = re.compile(r"export\.arxiv\.org answered (429|503)|could not fetch export\.arxiv")
# An arXiv paper's place as OpenAlex gives it: its arXiv page (older papers) or arXiv's own DOI,
# 10.48550/arXiv.<id> (checked live: every recent work's place was the DOI).
_ARXIV_ABS = re.compile(
    r"^https?://(?:(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/|(?:dx\.)?doi\.org/10\.48550/arxiv\.)"
    r"(?P<id>[\w./-]+?)(?:v\d+)?(?:\.pdf)?/?$",
    re.IGNORECASE,
)


def _arxiv_refused(error: CapabilityError) -> str | None:
    """Why arXiv did not answer, in words, when it refused or could not be reached; None for
    any other failure (an unreadable feed is not a reason to ask somewhere else)."""
    found = _ARXIV_REFUSAL.search(str(error))
    if found is None:
        return None
    return {"429": "429: too many requests from this network", "503": "503: arXiv is overloaded"
            }.get(found.group(1) or "", "it could not be reached")  # fmt: skip


def _openalex_arxiv(phrase: str, max_results: int, client, resolve, order: str,
                    refused: str) -> tuple[list[dict[str, Any]], str]:  # fmt: skip
    """arXiv's papers for the words, from OpenAlex: the same fields as arXiv's own feed, each
    paper at its arXiv address; a work OpenAlex gives no arXiv address for is left out."""
    _check_words(phrase, "api.openalex.org")
    on_arxiv = f"locations.source.id:{OPENALEX_ARXIV}"
    if order == "newest":
        # By date, OpenAlex's ranked search matches too loosely (checked live, 2026-10-25: the
        # newest works for "attention is all you need" held none of its words); its title and
        # abstract filter keeps only works that hold them.
        params: dict[str, Any] = {"filter": f"{on_arxiv},title_and_abstract.search:{phrase}",
                                  "sort": "publication_date:desc"}  # fmt: skip
    else:
        params = {"search": phrase, "filter": on_arxiv}
    params |= {"per-page": _limit(max_results),
               "select": "id,display_name,publication_year,publication_date,authorships,"
                         "abstract_inverted_index,locations"}  # fmt: skip
    url = f"{OPENALEX_WORKS}?{urlencode(params)}"
    try:
        body = _fetch(url, "application/json", _json_only, client, resolve)
    except CapabilityError as error:
        raise CapabilityError(f"arXiv is refusing requests from this network right now "
                              f"({refused}), and OpenAlex, which also lists its papers, could not "
                              f"answer either ({error}); try again later") from None  # fmt: skip
    items = []
    for work in _json(body, "OpenAlex").get("results") or []:
        title = " ".join(str(work.get("display_name") or "").split())
        arxiv_id = _arxiv_id_of(work)
        if not title or not arxiv_id:
            continue
        authors = [" ".join(str((a.get("author") or {}).get("display_name") or "").split())
                   for a in work.get("authorships") or []]  # fmt: skip
        authors = [name for name in authors if name]
        names = ", ".join(authors[:3]) + (" et al." if len(authors) > 3 else "")
        published = str(work.get("publication_date") or work.get("publication_year") or "")[:10]
        items.append({
            "title": title,
            "url": f"https://arxiv.org/abs/{arxiv_id}",
            "detail": f"{names} ({published})",
            "arxiv_id": arxiv_id,
            "published": published,
            "summary": _short(_abstract_text(work.get("abstract_inverted_index")), 300),
        })  # fmt: skip
        if len(items) >= max_results:
            break
    return items, url


def _arxiv_id_of(work: dict[str, Any]) -> str | None:
    for place in work.get("locations") or []:
        source = str((place.get("source") or {}).get("id") or "")
        if not source.endswith("/" + OPENALEX_ARXIV):
            continue
        found = _ARXIV_ABS.match(str(place.get("landing_page_url") or ""))
        if found is not None:
            return found.group("id")
    return None


def _abstract_text(inverted: dict[str, list[int]] | None) -> str:
    """OpenAlex keeps an abstract as each word's places; read back in order."""
    if not isinstance(inverted, dict):
        return ""
    placed = sorted((at, word) for word, places in inverted.items() for at in places or [])
    return " ".join(word for _, word in placed)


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
    licence = _licence(data)
    kind, note = licences.classify(licence)
    name = data.get("id") or model
    said = f"{name}: {note}. {_weights_said(formats)}."
    if data.get("gated"):
        said += (
            " It is gated: accept its terms on the Hub first (vesper downloads public models only)."
        )
    return {
        "id": name,
        "url": f"https://huggingface.co/{name}",
        "task": data.get("pipeline_tag") or "",  # a Hub record may hold none of these (W12: the
        "library": data.get("library_name") or "",  # check failed on null, a real model refused)
        "license": licence or "",
        "licence_class": kind,
        "licence_note": note,
        "downloads": int(data.get("downloads") or 0),
        "likes": int(data.get("likes") or 0),
        "updated": (data.get("lastModified") or "")[:10],
        "revision": data.get("sha") or "",
        "gated": bool(data.get("gated")),
        "weight_formats": formats,
        "safetensors": "safetensors" in formats,
        "files": len(files),
        "said": said,
    }


def _licence(data: dict[str, Any]) -> str | None:
    """The licence a Hub record names: its card's, else its ``license:`` tag (a card may list
    several; the first is said)."""
    card = data.get("cardData") or {}
    licence = card.get("license")
    if isinstance(licence, list):
        licence = licence[0] if licence else None
    return licence or next(
        (tag.split(":", 1)[1] for tag in data.get("tags") or [] if str(tag).startswith("license:")),
        None,
    )


def _weights_said(formats: list[str]) -> str:
    if "safetensors" in formats:
        return "Weights as safetensors: loadable without running code"
    if any(f.startswith("pickle") for f in formats):
        return ("Weights only in pickle formats: loading them can run code, so vesper will not "
                "download them")  # fmt: skip
    if "gguf" in formats:
        return "Weights as GGUF, for llama.cpp"
    return "No weight files are listed"


# A dataset's files by kind (hf.dataset_info, 2026-10-17): what loading it needs.
_DATA_FORMATS = {".parquet": "parquet", ".csv": "csv", ".tsv": "tsv", ".jsonl": "jsonl",
                 ".json": "json", ".arrow": "arrow", ".txt": "text", ".zip": "zip",
                 ".tar": "tar", ".xml": "xml", ".npy": "numpy", ".h5": "hdf5", ".wav": "audio",
                 ".mp3": "audio", ".flac": "audio", ".png": "image", ".jpg": "image",
                 ".jpeg": "image", ".mp4": "video"}  # fmt: skip
_COMPRESSED = {".gz": "gzip", ".zst": "zstd", ".xz": "xz", ".bz2": "bzip2"}

# Only the fields said are asked for: the whole record lists every file, and a large dataset's is
# megabytes (allenai/c4: 69,221 files, 4.6 MB, over the 2 MB a listing may be; these fields: 31 KB,
# measured 2026-10-17). The Hub's own "format:" tag names the format; only without one is the file
# list read, up to 16 MB of names.
_DATASET_FIELDS = ("tags", "cardData", "gated", "downloads", "lastModified", "private", "disabled")
HF_FILE_LIST_BYTES = 16 * 1024 * 1024


def _file_format(name: str) -> str | None:
    """A file's format by its name; a compressed one says what it holds: json (gzip)."""
    lower = name.lower()
    for ending, packed in _COMPRESSED.items():
        if lower.endswith(ending):
            inner = _file_format(lower[: -len(ending)])
            return f"{inner} ({packed})" if inner else packed
    return next((kind for ending, kind in _DATA_FORMATS.items() if lower.endswith(ending)), None)


def _dataset_record(url: str, dataset: str, client, resolve,
                    max_bytes: int = MAX_JSON_BYTES) -> dict[str, Any]:  # fmt: skip
    try:
        data = _json(_fetch(url, "application/json", _json_only, client, resolve, max_bytes),
                     "Hugging Face")  # fmt: skip
    except CapabilityError as error:
        if "answered 404" in str(error) or "answered 401" in str(error):
            raise PreconditionError(f"Hugging Face has no public dataset {dataset}") from None
        raise
    if not isinstance(data, dict):
        raise CapabilityError("Hugging Face sent a dataset record that is not an object")
    return data


def hf_dataset_info(dataset: str, client=None, resolve=None) -> dict[str, Any]:
    """One public dataset's licence (and what it allows), its files' formats, size and tasks."""
    if not _REPO_ID.match(dataset):
        raise PreconditionError(f"{dataset!r} is not an owner/name dataset id")
    url = f"{HF_DATASETS_API}/{quote(dataset, safe='/')}"
    fields = "&".join(f"expand[]={field}" for field in _DATASET_FIELDS)
    data = _dataset_record(f"{url}?{fields}", dataset, client, resolve)
    tags = [str(t) for t in data.get("tags") or []]
    formats = sorted({t.split(":", 1)[1] for t in tags if t.startswith("format:")})
    files: int | None = None
    too_many = False
    if not formats:  # the Hub has not read the files: their names say it
        try:
            listing = _dataset_record(f"{url}?expand[]=siblings", dataset, client, resolve,
                                      HF_FILE_LIST_BYTES)  # fmt: skip
        except web.TooLarge:
            too_many = True
        else:
            names = [str(s.get("rfilename", "")) for s in listing.get("siblings") or []]
            files = len(names)
            formats = sorted({kind for name in names if (kind := _file_format(name))})
    licence = _licence(data)
    kind, note = licences.classify(licence)
    tasks = [t.split(":", 1)[1] for t in tags if t.startswith("task_categories:")]
    languages = [t.split(":", 1)[1] for t in tags if t.startswith("language:")]
    size = next((t.split(":", 1)[1] for t in tags if t.startswith("size_categories:")), "")
    name = data.get("id") or dataset
    listed = ", ".join(formats) or ("not listed (more files than vesper reads the names of)"
                                    if too_many else "none listed")  # fmt: skip
    said = f"{name}: {note}. Files: {listed}"
    if size:
        said += f"; {size.replace('<n<', ' to ')} rows"
    said += "."
    if data.get("gated"):
        said += " It is gated: accept its terms on the Hub before loading it."
    found = {"id": name, "url": f"https://huggingface.co/datasets/{name}", "license": licence,
             "licence_class": kind, "formats": formats, "size": size, "tasks": tasks,
             "languages": languages, "downloads": int(data.get("downloads") or 0),
             "gated": bool(data.get("gated")), "updated": (data.get("lastModified") or "")[:10],
             "said": said}  # fmt: skip
    if files is not None:
        found["files"] = files
    return found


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
