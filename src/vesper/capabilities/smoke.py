"""Running a capability's smoke test (plan section 25): does it still work on this machine?

A spec declares its smoke test (``capabilities/spec.SmokeTest``): a committed fixture, the call
(``params``, with placeholders), what the result must hold (``expect``), and for a networked
capability a recorded answer (``http``); or ``skip`` with the reason it cannot be run offline.
This module runs one, **on the same path a request takes**:

- **A TOOL** runs through the ``Executor``: its preconditions, the sandbox when the spec says so,
  the attempt folder, and the spec's own verifier. Only the inputs (committed fixtures) and the
  output folder (a scratch run root) differ from a live request.
- **A networked TOOL** runs the same way, but its handler is entered through
  :func:`with_recorded_http`, inside the sandbox child: every HTTP request it makes is answered
  with the recorded fixture by an in-memory transport, and addresses resolve to a fixed public
  one. **Nothing leaves the machine.** It checks the handler, the parsing and the verifier, not
  the remote service (whose drift a live failure shows).
- **An ACTION** plans read-only; unless ``plan_only``, the plan is applied **to scratch copies
  only** (``{scratch}``, ``{scratch_dir}``) through a scratch undo journal, verified by the
  spec's checks (journalled, took effect), then undone. The spec validator refuses an applying
  smoke test whose paths are not scratch, and an APP_STATE, IRREVERSIBLE or networked ACTION
  that is not ``plan_only``: a smoke test never opens an app, posts, clones or touches the
  person's files.
- A capability whose required secrets are absent is **not configured**, never failed: a missing
  key is the owner's configuration, and the registry already leaves such a capability out.

Off the always-run path: ``vesper health`` and the weekly ``health.weekly`` trigger only.
"""

import shutil
import tempfile
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

PASSED = "passed"
FAILED = "failed"
SKIPPED = "skipped"  # declared `skip`: cannot be smoke-tested offline, with the reason
NOT_CONFIGURED = "not_configured"  # a required secret is absent: configuration, not rot
NO_SMOKE_TEST = "no_smoke_test"  # the spec declares none at all

PUBLIC_ADDRESS = "93.184.216.34"  # what every host resolves to in a recorded run (example.com's)
_CONTENT_TYPES = {
    ".json": "application/json",
    ".xml": "application/atom+xml",
    ".html": "text/html; charset=utf-8",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
}


@dataclass(frozen=True, slots=True)
class SmokeResult:
    capability: str
    version: str
    status: str  # PASSED | FAILED | SKIPPED | NOT_CONFIGURED | NO_SMOKE_TEST
    reason: str  # one sentence; for a failure, what did not hold
    duration_ms: float = 0.0
    mode: str = ""  # tool | recorded-http | plan | plan+apply

    @property
    def failed(self) -> bool:
        return self.status == FAILED


# ------------------------------------------------------------------ the recorded-HTTP entry
def with_recorded_http(
    smoke_entrypoint: str, smoke_http: str, smoke_content_type: str = "", **params: Any
) -> Any:
    """Inside the sandbox child: the real handler, every request answered with the fixture.

    Reached only through a smoke test (the runner gives the spec a copy whose entrypoint is this
    function); a request never names it. The handler's own ``client`` and ``resolve`` seams
    (the ones its tests use) receive an in-memory transport and a fixed public address.
    """
    import importlib

    import httpx

    body = Path(smoke_http).read_bytes()
    content_type = smoke_content_type or _CONTENT_TYPES.get(Path(smoke_http).suffix, "")
    routes = _routes(Path(smoke_http))

    def answer(request: httpx.Request) -> httpx.Response:
        if routes is not None:  # one recorded answer per host (W10: two sources at once)
            route = routes.get(request.url.host)
            if route is None:
                return httpx.Response(404, content=b"not recorded")
            return httpx.Response(route[0], content=route[1], headers={"content-type": route[2]})
        return httpx.Response(200, content=body, headers={"content-type": content_type})

    module_name, function_name = smoke_entrypoint.split(":", 1)
    function = getattr(importlib.import_module(module_name), function_name)
    with httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=False) as client:
        return function(**params, client=client, resolve=lambda host, port: [PUBLIC_ADDRESS])


def _routes(path: Path) -> dict[str, tuple[int, bytes, str]] | None:
    """A ``*.routes.json`` recording: host -> (status, body, content type), each body a file
    beside it (``{"host": {"file": "...", "status": 200, "type": "..."}}``). None for any other
    recording, which answers every request alike."""
    import json

    if not path.name.endswith(".routes.json"):
        return None
    routes = {}
    for host, route in json.loads(path.read_text(encoding="utf-8")).items():
        file = route.get("file")
        body = (path.parent / file).read_bytes() if file else route.get("body", "").encode()
        kind = route.get("type") or _CONTENT_TYPES.get(Path(file or "").suffix, "text/plain")
        routes[host] = (int(route.get("status", 200)), body, kind)
    return routes


def _recorded_spec(spec: Any) -> Any:
    """A copy of ``spec`` entered through :func:`with_recorded_http` (same checks, same sandbox)."""
    properties = dict(spec.input_schema.get("properties", {}))
    properties |= {name: {"type": "string"} for name in
                   ("smoke_entrypoint", "smoke_http", "smoke_content_type")}  # fmt: skip
    return replace(
        spec,
        handler=replace(spec.handler, entrypoint=f"{__name__}:with_recorded_http"),
        input_schema=dict(spec.input_schema) | {"properties": properties},
    )


# ------------------------------------------------------------------ placeholders
def _params(smoke: Any, fixture: Path, scratch: Path | None, scratch_dir: Path) -> dict:
    """The declared call, placeholders filled. ``{fixture_text}`` only when asked for."""

    def fill(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        out = value.replace("{fixture}", str(fixture)).replace("{scratch_dir}", str(scratch_dir))
        if scratch is not None:
            out = out.replace("{scratch}", str(scratch))
        if "{fixture_text}" in out:
            out = out.replace("{fixture_text}", fixture.read_text(encoding="utf-8"))
        return out

    return {name: fill(value) for name, value in dict(smoke.params).items()}


def _uses(smoke: Any, placeholder: str) -> bool:
    return any(isinstance(v, str) and placeholder in v for v in dict(smoke.params).values())


# ------------------------------------------------------------------ expectations
def check_expectations(expect: Mapping[str, Any], value: Mapping[str, Any]) -> list[str]:
    """What the result does not hold. ``name: v`` is equality; ``name_at_least: n`` is a floor
    on a number, or on a list's length."""
    problems = []
    for key, wanted in expect.items():
        if key.endswith("_at_least"):
            name = key[: -len("_at_least")]
            got = value.get(name)
            size = len(got) if isinstance(got, list | tuple | dict) else got
            if not isinstance(size, int | float) or size < wanted:
                problems.append(f"{name} should be at least {wanted}, got {_short(got)}")
        elif value.get(key) != wanted:
            problems.append(f"{key} should be {wanted!r}, got {_short(value.get(key))}")
    return problems


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 60 else text[:57] + "..."


# ------------------------------------------------------------------ running one
def run_one(
    spec: Any,
    *,
    home: Path,
    secrets_present: Iterable[str] | None = None,
    executor_factory: Callable[[Path, frozenset[str]], Any] | None = None,
    journal_factory: Callable[[Path], Any] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> SmokeResult:
    """Run ``spec``'s smoke test. Never raises for the capability's sake: a failure is a result."""
    started = clock()

    def result(status: str, reason: str, mode: str = "") -> SmokeResult:
        return SmokeResult(spec.id, spec.version, status, reason, (clock() - started) * 1000, mode)

    smoke = spec.smoke_test
    if smoke is None:
        return result(NO_SMOKE_TEST, "the spec declares no smoke test")
    if smoke.skip:
        return result(SKIPPED, smoke.skip)
    known = None if secrets_present is None else frozenset(secrets_present)
    if spec.requires_secrets:
        # Unknown (no vault here) counts as absent: a key is configuration, never rot.
        missing = [name for name in spec.requires_secrets if known is None or name not in known]
        if missing:
            return result(NOT_CONFIGURED, f"needs {', '.join(missing)} (vesper secrets set)")
    fixture = (home / smoke.fixture).resolve()
    if not fixture.exists():
        return result(FAILED, f"its fixture {smoke.fixture} is missing")
    with tempfile.TemporaryDirectory(prefix="vesper-smoke-") as folder:
        root = Path(folder)
        scratch_dir = root / "scratch-dir"
        scratch_dir.mkdir()
        scratch = None
        if _uses(smoke, "{scratch}"):
            scratch = root / "scratch" / fixture.name
            scratch.parent.mkdir()
            if fixture.is_dir():
                shutil.copytree(fixture, scratch)
            else:
                shutil.copy2(fixture, scratch)
        params = _params(smoke, fixture, scratch, scratch_dir)
        executor = (executor_factory or _executor)(root / "runs", known or frozenset())
        try:
            if str(spec.capability_class) == "ACTION":
                return _run_action(
                    spec, smoke, params, executor, root, home, journal_factory, result
                )
            return _run_tool(spec, smoke, params, executor, home, result)
        except Exception as error:  # noqa: BLE001 - a smoke test reports a crash, it never raises
            return result(FAILED, f"{type(error).__name__}: {error}")


def _executor(runs_root: Path, secrets_present: frozenset[str]) -> Any:
    from vesper.core.executor import Executor

    return Executor(runs_root=runs_root, secrets_present=secrets_present)


def _run_tool(spec, smoke, params, executor, home, result) -> SmokeResult:
    mode = "tool"
    if smoke.http:
        mode = "recorded-http"
        params = params | {
            "smoke_entrypoint": spec.handler.entrypoint,
            "smoke_http": str((home / smoke.http).resolve()),
        }
        spec = _recorded_spec(spec)
    execution = executor.execute(spec, params, run_id=uuid.uuid4().hex)
    if not execution.succeeded:
        return result(FAILED, execution.reason, mode)
    problems = check_expectations(smoke.expect, execution.result or {})
    return result(FAILED, "; ".join(problems), mode) if problems else result(PASSED, "", mode)


def _run_action(spec, smoke, params, executor, root, home, journal_factory, result) -> SmokeResult:
    if smoke.http:
        planned = _plan_with_recorded_http(spec, params, (home / smoke.http).resolve())
    else:
        planned = executor.plan_action(spec, params)
    if not planned.planned:
        return result(FAILED, planned.reason, "plan")
    if smoke.plan_only:
        problems = check_expectations(smoke.expect, {"planned": len(planned.changes)})
        return (
            result(FAILED, "; ".join(problems), "plan") if problems else result(PASSED, "", "plan")
        )
    journal = (journal_factory or _journal)(root / "undo")
    trace_id = f"smoke-{uuid.uuid4().hex}"
    try:
        execution = executor.execute(
            spec, planned.params, journal=journal, trace_id=trace_id, plan=planned.plan
        )
        if not execution.succeeded:
            return result(FAILED, execution.reason, "plan+apply")
        problems = check_expectations(smoke.expect, execution.result or {})
        journal.undo(trace_id)  # scratch only, but leave nothing behind that the check made
    finally:
        journal.close()
    return (
        result(FAILED, "; ".join(problems), "plan+apply") if problems
        else result(PASSED, "", "plan+apply")
    )  # fmt: skip


def _plan_with_recorded_http(spec: Any, params: Mapping[str, Any], http: Path) -> Any:
    """An ACTION's read-only plan, its lookups answered by the recorded fixture (in process:
    a plan writes nothing, so it needs no folder of its own)."""
    import httpx

    from vesper.capabilities.loader import resolve_entrypoint
    from vesper.core.executor import ActionPlan, ExecutionStatus, validate_params

    clean = validate_params(spec, params)
    body = http.read_bytes()
    kind = _CONTENT_TYPES.get(http.suffix, "")
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=body, headers={"content-type": kind})
    )
    with httpx.Client(transport=transport, follow_redirects=False) as client:
        try:
            plan = resolve_entrypoint(spec).plan(
                **clean, client=client, resolve=lambda host, port: [PUBLIC_ADDRESS]
            )
        except Exception as error:  # noqa: BLE001 - reported as the plan's failure
            return ActionPlan(
                ExecutionStatus.FAILED, f"{type(error).__name__}: {error}", None, clean
            )
    return ActionPlan(ExecutionStatus.SUCCEEDED, f"{spec.id} planned", plan, clean)


def _journal(directory: Path) -> Any:
    from vesper.safety.undo import UndoJournal

    return UndoJournal(directory, trash=lambda path: Path(path).unlink(missing_ok=True))


def run_all(
    specs: Iterable[Any], *, home: Path, secrets_present: Iterable[str] | None = None, **kwargs: Any
) -> list[SmokeResult]:
    """Every spec's smoke test, in id order."""
    present = None if secrets_present is None else list(secrets_present)
    return [
        run_one(spec, home=home, secrets_present=present, **kwargs)
        for spec in sorted(specs, key=lambda s: s.id)
    ]
