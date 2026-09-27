"""``social.post_bluesky`` — one public post to the owner's Bluesky account (Phase 4).

The owner's wish list placed "drafting and one-platform publishing" in Phase 4 (plan section
33, Revision 4) and the owner chose Bluesky on 2026-09-27. **One post, one platform, one yes
at a time; never autonomous, never a second site** (Category E bans autonomous multi-site
posting). The spec is IRREVERSIBLE and ALWAYS_CONFIRM: a public post may be read, copied or
indexed the moment it exists, so deleting it later does not take it back, and nothing may
pre-approve it (``--yes``, a trigger, a spoken yes: all refused by the gate itself).

Two phases, as every ACTION:

- **Plan (read-only, no network)**: the words exactly as the person gave them (never a model's:
  the spec has no ``extract: model``), at most 300 characters and 3,000 bytes (Bluesky's
  limits, counted conservatively by code point); the whole text through the egress gate at
  **NORMAL**, so a post carrying an identifier, a key or a personal matter is refused before
  anything is asked (a public post is the most public egress there is); the handle from the
  vault. The gate shows: ``post publicly to Bluesky as @handle (N characters): "the words"``.
- **Apply**: sign in with the app password (``com.atproto.server.createSession``), create the
  one record (``com.atproto.repo.createRecord``), then read it back
  (``com.atproto.repo.getRecord``) so the check compares what Bluesky holds with what was
  confirmed. Every call through ``web.post_json`` / ``web.get`` (the egress gate and a public
  host; a redirect is never followed on a send). Never retried: a second attempt could post
  twice. Links become clickable (link facets, byte offsets); nothing else is added.

Secrets: ``bluesky_handle`` and ``bluesky_app_password`` (an **app password**, never the account
password), from the vault only, revealed only as the request body at the HTTP boundary, never
returned, printed or traced. The session token is discarded when the call ends.
"""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from vesper.capabilities.actions.filesystem import PlanError

SERVICE = "https://bsky.social"
HOST = "bsky.social"
MAX_CHARACTERS = 300  # Bluesky counts graphemes; code points are never fewer, so never over
MAX_BYTES = 3000
SECRETS = ("bluesky_handle", "bluesky_app_password")
_LINK = re.compile(r"https?://[^\s<>\"]+")
_HANDLE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,252}[a-z0-9]$")

# Seams for the tests: a vault, an HTTP client and a resolver are injected, never the real ones.
vault_factory: Any = None
client_factory: Any = None
resolve: Any = None


@dataclass(frozen=True, slots=True)
class PostChange:
    """What the gate shows: the exact words and exactly where they go."""

    handle: str
    text: str
    operation: str = "post"

    @property
    def target(
        self,
    ) -> Path:  # the gate's writes list reads ``describe``; this keeps as_dict honest
        return Path(f"bsky.app/profile/{self.handle}")

    def describe(self) -> str:
        return (
            f"post publicly to Bluesky as @{self.handle} ({len(self.text)} characters): "
            f'"{self.text}"'
        )

    def as_dict(self) -> dict[str, Any]:
        return {"operation": "post", "target": f"@{self.handle}", "characters": len(self.text)}


@dataclass(slots=True)
class PostPlan:
    changes: list[PostChange] = field(default_factory=list)
    text: str = ""
    handle: str = ""

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: where and how much, never the words (``params_json`` holds them)."""
        return {"post": {"to": HOST, "handle": self.handle, "characters": len(self.text),
                         "sha256": hashlib.sha256(self.text.encode()).hexdigest()}}  # fmt: skip


def post_egress(text: str = "", **_: object) -> list[tuple[str, str]]:
    """What leaves, and where: the spec's ``egress``, shown by the gate as ``sends``."""
    return [
        (f"your post ({len(text or '')} characters), published for anyone to read", HOST),
        ("your Bluesky handle and app password, to sign in", HOST),
    ]


def plan_post(text: str) -> PostPlan:
    """The one post, exactly; refused with the reason when it must not go. No network."""
    words = (text or "").strip()
    if not words:
        raise PlanError("there is nothing to post")
    if len(words) > MAX_CHARACTERS:
        raise PlanError(
            f"Bluesky takes {MAX_CHARACTERS} characters; this is {len(words)}. Shorten it and "
            "ask again: vesper never cuts a post"
        )
    if len(words.encode("utf-8")) > MAX_BYTES:
        raise PlanError(f"Bluesky takes {MAX_BYTES} bytes; this is {len(words.encode())}")
    _check_content(words)
    handle = _handle()
    return PostPlan([PostChange(handle, words)], words, handle)


def _check_content(words: str) -> None:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    result = EgressGate(Redactor()).classify(words)
    if exceeds(result.level, Sensitivity.NORMAL):
        raise PlanError(
            f"this post would publish something rated {result.level} ({', '.join(result.kinds)}); "
            "vesper never posts that. Take it out and ask again"
        )


def _vault() -> Any:
    if vault_factory is not None:
        return vault_factory()
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


def _handle() -> str:
    try:
        raw = _vault().require(["bluesky_handle"])["bluesky_handle"].reveal()
    except Exception as error:  # noqa: BLE001 - a missing handle is a sentence, not a trace
        raise PlanError(
            "no Bluesky handle is stored: `vesper secrets set bluesky_handle` (for example "
            "yourname.bsky.social)"
        ) from error
    handle = raw.strip().lstrip("@").lower()
    if not _HANDLE.match(handle) or "." not in handle:
        raise PlanError("the stored bluesky_handle is not a handle such as yourname.bsky.social")
    return handle


def link_facets(text: str) -> list[dict[str, Any]]:
    """Clickable links: Bluesky marks them by UTF-8 byte offsets, not characters."""
    facets = []
    for match in _LINK.finditer(text):
        url = match.group(0).rstrip(".,;:!?)'")
        start = len(text[: match.start()].encode("utf-8"))
        facets.append({
            "index": {"byteStart": start, "byteEnd": start + len(url.encode("utf-8"))},
            "features": [{"$type": "app.bsky.richtext.facet#link", "uri": url}],
        })  # fmt: skip
    return facets


class PostAction:
    """The ACTION handler: calling it plans; ``apply`` publishes exactly that plan, once."""

    def __call__(self, **params: Any) -> PostPlan:
        return self.plan(**params)

    def plan(self, text: str = "") -> PostPlan:
        return plan_post(text)

    def apply(self, plan: PostPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        """Publish. Nothing is journalled: a post is not a file, and vesper cannot unsay it."""
        from vesper.capabilities.errors import CapabilityError
        from vesper.capabilities.tools import web

        _check_content(plan.text)  # the words confirmed are the words checked, again
        secrets = _vault().require(list(SECRETS))
        owned = client_factory is None
        client = client_factory() if client_factory is not None else web.open_client("*/*")
        try:
            session = web.post_json(
                client, f"{SERVICE}/xrpc/com.atproto.server.createSession",
                {"identifier": plan.handle,
                 "password": secrets["bluesky_app_password"].reveal()},
                resolve=resolve, what="sign-in",
            )  # fmt: skip
            did, token = session.get("did"), session.get("accessJwt")
            if not isinstance(did, str) or not isinstance(token, str):
                raise CapabilityError("Bluesky did not sign in; nothing was posted")
            record: dict[str, Any] = {
                "$type": "app.bsky.feed.post", "text": plan.text, "langs": ["en"],
                "createdAt": datetime.now(UTC).isoformat(timespec="milliseconds")
                .replace("+00:00", "Z"),
            }  # fmt: skip
            facets = link_facets(plan.text)
            if facets:
                record["facets"] = facets
            created = web.post_json(
                client, f"{SERVICE}/xrpc/com.atproto.repo.createRecord",
                {"repo": did, "collection": "app.bsky.feed.post", "record": record},
                headers={"Authorization": f"Bearer {token}"}, resolve=resolve, what="post",
            )  # fmt: skip
            uri, cid = created.get("uri"), created.get("cid")
            if not isinstance(uri, str) or not uri.startswith("at://"):
                raise CapabilityError("Bluesky did not say where the post is; check your profile")
            rkey = uri.rsplit("/", 1)[-1]
            confirmed, check = _read_back(client, did, rkey)
        finally:
            if owned:
                client.close()
        return {
            "planned": 1,
            "posted": [{
                "url": f"https://bsky.app/profile/{plan.handle}/post/{rkey}", "uri": uri,
                "cid": cid, "text": plan.text, "confirmed_text": confirmed, "check": check,
            }],
            "skipped": [],
        }  # fmt: skip


def _read_back(client: Any, did: str, rkey: str) -> tuple[str | None, str]:
    """What Bluesky now holds for the post; a failure here is reported, never raised: the post
    exists, and its address must reach the person."""
    import json

    from vesper.capabilities.tools import web

    url = (f"{SERVICE}/xrpc/com.atproto.repo.getRecord?repo={quote(did, safe=':')}"
           f"&collection=app.bsky.feed.post&rkey={quote(rkey, safe='')}")  # fmt: skip
    try:
        fetched = web.get(client, url, check_type=_json_only, resolve=resolve,
                          max_bytes=262_144, what="post")  # fmt: skip
        value = json.loads(fetched.body.decode("utf-8")).get("value") or {}
        text = value.get("text")
        return (text if isinstance(text, str) else None), "read back from Bluesky"
    except Exception as error:  # noqa: BLE001 - reported in the result; the post exists
        return None, f"could not read the post back: {type(error).__name__}: {error}"


def _json_only(content_type: str, url: str) -> None:
    from vesper.capabilities.errors import CapabilityError

    if content_type != "application/json":
        raise CapabilityError(f"Bluesky sent {content_type or 'no type'}, not JSON")


post_bluesky = PostAction()
