"""W00 prerequisite inventory: what each workflow's building blocks need on this machine.

The one W00 report that looks at the live machine, and it is content-free: names and booleans,
never a value and never a store's contents. ``read_machine`` reads only these: the vault by
name (which secrets are present, as every session does), the Google grant file's scopes (it
holds no token), how many calendar files are registered, which models are configured
(``model_registry.selectable``: no network, nothing loaded) and whether each program a
capability names resolves (``resolve_binary``: nothing is run). It activates nothing and sends
nothing. ``inventory`` is pure, so tests pass a synthetic ``Machine`` and never the owner's.

A workflow is listed as ready when every building block in its contract
(``golden/workflows.yaml``) is registered and active with what it needs present, and the
workflow-level needs no single capability states are met. Ready is not working: the trials
(``vesper eval --workflow-trials``) say what the building blocks complete.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

# Needs a workflow has that no single capability in its contract declares: F1 reads registered
# calendar files; F4's mail tools need the owner's Google sign-in and its scopes; the steps that
# write a brief or an email need some model (in the trials they are left unavailable on purpose).
EXTRAS: Mapping[str, tuple[str, ...]] = {
    "F1": ("calendar_files", "a_model_to_compose"),
    "F2": ("a_model_to_compose",),
    "F3": (),
    "F4": ("google_sign_in", "google_scopes", "a_model_to_compose"),
    "F5": (),
}


@dataclass(frozen=True, slots=True)
class Machine:
    """What this machine has, by name only."""

    secret_names: frozenset[str]
    google_scopes: tuple[str, ...] | None  # None: no sign-in recorded
    calendar_files: int
    models: tuple[str, ...]  # configured model ids
    programs: frozenset[str]  # the KNOWN_BINARIES names that resolve


def _programs(spec: Any) -> list[str]:
    return sorted(
        str(item["binary_available"])
        for item in getattr(spec, "preconditions", ()) or ()
        if isinstance(item, Mapping) and "binary_available" in item
    )


def capability_state(spec: Any, machine: Machine) -> dict[str, Any]:
    """One building block: active, and the secrets and programs it names present."""
    secrets = sorted(n for n in (spec.requires_secrets or ()) if n not in machine.secret_names)
    programs = [name for name in _programs(spec) if name not in machine.programs]
    active = str(spec.status) == "ACTIVE"
    return {
        "registered": True,
        "active": active,
        "network": bool(spec.requires_network),
        "secrets_missing": secrets,
        "programs_missing": programs,
        "ready": active and not secrets and not programs,
    }


def _extra(name: str, machine: Machine) -> bool:
    from vesper.capabilities.tools import google

    if name == "calendar_files":
        return machine.calendar_files > 0
    if name == "a_model_to_compose":
        return bool(machine.models)
    if name == "google_sign_in":
        return machine.google_scopes is not None
    if name == "google_scopes":
        return machine.google_scopes is not None and set(google.SCOPES) <= set(
            machine.google_scopes
        )
    raise ValueError(f"unknown workflow need {name!r}")


def inventory(catalog: Any, registry: Any, machine: Machine) -> dict[str, Any]:
    """Every workflow's building blocks and needs, and what is missing, by name."""
    report: dict[str, Any] = {}
    for case in catalog.cases:
        blocks: dict[str, Any] = {}
        missing: list[str] = []
        for cid in case.capabilities:
            spec = registry.by_id.get(cid)
            if spec is None:
                blocks[cid] = {"registered": False, "ready": False}
                missing.append(f"{cid}: not registered")
                continue
            state = capability_state(spec, machine)
            blocks[cid] = state
            missing += [f"{cid}: {name}" for name in state["secrets_missing"]]
            missing += [f"{cid}: program {name}" for name in state["programs_missing"]]
            if not state["active"]:
                missing.append(f"{cid}: not active")
        needs = {name: _extra(name, machine) for name in EXTRAS.get(case.id, ())}
        missing += [name for name, met in needs.items() if not met]
        report[case.id] = {"capabilities": blocks, "needs": needs, "ready": not missing,
                           "missing": missing}  # fmt: skip
    return {
        "format": 1,
        "mode": "prerequisite_inventory",
        "workflow_catalog": {"version": catalog.version, "sha256": catalog.sha256},
        "machine": {
            "secrets_present": sorted(machine.secret_names),
            "google_sign_in": machine.google_scopes is not None,
            "google_scopes": len(machine.google_scopes or ()),
            "calendar_files": machine.calendar_files,
            "models": list(machine.models),
            "programs": sorted(machine.programs),
        },
        "workflows": report,
        "note": "ready means the building blocks can run here, not that the workflow works",
    }


def read_machine(registry: Any, *, vault_factory: Callable[[], Any] | None = None) -> Machine:
    """This machine, by name only: nothing activated, nothing sent, no value kept."""
    from vesper.capabilities.tools import calendar, google
    from vesper.core import model_registry
    from vesper.core.binaries import KNOWN_BINARIES, BinaryUnavailableError, resolve_binary

    try:
        if vault_factory is None:
            from vesper.safety.secrets import SecretsVault

            vault_factory = SecretsVault
        names = frozenset(info.name for info in vault_factory().names() if info.present)
    except Exception:  # noqa: BLE001 - a locked or unreadable vault is a vault with nothing in it
        names = frozenset()
    grant = google.read_grant()
    try:
        calendars = len(calendar.registered())
    except (OSError, ValueError):
        calendars = 0
    models = tuple(
        str(choice["id"])
        for choice in model_registry.selectable(has_secret=lambda name: name in names)
        if choice.get("available")
    )
    programs = set()
    for name in KNOWN_BINARIES:
        try:
            resolve_binary(name)
        except BinaryUnavailableError:
            continue
        programs.add(name)
    return Machine(names, None if grant is None else tuple(grant.scopes), calendars, models,
                   frozenset(programs))  # fmt: skip
