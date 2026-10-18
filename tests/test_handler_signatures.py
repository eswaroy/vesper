"""Every handler takes every input its spec declares (2026-10-18).

The executor calls a TOOL's function, and an ACTION's ``plan``, with the validated parameters as
keywords: every property of the spec's ``input_schema``, its default filled in. A property the
handler does not take is a TypeError on every real run. Found when ``browser.read_page`` (feature
7 of the Jarvis features) failed inside ``browser.summarize``: its words-only ``asked`` input was
passed to ``read_page(browser)``, so the capability had failed on every dispatch since it was
built; its tests had called the function directly, never through the executor."""

import inspect

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.loader import resolve_entrypoint
from vesper.capabilities.registry import Registry

REGISTRY = Registry.load(embedder=RealisticEmbedder())
CALLED_WITH_KEYWORDS = [*REGISTRY.by_class("TOOL"), *REGISTRY.by_class("ACTION")]


def accepts(function, names):
    """The names among ``names`` that ``function`` cannot be given as keywords."""
    parameters = inspect.signature(function).parameters.values()
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters):
        return []
    taken = {
        p.name
        for p in parameters
        if p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    return sorted(set(names) - taken)


@pytest.mark.parametrize("spec", CALLED_WITH_KEYWORDS, ids=lambda spec: spec.id)
def test_the_handler_takes_every_input_the_spec_declares(spec):
    handler = resolve_entrypoint(spec)
    function = handler.plan if str(spec.capability_class) == "ACTION" else handler
    names = (spec.input_schema or {}).get("properties", {})
    assert accepts(function, names) == [], f"{spec.id}'s handler does not take these inputs"
