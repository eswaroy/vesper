"""Checks for downloads (Phase 4): what is on disk is exactly what the manifest pins.

``download_matches_manifest`` re-reads every file from the disk, never trusting the handler:
each one hashes to the value the manifest pins (sha256 for weights, the git blob id for small
files), nothing is there that the manifest does not list, no pickle-format weights or code are
present, and the commit is a full 40-hex id (an exact revision, not a branch name). Not
repairable: downloading again is not a repair.
"""

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_NEVER = (".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle", ".joblib", ".py")


def verify_download(folder: Path, manifest: Mapping[str, Any]) -> str | None:
    """Why ``folder`` does not match ``manifest``; None when it does. Shared with install."""
    if not _COMMIT.match(str(manifest.get("commit") or "")):
        return "the manifest does not pin a full commit id"
    listed = {str(entry["name"]): entry for entry in manifest.get("files") or []}
    if not listed:
        return "the manifest lists no files"
    present = {
        path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()
    }
    extra = sorted(set(present) - set(listed))
    if extra:
        return f"files the manifest does not list: {', '.join(extra[:3])}"
    missing = sorted(set(listed) - set(present))
    if missing:
        return f"files the manifest lists but are missing: {', '.join(missing[:3])}"
    for name in present:
        if name.lower().endswith(_NEVER):
            return f"{name} is a format that is never downloaded (pickle or code)"
    for name, entry in listed.items():
        data = present[name].read_bytes()
        if "sha256" in entry:
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                return f"{name} does not match its pinned sha256"
        elif "git_sha1" in entry:
            blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()  # noqa: S324 - git's blob id
            if blob != entry["git_sha1"]:
                return f"{name} does not match its pinned git blob id"
        else:
            return f"{name} has no pinned hash"
    return None


@check("download_matches_manifest")
def download_matches_manifest(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    folder = Path(str(result.get("folder") or ""))
    manifest_path = Path(str(result.get("manifest") or ""))
    if not folder.is_dir() or not manifest_path.is_file():
        return CheckResult.failed("the download's folder or manifest is missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return CheckResult.failed("the manifest is not readable JSON")
    if manifest.get("model") != params.get("model"):
        return CheckResult.failed(
            f"the manifest is for {manifest.get('model')}, not the model asked"
        )
    problem = verify_download(folder, manifest)
    if problem:
        return CheckResult.failed(problem)
    files = len(manifest["files"])
    return CheckResult.ok(f"{files} file(s) match their pinned hashes at {manifest['commit'][:12]}")
