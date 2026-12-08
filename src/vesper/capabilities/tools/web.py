"""Web pages: ``web.fetch_clean`` — one page, as the text a person would read.

Fetches one ``http``/``https`` address with httpx and keeps the main text with
trafilatura (navigation, adverts, footers and scripts dropped), as Markdown in the run
folder. Plain-text pages are kept as they are. A PDF is refused with the capability
that reads one: this tool fetches pages, not papers.

What leaves the machine is the address itself, so the address passes the egress gate
here as well as in the orchestrator (``max_sensitivity: NORMAL``): an address carrying
an email or a key is refused before any connection is made. Only public addresses are
fetched — every hop of a redirect is resolved and checked, so neither the request nor a
redirect can reach this machine, the local network or a cloud metadata address. Pages
from a private network are more likely private than public ones, and their text would
land in traces that may later reach a hosted model.

Bounded on purpose: at most ``MAX_BYTES`` read, ``MAX_REDIRECTS`` hops, a timeout on
every step. No cookies are kept and none are sent.
"""

import ipaddress
import logging
import re
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vesper.capabilities.errors import CapabilityError, PreconditionError

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
_TIMEOUT_S = 20.0
_HTML = ("text/html", "application/xhtml+xml")
_TEXT = ("text/plain", "text/markdown")
_SLUG = re.compile(r"[^A-Za-z0-9]+")
# Some sites (Wikipedia among them) refuse any program whose User-Agent carries no contact
# address. vesper sends none: it would identify the owner to every site they fetch.
_REFUSED = (
    "; the site refused the request, as some do for programs that give no contact address "
    "(vesper gives none, so that fetching a page does not identify you)"
)


def fetch_clean(url: str, client=None, resolve=None) -> dict:
    """Fetch ``url`` and write its main text to ``<slug>.md`` in the run folder.

    ``client`` (an ``httpx.Client``) and ``resolve`` (host → addresses) exist for tests;
    the executor never passes them.
    """
    owned = client is None
    client = client or open_client("text/html, text/plain;q=0.9, */*;q=0.1")
    try:
        fetched = get(client, url, resolve=resolve, check_type=_check_type)
    finally:
        if owned:
            client.close()
    final_url, content_type, body = fetched.url, fetched.content_type, fetched.body

    title, text = _clean(body, content_type, final_url)
    body_text = text.strip()
    first, _, rest = body_text.partition("\n")
    if title and first.lstrip("# ").strip().casefold() == title.casefold():
        body_text = rest.strip()  # the page's own heading repeats the title
    if not body_text:
        raise PreconditionError(
            f"{_host(final_url)} returned a page with no main text to keep (it may be built "
            "by scripts in the browser, which this tool does not run)"
        )
    document = f"# {title}\n\n{body_text}\n" if title else f"{body_text}\n"
    output = Path(f"{_slug(title or _host(final_url))}.md")
    try:
        output.write_text(document, encoding="utf-8")
    except OSError as error:
        raise CapabilityError(f"could not write the page text: {error}") from None

    return {
        "artifact": output.name,
        "title": title,
        "url": url,
        "final_url": final_url,
        "content_type": content_type,
        "characters": len(document),
        "words": len(document.split()),
    }


def fetch_egress(url: str, **_: object) -> list[tuple[str, str]]:
    """What ``fetch_clean`` sends, and where, for the gate to show: the whole address."""
    return [(f"the address {url} (and any address it redirects to)", _host(url))]


# ------------------------------------------------------------------ before connecting
def _check_egress(url: str, *, redirected: bool = False, ceiling: Any = None) -> None:
    """The whole address leaves the machine: it must pass the NORMAL ceiling.

    Host, path and query string, as written and decoded (``EgressGate.check_address``).
    Called for every hop: a redirect's address is sent too, to whichever host it names.
    ``ceiling`` is NORMAL unless a caller names another: only the owner's own Google account
    takes HIGH (the owner's answer, 2026-10-09; documents/google-integration-decision.md).
    """
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import (
        EgressBlockedError,
        EgressGate,
        Sensitivity,
        address_refusal,
    )

    try:
        EgressGate(Redactor()).check_address(
            url, destination=_host(url), ceiling=ceiling or Sensitivity.NORMAL
        )
    except EgressBlockedError as error:
        which = f"the redirect to {_host(url)}" if redirected else "the address"
        raise PreconditionError(address_refusal(error.result, which)) from None


def _check_egress_signed(url: str) -> None:
    """The egress gate on a redirect a server issued with a signed address, minus exactly one
    rule: a credential-named query parameter (``?Signature=``) is the server's own token, not
    anything of the person's. Every other finding still refuses the hop. Used only where the
    owner allowed it (2026-09-27: Hugging Face's CDN, for ``hf.download``)."""
    from vesper.safety import canaries
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import (
        URL_PARAMETER,
        EgressBlockedError,
        EgressGate,
        Sensitivity,
        _result,
        address_refusal,
        exceeds,
    )

    canaries.watch(url, path="address", destination=_host(url))
    gate = EgressGate(Redactor())
    found = gate.classify_address(url)
    kept = _result([f for f in found.findings if not f.kind.startswith(URL_PARAMETER)])
    if exceeds(kept.level, Sensitivity.NORMAL):
        error = EgressBlockedError(kept, _host(url), Sensitivity.NORMAL)
        raise PreconditionError(address_refusal(error.result, f"the redirect to {_host(url)}"))


def _host_in(host: str, allowed: tuple[str, ...]) -> bool:
    """``host`` is one of ``allowed``: an exact name, or under a ``.suffix`` (never a lookalike)."""
    host = host.lower()
    return any(host.endswith(name) if name.startswith(".") else host == name for name in allowed)


def signed_text(
    client,
    url: str,
    *,
    headers: dict,
    signed_hosts: tuple[str, ...],
    resolve=None,
    max_bytes: int = 4 * 1024 * 1024,
    what: str = "log",
) -> str:
    """A text that an API hands out as a redirect to a signed storage address (GitHub's Actions
    logs, 2026-11-27; the owner's answer to question 6 of documents/github-expert.md).

    The written exception, and only this: ``url`` is asked with ``headers`` (the API's token) and
    **must** answer with a redirect; the address it names must be on ``signed_hosts`` and passes
    the egress gate minus exactly the signature rule (``_check_egress_signed``) and the
    public-host check; it is then fetched **with no headers at all** (a signed address needs no
    token, so the token never reaches that host), no further redirect followed, capped."""
    import httpx

    check_outgoing(url, resolve)
    try:
        first = client.request("GET", url, headers=headers, follow_redirects=False)
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not reach {_host(url)}: {type(error).__name__}") from None
    if first.status_code >= 400:
        raise _refusal(_host(url), first.status_code, {})
    location = first.headers.get("location", "")
    if not first.is_redirect or not location.startswith("https://"):
        raise CapabilityError(f"{_host(url)} did not hand out the {what} as expected")
    if not _host_in(_host(location), signed_hosts):
        raise PreconditionError(f"the {what} is kept at {_host(location)}, which vesper does not "
                                "fetch from")  # fmt: skip
    _check_egress_signed(location)
    _check_address(location, resolve or _addresses)
    try:
        with client.stream("GET", location, headers={}, follow_redirects=False) as response:
            if response.status_code >= 400 or response.is_redirect:
                raise CapabilityError(f"{_host(location)} answered {response.status_code}")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    break  # the end of a long log is cut; the caller says so
    except httpx.HTTPError as error:
        where = _host(location)
        raise CapabilityError(f"could not reach {where}: {type(error).__name__}") from None
    return bytes(body[:max_bytes]).decode("utf-8", "replace")


def check_outgoing(url: str, resolve=None, *, ceiling: Any = None) -> None:
    """The two checks every fetch makes before connecting, for a program with its own network
    stack (``git`` in ``gh.clone``): the whole address through the egress gate at NORMAL, and a
    public host only. The caller must also stop that program following redirects."""
    _check_egress(url, ceiling=ceiling)
    _check_address(url, resolve or _addresses)


def _check_address(url: str, resolve) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise PreconditionError(f"only http and https addresses are fetched, not {parts.scheme!r}")
    if not parts.hostname:
        raise PreconditionError(f"{url} names no host")
    if parts.username or parts.password:
        raise PreconditionError("the address carries a user name or password; it is not fetched")
    try:
        addresses = resolve(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except OSError:
        raise PreconditionError(f"{parts.hostname} could not be found") from None
    private = [a for a in addresses if not ipaddress.ip_address(a).is_global]
    if not addresses or private:
        raise PreconditionError(
            f"{parts.hostname} is not a public address (it resolves to this machine, the "
            "local network or a reserved range); only public pages are fetched"
        )


def _addresses(host: str, port: int) -> list[str]:
    return sorted({info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})


# ------------------------------------------------------------------ fetching
class TooLarge(PreconditionError):
    """The answer was larger than the caller's cap (a caller may then ask for less)."""


@dataclass(frozen=True, slots=True)
class Fetched:
    url: str  # after redirects
    content_type: str
    body: bytes


def open_client(accept: str, *, contact: str | None = None, timeout_s: float | None = None):
    """An ``httpx.Client`` for :func:`get`: redirects are followed by hand, no cookies kept.

    ``contact`` is added to the User-Agent for the one kind of site that refuses a program
    without one (Wikimedia's: Wikipedia, Wiktionary, Wikidata; ``tools/reference.py``, decided
    2026-10-24 in documents/trusted-sources.md). Every other fetch still names no contact.
    ``timeout_s`` shortens the wait for a caller on the request path (an answer's sources)."""
    import httpx

    agent = _user_agent() if contact is None else _user_agent()[:-1] + f"; {contact})"
    limit = _TIMEOUT_S if timeout_s is None else timeout_s
    return httpx.Client(
        headers={"User-Agent": agent, "Accept": accept},
        timeout=httpx.Timeout(limit, connect=min(10.0, limit)),
        follow_redirects=False,
    )


def get(
    client, url: str, *, check_type, resolve=None, max_bytes: int = MAX_BYTES, what: str = "page"
) -> Fetched:
    """The one guarded way a capability fetches from the web (``paper.fetch`` uses it too).

    Every hop's whole address passes the egress gate and must be a public address before
    it is requested; ``check_type(content_type, url)`` refuses what the caller cannot
    read before the body is downloaded; at most ``max_bytes`` are read.
    """
    import httpx

    try:
        return _download(client, url, resolve or _addresses, check_type, max_bytes, what)
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not fetch {_host(url)}: {type(error).__name__}") from None


def _download(client, url: str, resolve, check_type, max_bytes: int, what: str) -> Fetched:
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        _check_egress(current, redirected=hop > 0)
        _check_address(current, resolve)
        with client.stream("GET", current) as response:
            if response.is_redirect and response.next_request is not None:
                current = str(response.next_request.url)
                continue
            if response.status_code >= 400:
                why = _REFUSED if response.status_code == 403 else ""
                raise CapabilityError(
                    f"{_host(current)} answered {response.status_code} "
                    f"{response.reason_phrase}{why}"
                )
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            check_type(content_type, current)
            too_large = TooLarge(
                f"the {what} at {_host(current)} is larger than {max_bytes // (1024 * 1024)} MB"
            )
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise too_large
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise too_large
            return Fetched(str(response.url), content_type, bytes(body))
    raise CapabilityError(f"{_host(url)} redirected more than {MAX_REDIRECTS} times")


def post_json(
    client,
    url: str,
    body: dict,
    *,
    headers: dict | None = None,
    resolve=None,
    max_bytes: int = 1_048_576,
    what: str = "service",
) -> dict:
    """The guarded way to send (Phase 4: ``social.post_bluesky``): the address through the
    egress gate and the public-host check, **no redirect ever followed** (a send is never
    re-sent somewhere else), a JSON answer read up to ``max_bytes``.

    The body is not run through the gate here, because it may carry the caller's own
    credentials for that service: the caller checks the content it sends before calling.
    """
    import json

    import httpx

    check_outgoing(url, resolve)
    _watch_body(body, url, "web.post_json")
    try:
        response = client.post(url, json=body, headers=headers or {})
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not reach {_host(url)}: {type(error).__name__}") from None
    if response.is_redirect:
        raise CapabilityError(f"{_host(url)} redirected the request; it was not sent again")
    if len(response.content) > max_bytes:
        raise CapabilityError(f"{_host(url)} answered with more than {max_bytes} bytes")
    try:
        answer = json.loads(response.content.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        answer = {}
    if response.status_code >= 400:
        detail = answer.get("message") or answer.get("error") if isinstance(answer, dict) else ""
        raise CapabilityError(
            f"{_host(url)} answered {response.status_code} {response.reason_phrase}"
            + (f": {str(detail)[:200]}" if detail else "")
        )
    if not isinstance(answer, dict):
        raise CapabilityError(f"the {what} at {_host(url)} sent an unexpected answer")
    return answer


class ServiceRefused(CapabilityError):
    """A service answered 4xx or 5xx. ``status`` and a short ``code`` (``invalid_grant``,
    ``NOT_FOUND``) let the caller tell an expired sign-in from a gone resource; the service's
    own prose is never kept, since it can echo what was sent."""

    def __init__(self, host: str, status: int, code: str = "", reason: str = "",
                 detail: str = "", retry_after: int = 0) -> None:  # fmt: skip
        self.status, self.code, self.reason = status, code, reason
        self.retry_after = retry_after  # seconds, when the service named them (Telegram's 429)
        # GitHub's own message ("A pull request already exists for ..."), kept in memory only for
        # the caller to turn into words; never in str(), so never in a trace's error column.
        self.detail = detail
        super().__init__(f"{host} answered {status}" + (f": {code}" if code else ""))


_CODE = re.compile(r"[A-Za-z_]{1,40}")


def _refusal(host: str, status: int, answer: Any) -> ServiceRefused:
    error = answer.get("error") if isinstance(answer, dict) else None
    reason = ""
    if isinstance(error, dict):  # Google's APIs: {"error": {"code": 404, "status": "NOT_FOUND"}}
        # Google's machine reason, when it gives one (2026-10-17): a 403 for a scope the sign-in
        # lacks (ACCESS_TOKEN_SCOPE_INSUFFICIENT) reads apart from an API not switched on in the
        # owner's project (SERVICE_DISABLED). A short code, never the service's prose.
        details = [d for d in error.get("details") or [] if isinstance(d, dict)]
        listed = [e for e in error.get("errors") or [] if isinstance(e, dict)]
        found = next((str(d.get("reason")) for d in details if d.get("reason")), "") or next(
            (str(e.get("reason")) for e in listed if e.get("reason")), ""
        )
        reason = found if _CODE.fullmatch(found or "-") else ""
        error = error.get("status")
    code = str(error) if isinstance(error, str) and _CODE.fullmatch(error) else ""
    detail = ""
    if isinstance(answer, dict) and isinstance(answer.get("message"), str):  # GitHub's form
        parts = [str(answer["message"])]
        for item in answer.get("errors") or []:
            if isinstance(item, dict):
                parts += [str(item[k]) for k in ("message", "code", "field") if item.get(k)]
            elif isinstance(item, str):
                parts.append(item)
        detail = " ".join(parts)[:400]
    told = answer.get("parameters") if isinstance(answer, dict) else None
    wait = told.get("retry_after") if isinstance(told, dict) else None
    return ServiceRefused(host, status, code, reason, detail, wait if isinstance(wait, int) else 0)


def _answer(response: Any, url: str, max_bytes: int, what: str, shape: type = dict) -> Any:
    """The JSON answer, which must be a ``shape`` (an object unless the caller expects a list:
    GitHub's listings, 2026-10-17); empty is ``{}``."""
    import json

    if response.is_redirect:
        raise CapabilityError(f"{_host(url)} redirected the request; it was not sent again")
    if len(response.content) > max_bytes:
        raise CapabilityError(f"{_host(url)} answered with more than {max_bytes} bytes")
    try:
        answer = json.loads(response.content.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        answer = {}
    if response.status_code >= 400:
        raise _refusal(_host(url), response.status_code, answer if isinstance(answer, dict) else {})
    if shape is list and answer == {} and not response.content.strip():
        answer = []
    if not isinstance(answer, shape):
        raise CapabilityError(f"the {what} at {_host(url)} sent an unexpected answer")
    return answer


def post_nothing(client, url: str, *, headers: dict, resolve=None) -> int:
    """A POST with no body, for a phone's notification (``core/webpush.py``, W13): a public host,
    no redirect followed, and the status back. The written exception to the egress gate's reading
    of the address: a push address is an opaque id Google issued, the kind of string the gate
    rightly suspects, and nothing of the person's is in it or sent with it."""
    from vesper.safety import canaries

    canaries.watch(url, path="web.post_nothing", destination=_host(url))
    _check_address(url, resolve or _addresses)
    response = client.post(url, content=b"", headers=headers, follow_redirects=False)
    return response.status_code


def post_form(
    client, url: str, form: dict, *, resolve=None, max_bytes: int = 65_536, what: str = "service"
) -> dict:
    """A form POST to a sign-in service's token endpoint (Google's, 2026-10-09): the address
    through the egress gate and the public-host check, **no redirect followed**, a capped JSON
    answer. Like ``post_json``, the body is not gated: it carries the client's own secret and the
    service's tokens, never anything of the person's."""
    import httpx

    check_outgoing(url, resolve)
    _watch_body(form, url, "web.post_form")
    try:
        response = client.post(url, data=form)
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not reach {_host(url)}: {type(error).__name__}") from None
    return _answer(response, url, max_bytes, what)


METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


def request_json(
    client,
    method: str,
    url: str,
    *,
    body: dict | None = None,
    headers: dict | None = None,
    resolve=None,
    ceiling: Any = None,
    max_bytes: int = 2_097_152,
    what: str = "service",
    shape: type = dict,
    path_secret: Any = None,
) -> Any:
    """One call to a JSON API (Google Calendar and Gmail, 2026-10-09): GET, POST, PUT, PATCH or
    DELETE. ``shape`` is what the answer must be: an object, or a list (GitHub's listings).

    The address passes the egress gate at ``ceiling`` (NORMAL unless named) and the public-host
    check; **every string in the body passes the gate at the same ceiling** (the body is what the
    person's words become); the headers go to this one host only, because **no redirect is ever
    followed**; the answer is capped, and empty is ``{}`` (a DELETE answers nothing).

    ``path_secret`` is the one written exception to "a secret goes only in a header" (decision
    TG4, documents/telegram-channel-plan.md): Telegram takes a bot's token nowhere but in the
    path. Every check, error and log sees ``url`` with its ``{secret}`` placeholder; the
    ``SecretValue`` is put in at the send itself, for ``PATH_SECRET_HOSTS`` over https only.
    """
    import httpx

    method = method.upper()
    if method not in METHODS:
        raise ValueError(f"{method} is not a method vesper sends")
    target = url if path_secret is None else _with_path_secret(url, path_secret)
    check_outgoing(url, resolve, ceiling=ceiling)
    if body is not None:
        _watch_body(body, url, "web.request_json")
        _check_body(body, _host(url), ceiling)
    try:
        response = client.request(
            method, target, json=body, headers=headers or {}, follow_redirects=False
        )
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not reach {_host(url)}: {type(error).__name__}") from None
    return _answer(response, url, max_bytes, what, shape)


PATH_SECRET_HOSTS = ("api.telegram.org",)
_PLACEHOLDER = "{secret}"
_PATH_SECRET = re.compile(r"[A-Za-z0-9_:-]+")  # nothing that could end or leave its path segment


def _with_path_secret(url: str, secret: Any) -> str:
    """``url`` with its placeholder filled, or a refusal before anything is sent."""
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.netloc not in PATH_SECRET_HOSTS
        or url.count(_PLACEHOLDER) != 1
        or _PLACEHOLDER not in parts.path
    ):
        raise ValueError(f"a path secret goes once, in an https path of {PATH_SECRET_HOSTS[0]}")
    value = secret.reveal().strip()
    if not _PATH_SECRET.fullmatch(value):
        raise PreconditionError(f"the stored token for {parts.netloc} is not one; store it again")
    logging.getLogger("httpx").addFilter(_no_path_secret)  # adding it twice changes nothing
    return url.replace(_PLACEHOLDER, value)


def _no_path_secret(record: logging.LogRecord) -> bool:
    """httpx logs every address it asks at INFO: the ones that hold a secret are never logged."""
    message = record.getMessage()
    return not any(f"//{host}/" in message for host in PATH_SECRET_HOSTS)


def request_bytes(
    client,
    url: str,
    *,
    headers: dict | None = None,
    resolve=None,
    ceiling: Any = None,
    max_bytes: int = MAX_BYTES,
    what: str = "file",
    path_secret: Any = None,
) -> Fetched:
    """One GET of a file from an API that needs a credential header (Google Drive, 2026-10-17),
    or Telegram's token in the path (``path_secret``, as in ``request_json``: T4).

    The address passes the egress gate at ``ceiling`` and the public-host check; the headers go
    to this one host only, because **no redirect is ever followed**; the answer is streamed and
    capped (``TooLarge``). A refusal is a ``ServiceRefused`` with its status and code.
    """
    import json

    import httpx

    target = url if path_secret is None else _with_path_secret(url, path_secret)
    check_outgoing(url, resolve, ceiling=ceiling)
    try:
        with client.stream("GET", target, headers=headers or {}) as response:
            if response.is_redirect:
                raise CapabilityError(f"{_host(url)} redirected the request; it was not followed")
            if response.status_code >= 400:
                text = response.read()[:65_536]
                try:
                    answer = json.loads(text.decode("utf-8") or "{}")
                except (UnicodeDecodeError, ValueError):
                    answer = {}
                raise _refusal(_host(url), response.status_code,
                               answer if isinstance(answer, dict) else {})  # fmt: skip
            too_large = TooLarge(
                f"the {what} at {_host(url)} is larger than {max_bytes // (1024 * 1024)} MB"
            )
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise too_large
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise too_large
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            where = str(response.url) if path_secret is None else url
            return Fetched(where, content_type, bytes(body))
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not reach {_host(url)}: {type(error).__name__}") from None


def check_file(name: str, data: bytes, host: str) -> Any:
    """What ``send_file`` would refuse, read before anyone is asked: the file's words
    (``core/filetext.Read``), or a refusal naming the kind of thing in it, never the thing."""
    from vesper.core import filetext

    found = filetext.read(name, data)
    _check_body([name, found.text], host, None)
    return found


def send_file(
    client, url: str, name: str, data: bytes, *, fields: dict | None = None, resolve=None,
    max_bytes: int = 1_048_576, what: str = "service", path_secret: Any = None,
    part: str = "document", words: str | None = None,
) -> dict:  # fmt: skip
    """One file as a multipart POST (Telegram's ``sendDocument``, T5). The address, the fields, the
    file's name and **every word read out of its bytes here** pass the egress gate at NORMAL and
    S2's canaries; a file whose words cannot be read does not go. **No redirect is followed.**
    ``path_secret`` as in ``request_json``. ``words`` are given only for sound vesper made from
    exactly them: they are checked in the file's place."""
    import httpx

    from vesper.core import filetext

    target = url if path_secret is None else _with_path_secret(url, path_secret)
    check_outgoing(url, resolve)
    body = [fields or {}, name, filetext.read(name, data).text if words is None else words]
    _watch_body(body, url, "web.send_file")
    _check_body(body, _host(url), None)
    try:
        response = client.post(target, data=fields or {}, files={part: (name, data)},
                               follow_redirects=False)  # fmt: skip
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not reach {_host(url)}: {type(error).__name__}") from None
    return _answer(response, url, max_bytes, what)


def _watch_body(body: Any, url: str, path: str) -> None:
    """S2: a planted canary anywhere in what is sent (base64 and MIME unwrapped) stops it."""
    from vesper.safety import canaries

    canaries.watch_body(body, path=path, destination=_host(url))


def _check_body(body: Any, host: str, ceiling: Any) -> None:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

    strings: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            strings.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list | tuple):
            for item in value:
                walk(item)

    walk(body)
    try:
        EgressGate(Redactor()).check(
            "\n".join(strings), destination=host, ceiling=ceiling or Sensitivity.NORMAL
        )
    except EgressBlockedError as error:
        kinds = ", ".join(error.result.kinds) or "private details"
        raise PreconditionError(f"not sent to {host}: it holds {kinds}") from None


@dataclass(frozen=True, slots=True)
class Downloaded:
    url: str  # after redirects
    path: Path
    size: int
    sha256: str
    git_sha1: str  # the git blob id: how a repository names a file it does not store by LFS


def download(
    client,
    url: str,
    destination: Path,
    *,
    max_bytes: int,
    resolve=None,
    on_bytes=None,
    should_stop=None,
    what: str = "file",
    signed_redirects: tuple[tuple[str, ...], tuple[str, ...]] | None = None,
) -> Downloaded:
    """A large file to disk, on the same guarded path as :func:`get` (Phase 4 downloads).

    Every hop passes the egress gate and must be a public address; the body is streamed to
    ``destination`` (created new, never overwriting) and hashed as it arrives, never held in
    memory; at most ``max_bytes`` are written, and a partial file is removed. ``on_bytes(n)``
    reports progress; ``should_stop()`` True stops it. A redirect to a content host (a CDN) is
    one more checked hop.

    ``signed_redirects = (issuers, cdn_hosts)``: a redirect *issued by* one of ``issuers`` *to*
    one of ``cdn_hosts`` may carry the server's own signature parameter (every other rule of
    the gate still applies to it). Only Hugging Face downloads pass it (``hf.download``, the
    voice setup's pinned model, ``core/speech.setup_models``, the chosen speaking voice's pinned
    files, ``core/voices.fetch``, and the speaker model, ``core/speaker_id.fetch_model``), on the
    owner's decision of 2026-09-27; nowhere else is a credential-named parameter ever sent.
    """
    import hashlib

    import httpx

    resolve = resolve or _addresses
    current = url
    issuer = ""  # the host that answered the previous hop with a redirect
    try:
        for hop in range(MAX_REDIRECTS + 1):
            signed = (
                hop > 0
                and signed_redirects is not None
                and _host_in(issuer, signed_redirects[0])
                and _host_in(_host(current), signed_redirects[1])
            )
            if signed:
                _check_egress_signed(current)
            else:
                _check_egress(current, redirected=hop > 0)
            _check_address(current, resolve)
            with client.stream("GET", current) as response:
                if response.is_redirect and response.next_request is not None:
                    issuer = _host(current)
                    current = str(response.next_request.url)
                    continue
                if response.status_code >= 400:
                    raise CapabilityError(
                        f"{_host(current)} answered {response.status_code} {response.reason_phrase}"
                    )
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > max_bytes:
                    raise PreconditionError(
                        f"the {what} is larger than the {max_bytes:,} bytes allowed"
                    )
                sha256 = hashlib.sha256()
                size = 0
                chunks = bytearray()
                # Opened before the cleanup is armed: a name that is taken raises here, and the
                # file already there is never touched (never an overwrite, never a removal).
                handle = destination.open("xb")
                try:
                    with handle:
                        for chunk in response.iter_bytes():
                            size += len(chunk)
                            if size > max_bytes:
                                raise PreconditionError(
                                    f"the {what} grew past the {max_bytes:,} bytes allowed"
                                )
                            if should_stop is not None and should_stop():
                                raise CapabilityError("stopped on request")
                            handle.write(chunk)
                            sha256.update(chunk)
                            if size <= _GIT_HASH_LIMIT:  # small files are named by blob id
                                chunks.extend(chunk)
                            else:
                                chunks.clear()
                            if on_bytes is not None:
                                on_bytes(len(chunk))
                except BaseException:
                    destination.unlink(missing_ok=True)  # the partial file this call created
                    raise
                blob = hashlib.sha1(f"blob {size}\0".encode() + bytes(chunks)).hexdigest()  # noqa: S324 - git's own blob id, not security
                return Downloaded(
                    str(response.url), destination, size, sha256.hexdigest(),
                    blob if size <= _GIT_HASH_LIMIT else "",
                )  # fmt: skip
    except httpx.HTTPError as error:
        raise CapabilityError(f"could not fetch {_host(current)}: {type(error).__name__}") from None
    raise CapabilityError(f"{_host(url)} redirected more than {MAX_REDIRECTS} times")


_GIT_HASH_LIMIT = 10 * 1024 * 1024  # small files a repository stores in git, named by blob id


def _check_type(content_type: str, url: str) -> None:
    if content_type in _HTML or content_type in _TEXT:
        return
    if content_type == "application/pdf":
        raise PreconditionError(
            f"{_host(url)} sent a PDF; paper.fetch reads papers and pdf.extract_text reads a "
            "PDF on disk"
        )
    shown = content_type or "no stated type"
    raise PreconditionError(f"{_host(url)} sent {shown}, not a web page")


# ------------------------------------------------------------------ cleaning
def _clean(body: bytes, content_type: str, url: str) -> tuple[str, str]:
    if content_type in _TEXT:
        return "", body.decode("utf-8", "replace")

    import trafilatura
    from trafilatura.utils import load_html

    tree = load_html(body)  # detects the page's own encoding
    if tree is None:
        raise PreconditionError(f"{_host(url)} sent a page that is not readable HTML")
    title = _title(tree)
    text = trafilatura.extract(
        tree,
        url=url,
        output_format="markdown",
        include_comments=False,
        include_tables=True,
        include_links=False,
        include_images=False,
    )
    return title, text or ""


def _title(tree) -> str:
    """The page's own title: ``og:title``, else ``<title>``, else the first heading.

    Read directly rather than through trafilatura's metadata pass, which also hunts for
    dates and authors: 5.8 s of a 7.7 s clean on a 267 KB documentation page.
    """
    candidates = [
        *tree.xpath("//meta[@property='og:title']/@content"),
        *(element.text_content() for element in tree.xpath("//title")),
        *(element.text_content() for element in tree.xpath("//h1")),
    ]
    for candidate in candidates:
        title = " ".join(str(candidate).split())
        if title:
            return title[:200]
    return ""


def _slug(name: str) -> str:
    return _SLUG.sub("-", name).strip("-").lower()[:60].strip("-") or "page"


def _host(url: str) -> str:
    return urlsplit(url).hostname or url


def _user_agent() -> str:
    from vesper import __version__

    return f"vesper/{__version__} (personal page fetcher)"
