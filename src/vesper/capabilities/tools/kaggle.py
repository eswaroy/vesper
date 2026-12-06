"""Kaggle: the owner's training runs and their GPU quota (2026-10-16, feature 1 of the engineer
features: "train my notebook on a T4", "how's my run doing?", "tell me if the loss goes NaN").

**How vesper talks to Kaggle**: Kaggle's own API, as its official client ``kagglesdk`` calls it
(read from that package's source, 0.1.37): one JSON ``POST`` per call to
``https://api.kaggle.com/v1/kernels.KernelsApiService/<Method>``, through ``web.request_json``:
the address and every string of the body pass the egress gate at NORMAL first, the public-host
check runs, no redirect is ever followed, and the answer is capped. The ``kaggle`` package is
not used: it has its own HTTP stack (as ``huggingface_hub`` was not, for ``hf.download``).

**Sign-in**: two vault entries, ``kaggle_username`` and ``kaggle_key``. The key is either the
legacy key from ``kaggle.json`` (32 hex characters: sent as HTTP Basic with the username, as the
client does) or one of Kaggle's newer API tokens (anything else: sent as a Bearer token). It is
revealed only as that one header.

**What is read here**: a run's status (``GetKernelSessionStatus``), its log and the names of its
output files (``ListKernelSessionOutput``), and the weekly GPU quota
(``GetAcceleratorQuotaStatistics``). The log is read by rules (``core/trainlog.py``) and goes to
no model. The capabilities list output files and never download them. One command downloads one:
``vesper reader fetch`` (top-tier C3, the owner's word of 2026-12-06) takes the adapter whose size
and SHA-256 the run's own log stated, through ``web.download`` with no exception to the gate (its
address, on ``www.kaggleusercontent.com``, passes the gate as it is: checked 2026-12-06), and
places it only when it hashes to what the log said.

In process (``sandbox: false``), as ``web.search``: the key is read from the vault here.
"""

import base64
import contextlib
import re
import time
from datetime import datetime
from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import web

API = "https://api.kaggle.com/v1"
HOST = "api.kaggle.com"
WEB = "https://www.kaggle.com"
SERVICE = "kernels.KernelsApiService"
USER_NAME = "kaggle_username"
KEY_NAME = "kaggle_key"
_LEGACY_KEY = re.compile(r"[0-9a-f]{32}")
MAX_ANSWER_BYTES = 8 * 1_048_576  # a run's log can be long
LOW_GPU_HOURS = 0.5  # below this, a GPU run is refused before it starts

# Seams for the tests: a vault, an HTTP client and a resolver are injected, never the real ones.
vault_factory: Any = None
client_factory: Any = None
resolver: Any = None


def _vault() -> Any:
    if vault_factory is not None:
        return vault_factory()
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


class Session:
    """The owner's Kaggle sign-in, for one task: a few calls, then ``close``."""

    def __init__(self, vault: Any = None, *, client: Any = None, resolve: Any = None) -> None:
        from vesper.safety.secrets import MissingSecretsError

        try:
            stored = (vault or _vault()).require([USER_NAME, KEY_NAME])
        except MissingSecretsError:
            raise PreconditionError(
                "vesper is not signed in to Kaggle: copy your username and an API token (or the "
                "key in kaggle.json) from kaggle.com > Settings > API, then `vesper secrets set "
                f"{USER_NAME}` and `vesper secrets set {KEY_NAME}`"
            ) from None
        self.username = stored[USER_NAME].reveal().strip()
        self._key = stored[KEY_NAME]
        self._owned = client is None and client_factory is None
        self._client = client or (client_factory() if client_factory is not None
                                  else web.open_client("application/json"))  # fmt: skip
        self._resolve = resolve if resolve is not None else resolver

    def close(self) -> None:
        if self._owned:
            self._client.close()

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _authorization(self) -> str:
        key = self._key.reveal().strip()
        if _LEGACY_KEY.fullmatch(key):
            pair = f"{self.username}:{key}".encode()
            return "Basic " + base64.b64encode(pair).decode("ascii")
        return f"Bearer {key}"

    def call(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        """One call to Kaggle's kernels service. A refusal is said in words, never Kaggle's
        own prose (it can echo what was sent)."""
        try:
            return web.request_json(
                self._client, "POST", f"{API}/{SERVICE}/{method}", body=body,
                headers={"Authorization": self._authorization()}, resolve=self._resolve,
                max_bytes=MAX_ANSWER_BYTES, what="Kaggle API",
            )  # fmt: skip
        except web.ServiceRefused as error:
            if error.status in (401, 403):
                raise PreconditionError(
                    f"Kaggle refused the sign-in ({error.status}): check `{USER_NAME}` and "
                    f"`{KEY_NAME}` (vesper secrets set {KEY_NAME})"
                ) from None
            if error.status == 404:
                raise PreconditionError("Kaggle knows no such notebook for this account") from None
            if error.status == 429:
                raise PreconditionError("Kaggle asked vesper to slow down; try later") from None
            raise


def session(client: Any = None, resolve: Any = None) -> Session:
    return Session(client=client, resolve=resolve)


# ------------------------------------------------------------------ reading answers
def seconds(duration: Any) -> float | None:
    """Kaggle's durations ("4521.5s", protobuf's form) in seconds; None when absent."""
    if duration is None or duration == "":
        return None
    text = str(duration).strip()
    if text.endswith("s"):
        text = text[:-1]
    try:
        return float(text)
    except ValueError:
        return None


def _when(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None


def gpu_quota(session: Session) -> dict[str, Any]:
    """This week's GPU time: used, allowed, left (hours), and when it refreshes."""
    answer = session.call("GetAcceleratorQuotaStatistics", {})
    gpu = answer.get("gpuQuota") or {}
    used = seconds(gpu.get("timeUsed")) or 0.0
    allowed = seconds(gpu.get("totalTimeAllowed"))
    refresh = _when(answer.get("quotaRefreshTime"))
    left = None if allowed is None else max(0.0, allowed - used)
    return {"used_hours": round(used / 3600, 2),
            "allowed_hours": round(allowed / 3600, 2) if allowed is not None else None,
            "left_hours": round(left / 3600, 2) if left is not None else None,
            "refreshes": refresh.strftime("%a %d %b %H:%M") if refresh else ""}  # fmt: skip


def run_status(session: Session, owner: str, slug: str) -> tuple[str, str]:
    """(status in Kaggle's words, lower-cased: queued, running, complete, error, ...; the
    failure message when it failed)."""
    answer = session.call("GetKernelSessionStatus", {"userName": owner, "kernelSlug": slug})
    status = str(answer.get("status") or "").lower()
    return status, str(answer.get("failureMessage") or "")


def run_output(session: Session, owner: str, slug: str) -> tuple[list[str], str]:
    """(the run's output file names, its log). The files are listed, never downloaded."""
    answer = session.call("ListKernelSessionOutput",
                          {"userName": owner, "kernelSlug": slug, "pageSize": 50})  # fmt: skip
    files = [str(f.get("fileName")) for f in answer.get("files") or []
             if isinstance(f, dict) and f.get("fileName")]  # fmt: skip
    return files, str(answer.get("log") or "")


def output_address(session: Session, owner: str, slug: str, name: str) -> str | None:
    """Where one named output file of the run is served (every page read), or None. Only
    ``vesper reader fetch`` asks, for the one file whose hash the run's own log stated."""
    token = None
    for _ in range(100):
        body: dict[str, Any] = {"userName": owner, "kernelSlug": slug, "pageSize": 100}
        if token:
            body["pageToken"] = token
        answer = session.call("ListKernelSessionOutput", body)
        for found in answer.get("files") or []:
            if isinstance(found, dict) and found.get("fileName") == name and found.get("url"):
                return str(found["url"])
        token = answer.get("nextPageToken")
        if not token:
            return None
    return None


def page(owner: str, slug: str) -> str:
    return f"{WEB}/code/{owner}/{slug}"


def duration_said(value: float) -> str:
    minutes = round(value / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60} min" if minutes % 60 else f"{minutes // 60} h"


# ------------------------------------------------------------------ the capabilities
def quota_egress(**_: object) -> list[tuple[str, str]]:
    return [("a request for your weekly GPU and TPU quota (your Kaggle sign-in)", HOST)]


def status_egress(**_: object) -> list[tuple[str, str]]:
    return [("your Kaggle username and the run's name, to read its status and log", HOST)]


def quota(asked: str = "", client: Any = None, resolve: Any = None) -> dict[str, Any]:
    """``kaggle.quota``: this week's Kaggle GPU time."""
    with session(client, resolve) as kaggle:
        found = gpu_quota(kaggle)
    if found["allowed_hours"] is None:
        said = f"You have used {found['used_hours']} GPU hours on Kaggle this week."
    else:
        said = (f"You have {found['left_hours']} of {found['allowed_hours']} GPU hours left on "
                f"Kaggle this week")  # fmt: skip
        said += f"; it refreshes {found['refreshes']}." if found["refreshes"] else "."
    return {**found, "said": said}


def status(asked: str = "", run: str = "", now: float | None = None, client: Any = None,
           resolve: Any = None) -> dict[str, Any]:  # fmt: skip
    """``kaggle.status``: one run vesper started (the latest, or the one the words name): its
    state, how long it has run, and what its log says about the loss."""
    from vesper.core import trainlog
    from vesper.memory import kaggleruns

    now = now or time.time()
    store = kaggleruns.open_if_any(key=kaggleruns.store_key())
    if store is None:
        raise PreconditionError("vesper has not started a Kaggle run yet: say \"train "
                                "<notebook>.ipynb on kaggle\" to start one")  # fmt: skip
    with store:
        if run:
            matches = store.find(run)
            if not matches:
                raise PreconditionError(f"vesper started no Kaggle run called {run!r}")
            chosen = matches[0]
        else:
            chosen = store.latest()
        if chosen is None:
            raise PreconditionError("vesper has not started a Kaggle run yet")
        with session(client, resolve) as kaggle:
            state, failure = run_status(kaggle, chosen.owner, chosen.slug)
            files, log = ([], "")
            # A run still queued has no output yet: its status is what there is.
            with contextlib.suppress(CapabilityError, PreconditionError):
                files, log = run_output(kaggle, chosen.owner, chosen.slug)
        store.record_status(chosen.id, state, failure=failure, now=now)
        chosen = store.get(chosen.id) or chosen
    reading = trainlog.read(log) if log else trainlog.Reading()
    words = {"queued": "is queued", "running": "is running", "complete": "finished",
             "error": "failed", "cancel_requested": "is being cancelled",
             "cancel_acknowledged": "was cancelled", "new_script": "is starting"}  # fmt: skip
    said = f"Your Kaggle run {chosen.title} {words.get(state, 'is ' + (state or 'starting'))}"
    took = duration_said(chosen.elapsed(now))
    said += f" ({took} so far)." if chosen.active else f" after {took}."
    if state == "error" and failure:
        said += f" Kaggle says: {failure.splitlines()[0][:200]}"
    metrics = reading.summary() if log else "Its log is not available yet."
    return {"run": chosen.title, "ref": chosen.ref, "status": state or "started",
            "url": chosen.url, "hours": round(chosen.elapsed(now) / 3600, 2),
            "metrics": metrics, "reading": reading.as_dict(), "outputs": files,
            "said": f"{said} {metrics}".strip()}  # fmt: skip
