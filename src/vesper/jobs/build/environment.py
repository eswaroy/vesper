"""A build's dependencies (D9): one network-on step, off by default, typed per build.

The owner approves a lockfile in which every package is pinned with its hash. A separate image is
built from it, wheels only, so nothing's ``setup.py`` runs, and from PyPI alone; every later step
runs in that image with the network off. Docker cannot limit a build step to one host, so what
holds it to PyPI is pip's ``--index-url`` and the pinned hashes: a package that differs is refused.
"""

import hashlib
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

INDEX = "https://pypi.org/simple"
TAG = "vesper-build"
_LINE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9.!+_-]+)((?:\s+--hash=sha256:[0-9a-f]{64})+)$"
)
_PERMISSIVE = re.compile(r"\b(?:MIT|BSD|Apache|ISC|PSF|Python Software|Unlicense|CC0|Zlib)\b", re.I)
_DOCKERFILE = """FROM {base}
COPY requirements.lock /tmp/requirements.lock
RUN python -m pip install --no-cache-dir --require-hashes --only-binary :all: --no-deps \\
    --index-url {index} --target {deps} -r /tmp/requirements.lock
"""
_REPORT = (
    "import importlib.metadata as m, json, sys;"
    "sys.path.insert(0, {deps!r});"
    "print(json.dumps([{{'name': d.metadata['Name'],"
    " 'license': d.metadata.get('License-Expression') or d.metadata.get('License') or"
    " ' '.join(v for k, v in d.metadata.items() if k == 'Classifier' and 'License' in v),"
    " 'imports': sorted({{str(f).split('/')[0].removesuffix('.py') for f in (d.files or [])"
    " if not str(f).split('/')[0].endswith(('.dist-info', '.data'))}})}}"
    " for d in m.distributions(path=[{deps!r}])]))"
)


@dataclass(frozen=True, slots=True)
class Pin:
    name: str
    version: str
    hashes: tuple[str, ...]


def _joined(text: str) -> list[str]:
    lines = []
    held = ""
    for raw in text.splitlines():
        line = raw.split(" #", 1)[0].rstrip()
        if line.lstrip().startswith("#") or not line.strip():
            continue
        if line.endswith("\\"):
            held += line[:-1] + " "
            continue
        lines.append(" ".join((held + line).split()))
        held = ""
    if held.strip():
        lines.append(" ".join(held.split()))
    return lines


def pins(text: str) -> list[Pin]:
    found = []
    for line in _joined(text):
        match = _LINE.match(line)
        if match:
            found.append(
                Pin(match[1], match[2], tuple(re.findall(r"sha256:([0-9a-f]{64})", match[3])))
            )
    return found


def lock_problems(text: str) -> list[str]:
    """Anything but ``name==version --hash=sha256:...`` is refused, with its first words."""
    lines = _joined(text)
    if not lines:
        return ["the lockfile is empty"]
    return [f"not pinned with a hash: {line[:60]}" for line in lines if not _LINE.match(line)]


def image_for(lock: str, base: str) -> str:
    return f"{TAG}:{hashlib.sha256((base + lock).encode()).hexdigest()[:16]}"


def licence_problems(rows: list[dict[str, Any]]) -> list[str]:
    return [f"{row['name']}: licence {str(row.get('license') or 'not stated')[:40]} needs your look"
            for row in rows if not _PERMISSIVE.search(str(row.get("license") or ""))]  # fmt: skip


def build_image(lock: str, *, backend: Any = None) -> dict[str, Any]:
    """The image, then what it holds, read with the network off. Raises RuntimeError saying why."""
    from vesper.safety.sandbox.docker import DEPS, DockerBackend

    if problems := lock_problems(lock):
        raise RuntimeError("; ".join(problems))
    docker = backend if backend is not None else DockerBackend()
    if reason := docker.unavailable_reason():
        raise RuntimeError(reason)
    tag = image_for(lock, docker.image)
    with tempfile.TemporaryDirectory(prefix="vesper-build-image-") as scratch:
        context = Path(scratch)
        (context / "requirements.lock").write_text(lock, encoding="utf-8")
        (context / "Dockerfile").write_text(
            _DOCKERFILE.format(base=docker.image, index=INDEX, deps=DEPS), encoding="utf-8"
        )
        built = docker.ask(["build", "--pull=false", "--quiet", "--tag", tag, str(context)],
                           timeout=900)  # fmt: skip
    if built is None or built.returncode != 0:
        said = (built.stderr or "").strip().splitlines()[-1:] if built is not None else []
        raise RuntimeError("docker could not build the image" + (f": {said[0]}" if said else ""))
    report = docker.ask(["run", "--rm", "--network", "none", "--entrypoint", "python", tag, "-c",
                         _REPORT.format(deps=DEPS)], timeout=120)  # fmt: skip
    if report is None or report.returncode != 0:
        raise RuntimeError("the new image could not say what it holds")
    rows = json.loads(report.stdout)
    return {"image": tag, "packages": [r["name"] for r in rows],
            "imports": sorted({name for r in rows for name in r["imports"]}),
            "licence_problems": licence_problems(rows)}  # fmt: skip
