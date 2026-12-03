"""code.run_analysis: code a model wrote, run on the owner's file in the Docker sandbox (D2).

Generated code is untrusted (invariant 7), so it runs **only** in the Docker backend, in the
analysis image (``safety/sandbox/analysis.py``: pandas, numpy, matplotlib, pinned and installed
with the network off): no network, a read-only root, the owner's file mounted read-only, one
writable output folder, memory, CPU, process and time caps, no capabilities, user nobody, and the
child's guard on as well. Without Docker running, or without the image, nothing runs and it is
said with the command that fixes it; there is no host fallback.

Before anything runs, ``scan`` refuses code that imports anything but the analysis libraries and
a short list of standard modules, or that calls ``exec``/``eval``/``__import__``: the container
would contain it anyway, but a refusal said is better than a contained failure. The gate shows
the code in full (``shows``) before it runs. The result is labelled for what it is: computed by
code a model wrote, the code's hash and length kept. Its files land in a run folder of vesper's
own (``data/runs/<id>/``), which the request's trace names, so retention and ``forget`` reach it.
"""

import ast
import hashlib
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError
from vesper.safety.sandbox import (
    CodeTrust,
    ResourceLimits,
    SandboxRefusedError,
    SandboxRequest,
    run_in_sandbox,
)

RUNNER = "vesper_analysis_run"
TIMEOUT_S = 120.0
MEMORY_MB = 1536
# The image's reviewed libraries, imported before the guard: numpy's own start opens native code
# (ctypes), which the guard refuses to the code itself (found live, 2026-12-03: every import of
# numpy stopped with "refuses ctypes.dlopen").
PRELOAD = ("numpy", "pandas", "matplotlib", "matplotlib.pyplot")
MAX_CODE = 20_000
ALLOWED = frozenset({
    "pandas", "numpy", "matplotlib", "math", "statistics", "json", "csv", "datetime",
    "collections", "itertools", "functools", "re", "decimal", "fractions", "string",
    "textwrap", "operator", "dataclasses", "typing", "calendar",
})  # fmt: skip
_CALLS = frozenset({"exec", "eval", "__import__", "compile", "breakpoint", "globals", "vars"})


def runs_root() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "runs"


def _backend() -> Any:
    from vesper.safety.sandbox import analysis
    from vesper.safety.sandbox.docker import DockerBackend

    return DockerBackend(image=analysis.image_tag())


def scan(code: str) -> list[str]:
    """Why the code may not run (empty: it may). Rules over its syntax tree only."""
    if len(code) > MAX_CODE:
        return [f"the code is longer than {MAX_CODE} characters"]
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return [f"the code is not Python ({error.msg}, line {error.lineno})"]
    found: list[str] = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        for name in names:
            if name.split(".")[0] not in ALLOWED:
                found.append(f"it imports {name or 'a relative module'}, which analysis code "
                              "may not use")  # fmt: skip
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and (node.func.id in _CALLS)
        ):
            found.append(f"it calls {node.func.id}, which analysis code may not use")
    return list(dict.fromkeys(found))


def shows(params: dict[str, Any]) -> dict[str, Any]:
    """What the gate shows before it runs (``confirm.decide(runs=, code=)``): where the code runs
    and what it may read, and the code in full, never cut."""
    path = Path(str(params.get("path") or ""))
    return {
        "runs": [
            f"code a model wrote, in a sealed container: reads only {path.name} (read-only), "
            f"no network, writes only its own run folder, at most {TIMEOUT_S:g} s and "
            f"{MEMORY_MB} MB"
        ],
        "code": str(params.get("code") or ""),
    }


def run_analysis(code: str, path: str, asked: str = "") -> dict[str, Any]:
    problems = scan(code)
    if problems:
        raise PreconditionError("; ".join(problems))
    source = Path(path)
    if not source.is_file():
        raise PreconditionError(f"{source.name} is not a file here")
    if source.suffix.lower() == ".parquet":  # pyarrow is not on the approved list (D2)
        raise PreconditionError(f"nothing ran: the analysis image has no Parquet reader; convert "
                                f"{source.name} to CSV first (vesper can)")  # fmt: skip
    backend = _backend()
    why_not = backend.unavailable_reason()
    if why_not is not None:
        if "image" in why_not:
            why_not = "the analysis image is not built: run vesper analysis setup"
        raise PreconditionError(f"nothing ran: {why_not}")
    folder = runs_root() / uuid.uuid4().hex
    out = folder / "out"
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="vesper-analysis-") as scratch:
        code_dir = Path(scratch)
        shutil.copyfile(Path(__file__).with_name("analysisrun.py"), code_dir / f"{RUNNER}.py")
        request = SandboxRequest(
            entrypoint=f"{RUNNER}:run", params={"code": code, "data_path": str(source)},
            trust=CodeTrust.UNTRUSTED, inputs=(source,), output_dir=out, code_dir=code_dir,
            confine_writes=True, limits=ResourceLimits(timeout_s=TIMEOUT_S, memory_mb=MEMORY_MB),
            preload=PRELOAD,
        )  # fmt: skip
        try:
            result = run_in_sandbox(request, [backend])
        except SandboxRefusedError as refused:
            raise PreconditionError(f"nothing ran: {refused}") from None
    if not result.ok or not isinstance(result.value, dict):
        stopped = (result.error_type or "no result").lower()
        why = "it ran out of time" if "timeout" in stopped else f"it stopped ({stopped})"
        raise PreconditionError(f"the analysis code did not finish: {why}")
    value = result.value
    files = [str(out / name) for name in value.get("files") or [] if (out / name).is_file()]
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
    said = ("Computed by code a model wrote, run in the sealed sandbox; the code is shown above."
            + (f" It stopped with {value['error']}." if value.get("error") else ""))  # fmt: skip
    return {
        "said": said,
        "output": str(value.get("output") or ""),
        "truncated": bool(value.get("truncated")),
        "error": str(value.get("error") or ""),
        "files": files,
        "folder": str(folder),
        "code": code,
        "code_sha256": digest,
        "lines": len(code.splitlines()),
    }


run_analysis.shows = shows  # type: ignore[attr-defined]  # the gate's lines (confirm_step reads it)
