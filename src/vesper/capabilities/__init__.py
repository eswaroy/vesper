"""Capabilities: the specs, their handlers, and the registry that indexes them.

One contract covers TOOL, ACTION, MODEL and COMPOSITE; only the handler differs
(plan section 1). Adding a capability means adding a YAML file under ``specs/``
and its handler module — never editing the router.
"""

from vesper.capabilities.loader import (
    SpecCollectionError,
    default_specs_root,
    load_spec_file,
    load_specs,
    resolve_entrypoint,
)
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
    "SmokeTest",
    "SpecCollectionError",
    "SpecError",
    "Status",
    "Step",
    "Trigger",
    "default_specs_root",
    "load_spec_file",
    "load_specs",
    "resolve_entrypoint",
]
