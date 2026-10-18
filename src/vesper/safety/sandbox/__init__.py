"""Sandbox: the only way vesper executes capability code in a separate process.

Invariant 7 is enforced here, not by convention:

- UNTRUSTED code — and anything under a ``generated`` package, whatever the caller
  claims — needs CONTAINER isolation: the Docker backend (``docker.py``, 2026-10-18), and
  only while Docker Desktop runs with the sandbox image built. Otherwise it does not run.
- REVIEWED code runs on the cheapest backend that suffices: the pass-through runner, a
  separate process with a real timeout, and no security boundary. Its results say exactly
  that. Docker is never asked about for it.

ACTIONs never go through the sandbox: they need real system access (action-safety).
"""

import json
from collections.abc import Sequence

from vesper.safety.sandbox.contract import (
    DEFAULT_LIMITS,
    CodeTrust,
    Enforcement,
    Isolation,
    Outcome,
    ResourceLimits,
    SandboxBackend,
    SandboxRefusedError,
    SandboxRequest,
    SandboxResult,
)

__all__ = [
    "DEFAULT_LIMITS",
    "CodeTrust",
    "Enforcement",
    "Isolation",
    "Outcome",
    "ResourceLimits",
    "SandboxBackend",
    "SandboxRefusedError",
    "SandboxRequest",
    "SandboxResult",
    "default_backends",
    "is_generated_code",
    "required_isolation",
    "run_in_sandbox",
    "select_backend",
]


def is_generated_code(entrypoint: str) -> bool:
    """Code from the factory's quarantine (``capabilities/generated``), by package path."""
    return "generated" in entrypoint.split(":", 1)[0].split(".")


def required_isolation(request: SandboxRequest) -> Isolation:
    if request.trust is CodeTrust.UNTRUSTED or is_generated_code(request.entrypoint):
        return Isolation.CONTAINER
    return Isolation.PROCESS


def default_backends() -> list[SandboxBackend]:
    from vesper.safety.sandbox.docker import DockerBackend
    from vesper.safety.sandbox.passthrough import PassThroughBackend

    return [PassThroughBackend(), DockerBackend()]  # nothing runs at construction


def select_backend(
    request: SandboxRequest, backends: Sequence[SandboxBackend] | None = None
) -> SandboxBackend:
    """The least-isolated available backend that is still isolated enough, or refuse."""
    request.validate()
    needed = required_isolation(request)
    candidates = backends if backends is not None else default_backends()
    reasons: list[str] = []
    for backend in sorted(candidates, key=lambda b: b.isolation):
        if backend.isolation < needed:
            reasons.append(f"{backend.name}: {backend.isolation.name} isolation is not enough")
            continue
        if not backend.available():
            why = getattr(backend, "unavailable_reason", None)
            reasons.append(f"{backend.name}: {(why() if why else None) or 'not available'}")
            continue
        refusal = backend.refusal(request)
        if refusal is not None:
            reasons.append(f"{backend.name}: {refusal}")
            continue
        return backend

    trust = "generated" if is_generated_code(request.entrypoint) else request.trust.value
    message = (
        f"refused to run {request.entrypoint!r}: {trust} code needs {needed.name} isolation. "
        + "; ".join(reasons or ["no sandbox backends configured"])
    )
    if needed is Isolation.CONTAINER:
        message += ". Generated or untrusted code runs only inside the Docker sandbox."
    raise SandboxRefusedError(message)


def run_in_sandbox(
    request: SandboxRequest, backends: Sequence[SandboxBackend] | None = None
) -> SandboxResult:
    """Validate, pick a backend (or refuse without executing anything), and run."""
    try:
        json.dumps(dict(request.params))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"params must be JSON-serialisable: {exc}") from None
    return select_backend(request, backends).run(request)
