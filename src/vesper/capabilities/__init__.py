"""Capabilities: the specs, their handlers, and the registry that indexes them.

One contract covers TOOL, ACTION, MODEL and COMPOSITE; only the handler differs
(plan section 1). Adding a capability means adding a YAML file under ``specs/``
and its handler module — never editing the router.

**Exports load lazily.** Every sandboxed handler lives under this package, so its
child process runs this file first. Eager imports of the registry, loader, YAML and
verifier cost 110 ms per call (measured: importing ``vesper.capabilities.errors``
took 150 ms against a 43 ms interpreter start), more than the sandbox's own
overhead. ``from vesper.capabilities import Registry`` still works; it just pays for
the registry only when asked.
"""

import importlib
from typing import Any

_EXPORTS = {
    "IntentIndex": "index",
    "Match": "index",
    "VectorCache": "index",
    "SpecCollectionError": "loader",
    "default_specs_root": "loader",
    "load_spec_file": "loader",
    "load_specs": "loader",
    "resolve_entrypoint": "loader",
    "Registry": "registry",
    "RegistryError": "registry",
    "default_cache": "registry",
    "startup_problems": "registry",
    "CapabilityClass": "spec",
    "CapabilitySpec": "spec",
    "Confirmation": "spec",
    "CostModel": "spec",
    "Handler": "spec",
    "Intent": "spec",
    "SmokeTest": "spec",
    "SpecError": "spec",
    "Status": "spec",
    "Step": "spec",
    "Trigger": "spec",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module 'vesper.capabilities' has no attribute {name!r}")
    value = getattr(importlib.import_module(f"vesper.capabilities.{module}"), name)
    globals()[name] = value  # later lookups skip this function
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
