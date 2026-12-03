"""The sandbox contract: one request/result shape for every backend.

Shaped for the Docker backend from day one — JSON in, JSON out, explicit inputs and a
single output directory, resource limits — so adding container isolation (2026-10-18,
``docker.py``) changed which backend runs, not how callers call it.

Every result states which limits were *actually* enforced. A pass-through run that
enforced only the timeout says so, and the trace will show it.
"""

import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Any, Protocol


class CodeTrust(StrEnum):
    """Who wrote the code. Invariant 7: generated code is untrusted until reviewed."""

    REVIEWED = "reviewed"  # hand-written or human-approved, registered capability code
    UNTRUSTED = "untrusted"  # generated, quarantined, or of unknown origin


class Isolation(IntEnum):
    """How strongly a backend separates code from the machine. Ordered: higher is stronger."""

    PROCESS = 1  # separate process: timeout and crash isolation only, NOT a security boundary
    CONTAINER = 2  # container: no network, mounted I/O only, memory/CPU caps (Phase 7)


class Outcome(StrEnum):
    OK = "ok"
    RAISED = "raised"  # the code raised, or returned something that is not JSON
    TIMEOUT = "timeout"  # killed, with every process it started
    CRASHED = "crashed"  # the process died without producing a result
    CANCELLED = "cancelled"  # stopped on request (a cancelled job), with every process it started


@dataclass(frozen=True, slots=True)
class ResourceLimits:
    """Plan section 21 defaults: 120 s, 2 GB, 2 cores, no network."""

    timeout_s: float = 120.0
    memory_mb: int = 2048
    cpus: float = 2.0
    network: bool = False


DEFAULT_LIMITS = ResourceLimits()

_ENTRYPOINT = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*")
_MODULE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")


@dataclass(frozen=True, slots=True)
class SandboxRequest:
    entrypoint: str  # "package.module:function"
    params: Mapping[str, Any]  # keyword arguments; must be JSON-serialisable
    trust: CodeTrust
    inputs: tuple[Path, ...] = ()  # files the code may read
    output_dir: Path | None = None  # the only place the code may write; also its working dir
    limits: ResourceLimits = DEFAULT_LIMITS
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    # Asked between slices of waiting (a cancelled job): True stops the run and kills its tree.
    should_stop: Callable[[], bool] | None = field(default=None, compare=False, repr=False)
    # The folder holding the code's modules, for a backend that cannot see vesper's own packages:
    # a container mounts it read-only and puts it first on sys.path (2026-10-18, the factory).
    code_dir: Path | None = None
    # The child refuses, from before the code is imported: writing outside output_dir and the
    # temporary folder, the network, starting or signalling programs, native code (an audit
    # hook, _child.py). For code the capability factory wrote, in the container and after the
    # owner approved it alike. A guard against a tool doing what it should not, never a boundary
    # against code written to escape it: that is the container's job, and the owner's review.
    confine_writes: bool = False
    # Reviewed libraries imported before the guard is installed (D2: numpy's own start opens
    # native code through ctypes, which the guard refuses): what the code then does is guarded.
    # Module names only; never code the request's author wrote.
    preload: tuple[str, ...] = ()

    @property
    def module(self) -> str:
        return self.entrypoint.split(":", 1)[0]

    def validate(self) -> None:
        if not _ENTRYPOINT.fullmatch(self.entrypoint):
            raise ValueError(
                f"entrypoint must look like 'package.module:function', got {self.entrypoint!r}"
            )
        for name in self.preload:
            if not _MODULE.fullmatch(name):
                raise ValueError(f"preload must name modules, got {name!r}")
        if self.limits.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if self.output_dir is not None and not self.output_dir.is_dir():
            raise ValueError(f"output_dir does not exist: {self.output_dir}")
        if self.code_dir is not None and not self.code_dir.is_dir():
            raise ValueError(f"code_dir does not exist: {self.code_dir}")


@dataclass(frozen=True, slots=True)
class Enforcement:
    """What a backend genuinely enforces. Never claim a limit that is not enforced."""

    timeout: bool
    memory: bool
    cpu: bool
    network: bool
    filesystem: bool


@dataclass(frozen=True, slots=True)
class SandboxResult:
    run_id: str
    outcome: Outcome
    value: Any  # the function's JSON return value when OK
    error_type: str | None
    error_message: str | None
    stdout: str  # truncated
    stderr: str  # truncated
    exit_code: int | None
    duration_ms: float
    backend: str
    isolation: Isolation
    enforced: Enforcement
    outputs: tuple[Path, ...] = ()  # files written or changed in output_dir

    @property
    def ok(self) -> bool:
        return self.outcome is Outcome.OK


class SandboxRefusedError(Exception):
    """No available backend may run this request. Nothing was executed."""


class SandboxBackend(Protocol):
    name: str
    isolation: Isolation
    enforced: Enforcement

    def available(self) -> bool: ...

    def refusal(self, request: SandboxRequest) -> str | None:
        """Why this backend will not run ``request``, or None if it will."""
        ...

    def run(self, request: SandboxRequest) -> SandboxResult: ...
