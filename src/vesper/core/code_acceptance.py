"""Owner-defined acceptance tests for isolated coding-agent changes (W11).

Only the pinned, offline container executes the candidate. Reports bind the exact tree,
patch and tests; a successful agent process is deliberately insufficient.
"""

import fnmatch
import hashlib
import os
import re
import uuid
from dataclasses import asdict
from pathlib import Path, PurePosixPath

from vesper.core.experiments import digest, fingerprint, read_json, safe
from vesper.memory import agentruns
from vesper.safety.sandbox.contract import (
    CodeTrust,
    Isolation,
    Outcome,
    ResourceLimits,
    SandboxRefusedError,
    SandboxRequest,
)
from vesper.safety.sandbox.docker import DockerBackend

backend_factory = DockerBackend


def relative(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError("acceptance paths must be relative POSIX paths")
    parts = PurePosixPath(value).parts
    if value.startswith("/") or any(p in {"..", ".git"} for p in parts):
        raise ValueError("acceptance paths must stay within the repository")
    return value


def contract(path, repo, base):
    from vesper.capabilities.actions.codeagent import _base_bytes

    value, _ = read_json(Path(path))
    required = {"version", "allowed_paths", "tests", "min_passed", "timeout_s", "constraints"}
    if not isinstance(value, dict) or set(value) != required or value["version"] != 1:
        raise ValueError("provide a version 1 acceptance contract")
    for field in ("allowed_paths", "tests", "constraints"):
        if not isinstance(value[field], list) or not 1 <= len(value[field]) <= 50:
            raise ValueError(f"acceptance {field} must contain 1 to 50 entries")
    if type(value["min_passed"]) is not int or not 1 <= value["min_passed"] <= 10000:
        raise ValueError("acceptance min_passed must be a positive bounded integer")
    if type(value["timeout_s"]) is not int or not 1 <= value["timeout_s"] <= 300:
        raise ValueError("acceptance timeout must be between 1 and 300 seconds")
    for pattern in value["allowed_paths"]:
        relative(pattern)
    snapshots = {}
    for name in value["tests"]:
        relative(name)
        if not name.endswith(".py") or any(c in name for c in "*?["):
            raise ValueError("acceptance tests must name exact committed Python files")
        content = _base_bytes(Path(repo), base, name)
        if len(content) > 1024**2:
            raise ValueError("acceptance test is too large")
        snapshots[name] = content.decode("utf-8")
    if any(not isinstance(c, str) or not c.strip() or len(c) > 2000 for c in value["constraints"]):
        raise ValueError("provide bounded acceptance constraints")
    safe(value, normal=True)
    safe(snapshots)
    return {**value, "snapshots": snapshots}


def tree(copy):
    """Bounded traversal that refuses reparse points before descending or reading."""
    root = Path(copy)
    if root.is_symlink() or root.is_junction():
        raise ValueError("the coding copy is a link")
    found, folders, total, visited = {}, [root], 0, 0
    while folders:
        with os.scandir(folders.pop()) as entries:
            for entry in entries:
                visited += 1
                path = Path(entry.path)
                if path.is_symlink() or path.is_junction() or entry.name.lower() == ".git":
                    raise ValueError("links and nested git folders are refused")
                if entry.is_dir(follow_symlinks=False):
                    folders.append(path)
                elif entry.is_file(follow_symlinks=False):
                    item = fingerprint(path, limit=20 * 1024**2)
                    total += item["size"]
                    found[path.relative_to(root).as_posix()] = item["sha256"]
                else:
                    raise ValueError("special files are refused")
                if visited > 5000 or total > 500 * 1024**2:
                    raise ValueError("the coding copy exceeds acceptance limits")
    return found


def bindings(run):
    from vesper.capabilities.actions import codeagent

    copy = Path(run.copy)
    if copy.parent.parent.resolve() != agentruns.work_root().resolve():
        raise ValueError("the coding copy is outside vesper's owned work folder")
    files = tree(copy)
    gitdir = copy.parent / "git"
    for name in codeagent._CONTROL:
        candidate = gitdir / name
        if any(p.is_symlink() or p.is_junction() for p in (candidate, *candidate.parents)):
            raise ValueError("git control links are refused")
    control = codeagent._control_digest(gitdir)
    if control != run.acceptance.get("git_control"):
        raise ValueError("git settings changed or this legacy handoff needs fresh delegation")
    changes = codeagent.changed_files(copy.parent / "git", copy)
    tracked = set(filter(None, codeagent._git(gitdir, copy, "ls-files", "-z").split("\0")))
    if set(files) != tracked:
        raise ValueError(
            "ignored or unreviewable files are outside the saved patch; review the copy"
        )
    if changes != run.files:
        raise ValueError("the agent's changes changed after the handoff")
    patch = codeagent._git(
        copy.parent / "git",
        copy,
        "diff",
        "--cached",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--binary",
    )
    kept = agentruns.patch_path(run.trace_id)
    if not kept.is_file() or kept.read_bytes().decode("utf-8") != patch:
        raise ValueError("the patch changed after the handoff")
    plan = run.acceptance.get("plan") or {}
    if not plan:
        raise ValueError("an owner acceptance test contract is required")
    for item in changes:
        name = relative(item["path"])
        if name in plan["tests"] or not any(
            fnmatch.fnmatchcase(name, p) for p in plan["allowed_paths"]
        ):
            raise ValueError("the patch violates the acceptance path constraints")
    return {
        "tree": digest(files),
        "patch": hashlib.sha256(patch.encode()).hexdigest(),
        "contract": digest(plan),
        "base": run.base,
        "repo": digest(run.repo),
    }


def require_passed(run):
    report = run.validation
    if report.get("state") != "passed":
        raise ValueError("sandboxed acceptance has not passed; validate the agent's changes first")
    if report.get("bindings") != bindings(run):
        raise ValueError("the validated code or acceptance contract changed; validation is stale")


def validate(number, *, acceptance="", output=None, source_trace_id=None):
    from vesper.safety.sandbox import _acceptance

    with agentruns.AgentStore(key=agentruns.store_key()) as store:
        run = store.get(number)
        if run is None or run.state != "done":
            raise ValueError("select a finished, unapplied coding handoff")
        if acceptance:
            plan = contract(acceptance, run.repo, run.base)
            store.set_acceptance(number, {**run.acceptance, "plan": plan})
            run = store.get(number)
        bound = bindings(run)
        # This directory belongs to the handler workspace, never the owner's repository.
        root = (
            Path(output)
            if output is not None
            else (Path(run.copy).parent / ("validation-" + uuid.uuid4().hex))
        )
        root.mkdir(parents=True, exist_ok=False)
        code = root / "snapshot"
        project = code / "project"
        project.mkdir(parents=True)
        names = tree(Path(run.copy))
        for name in names:
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((Path(run.copy) / name).read_bytes())
        if tree(project) != names:
            raise ValueError("the candidate changed while the sandbox snapshot was made")
        plan = run.acceptance["plan"]
        for name, text in plan["snapshots"].items():
            target = code / "acceptance" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        (code / "acceptance_runner.py").write_bytes(Path(_acceptance.__file__).read_bytes())
        (code / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        out = root / "output"
        out.mkdir()
        report = {
            "state": "unavailable",
            "bindings": bound,
            "agent_run_id": number,
            "source_trace_id": source_trace_id,
        }
        try:
            result = backend_factory().run(
                SandboxRequest(
                    "acceptance_runner:run",
                    {"tests": plan["tests"]},
                    CodeTrust.UNTRUSTED,
                    code_dir=code,
                    output_dir=out,
                    confine_writes=True,
                    limits=ResourceLimits(timeout_s=plan["timeout_s"], network=False),
                )
            )
            counts = result.value if isinstance(result.value, dict) else {}
            enforced = asdict(result.enforced)
            passed = (
                result.outcome is Outcome.OK
                and result.isolation >= Isolation.CONTAINER
                and all(enforced.values())
                and counts.get("exit_code") == 0
                and type(counts.get("passed")) is int
                and counts["passed"] >= plan["min_passed"]
                and counts.get("failed") == 0
                and type(counts.get("collected")) is int
                and counts["collected"] >= counts["passed"]
            )
            report.update(
                state="passed" if passed else "failed",
                counts=counts,
                backend=result.backend,
                isolation=result.isolation.name,
                enforced=enforced,
                sandbox_run_id=result.run_id,
            )
        except SandboxRefusedError:
            report["reason"] = "The pinned offline container is unavailable; no host fallback"
        if bindings(store.get(number)) != bound:
            report.update(state="failed", reason="The candidate changed during validation")
        opaque = [
            v
            for v in [*bound.values(), report.get("sandbox_run_id"), source_trace_id]
            if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64}", v)
        ]
        safe(report, opaque=opaque)
        store.set_validation(number, report)
    return {
        **report,
        "summary": f"Coding acceptance: {report['state']}",
        "_sensitivity": "HIGH",
        "agent_run_id": number,
        "agent_sources": [run.trace_id] if run.trace_id else [],
    }
