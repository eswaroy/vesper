"""Downloads: ``hf.download`` — a public Hugging Face model's safe files, hash-checked (Phase 4).

The owner's wish list placed downloads in Phase 4 as jobs (plan section 33, rev 4), through the
model admission gate's first questions (section 28): **safetensors only, hash-pinned, the exact
revision, never executed on download**.

- **The exact revision**: the requested revision (``main`` by default) is resolved once to its
  commit, and every file is fetched from that commit, so a push during the download cannot mix
  two versions. The commit is in the manifest.
- **Safetensors only**: weights in pickle formats (``.bin``, ``.pt``, ``.pth``, ``.ckpt``,
  ``.pkl``) are never downloaded, since loading them can run code; other formats (``.gguf``,
  ``.onnx``, ``.h5``) are skipped, not being safetensors. A repository with no safetensors
  weights is refused. **Code is never downloaded** (``.py``: a model's custom code is exactly
  what "never executed" rules out), nor anything else outside a short list of data files
  (configs, tokenizers, the card and licence).
- **Hash-pinned**: every file is checked against the hash the Hub states for it at that commit
  (the LFS sha256 for weights, the git blob id for small files); a mismatch fails the run and
  the file is removed.
- **Through the egress gate**: the model id and file names leave the machine, on
  ``web.download`` (every hop checked, public addresses only, streamed and capped). The
  ``huggingface_hub`` client is not used: its own HTTP stack would go around the gate.

The files land in this run's own folder (``data/runs/<job>/attempt-1/``), as every tool's do,
with ``manifest.json``. **They reach ``tools/models/`` only through ``vesper models install``**,
which checks them again; nothing here loads, imports or runs them. It runs as a job
(``async_threshold_ms: 0``): progress is written to ``progress.json`` for ``vesper jobs``.
"""

import json
import re
import time
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import web

HF = "https://huggingface.co"
# The owner's decision of 2026-09-27: the Hub serves weights by redirecting to its own CDN with a
# signed address (?Signature=...), the server's token and nothing of the owner's. Only a
# redirect issued by huggingface.co to these hosts may carry it; the rest of the gate applies.
SIGNED_REDIRECTS = (("huggingface.co",), (".hf.co", "cdn-lfs.huggingface.co"))
HF_API = f"{HF}/api/models"
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_SMALL_FILE = 50 * 1024 * 1024  # a config or tokenizer file; weights are bounded by max_gb
_REPO_ID = re.compile(r"^[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}$")
_REVISION = re.compile(r"^[\w.-][\w./-]{0,99}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
PICKLE = (".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".joblib")
OTHER_WEIGHTS = (".gguf", ".onnx", ".h5", ".keras", ".tflite", ".msgpack", ".ot", ".npz")
DATA_SUFFIXES = (".json", ".txt", ".md", ".model", ".tiktoken", ".jinja")
DATA_NAMES = ("license", "licence", "notice")


def download_egress(model: str, **_: object) -> list[tuple[str, str]]:
    return [
        (f"the model id {model!r} and the names of its files", "huggingface.co"),
        ("the same file requests, redirected", "Hugging Face's file hosts"),
    ]


def hf_download(
    model: str, revision: str = "main", max_gb: float = 5.0, client=None, resolve=None
) -> dict[str, Any]:
    """Download ``model``'s safetensors weights and data files at one exact commit."""
    if not _REPO_ID.match(model):
        raise PreconditionError(f"{model!r} is not an owner/name model id")
    if not _REVISION.match(revision) or ".." in revision:
        raise PreconditionError(f"{revision!r} is not a revision name")
    if not 0 < max_gb <= 100:
        raise PreconditionError("max_gb must be above 0 and at most 100")
    owned = client is None
    client = client or web.open_client("application/json")
    try:
        info = _revision_info(client, model, revision, resolve)
        commit = str(info.get("sha") or "")
        if not _COMMIT.match(commit):
            raise CapabilityError("Hugging Face did not state the commit of that revision")
        if info.get("gated") or info.get("private"):
            raise PreconditionError(
                f"{model} is gated or private: vesper downloads public models only"
            )
        wanted, skipped = select(info.get("siblings") or [])
        if not any(f["name"].lower().endswith(".safetensors") for f in wanted):
            raise PreconditionError(
                f"{model} has no safetensors weights at {commit[:12]}; weights in other formats "
                "are not downloaded (admission gate: safetensors only)"
            )
        total = sum(f["size"] for f in wanted)
        if total > max_gb * 1024**3:
            raise PreconditionError(
                f"{model} is {total / 1024**3:.1f} GB to download, over the {max_gb:g} GB allowed"
            )
        # A short fixed name: the run folder is already deep, and Windows' 260-character path
        # limit broke a live download whose folder was named after the model (2026-09-27).
        # The manifest names the model and the commit.
        folder = Path("model")
        folder.mkdir()
        progress = _Progress(total)
        for item in wanted:
            _fetch_file(client, model, commit, item, folder, progress, resolve)
        from vesper.capabilities.tools import licences, lookup

        licence = lookup._licence(info)  # noqa: SLF001 - one reading of a Hub record's licence
        _, licence_note = licences.classify(licence)
        manifest = {
            "model": model,
            "revision_asked": revision,
            "commit": commit,
            "license": licence,
            "licence_note": licence_note,
            "source": f"{HF}/{model}/tree/{commit}",
            "files": [
                {k: v for k, v in f.items() if k in ("name", "size", "sha256", "git_sha1")}
                for f in wanted
            ],  # fmt: skip
            "skipped": skipped,
            "downloaded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "admission": "safetensors only, hash-pinned, exact commit, never executed",
        }
        manifest_path = Path("manifest.json")
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        progress.finish()
        return {
            "folder": str(folder.resolve()),
            "manifest": str(manifest_path.resolve()),
            "model": model,
            "commit": commit,
            "files": len(wanted),
            "bytes": total,
            "skipped": skipped,
            "license": licence or "not stated",  # the schema says string; unknown is said
            "licence_note": licence_note,
        }
    finally:
        if owned:
            client.close()


def select(siblings: list[dict]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """(files to download with their pinned hashes, files left out and why)."""
    wanted: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for sibling in siblings:
        name = str(sibling.get("rfilename") or "")
        lower = name.lower()
        leaf = PurePosixPath(lower).name
        path = PurePosixPath(name)
        if not name or path.is_absolute() or ".." in path.parts or ":" in name or "\\" in name:
            skipped.append({"name": name, "reason": "not a plain relative file name"})
            continue
        if lower.endswith(PICKLE):
            skipped.append({"name": name, "reason": "pickle-format weights can run code on load"})
            continue
        if lower.endswith(OTHER_WEIGHTS):
            skipped.append({"name": name, "reason": "not safetensors (admission gate)"})
            continue
        if lower.endswith(".py"):
            skipped.append({"name": name, "reason": "code is never downloaded"})
            continue
        is_weights = lower.endswith(".safetensors") or lower.endswith(".safetensors.index.json")
        is_data = lower.endswith(DATA_SUFFIXES) or leaf.split(".")[0] in DATA_NAMES
        if not (is_weights or is_data) or leaf.startswith("."):
            skipped.append({"name": name, "reason": "not weights or a data file vesper keeps"})
            continue
        lfs = sibling.get("lfs") or {}
        size = int(lfs.get("size") or sibling.get("size") or 0)
        entry: dict[str, Any] = {"name": name, "size": size}
        if lfs.get("sha256"):
            entry["sha256"] = str(lfs["sha256"]).lower()
        elif sibling.get("blobId"):
            entry["git_sha1"] = str(sibling["blobId"]).lower()
        else:
            skipped.append({"name": name, "reason": "the Hub states no hash for it"})
            continue
        if not is_weights and size > MAX_SMALL_FILE:
            skipped.append({"name": name, "reason": "a data file over 50 MB"})
            continue
        wanted.append(entry)
    return wanted, skipped


def _revision_info(client, model: str, revision: str, resolve) -> dict[str, Any]:
    url = f"{HF_API}/{quote(model, safe='/')}/revision/{quote(revision, safe='')}?blobs=true"
    try:
        body = web.get(client, url, check_type=_json_only, resolve=resolve,
                       max_bytes=MAX_JSON_BYTES, what="listing").body  # fmt: skip
    except CapabilityError as error:
        if "answered 404" in str(error) or "answered 401" in str(error):
            raise PreconditionError(
                f"Hugging Face has no public model {model} at {revision}"
            ) from None
        raise
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CapabilityError("Hugging Face sent a listing that is not readable JSON") from None
    if not isinstance(data, dict):
        raise CapabilityError("Hugging Face sent an unexpected listing")
    return data


def _fetch_file(client, model: str, commit: str, item: dict, folder: Path, progress, resolve):
    target = folder.joinpath(*PurePosixPath(item["name"]).parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"{HF}/{quote(model, safe='/')}/resolve/{commit}/{quote(item['name'], safe='/')}"
    got = web.download(
        client, url, target, max_bytes=max(item["size"], 1) if item["size"] else MAX_SMALL_FILE,
        resolve=resolve, on_bytes=progress.add, what=item["name"],
        signed_redirects=SIGNED_REDIRECTS,
    )  # fmt: skip
    expected = item.get("sha256") or item.get("git_sha1")
    actual = got.sha256 if "sha256" in item else got.git_sha1
    if actual != expected:
        target.unlink(missing_ok=True)  # vesper's own run folder
        raise CapabilityError(
            f"{item['name']} does not match the hash Hugging Face states for it at {commit[:12]}; "
            "it was removed and nothing is kept"
        )
    item["size"] = got.size


def _json_only(content_type: str, url: str) -> None:
    if content_type != "application/json":
        raise CapabilityError(f"{web._host(url)} sent {content_type or 'no type'}, not JSON")  # noqa: SLF001 - the web module's own helper


class _Progress:
    """``progress.json`` in the run folder, at most once a second, for ``vesper jobs``."""

    def __init__(self, total: int) -> None:
        self.total, self.done, self._last = max(total, 1), 0, 0.0

    def add(self, n: int) -> None:
        self.done += n
        now = time.monotonic()
        if now - self._last >= 1.0:
            self._last = now
            self._write()

    def finish(self) -> None:
        self.done = self.total
        self._write()

    def _write(self) -> None:
        pct = round(100 * self.done / self.total, 1)
        message = f"{self.done / 1024**2:,.1f} of {self.total / 1024**2:,.1f} MB"
        Path("progress.json").write_text(json.dumps({"pct": pct, "message": message}), "utf-8")
