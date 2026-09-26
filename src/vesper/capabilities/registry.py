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
from dataclasses import dataclass
from pathlib import Path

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
    ) -> None:
        self.specs = tuple(sorted(specs, key=lambda spec: spec.id))
        self.by_id = {spec.id: spec for spec in self.specs}
        self.specs_root = specs_root
        self._embedder = embedder
        self._cache = cache
        self._index: IntentIndex | None = None
        self._fingerprint = _fingerprint(specs_root) if specs_root else None

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(
        cls,
        specs_root: Path | None = None,
        *,
        embedder: Embedder | None = None,
        cache: VectorCache | None = None,
        project_home: Path | None = None,
    ) -> "Registry":
        """Load and validate. Raises RegistryError listing everything that is wrong."""
        specs_root = specs_root or loader.default_specs_root()
        try:
            specs = loader.load_specs(specs_root)
        except loader.SpecCollectionError as error:
            raise RegistryError(error.problems) from error

        problems = startup_problems(specs, project_home=project_home or home())
        if problems:
            raise RegistryError(problems)
        return cls(specs, specs_root=specs_root, embedder=embedder, cache=cache)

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
        )

    def by_class(self, capability_class: str) -> tuple[CapabilitySpec, ...]:
        return tuple(spec for spec in self.specs if spec.capability_class == capability_class)

    # ------------------------------------------------------------------ resolution inputs
    def triggers(self, text: str) -> tuple[CapabilitySpec, ...]:
        """Stage 1: exact rules, checked before any embedding. High precision only.

        More than one hit means the triggers are wrong, not that the request is
        ambiguous; the caller must treat it as no match and fall through.
        """
        return tuple(
            spec
            for spec in self.specs
            if spec.resolvable and any(trigger.matches(text) for trigger in spec.intent.triggers)
        )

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
        """Stage 2: rank capabilities against an already-embedded request."""
        allowed = None if among is None else [spec.id for spec in among]
        return self.index().rank(vector, limit=limit, among=allowed)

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
        return Registry.load(self.specs_root, embedder=self._embedder, cache=self._cache)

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
