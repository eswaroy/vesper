"""Information-flow labels for composite and planned work (top-tier D1).

Vesper already asks when pasted words, or a model's reading, chose a capability
(``core/provenance.py``, ``confirm.decide(chosen_from_paste=, chosen_by_model=)``). The same idea
reaches the values a chain of steps passes along: whatever a step read from outside the request
(a web page, mail, a document's text, an MCP server's answer) can carry instructions, so the
workspace labels it, the label follows everything made from it (a model's summary of a hostile
page is still the page's), and a labelled value never becomes a parameter of a step that sends,
keeps or changes something unless the gate names it and the person says yes.

Both questions are decided by rule from a spec's own declarations, never from a list to keep in
step with the registry:

- **reads outside**: the step is networked, reads images, or takes a document, folder or address
  (``format: file-path | dir-path | pdf | url``). An ACTION's own result is what it did, not what
  it read, unless it asked a server (``mcp.call``: networked). A MODEL step is networked only to
  ask a model: what it writes comes from what it was handed, whose labels it keeps, unless it
  reads a document or an image itself.
- **acts**: an ACTION, a networked TOOL (it sends), or a TOOL that keeps something in vesper's
  own stores (an ``undo_note``, or one of ``KEEPS``: a test holds every TOOL that returns a
  record's id to one list or the other). A MODEL step never acts: it only writes text, labelled.

**Who wired the chain decides when it is asked.** A model's plan (``planner.is_planned``) is
wired by a model an injection can steer: a step that acts on a labelled value is named and asked
about, and refused where nobody can be asked. A reviewed composite's wiring was decided by a
person (``learn.add_paper`` keeps the paper it fetched because that is what was asked): its flows
are recorded, and its ACTION steps, asked about as ever, name the values that came from outside.
Like a model's reading or pasted words (W02), the question is one the owner's ``--yes`` covers.

Labels are capability ids, never content: they are traced and checkpointed as they are.
"""

from collections.abc import Iterable, Mapping
from typing import Any

# A step result checkpointed before the labels existed: its origin is not known, so it is taken
# as outside (over-classified, as every safety reading here is).
UNKNOWN = "an earlier run"
_DOCUMENT_FORMATS = frozenset({"file-path", "dir-path", "pdf", "url"})
# TOOLs that keep something in vesper's own stores without an ``undo_note`` (reviewed 2026-12-02;
# tests/test_information_flow.py holds every TOOL returning a record id to this or ``READS``).
KEEPS = frozenset({
    "memory.remember", "learn.keep_paper", "learn.plan", "experiments.register",
    "experiments.observe", "experiments.write_recipe",
})  # fmt: skip
# TOOLs that return record ids they only read (reviewed 2026-12-02).
READS = frozenset({"browser.recall", "code.validate_agent_changes", "experiments.recipe_packet"})


def reads_outside(spec: Any) -> bool:
    """Whether what ``spec`` returns may carry words from outside the request."""
    kind = str(getattr(spec, "capability_class", ""))
    if bool(getattr(spec, "requires_network", False)) and kind != "MODEL":
        return True
    if kind == "ACTION":
        return False
    if bool(getattr(spec, "reads_images", False)):
        return True
    properties = (getattr(spec, "input_schema", None) or {}).get("properties", {})
    return any((prop or {}).get("format") in _DOCUMENT_FORMATS for prop in properties.values())


def acts(spec: Any) -> str:
    """What ``spec`` does that a value read from outside must not steer unasked ("" if nothing)."""
    kind = str(getattr(spec, "capability_class", ""))
    if kind == "MODEL":
        return ""
    if kind == "ACTION":
        return "change things"
    if bool(getattr(spec, "requires_network", False)):
        return "send them over the network"
    if getattr(spec, "undo_note", None) or str(getattr(spec, "id", "")) in KEEPS:
        return "keep them in vesper's stores"
    return ""


def labels(spec: Any, consumed: Iterable[tuple[str, ...]]) -> tuple[str, ...]:
    """The label of what ``spec`` makes from artifacts labelled ``consumed``: its own id when it
    reads outside, plus every label it was handed. Sorted, so a label is a stable value."""
    found = {source for sources in consumed for source in sources}
    if reads_outside(spec):
        found.add(str(spec.id))
    return tuple(sorted(found))


def untrusted_params(
    params: Mapping[str, Any], artifacts: Mapping[str, Any], references: Any
) -> dict[str, tuple[str, ...]]:
    """Each parameter fed by a labelled artifact, with its sources (``references(value)`` names
    the artifacts a parameter's value refers to)."""
    found: dict[str, tuple[str, ...]] = {}
    for name, value in params.items():
        sources = {
            source
            for ref in references(value)
            if ref in artifacts
            for source in getattr(artifacts[ref], "outside", ())
        }
        if sources:
            found[name] = tuple(sorted(sources))
    return found


def said(untrusted: Mapping[str, Iterable[str]]) -> list[str]:
    """The gate's lines: which values came from outside, and from what."""
    return [
        f"{name} comes from what {', '.join(sources)} read, not from your words: "
        "check it before it is used"
        for name, sources in untrusted.items()
    ]


def asked_later(composite: Any, registry: Any) -> tuple[str, ...]:
    """The steps of a model's plan that will ask about what an earlier step read, known from the
    plan's wiring before anything runs, so the plan's own question can say so (empty for a
    reviewed composite, whose flows are recorded, not asked)."""
    if not str(getattr(composite, "id", "")).startswith("planned."):
        return ()
    from vesper.core.workspace import references_in

    outside: dict[str, tuple[str, ...]] = {}
    found: list[str] = []
    for step in getattr(composite, "steps", ()):
        spec = registry.by_id.get(step.capability)
        if spec is None:
            continue
        consumed = [name for value in step.params.values() for name in references_in(value)]
        handed = [outside[name] for name in consumed if name in outside]
        if handed and acts(spec) and spec.id not in found:
            found.append(spec.id)
        label = labels(spec, handed)
        if label:
            names = [entry.split("=", 1)[0] for entry in step.produces] or list(
                spec.output_schema.get("properties", {})
            )
            outside.update(dict.fromkeys(names, label))
    return tuple(found)
