"""One health run (plan section 25): every smoke test, every environment precondition, the marks.

``vesper health`` and the weekly ``health.weekly`` trigger both call :func:`run`. For each
capability it checks the machine (the programs, services and fixed paths its preconditions name)
and runs its smoke test (``capabilities/smoke.py``); a failure of either sets the capability
aside (``capabilities/health.py``), a pass takes back a mark it had. A composite follows its
steps (the registry sets it aside when one is), so it is reported, not run.

:func:`repairs` is what ``vesper health --fix`` may do: send a LibreOffice profile that will no
longer start to the Recycle Bin (it makes a fresh one on its next start; restorable). It never
fetches a program: GitHub serves release files through a signed redirect the egress gate refuses,
and loosening that is the owner's decision; a missing program's source and checksum are printed.

Off the always-run path. Content-free results: capability ids, statuses, and reasons that name
vesper's own fixtures and programs, never a request.
"""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities import health, smoke

HEALTHY = "healthy"
UNHEALTHY = "unhealthy"


@dataclass(frozen=True, slots=True)
class Checked:
    capability: str
    version: str
    capability_class: str
    smoke: smoke.SmokeResult | None  # None for a composite (it follows its steps)
    environment: tuple[str, ...]  # unmet environment conditions, as labels

    @property
    def failed(self) -> bool:
        return bool(self.environment) or (self.smoke is not None and self.smoke.failed)

    @property
    def reason(self) -> str:
        if self.environment:
            return "not available here: " + ", ".join(self.environment)
        return self.smoke.reason if self.smoke is not None else ""


@dataclass(slots=True)
class HealthReport:
    checked: list[Checked] = field(default_factory=list)
    set_aside: list[str] = field(default_factory=list)
    taken_back: list[str] = field(default_factory=list)
    still_aside: list[str] = field(default_factory=list)

    @property
    def failed(self) -> list[Checked]:
        return [c for c in self.checked if c.failed]

    def counts(self) -> dict[str, int]:
        found: Counter = Counter()
        for c in self.checked:
            if c.failed:
                found["failed"] += 1
            elif c.smoke is None:
                found["follows_steps"] += 1
            else:
                found[c.smoke.status] += 1
        return dict(sorted(found.items()))

    def as_dict(self) -> dict[str, Any]:
        return {
            "counts": self.counts(),
            "failed": [{"capability": c.capability, "reason": c.reason} for c in self.failed],
            "set_aside": self.set_aside,
            "taken_back": self.taken_back,
            "still_aside": self.still_aside,
            "checked": [
                {
                    "capability": c.capability,
                    "status": "failed"
                    if c.failed
                    else (c.smoke.status if c.smoke else "follows_steps"),
                    "mode": c.smoke.mode if c.smoke else "",
                    "ms": round(c.smoke.duration_ms) if c.smoke else 0,
                }
                for c in self.checked
            ],
        }

    def trace_detail(self) -> dict[str, Any]:
        """For the trace row: counts and ids only."""
        return {
            "counts": self.counts(),
            "failed": [c.capability for c in self.failed],
            "set_aside": self.set_aside,
            "taken_back": self.taken_back,
        }

    def line(self) -> str:
        """One sentence, for a notification."""
        if not self.failed:
            return f"all {len(self.checked)} capabilities checked: nothing set aside"
        names = ", ".join(c.capability for c in self.failed[:4])
        more = f" and {len(self.failed) - 4} more" if len(self.failed) > 4 else ""
        return f"{len(self.failed)} capability(ies) set aside: {names}{more} (vesper health)"


def environment_unmet(spec: Any) -> tuple[str, ...]:
    """The machine-side preconditions this spec names that are not met here, as labels.

    Checking ``service_available`` starts the service, as a request would.
    """
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary
    from vesper.core.services import ServiceUnavailableError, ensure_service

    unmet = []
    for condition in spec.preconditions:
        ((kind, argument),) = condition.items()
        if not health.environment_condition(kind, argument):
            continue
        missing_path = (kind == "file_exists" and not Path(argument).is_file()) or (
            kind == "dir_exists" and not Path(argument).is_dir()
        )
        try:
            if kind == "binary_available":
                resolve_binary(argument)
            elif kind == "service_available":
                ensure_service(argument)
            elif missing_path:
                raise FileNotFoundError(argument)
        except (BinaryUnavailableError, ServiceUnavailableError, FileNotFoundError):
            unmet.append(health.label(kind, argument))
    return tuple(unmet)


def run(
    registry: Any,
    state: "health.HealthState",
    *,
    only: str | None = None,
    secrets_present: Iterable[str] | None = None,
    home: Path | None = None,
    check_environment: Callable[[Any], tuple[str, ...]] = environment_unmet,
    run_smoke: Callable[..., smoke.SmokeResult] = smoke.run_one,
) -> HealthReport:
    """Check every declared capability (or ``only``), then set aside or take back."""
    from vesper.core import paths

    home = home or paths.home()
    report = HealthReport()
    specs = [s for s in getattr(registry, "declared", registry.specs) if only in (None, s.id)]
    for spec in sorted(specs, key=lambda s: s.id):
        if str(spec.capability_class) == "COMPOSITE":
            report.checked.append(Checked(spec.id, spec.version, "COMPOSITE", None, ()))
            continue
        environment = check_environment(spec)
        result = run_smoke(spec, home=home, secrets_present=secrets_present)
        report.checked.append(
            Checked(spec.id, spec.version, str(spec.capability_class), result, environment)
        )
    declared = {spec.id: spec for spec in specs}
    for checked in report.checked:
        if checked.smoke is None:
            continue
        spec = declared.get(checked.capability)
        marked = state.marks.get(checked.capability)
        if checked.failed and marked is not None and marked.version == checked.version:
            report.still_aside.append(checked.capability)  # keeps the date it was first found
        elif checked.failed and spec is not None:
            source = health.PRECONDITIONS if checked.environment else health.SMOKE
            state.set_aside(spec, source=source, reason=checked.reason)
            report.set_aside.append(checked.capability)
        elif marked is not None and checked.smoke.status in {smoke.PASSED, smoke.SKIPPED,
                                                               smoke.NO_SMOKE_TEST}:  # fmt: skip
            # A capability that cannot be smoke-tested is taken back on a passing environment
            # check: its mark came from the machine, and the machine is fine now.
            state.clear(checked.capability)
            report.taken_back.append(checked.capability)
        elif marked is not None:
            report.still_aside.append(checked.capability)
    return report


def format_report(report: HealthReport) -> str:
    lines = []
    for c in report.checked:
        if c.smoke is None:
            status, detail = "steps", "follows its steps"
        elif c.failed:
            status, detail = "FAILED", c.reason
        else:
            status = c.smoke.status.replace("_", " ")
            detail = c.smoke.reason if c.smoke.status != smoke.PASSED else c.smoke.mode
        ms = f"{c.smoke.duration_ms:7.0f} ms" if c.smoke is not None else " " * 10
        lines.append(f"  {c.capability:28} {status:15} {ms}  {_clip(detail)}")
    counts = ", ".join(f"{k.replace('_', ' ')} {n}" for k, n in report.counts().items())
    lines += ["", f"{len(report.checked)} capabilities: {counts}"]
    if report.set_aside:
        lines.append(
            "set aside (the resolver says they cannot run): " + ", ".join(report.set_aside)
        )
    if report.taken_back:
        lines.append("taken back: " + ", ".join(report.taken_back))
    if report.still_aside:
        lines.append("still set aside: " + ", ".join(report.still_aside))
    return "\n".join(lines)


def _clip(text: str, width: int = 70) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= width else flat[: width - 3] + "..."


# ------------------------------------------------------------------ what --fix may do
@dataclass(frozen=True, slots=True)
class Repair:
    what: str
    action: Callable[[], str]

    def describe(self) -> str:
        return self.what

    def apply(self) -> str:
        return self.action()


@dataclass(slots=True)
class RepairPlan:
    steps: list[Repair] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)


def repairs(
    *,
    office_starts: Callable[[], bool] | None = None,
    missing_programs: Callable[[], list[str]] | None = None,
    trash: Callable[[str], None] | None = None,
) -> RepairPlan:
    """What ``vesper health --fix`` would do. Read-only: nothing is changed until ``apply``."""
    from vesper.core.paths import tools_dir

    plan = RepairPlan()
    for name in (missing_programs or _missing_programs)():
        plan.manual.append(_how_to_get(name))
    profile = tools_dir() / "libreoffice-profile"
    if not (office_starts or _office_starts)() and profile.is_dir():

        def renew() -> str:
            (trash or _send2trash)(str(profile))
            return "sent to the Recycle Bin; LibreOffice makes a fresh profile when it next starts"

        plan.steps.append(Repair(
            f"send the LibreOffice profile {profile} to the Recycle Bin (it will not start "
            "listening; LibreOffice makes a fresh one, and the old can be restored)", renew,
        ))  # fmt: skip
    return plan


def _missing_programs() -> list[str]:
    from vesper.core.binaries import KNOWN_BINARIES, BinaryUnavailableError, resolve_binary

    missing = []
    for name in sorted(KNOWN_BINARIES):
        try:
            resolve_binary(name)
        except BinaryUnavailableError:
            missing.append(name)
    return missing


def _office_starts() -> bool:
    from vesper.core.services import ServiceUnavailableError, ensure_office

    try:
        ensure_office()
    except ServiceUnavailableError:
        return False
    return True


def _how_to_get(name: str) -> str:
    """Where a missing program comes from, from its folder's SOURCE.txt when there is one."""
    from vesper.core.paths import tools_dir

    folders = {"git": "git", "rg": "ripgrep", "llama_server": "llama.cpp"}
    source = tools_dir() / folders.get(name, name) / "SOURCE.txt"
    if source.is_file():
        first = source.read_text(encoding="utf-8").splitlines()[:2]
        return (
            f"{name} is missing: fetch it from {' '.join(first)}, check the sha256, "
            f"unpack it into {source.parent}"
        )
    if name in {"pandoc", "ffmpeg"}:
        return (
            f"{name} is missing from .venv: reinstall its package into .venv "
            "(pypandoc_binary / imageio-ffmpeg)"
        )
    return f"{name} is missing: see core/binaries.py for where vesper expects it"


def _send2trash(path: str) -> None:
    from send2trash import send2trash

    send2trash(path)
