"""``web.search`` — a general web search through Tavily's API (2026-10-09, the owner's request).

A search API, never browser automation (tier 4 is banned). The service is the owner's choice
(documents/capability-expansion.md, "web.search"): 1,000 free searches a month with no card,
and a key sent as an ``Authorization: Bearer`` header, so nothing credential-like ever sits in
an address.

What leaves the machine: the search words, to ``api.tavily.com``, after they pass the egress
gate at NORMAL as typed (``lookup._check_words``, the rule every search follows). The key is the
vault entry ``tavily_api_key``, revealed only as that header, on one POST through
``web.post_json``: the public-host check first, and **no redirect is ever followed**, so the
header can never be carried to another address. Basic results only, and never Tavily's own
generated answer (``include_answer: false``): what comes back are pages, not a model's words.

What comes back is untrusted input: titles, addresses and a snippet, listed, never followed,
never fetched, never read as an instruction. Only ``http``/``https`` addresses are kept.

In process (``sandbox: false``): the key is read from the vault here, as ``social.post_bluesky``
reads its own, and never written into a sandbox child's request file.
"""

from typing import Any
from urllib.parse import urlsplit

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import lookup, web

SERVICE = "https://api.tavily.com/search"
HOST = "api.tavily.com"
KEY_NAME = "tavily_api_key"
MAX_RESULTS = 10
MAX_ANSWER_BYTES = 1_048_576
DETAIL_CHARS = 300

# Seams for the tests: a vault is injected, never the real one.
vault_factory: Any = None


def web_search_egress(query: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the search words {query!r}", HOST)]


def _vault() -> Any:
    if vault_factory is not None:
        return vault_factory()
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


def _key() -> Any:
    from vesper.safety.secrets import MissingSecretsError

    try:
        return _vault().require([KEY_NAME])[KEY_NAME]
    except MissingSecretsError:
        raise PreconditionError(
            f"no web search key is stored: get a free one at tavily.com, then "
            f"`vesper secrets set {KEY_NAME}`"
        ) from None


def web_search(
    query: str, max_results: int = 5, client: Any = None, resolve: Any = None,
    topic: str = "general", days: int | None = None,
) -> dict[str, Any]:  # fmt: skip
    """Pages on the web matching ``query``, as the search service ranks them. ``topic`` "news"
    with ``days`` asks the service's news index for that many days back (W10's current
    evidence: ``core/freshness.py``); a result keeps its own date when the service gives one."""
    if topic not in ("general", "news"):
        raise PreconditionError(f"{topic!r} is not a search topic: general or news")
    words = " ".join(str(query).split())
    if not words:
        raise PreconditionError("say what to search the web for")
    if len(words) > 400:  # the service's own limit is 400 characters
        raise PreconditionError("that is more than 400 characters to search for; shorten it")
    lookup._check_words(words, HOST)  # noqa: SLF001 - the one word check every search shares
    if not 1 <= int(max_results) <= MAX_RESULTS:
        raise PreconditionError(f"ask for 1 to {MAX_RESULTS} results")
    key = _key()
    body = {
        "query": words,
        "search_depth": "basic",
        "max_results": int(max_results),
        "include_answer": False,
        "include_raw_content": False,
        "include_images": False,
    }
    if topic == "news":
        body["topic"] = "news"
        if days is not None:
            body["days"] = max(1, min(int(days), 365))
    owned = client is None
    client = client if client is not None else web.open_client("application/json")
    try:
        answer = web.post_json(
            client, SERVICE, body,
            headers={"Authorization": f"Bearer {key.reveal()}"},
            resolve=resolve, max_bytes=MAX_ANSWER_BYTES, what="web search",
        )  # fmt: skip
    except CapabilityError as error:
        if " 401 " in f" {error} " or " 403 " in f" {error} ":
            raise PreconditionError(
                f"the web search service refused the key; check it, then "
                f"`vesper secrets set {KEY_NAME}`"
            ) from None
        if " 429 " in f" {error} " or " 432 " in f" {error} ":
            raise PreconditionError(
                "the web search service says this key's searches are used up for now "
                "(the free plan allows 1,000 a month)"
            ) from None
        raise
    finally:
        if owned:
            client.close()
    return {
        "query": words,
        "source": "tavily",
        "count": 0,
        "results": [],
    } | _listing(answer.get("results"), int(max_results))


def _listing(raw: Any, limit: int) -> dict[str, Any]:
    if not isinstance(raw, list):
        raise CapabilityError("the web search service sent an unexpected answer")
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname or url in seen:
            continue  # only an ordinary web address is ever listed
        seen.add(url)
        title = lookup._short(entry.get("title"), 200) or parts.hostname  # noqa: SLF001
        items.append({
            "title": title,
            "url": url,
            "detail": lookup._short(entry.get("content"), DETAIL_CHARS),  # noqa: SLF001
            "site": parts.hostname,
        })  # fmt: skip
        published = str(entry.get("published_date") or "").strip()
        if published:
            items[-1]["published"] = published[:40]
        if len(items) == limit:
            break
    return {"count": len(items), "results": items}
