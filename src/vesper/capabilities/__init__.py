"""Capabilities: the specs, their handlers, and the registry that indexes them.

One contract covers TOOL, ACTION, MODEL and COMPOSITE; only the handler differs
(plan section 1). Adding a capability means adding a YAML file under ``specs/``
and its handler module — never editing the router.
"""

from vesper.capabilities.index import IntentIndex, Match, VectorCache
from vesper.capabilities.loader import (
    SpecCollectionError,
    default_specs_root,
    load_spec_file,
    load_specs,
    resolve_entrypoint,
)
from vesper.capabilities.registry import Registry, RegistryError, default_cache, startup_problems
from vesper.capabilities.spec import (
    CapabilityClass,
    CapabilitySpec,
    Confirmation,
    CostModel,
    Handler,
    Intent,
    SmokeTest,
    SpecError,
    Status,
    Step,
    Trigger,
)

__all__ = [
    "CapabilityClass",
    "CapabilitySpec",
    "Confirmation",
    "CostModel",
    "Handler",
    "Intent",
    "IntentIndex",
    "Match",
    "Registry",
    "RegistryError",
    "SmokeTest",
    "SpecCollectionError",
    "SpecError",
    "Status",
    "Step",
    "Trigger",
    "VectorCache",
    "default_cache",
    "default_specs_root",
    "load_spec_file",
    "load_specs",
    "resolve_entrypoint",
    "startup_problems",
]
