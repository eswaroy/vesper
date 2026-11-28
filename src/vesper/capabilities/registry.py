"""The capability registry: load once, validate everything, then serve views.

Plan section 15. At startup it loads every spec, validates it against the
meta-schema, checks that handler entrypoints import and verifier checks exist,
builds the trigger table and the intent index, and exposes filtered views. A
registry that loads is a promise that nothing in it will fail for a structural
reason mid-request.

**Everything that can be checked at startup is checked at startup**, and every
problem is reported together: a half-loaded registry that silently drops one
capability is worse than one that refuses to start, because the missing
capability shows up as a bad route rather than as an error.

The index is built lazily. ``vesper capabilities list`` must not pay 1.3 s of
ONNX session start-up to print twelve lines.
"""

import hashlib
from collections.abc import Container, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from vesper import verify
from vesper.capabilities import loader
from vesper.capabilities.index import (
    Embedder,
    IntentIndex,
    Match,
    VectorCache,
    conflicting_triggers,
)
from vesper.capabilities.spec import RESOLVABLE_STATUSES, CapabilitySpec, Status
from vesper.core.enums import Sensitivity
from vesper.core.paths import data_dir, home
from vesper.verify.goal import unknown_goal_checks


def _held_by_mode(capability_id: str) -> bool:
    """Held back by the request's mode (core/modes.py, 2026-11-22): only while a person's request
    is decided in one; nothing anywhere else (eval, health, the factory) ever has a mode."""
    from vesper.core.modes import holds

    return holds(capability_id)


class RegistryError(ValueError):
    """The capability set cannot be served. Carries every problem found."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        listed = "\n".join(f"  - {problem}" for problem in self.problems)
        super().__init__(f"the registry cannot start: {len(self.problems)} problem(s)\n{listed}")


@dataclass(frozen=True, slots=True)
class _Fingerprint:
    """What the spec files contained when they were loaded.

    By content hash, not modification time and size: an edit such as ``1.2.0`` ->
    ``2.0.0`` keeps the size, and a quick rewrite can land in the same timestamp tick,
    so mtime and size together missed a real edit under test load. Spec files are a
    few kilobytes each; hashing them is cheap.
    """

    entries: tuple[tuple[str, str], ...]  # path, sha256 of the content


class Registry:
    """Every capability vesper can run, and the indexes over them."""

    def __init__(
        self,
        specs: Sequence[CapabilitySpec],
        *,
        specs_root: Path | None = None,
        embedder: Embedder | None = None,
        cache: VectorCache | None = None,
        health: Any = None,
    ) -> None:
        # What the YAML declares; ``specs`` is the same with this machine's health applied.
        self.declared = tuple(sorted(specs, key=lambda spec: spec.id))
        self.health = health  # capabilities.health.HealthState, or None: nothing set aside
        self.specs_root = specs_root
        self._embedder = embedder
        self._cache = cache
        self._index: IntentIndex | None = None
        self._fingerprint = _fingerprint(specs_root) if specs_root else None
        self._apply_health()

    # ------------------------------------------------------------------ health (Phase 6)
    def _apply_health(self) -> None:
        """Hand out a DEGRADED copy of every capability set aside on this machine.

        A copy (``dataclasses.replace``), never an edit: the YAML and the declared spec stay as
        they are, and every reader of ``status`` sees DEGRADED without code of its own. A
        composite with a step set aside is set aside too.
        """
        marks = self.health.degraded(self.declared) if self.health is not None else {}
        reasons = {cid: mark.describe() for cid, mark in marks.items()}
        declared = {spec.id: spec for spec in self.declared}
        changed = True
        while changed:  # a composite of composites follows its steps too
            changed = False
            for spec in self.declared:
                if spec.id in reasons or str(spec.capability_class) != "COMPOSITE":
                    continue
                broken = [s.capability for s in spec.steps if s.capability in reasons]
                if broken:
                    reasons[spec.id] = f"its step {broken[0]} is set aside"
                    changed = True
        self.degraded_reasons = {
            cid: why for cid, why in reasons.items()
            if cid in declared and declared[cid].status is Status.ACTIVE
        }  # fmt: skip
        self.specs = tuple(
            replace(spec, status=Status.DEGRADED) if spec.id in self.degraded_reasons else spec
            for spec in self.declared
        )
        self.by_id = {spec.id: spec for spec in self.specs}
        # What was applied, apart from what the state last read: the same state object may
        # write a mark itself (three failures in a row), and must still be applied here.
        self._health_stamp = self.health.stamp() if self.health is not None else None

    def refresh_health(self) -> bool:
        """Re-apply the marks when their file changed (one ``stat``): True when it did.

        Called at the start of every request, so a mark written by the weekly check, another
        process, or this request path's own three-in-a-row rule reaches the registry in use.
        """
        if self.health is None or self.health.stamp() == self._health_stamp:
            return False
        if self.health.changed():  # written elsewhere: read it; written by this state: current
            self.health.reload()
        self._apply_health()
        return True

    def declared_status(self, capability_id: str) -> Status:
        return next(spec.status for spec in self.declared if spec.id == capability_id)

    def degraded_reason(self, capability_id: str) -> str:
        return self.degraded_reasons.get(capability_id, "")

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(
        cls,
        specs_root: Path | None = None,
        *,
        embedder: Embedder | None = None,
        cache: VectorCache | None = None,
        project_home: Path | None = None,
        health: Any = None,
    ) -> "Registry":
        """Load and validate. Raises RegistryError listing everything that is wrong.

        ``health`` (``capabilities.health.HealthState``) sets aside what this machine has
        found broken; without it nothing is (the golden set measures the policy, not a machine).
        """
        specs_root = specs_root or loader.default_specs_root()
        try:
            specs = loader.load_specs(specs_root)
        except loader.SpecCollectionError as error:
            raise RegistryError(error.problems) from error

        problems = startup_problems(specs, project_home=project_home or home())
        if problems:
            raise RegistryError(problems)
        return cls(specs, specs_root=specs_root, embedder=embedder, cache=cache, health=health)

    def __len__(self) -> int:
        return len(self.specs)

    def __contains__(self, capability_id: object) -> bool:
        return capability_id in self.by_id

    def get(self, capability_id: str) -> CapabilitySpec:
        try:
            return self.by_id[capability_id]
        except KeyError:
            raise KeyError(f"no capability {capability_id!r} in the registry") from None

    # ------------------------------------------------------------------ views
    def available(
        self,
        *,
        offline: bool = False,
        sensitivity: Sensitivity | None = None,
        statuses: Container[Status] = RESOLVABLE_STATUSES,
        secrets_present: Iterable[str] | None = None,
    ) -> tuple[CapabilitySpec, ...]:
        """The capabilities that could run right now.

        ``offline`` drops anything needing the network. ``sensitivity`` drops
        anything whose ceiling is below the content in hand — the egress rule
        expressed as a filter, so a CRITICAL request cannot even be *considered*
        for a capability that would send it somewhere. ``secrets_present`` drops
        capabilities whose credentials are not in the vault.
        """
        known_secrets = None if secrets_present is None else set(secrets_present)
        return tuple(
            spec
            for spec in self.specs
            if spec.status in statuses
            and not spec.intent.step_only  # reached only through a composite's steps
            and not (offline and spec.requires_network)
            and (sensitivity is None or spec.allows(sensitivity))
            and (
                known_secrets is None
                or all(name in known_secrets for name in spec.requires_secrets)
            )
            and not _held_by_mode(spec.id)
        )

    def by_class(self, capability_class: str) -> tuple[CapabilitySpec, ...]:
        return tuple(spec for spec in self.specs if spec.capability_class == capability_class)

    # ------------------------------------------------------------------ resolution inputs
    def triggers(self, text: str) -> tuple[CapabilitySpec, ...]:
        """Stage 1: exact rules, checked before any embedding. High precision only.

        More than one hit means the triggers are wrong, not that the request is
        ambiguous; the caller must treat it as no match and fall through. A capability set
        aside on this machine (DEGRADED) still answers its trigger, so the resolver can say it
        cannot run rather than send the request somewhere worse.
        """
        from vesper.core.parameters import _once

        # Within one resolution the same words are tried once (G2, 2026-11-28): the resolver asks
        # for the words as typed and for their courteous form, the same string for most requests.
        return _once(("triggers", id(self)), text, lambda: tuple(
            spec
            for spec in self.specs
            if (spec.resolvable or (spec.status is Status.DEGRADED and not spec.intent.step_only))
            and any(trigger.matches(text) for trigger in spec.intent.triggers)
        ))  # fmt: skip

    def index(self, embedder: Embedder | None = None) -> IntentIndex:
        """The intent index, built on first use."""
        if self._index is None:
            chosen = embedder or self._embedder
            if chosen is None:
                raise RegistryError(
                    ["the registry has no embedder, so intent matching is unavailable"]
                )
            self._index = IntentIndex.build(self.specs, chosen, self._cache)
        return self._index

    def match(
        self,
        vector: Sequence[float],
        *,
        limit: int = 5,
        among: Iterable[CapabilitySpec] | None = None,
    ) -> tuple[Match, ...]:
        """Stage 2: rank capabilities against an already-embedded request.

        The index keeps the spec objects it was built from; each match is handed the spec as it
        stands now, so a capability set aside or taken back since is never seen stale.
        """
        allowed = None if among is None else [spec.id for spec in among]
        return tuple(
            match if match.spec is self.by_id.get(match.spec.id, match.spec)
            else replace(match, spec=self.by_id.get(match.spec.id, match.spec))
            for match in self.index().rank(vector, limit=limit, among=allowed)
        )  # fmt: skip

    # ------------------------------------------------------------------ hot reload
    def stale(self) -> bool:
        """Have the spec files changed since they were loaded?

        Polled by the caller for now. The file watcher that drives this arrives with
        watchdog in Phase 4, where the trigger bus needs it anyway.
        """
        if self.specs_root is None:
            return False
        return _fingerprint(self.specs_root) != self._fingerprint

    def reload(self) -> "Registry":
        """Reload from disk. Returns a new registry; the old one stays usable.

        Replacing the object rather than mutating it means a reload that fails
        validation leaves the running registry untouched — a broken spec saved
        mid-edit must not take the system down.
        """
        if self.specs_root is None:
            raise RegistryError(["this registry was not loaded from disk, so it cannot reload"])
        return Registry.load(
            self.specs_root, embedder=self._embedder, cache=self._cache, health=self.health
        )

    def reload_if_stale(self) -> "Registry":
        return self.reload() if self.stale() else self


def startup_problems(
    specs: Sequence[CapabilitySpec], *, project_home: Path | None = None
) -> list[str]:
    """Everything wrong with a capability set that can be found without running it."""
    return [
        *loader.check_handlers(specs),
        *loader.check_composite_references(specs),
        *loader.check_fixtures(specs, project_home or home()),
        *(
            f"{spec.id}: verifier names no such check: {', '.join(missing)}"
            for spec in specs
            if (missing := verify.unknown_checks(spec))
        ),
        *(
            f"{spec.id}: goal_checks names no such goal check: {', '.join(missing)}"
            for spec in specs
            if (missing := unknown_goal_checks(spec))
        ),
        *conflicting_triggers(specs),
    ]


def default_cache() -> VectorCache:
    """The on-disk intent-vector cache, under the gitignored data directory."""
    return VectorCache(data_dir() / "capability_vectors.sqlite")


def _fingerprint(root: Path) -> _Fingerprint:
    entries = [
        (str(path.relative_to(root)), hashlib.sha256(path.read_bytes()).hexdigest())
        for path in loader.spec_files(root)
    ]
    return _Fingerprint(tuple(sorted(entries)))
