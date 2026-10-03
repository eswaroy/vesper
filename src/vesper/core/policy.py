"""Which model answers a plain question, and the probability of that choice (propensity).

Plan sections 14 and 30 (revision 2): **propensity is the probability the routing policy gave
to the action it actually took, written at decision time.** It cannot be reconstructed later,
and without it off-policy evaluation and IPS weighting (Phases 7 and 10) have nothing to
correct with. A deterministic decision records 1.0.

**Exploration is confined to the one choice where it is harmless**: which production model
on the ladder answers a plain model answer. Both are free tiers, both are in production, and
the person sees an answer either way. With probability ``epsilon`` the policy picks uniformly
among the other rungs instead of the first; the answer's propensity is recorded either way.
Exploration never touches *whether* a request goes to a tool, an action or a model (that
choice is deterministic, propensity 1.0): routing a file conversion to a model to "see what
happens" would be a wrong execution, the worst failure in the system.

Why explore at all: the success predictor (Phase 7) will learn from what happened to the
answers vesper chose. Without exploration it only ever sees the first rung's outcomes and
cannot learn when the second would have done better; the shadow runs (``core/shadow.py``)
supply paired counterfactuals, and exploration supplies the person's own reaction
(re-asks, ratings) to the other rung.
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass

from vesper.core.provider_config import ProviderConfig

EPSILON = 0.05  # share of plain answers that explore another rung


@dataclass(frozen=True, slots=True)
class ModelChoice:
    """The providers to try, in order, and the probability of putting the first one first."""

    order: tuple[ProviderConfig, ...]
    propensity: float
    explored: bool  # the first provider is not the greedy choice


class ModelPolicy:
    """Epsilon-greedy over the ladder's first position; the rest keep their order."""

    def __init__(self, epsilon: float = EPSILON, rng: random.Random | None = None) -> None:
        if not 0.0 <= epsilon < 1.0:
            raise ValueError("epsilon must be within [0, 1)")
        self.epsilon = epsilon
        self._rng = rng or random.Random()  # noqa: S311 - exploration, not a secret

    def choose(self, ladder: Sequence[ProviderConfig]) -> ModelChoice:
        """Explore among the hosted rungs only: the local model stays last, the backup it was
        chosen to be (2026-10-03), and is never loaded just to explore."""
        from vesper.core.enums import Tier

        ladder = tuple(ladder)
        hosted = tuple(c for c in ladder if c.tier is not Tier.LOCAL)
        local = tuple(c for c in ladder if c.tier is Tier.LOCAL)
        if len(hosted) < 2 or self.epsilon == 0.0:
            return ModelChoice(ladder, 1.0, False)
        others = len(hosted) - 1
        greedy_p = 1.0 - self.epsilon
        if self._rng.random() >= self.epsilon:
            return ModelChoice(ladder, greedy_p, False)
        pick = 1 + self._rng.randrange(others)
        order = (hosted[pick], *hosted[:pick], *hosted[pick + 1 :], *local)
        return ModelChoice(order, self.epsilon / others, True)


DETERMINISTIC = ModelPolicy(epsilon=0.0)
