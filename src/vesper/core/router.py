"""The router: tool, action, model, a question back, or the wish list (plan Revision 4).

Phase 3's exit criterion is that vesper chooses between a tool, an action and a model without
being told which. The resolver (``core/resolver.py``) already decides whether a *capability*
fits; this module decides what happens to everything it does not dispatch. It is rules only,
under 1 ms, and deterministic (propensity 1.0): invariant 5 forbids a generative model on this
path, and the technology decision table (plan section 35) puts "choosing which tool to call"
at bi-encoder + rules.

| The resolver said | The words are | Route |
|---|---|---|
| dispatch | - | the capability's class: ``tool``, ``action`` or ``composite`` |
| clarify | - | ``clarify``: the person picks from the top three |
| unavailable | - | ``wish``: a capability fits but cannot run here now; never a model |
| multi-step | - | as when nothing fits (below); the planner is Phase 7, nothing runs |
| nothing fits | an instruction (or unclear grammar) | ``wish``: something to build, never a model |
| nothing fits | a question or a request for text, asking to change nothing | ``model`` |
| nothing fits | text, and also to write a file | ``wish``: nothing saves a model's text yet |

**Why an instruction never goes to a model.** "install pandas for me" or "delete my temp
files" answered with a paragraph about *how* is not doing it, and it hides a gap that the wish
list exists to show. The grammar comes from the side-effect classifier's mood reader
(``safety/side_effects``), which already drops pasted material and reads unclear grammar as an
instruction (the cautious reading, as everywhere else).

**A model route is a decision, not a guarantee of an answer.** The sensitivity gate still
refuses a HIGH or CRITICAL request (both providers are NORMAL-only), the cost governor can
still refuse, and a request with no provider answering fails; all of them keep ``route =
model`` and record why in ``outcome``.
"""

from dataclasses import dataclass
from typing import Any

from vesper.core.enums import Route, SideEffectLevel

_CLASS_ROUTES = {"TOOL": Route.TOOL, "ACTION": Route.ACTION, "COMPOSITE": Route.COMPOSITE}
# A request for text may read a file the person names (the model cannot see it, and says so);
# anything that would write, change an application or be irreversible is not a model's to do.
_MODEL_CEILING = (SideEffectLevel.NONE, SideEffectLevel.FILESYSTEM_READ, SideEffectLevel.NETWORK)


@dataclass(frozen=True, slots=True)
class RouteDecision:
    route: Route
    reason: str
    propensity: float = 1.0  # the router is deterministic


RECALL_REASON = "about our conversations: answered from them by rule"


def decide_route(resolution: Any, words: Any, text: str | None = None) -> RouteDecision:
    """Where a resolved request goes. ``words`` is the side-effect classifier's assessment;
    ``text``, when given, lets a request about our conversations (past ones, or this one) go
    to the model route, where it is answered from them by rule (``core/past.py``)."""
    from vesper.core.resolver import Verdict
    from vesper.safety.side_effects import Mood

    verdict = resolution.verdict
    if verdict is Verdict.DISPATCH:
        klass = str(resolution.capability.capability_class)
        if klass not in _CLASS_ROUTES:
            return RouteDecision(Route.MODEL, f"{resolution.capability.id} is a MODEL capability")
        return RouteDecision(_CLASS_ROUTES[klass], f"dispatched to {resolution.capability.id}")
    if text is not None and verdict is not Verdict.UNAVAILABLE:
        from vesper.core.past import recall_request

        if recall_request(text):
            # Never a capability's clarification, the wish list, or a model's guess about the
            # past: "remind me what you said about X" reads as an instruction otherwise.
            return RouteDecision(Route.MODEL, RECALL_REASON)
    if verdict is Verdict.CLARIFY:
        return RouteDecision(Route.CLARIFY, "capabilities too close to call: the person picks")
    if verdict is Verdict.UNAVAILABLE:
        return RouteDecision(Route.WISH, "a capability fits but cannot run here now")

    moods = set(words.moods)
    if not moods or Mood.INSTRUCTION in moods:
        why = "an instruction" if moods else "no clear question (unclear grammar reads as one)"
        return RouteDecision(Route.WISH, f"{why} that no capability does: noted on the wish list")
    if words.level not in _MODEL_CEILING:
        return RouteDecision(
            Route.WISH,
            f"it asks for text and also to {words.level.value.lower().replace('_', ' ')}: "
            "no capability does both yet",
        )
    return RouteDecision(Route.MODEL, "a question or a request for text that no tool answers")
