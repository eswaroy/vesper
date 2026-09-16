"""What a check is, and the registry specs name them through.

> System quality is bounded by the verifier, not the router.

Two rules shape everything here.

**A check returns a result; it does not raise.** An exception from a check is a
bug in the check, and is reported as BROKEN — never silently counted as a
failed output. Telling "the output is wrong" apart from "the checker is broken"
is the difference between fixing a converter and chasing a ghost.

**Every check carries a reason string.** It is fed verbatim into repair prompts
and printed by ``vesper trace --explain``. A check that passes without being
able to say why is a vacuous check.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # typing only, so capabilities may depend on verify and not the reverse
    from vesper.capabilities.spec import CapabilitySpec


class CheckOutcome(StrEnum):
    """What happened to one check, or to a whole bundle."""

    PASSED = "passed"
    FAILED = "failed"  # the output is wrong
    BROKEN = "broken"  # the check itself raised: our bug, not the output's
    SKIPPED = "skipped"  # the bundle short-circuited before reaching it


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One check's verdict. Build with :meth:`ok` or :meth:`failed`."""

    passed: bool
    reason: str
    score: float = 1.0
    repairable: bool = False  # would retrying with the reason attached help?

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("a check result needs a reason; it is used verbatim in repair")
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"score must be in [0, 1], got {self.score}")
        if self.passed and self.repairable:
            raise ValueError("a passing check cannot be repairable")

    @classmethod
    def ok(cls, reason: str, score: float = 1.0) -> "CheckResult":
        return cls(passed=True, reason=reason, score=score)

    @classmethod
    def failed(cls, reason: str, *, repairable: bool = False, score: float = 0.0) -> "CheckResult":
        """``repairable`` means a retry with this reason attached has a chance.

        Format and syntax failures are repairable. "The source file was corrupt"
        is not, and neither is "the handler returned the wrong shape".
        """
        return cls(passed=False, reason=reason, score=score, repairable=repairable)


@dataclass(frozen=True, slots=True)
class CheckContext:
    """Everything a check may look at besides the result and the parameters.

    ``workspace`` is the typed artifact store (Phase 1, step 6); it is None until
    that lands, and checks must not assume it.
    """

    spec: "CapabilitySpec"
    workspace: Any = None

    def file_outputs(self, result: Mapping[str, Any]) -> tuple[Path, ...]:
        """Paths the result returned for every ``type: file`` field of the output schema.

        Derived from the spec, so a check never hardcodes a field name like
        "artifact" and silently skips a capability that named its output something else.
        """
        properties = self.spec.output_schema.get("properties", {})
        names = [name for name, prop in properties.items() if prop.get("type") == "file"]
        return tuple(
            Path(result[name]) for name in names if isinstance(result.get(name), str | Path)
        )

    def input_paths(self, params: Mapping[str, Any]) -> tuple[Path, ...]:
        """Paths the request pointed at: input properties that must already exist."""
        properties = self.spec.input_schema.get("properties", {})
        names = [
            name
            for name, prop in properties.items()
            if prop.get("must_exist") and prop.get("format") in {"file-path", "dir-path"}
        ]
        return tuple(
            Path(params[name]) for name in names if isinstance(params.get(name), str | Path)
        )


CheckFunction = Callable[[Mapping[str, Any], Mapping[str, Any], CheckContext], CheckResult]

_REGISTRY: dict[str, CheckFunction] = {}


class UnknownCheckError(KeyError):
    """A spec names a check that is not registered."""


def check(name: str) -> Callable[[CheckFunction], CheckFunction]:
    """Register a check under the name specs use in their ``verifier`` list."""

    def register(function: CheckFunction) -> CheckFunction:
        existing = _REGISTRY.get(name)
        if existing is not None and existing is not function:
            raise ValueError(
                f"check {name!r} is already registered by "
                f"{existing.__module__}:{existing.__qualname__}"
            )
        _REGISTRY[name] = function
        return function

    return register


def get_check(name: str) -> CheckFunction:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise UnknownCheckError(
            f"no check named {name!r}; registered: {', '.join(registered_checks())}"
        ) from None


def registered_checks() -> tuple[str, ...]:
    return tuple(sorted(_REGISTRY))
