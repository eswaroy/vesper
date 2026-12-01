"""The tool execution layer: typed inputs, sandbox dispatch, verification, clear errors.

Given a resolved capability and its parameters, the executor

1. **refuses** what it must not run: COMPOSITEs (they run step by step through
   ``core.composite.CompositeRunner``), and a MODEL capability without a model runtime;
2. **validates the parameters** against the input schema — types, defaults, and
   paths that must be absolute and must exist. A relative path is refused rather
   than resolved against some working directory: a guessed path plus a write is a
   destroyed file;
3. **checks preconditions** before anything runs, so "LibreOffice is not installed"
   arrives as a sentence, not a stack trace;
4. **runs the handler** — out of process through the sandbox when the spec says so,
   in process otherwise — inside a fresh directory per attempt;
5. **verifies the output** and follows ``verify.next_action``: accept, retry a
   repairable failure (at most twice), or surface the diagnosis.

**Tools only ever write inside ``data/runs/<run id>/attempt-<n>/``.** Nothing outside
vesper's own run directory is created or overwritten here, which is how Phase 1
keeps invariant 6 without an undo journal: handing a result to a location the
person chose is a separate, no-overwrite step. A handler that reports an output
path outside its attempt directory fails, and an in-process handler — which
cannot be confined to a directory — may not declare file outputs at all.

Every attempt is kept: the parent trace row summarises the execution and one child
row per attempt records what each try did (``attempt_records``).

**MODELs** (Phase 3) run in process, never in the sandbox (a model call is not untrusted
code), and only with a ``ModelRuntime`` (``core/model_runtime.py``). The handler is an object
with ``messages(params)`` (stable instructions first, the request's part last, for the
providers' prompt caches), ``parse(text, params)`` (the answer as the output schema's
dictionary; ``ValueError`` is a repairable failure) and ``max_tokens``. The spec's own verifier
list is the cascade's check, so a model's output is judged by the same engine as a tool's: a
repairable failure is repaired once at the same rung, anything else escalates one rung, and a
BROKEN check stops. One child row per provider call, like `vesper ask`'s, so the circuit
breaker learns from them.

**ACTIONs** (Phase 2) change the person's files, so they follow a different path through
the same contract. ``plan_action`` runs the handler's read-only phase and returns the
exact list of changes — what the confirmation gate shows. ``execute`` then applies
*that* plan, once, in process (an ACTION needs the real filesystem, never the sandbox),
and only with the undo journal and a trace id: every change is journalled before it is
made. There are no repair retries — moving files again is not a repair — and no
timeout thread: a batch stopped halfway by a timeout would leave a worse state than one
that finishes, and everything it does is journalled either way.
"""

import contextvars
import hashlib
import json
import shutil
import threading
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from vesper.capabilities.loader import resolve_entrypoint
from vesper.capabilities.spec import CapabilityClass, CapabilitySpec, SpecError, Status
from vesper.core.binaries import BinaryUnavailableError, resolve_binary
from vesper.core.enums import Tier
from vesper.core.paths import data_dir
from vesper.core.services import ServiceUnavailableError, ensure_service
from vesper.memory.traces import TraceRecord
from vesper.safety.sandbox import (
    CodeTrust,
    Outcome,
    ResourceLimits,
    SandboxBackend,
    SandboxRefusedError,
    SandboxRequest,
    run_in_sandbox,
)
from vesper.safety.scope import ScopedJournal, TaskScope
from vesper.safety.undo import RemoteEffectUnclear
from vesper.verify import Action, Decision, Verification, next_action, verify
from vesper.verify.policy import MAX_REPAIRS

PRECONDITION_ERROR = "PreconditionError"  # the class name the sandbox reports
MADE_PACKAGE = "vesper.capabilities.made."  # tools the factory wrote and the owner approved
_PREVIEW_CHARS = 500


class ExecutionStatus(StrEnum):
    SUCCEEDED = "succeeded"  # ran and every check passed
    VERIFICATION_FAILED = "verification_failed"  # ran, output is wrong
    UNVERIFIED = "unverified"  # ran, but a check itself broke: never a success
    PRECONDITION_FAILED = "precondition_failed"  # cannot run on this input
    INVALID_PARAMS = "invalid_params"  # the call does not match the input schema
    FAILED = "failed"  # the handler raised or returned something unusable
    TIMED_OUT = "timed_out"
    CRASHED = "crashed"  # the process died without a result
    REFUSED = "refused"  # not executable here (class, status, sandbox policy)
    CANCELLED = "cancelled"  # stopped on request (a cancelled job): nothing to verify
    EFFECT_UNCLEAR = "effect_unclear"  # remote call ended without a trustworthy result


# Only these statuses ever produce a result a caller may use.
USABLE = frozenset({ExecutionStatus.SUCCEEDED})


@dataclass(frozen=True, slots=True)
class Attempt:
    """One try at running the handler."""

    number: int
    status: ExecutionStatus
    duration_ms: float
    directory: Path | None
    value: Mapping[str, Any] | None = None
    error: str | None = None
    verification: Verification | None = None
    decision: Decision | None = None
    backend: str | None = None  # "passthrough", "in-process"
    timeout_enforced: bool = False  # True only when the work is actually killed on timeout


@dataclass(frozen=True, slots=True)
class Execution:
    capability_id: str
    capability_version: str
    status: ExecutionStatus
    params: Mapping[str, Any]
    run_id: str
    run_directory: Path | None
    attempts: tuple[Attempt, ...]
    reason: str  # one sentence a person can act on; never a bare error
    duration_ms: float = 0.0
    tier: Tier = Tier.TOOL  # ACTION for capabilities that change the person's files
    # A MODEL capability's call: executed model, tokens, cost, escalation, provider attempts.
    model: Mapping[str, Any] | None = None
    # Unmet preconditions about this machine (a program, a service, a fixed path), as
    # ``kind:argument`` labels; never the request's own inputs (Phase 6, capabilities/health.py).
    environment: tuple[str, ...] = ()

    @property
    def succeeded(self) -> bool:
        return self.status in USABLE

    @property
    def result(self) -> Mapping[str, Any] | None:
        """The verified output, or None. An unverified output is never handed out."""
        return self.attempts[-1].value if self.succeeded and self.attempts else None

    @property
    def verification(self) -> Verification | None:
        return self.attempts[-1].verification if self.attempts else None

    def as_trace_fields(self) -> dict[str, Any]:
        """The execution columns of the request's parent trace row."""
        fields: dict[str, Any] = {
            "executed": f"{self.capability_id}@{self.capability_version}",
            "tier": self.tier,
            "params_json": dict(self.params),
            "latency_ms_total": int(self.duration_ms),
            "repaired": self.succeeded and len(self.attempts) > 1,
            "escalated": False,  # a TOOL has no tier above it
            "error": None if self.succeeded else self.reason,
        }
        if self.verification is not None:
            fields |= self.verification.as_trace_fields()
        if self.model is not None:
            keys = (
                "tokens_in", "tokens_out", "cost_usd", "escalated", "escalation_reason",
                "cost_detail",
            )  # fmt: skip
            fields |= {key: self.model[key] for key in keys if self.model.get(key) is not None}
            fields["repaired"] = bool(self.model.get("repaired"))
        if self.result is not None:
            from vesper.core.result_privacy import result_level

            level = result_level(self.result)
            if str(level) != "NORMAL":
                fields["sensitivity"] = fields["retention_class"] = str(level)
            encoded = json.dumps(self.result, ensure_ascii=False, sort_keys=True, default=str)
            fields["output_text"] = encoded
            fields["output_preview"] = encoded[:_PREVIEW_CHARS]
            fields["output_hash"] = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        return fields

    def attempt_records(self, parent: TraceRecord) -> list[TraceRecord]:
        """One child row per attempt, linked to the request's parent row.

        ``params_json`` on a child row holds the attempt's execution metadata (number,
        backend, whether the timeout was enforced, status), not the call's parameters,
        which live on the parent.
        """
        model_rows: list[TraceRecord] = []
        if self.model is not None:
            # A call that returned text was checked; its verdict is why it was accepted,
            # repaired or escalated (found missing by notes.compose's live run, 2026-09-27).
            from vesper.core.cascade import attempts_with_checks

            checked = attempts_with_checks(
                self.model.get("calls", ()), self.model.get("checks", ())
            )
            model_rows = [
                TraceRecord(
                    entry_point=parent.entry_point,
                    parent_id=parent.id,
                    session_id=parent.session_id,
                    is_bootstrap=parent.is_bootstrap,
                    sensitivity=parent.sensitivity,
                    retention_class=parent.retention_class,
                    ts=call.started_at,
                    executed=f"{call.provider}/{call.model}",
                    tier=call.tier,
                    latency_ms_total=round(call.latency_ms),
                    params_json={
                        "error_kind": call.error_kind,
                        "emitted_chars": call.emitted_chars,
                        "check": verdict[:300] if verdict else None,
                        **({"served_by": call.served_by} if call.served_by else {}),
                    },
                    error=call.error,
                )
                for call, verdict in checked
            ]
            if self.tier is not Tier.ACTION:
                return model_rows  # a MODEL capability: its rows are its calls
        records = []
        for attempt in self.attempts:
            record = TraceRecord(
                entry_point=parent.entry_point,
                parent_id=parent.id,
                session_id=parent.session_id,
                is_bootstrap=parent.is_bootstrap,
                sensitivity=parent.sensitivity,
                retention_class=parent.retention_class,
                executed=f"{self.capability_id}@{self.capability_version}",
                tier=self.tier,
                latency_ms_total=int(attempt.duration_ms),
                params_json={
                    "attempt": attempt.number,
                    "status": str(attempt.status),
                    "backend": attempt.backend,
                    "timeout_enforced": attempt.timeout_enforced,
                },
                error=attempt.error,
            )
            if attempt.verification is not None:
                for name, value in attempt.verification.as_trace_fields().items():
                    setattr(record, name, value)
            records.append(record)
        return records + model_rows  # an ACTION that planned its steps with a model: its calls


class ParameterError(ValueError):
    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True, slots=True)
class ActionPlan:
    """An ACTION's read-only phase: what it would change, or why it cannot."""

    status: ExecutionStatus  # SUCCEEDED means a plan exists; nothing has been changed
    reason: str
    plan: Any  # the handler's plan (a FilePlan for file actions), or None
    params: Mapping[str, Any]
    environment: tuple[str, ...] = ()  # unmet machine-side preconditions (Phase 6)

    @property
    def planned(self) -> bool:
        return self.status is ExecutionStatus.SUCCEEDED and self.plan is not None

    @property
    def changes(self) -> tuple[Any, ...]:
        return tuple(getattr(self.plan, "changes", ()) or ())


def _action_handler(spec: CapabilitySpec) -> Any:
    """The ACTION's handler object: calling it plans, ``apply`` makes the plan."""
    handler = resolve_entrypoint(spec)
    if not callable(getattr(handler, "plan", None)) or not callable(
        getattr(handler, "apply", None)
    ):
        raise SpecError(
            spec.source,
            [f"{spec.id}: an ACTION handler needs plan() and apply() (capabilities.actions)"],
        )
    return handler


def plans_with_models(spec: CapabilitySpec) -> bool:
    """Whether this ACTION's read-only plan needs a model; a handler that cannot load says no."""
    try:
        return bool(getattr(_action_handler(spec), "plans_with_models", False))
    except Exception:  # noqa: BLE001 - plan_action reports it properly, with its reason
        return False


@dataclass(slots=True)
class Executor:
    """Runs TOOL capabilities. One instance per process is enough; it holds no request state."""

    runs_root: Path | None = None  # default: data/runs
    backends: Sequence[SandboxBackend] | None = None  # default: the sandbox's own list
    offline: bool = False
    secrets_present: frozenset[str] | None = None  # None means "unknown": fail closed
    models: Any = None  # core.model_runtime.ModelRuntime: MODEL capabilities run only with one
    _clock: Any = field(default=time.perf_counter, repr=False)

    def execute(
        self,
        spec: CapabilitySpec,
        params: Mapping[str, Any],
        *,
        run_id: str | None = None,
        journal: Any = None,
        trace_id: str | None = None,
        plan: Any = None,
        should_stop: Any = None,
        entry_point: str | None = None,
        speculative: bool = False,
    ) -> Execution:
        """``should_stop`` (a job's cancel check) is asked before each attempt and, for a
        sandboxed handler, while it runs; True stops it and kills its process tree.
        ``entry_point`` goes on an ACTION's operation row (W03), for the row recovery writes.
        ``speculative`` (S11): a run ahead of any request; anything but a reviewed pure local read
        is refused here, before a run folder exists (``core/anticipate.refusal``)."""
        if speculative:
            from vesper.core import anticipate

            why = anticipate.refusal(spec)
            if why:
                raise anticipate.SpeculationRefused(why)
        started = self._clock()
        run_id = run_id or uuid.uuid4().hex

        def finish(
            status: ExecutionStatus,
            reason: str,
            *,
            clean: Mapping[str, Any] | None = None,
            attempts: Sequence[Attempt] = (),
            directory: Path | None = None,
        ) -> Execution:
            return Execution(
                capability_id=spec.id,
                capability_version=spec.version,
                status=status,
                params=dict(clean if clean is not None else params),
                run_id=run_id,
                run_directory=directory,
                attempts=tuple(attempts),
                reason=reason,
                duration_ms=(self._clock() - started) * 1000,
            )

        refusal = _refusal(spec)
        if refusal is not None:
            return finish(ExecutionStatus.REFUSED, refusal)

        try:
            clean = validate_params(spec, params)
        except ParameterError as error:
            return finish(
                ExecutionStatus.INVALID_PARAMS,
                f"{spec.id} was called with parameters it cannot use: {error}",
            )

        root = self.runs_root or data_dir() / "runs"
        found = unmet_conditions(
            spec, clean, offline=self.offline, secrets_present=self.secrets_present, disk_root=root
        )
        if found:
            unmet = list(dict.fromkeys(sentence for _, _, sentence in found))
            return replace(
                finish(
                    ExecutionStatus.PRECONDITION_FAILED,
                    f"{spec.id} cannot run: " + "; ".join(unmet),
                    clean=clean,
                ),
                environment=environment_labels(found),
            )

        if spec.capability_class is CapabilityClass.MODEL:
            return self._run_model(spec, clean, finish)

        if spec.capability_class is CapabilityClass.ACTION:
            if journal is None or trace_id is None or plan is None:
                return finish(
                    ExecutionStatus.REFUSED,
                    f"{spec.id} is an ACTION: it runs only a confirmed plan, with the undo "
                    "journal and a trace id",
                    clean=clean,
                )
            attempt = self._apply_action(
                spec, clean, plan, journal, trace_id, should_stop,
                operation=(params, entry_point),
            )  # fmt: skip
            # An ACTION that planned its steps with a model hands back the calls' record: the
            # request's row and child rows carry them, as a MODEL capability's do.
            model = attempt.value.pop("_model", None) if isinstance(attempt.value, dict) else None
            reason = (
                f"{spec.id} succeeded"
                if attempt.status is ExecutionStatus.SUCCEEDED
                else attempt.error or str(attempt.status)
            )
            return replace(
                finish(attempt.status, reason, clean=clean, attempts=[attempt]),
                tier=Tier.ACTION, model=model,
            )  # fmt: skip

        run_directory = root / run_id
        if run_directory.exists():
            # Reusing a run would mix two executions' files and let an old output pass
            # a new run's checks.
            return finish(
                ExecutionStatus.REFUSED,
                f"run {run_id} already exists; every execution needs a fresh run directory",
                clean=clean,
            )
        attempts: list[Attempt] = []
        for number in range(1, MAX_REPAIRS + 2):
            if should_stop is not None and should_stop():
                return finish(
                    ExecutionStatus.CANCELLED, f"{spec.id} was stopped on request",
                    clean=clean, attempts=attempts, directory=run_directory,
                )  # fmt: skip
            attempt = self._attempt(
                spec,
                clean,
                run_directory / f"attempt-{number}",
                number,
                should_stop,
                request_id=trace_id,
            )
            attempts.append(attempt)
            if attempt.status is not ExecutionStatus.SUCCEEDED and attempt.decision is None:
                # Did not produce an output to verify: raised, timed out, crashed,
                # refused, or cannot run. None of these is fixed by trying again.
                return finish(
                    attempt.status,
                    attempt.error or str(attempt.status),
                    clean=clean,
                    attempts=attempts,
                    directory=run_directory,
                )
            decision = attempt.decision
            if decision is not None and decision.action is Action.REPAIR:
                continue
            break

        final = attempts[-1]
        reason = (
            f"{spec.id} succeeded"
            + (f" after {len(attempts) - 1} repair(s)" if len(attempts) > 1 else "")
            if final.status is ExecutionStatus.SUCCEEDED
            else final.error or str(final.status)
        )
        return finish(final.status, reason, clean=clean, attempts=attempts, directory=run_directory)

    # ------------------------------------------------------------------ a MODEL
    def _run_model(self, spec: CapabilitySpec, params: Mapping[str, Any], finish: Any) -> Execution:
        from vesper.core.cascade import Check
        from vesper.core.governor import by_model_detail, costs_by_model, verified_cost

        if self.models is None:
            return finish(
                ExecutionStatus.REFUSED,
                f"{spec.id} is a MODEL capability: it runs only with a model runtime",
                clean=params,
            )
        handler = resolve_entrypoint(spec)
        started = self._clock()
        verifications: list[Verification] = []

        def check(text: str) -> Check:
            try:
                result = handler.parse(text, params)
            except ValueError as error:
                return Check(False, f"unusable answer: {error}", repairable=True)
            verification = verify(spec, result, params)
            verifications.append(verification)
            if verification.broken:
                return Check(False, verification.diagnosis(), final=True, value=result)
            return Check(
                verification.passed, verification.diagnosis(), verification.repairable, result
            )

        models = self.models
        if getattr(handler, "reads_images", False):
            # Only a rung that reads images is asked (provider_config.accepts_images); the others
            # are left out rather than refused one by one (a refusal would open their breaker).
            seeing = [p for p in models.ladder if getattr(p, "accepts_images", False)]
            if not seeing:
                return finish(
                    ExecutionStatus.REFUSED,
                    f"{spec.id} needs a model that reads images, and none is configured",
                    clean=params,
                )
            models = replace(models, ladder=seeing)
        if getattr(handler, "local_only", False):
            # Only the rung on this machine is asked (2026-10-17, model.triage_mail: the owner's
            # mail is read by the local model alone, whatever its sensitivity); without one,
            # nothing is read, never a hosted rung instead.
            here = [p for p in models.ladder if getattr(p, "tier", None) is Tier.LOCAL]
            if not here:
                return finish(
                    ExecutionStatus.REFUSED,
                    f"{spec.id} reads only with the model on this machine, and none is configured",
                    clean=params,
                )
            models = replace(models, ladder=here)
        from vesper.capabilities.errors import PreconditionError

        try:
            messages = handler.messages(params)
        except (PreconditionError, ValueError) as error:
            # What it was handed cannot be read (image.ask: not an image; file.ask: not a
            # document, or no text in it): said as a refusal, before any model is asked. Until
            # 2026-11-14 this ended the request in a traceback.
            return finish(ExecutionStatus.REFUSED, f"{spec.id} was not run: {error}", clean=params)
        call = models.complete(
            messages, check, max_tokens=handler.max_tokens, **_constraints(handler, params)
        )
        if call.result is None:
            return finish(
                ExecutionStatus.REFUSED, f"{spec.id} was not run: {call.refused}", clean=params
            )
        verification = verifications[-1] if verifications else None
        outcome = call.result
        completion = outcome.completion
        succeeded = outcome.succeeded
        if succeeded:
            status = ExecutionStatus.SUCCEEDED
        elif verification is not None and verification.broken:
            status = ExecutionStatus.UNVERIFIED
        elif verification is not None:
            status = ExecutionStatus.VERIFICATION_FAILED
        else:
            status = ExecutionStatus.FAILED
        # Every output the cascade received was billed, the rejected ones too.
        cost = verified_cost(outcome, call.cost.estimates_usd)
        tokens_in, tokens_out = outcome.tokens()
        attempt = Attempt(
            number=1,
            status=status,
            duration_ms=(self._clock() - started) * 1000,
            directory=None,
            value=outcome.value if succeeded else None,
            error=None if succeeded else outcome.error,
            verification=verification,
            backend=f"model:{outcome.config.executed_id}" if outcome.config else "model",
        )
        cost_detail = call.cost.as_trace_detail()
        cost_detail["by_model"] = by_model_detail(
            costs_by_model(outcome.outputs, outcome.attempts, call.cost.estimates_usd)
        )
        if completion is not None and completion.cached_tokens_in is not None:
            cost_detail["cached_tokens_in"] = completion.cached_tokens_in
        model = {
            "executed": outcome.config.executed_id if outcome.config else None,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": cost,
            "escalated": outcome.escalated,
            "escalation_reason": outcome.escalation_reason,
            "repaired": outcome.repaired,
            "cost_detail": cost_detail,
            "calls": outcome.attempts,
            "checks": outcome.checks,  # (model, "pass" or the reason), one per output checked
        }
        reason = f"{spec.id} succeeded" if succeeded else (outcome.error or str(status))
        tier = outcome.config.tier if outcome.config else Tier.HOSTED
        return replace(
            finish(status, reason, clean=params, attempts=[attempt]), tier=tier, model=model
        )

    # ------------------------------------------------------------------ one attempt
    def _attempt(
        self,
        spec: CapabilitySpec,
        params: Mapping[str, Any],
        directory: Path,
        number: int,
        should_stop: Any = None,
        request_id: str | None = None,
    ) -> Attempt:
        directory.mkdir(parents=True, exist_ok=False)
        started = self._clock()
        handler = spec.handler
        if handler is None:  # _refusal already turned these away; this is a programming error
            raise RuntimeError(f"{spec.id} reached execution without a handler")

        if handler.sandbox:
            outcome = self._run_sandboxed(spec, params, directory, should_stop)
        else:
            outcome = _run_in_process(spec, params, handler.timeout_s, request_id=request_id)

        status, value, error, backend, enforced = outcome
        duration = (self._clock() - started) * 1000
        if status is not ExecutionStatus.SUCCEEDED:
            return Attempt(
                number, status, duration, directory, None, error, None, None, backend, enforced
            )

        # A usable result is a mapping whose file outputs stay inside this attempt.
        if not isinstance(value, Mapping):
            return Attempt(
                number, ExecutionStatus.FAILED, duration, directory, None,
                f"{spec.id} returned {type(value).__name__}, not a mapping of output fields",
                None, None, backend, enforced,
            )  # fmt: skip
        placed = _place_file_outputs(spec, value, directory)
        if isinstance(placed, str):
            return Attempt(
                number, ExecutionStatus.FAILED, duration, directory, None, placed,
                None, None, backend, enforced,
            )  # fmt: skip

        verification = verify(spec, placed, params)
        # can_escalate=False: a TOOL has nothing above it, and Phase 1 calls no models.
        decision = next_action(verification, repairs_so_far=number - 1, can_escalate=False)
        if decision.action is Action.ACCEPT:
            final_status, final_error = ExecutionStatus.SUCCEEDED, None
        elif verification.broken and not verification.failures:
            final_status, final_error = ExecutionStatus.UNVERIFIED, verification.diagnosis()
        else:
            final_status, final_error = (
                ExecutionStatus.VERIFICATION_FAILED,
                verification.diagnosis(),
            )
        return Attempt(
            number, final_status, (self._clock() - started) * 1000, directory, placed,
            final_error, verification, decision, backend, enforced,
        )  # fmt: skip

    # ------------------------------------------------------------------ actions
    def plan_action(
        self, spec: CapabilitySpec, params: Mapping[str, Any], *, models: Any = None
    ) -> "ActionPlan":
        """An ACTION's read-only phase: the exact changes it would make. Changes nothing."""
        if spec.capability_class is not CapabilityClass.ACTION:
            return ActionPlan(ExecutionStatus.REFUSED, f"{spec.id} is not an ACTION", None, {})
        refusal = _refusal(spec)
        if refusal is not None:
            return ActionPlan(ExecutionStatus.REFUSED, refusal, None, dict(params))
        try:
            clean = validate_params(spec, params)
        except ParameterError as error:
            return ActionPlan(
                ExecutionStatus.INVALID_PARAMS,
                f"{spec.id} was called with parameters it cannot use: {error}",
                None,
                dict(params),
            )
        found = unmet_conditions(
            spec, clean, offline=self.offline, secrets_present=self.secrets_present,
            disk_root=self.runs_root or data_dir() / "runs",
        )  # fmt: skip
        if found:
            unmet = list(dict.fromkeys(sentence for _, _, sentence in found))
            return ActionPlan(
                ExecutionStatus.PRECONDITION_FAILED,
                f"{spec.id} cannot run: " + "; ".join(unmet),
                None,
                clean,
                environment_labels(found),
            )
        try:
            handler = _action_handler(spec)
            if getattr(handler, "plans_with_models", False):  # humanize.apply: read-only, local
                plan = handler.plan(**clean, models=models or self.models)
            else:
                plan = handler.plan(**clean)
        except SpecError as error:
            return ActionPlan(ExecutionStatus.FAILED, "; ".join(error.problems), None, clean)
        except Exception as error:  # noqa: BLE001  a handler's refusal or bug, reported as such
            if type(error).__name__ == PRECONDITION_ERROR:
                return ActionPlan(
                    ExecutionStatus.PRECONDITION_FAILED,
                    f"{spec.id} cannot run on this input: {error}",
                    None,
                    clean,
                )
            return ActionPlan(
                ExecutionStatus.FAILED,
                f"{spec.id} could not plan: {type(error).__name__}: {error}",
                None,
                clean,
            )
        from vesper.safety import canaries

        stopped = canaries.stop_plan(getattr(plan, "changes", None) or (), clean,
                                     capability=spec.id)  # fmt: skip
        if stopped is not None:  # S2: a decoy file the words never named
            return ActionPlan(ExecutionStatus.REFUSED, stopped, None, clean)
        return ActionPlan(ExecutionStatus.SUCCEEDED, f"{spec.id} planned", plan, clean)

    def _apply_action(
        self, spec: CapabilitySpec, params: Mapping[str, Any], plan: Any, journal: Any,
        trace_id: str, should_stop: Any = None, operation: Any = None,
    ) -> Attempt:  # fmt: skip
        """W03: the operation's row is written before the handler starts (``running``), then
        ``applied`` when it returns and ``verified`` or ``failed`` after its checks. A stop
        (a Ctrl+C, a kill) leaves it where it was: recovery reads back what was made."""
        ledger = getattr(journal, "ledger", None)
        op_id = None
        if ledger is not None:
            from vesper.safety.operations import journal_backed

            requested, entry_point = operation or (params, None)
            changes = list(getattr(plan, "changes", None) or ())
            op_id = ledger.begin(
                trace_id, capability=spec.id, version=spec.version, params=requested,
                planned=len(changes), entry_point=entry_point,
                journaled=bool(changes) and all(journal_backed(c) for c in changes),
            )  # fmt: skip
        try:
            attempt = self._apply_once(
                spec, params, plan, journal, trace_id, should_stop, ledger, op_id
            )
            if op_id is not None:
                if attempt.status is ExecutionStatus.EFFECT_UNCLEAR:
                    # Make this row recoverable immediately (not only after a process stop).
                    # Recovery records the pending remote call as waiting for the owner.
                    ledger.release(op_id)
                    from vesper.core import recovery

                    found = recovery.of_request(journal, None, trace_id)
                    if found is not None:
                        attempt = replace(attempt, error=found.said)
                else:
                    ledger.mark(op_id, "verified" if attempt.status is ExecutionStatus.SUCCEEDED
                                else "failed")  # fmt: skip
        except BaseException:
            if op_id is not None:
                ledger.release(op_id)  # unwound by a stop: nothing here runs it any more
            raise
        return attempt

    def _apply_once(
        self, spec: CapabilitySpec, params: Mapping[str, Any], plan: Any, journal: Any,
        trace_id: str, should_stop: Any, ledger: Any, op_id: int | None,
    ) -> Attempt:  # fmt: skip
        started = self._clock()

        def attempt(status: ExecutionStatus, error: str, **found: Any) -> Attempt:
            return Attempt(
                1, status, (self._clock() - started) * 1000, None, error=error,
                backend="in-process", **found,
            )  # fmt: skip

        try:
            handler = _action_handler(spec)
            # W02: the plan applied is the plan the gate showed, and its changes are all this
            # task may touch: anything else through the journal is refused before it is made.
            journal = ScopedJournal(journal, TaskScope.of(plan, trace_id))
            extra: dict[str, Any] = {}
            if getattr(handler, "cancellable", False):  # a long ACTION run as a job (gh.clone)
                extra["should_stop"] = should_stop
            if getattr(handler, "uses_models", False):  # browser.task plans each step
                if self.models is None:
                    return attempt(ExecutionStatus.REFUSED, f"{spec.id} plans its steps with a "
                                   "model, and no model runtime is open")  # fmt: skip
                extra["models"] = self.models
            value = handler.apply(plan, journal=journal, trace_id=trace_id, **extra)
        except RemoteEffectUnclear as error:
            return attempt(ExecutionStatus.EFFECT_UNCLEAR, str(error))
        except SpecError as error:
            return attempt(ExecutionStatus.FAILED, "; ".join(error.problems))
        except Exception as error:  # noqa: BLE001  reported as a structured failure
            if type(error).__name__ == "Cancelled":  # stopped on request: nothing was placed
                return attempt(ExecutionStatus.CANCELLED, f"{spec.id} was stopped on request")
            return attempt(
                ExecutionStatus.FAILED, f"{spec.id} failed: {type(error).__name__}: {error}"
            )
        if op_id is not None:
            ledger.mark(op_id, "applied")  # the handler returned: its changes are made or skipped
        if not isinstance(value, Mapping):
            return attempt(
                ExecutionStatus.FAILED,
                f"{spec.id} returned {type(value).__name__}, not a mapping of output fields",
            )
        verification = verify(spec, value, params)
        # No repairs: running a file action again is not a repair. Nothing to escalate to.
        decision = next_action(verification, repairs_so_far=MAX_REPAIRS, can_escalate=False)
        if decision.action is Action.ACCEPT:
            status, error = ExecutionStatus.SUCCEEDED, None
        elif verification.broken and not verification.failures:
            status, error = ExecutionStatus.UNVERIFIED, verification.diagnosis()
        else:
            status, error = ExecutionStatus.VERIFICATION_FAILED, verification.diagnosis()
        return Attempt(
            1, status, (self._clock() - started) * 1000, None, value, error, verification,
            decision, "in-process", False,
        )  # fmt: skip

    def _run_sandboxed(
        self,
        spec: CapabilitySpec,
        params: Mapping[str, Any],
        directory: Path,
        should_stop: Any = None,
    ) -> tuple[ExecutionStatus, Any, str | None, str | None, bool]:
        handler = spec.handler
        if handler is None:
            raise RuntimeError(f"{spec.id} reached the sandbox without a handler")
        request = SandboxRequest(
            entrypoint=handler.entrypoint,
            params=dict(params),
            trust=CodeTrust.REVIEWED,
            inputs=tuple(_input_paths(spec, params)),
            output_dir=directory,
            limits=ResourceLimits(timeout_s=handler.timeout_s),
            should_stop=should_stop,
            # Code the factory wrote stays under its guard after the owner approved it: its
            # run folder only, no network, no programs (factory/, 2026-10-18).
            confine_writes=handler.module.startswith(MADE_PACKAGE),
        )
        try:
            result = run_in_sandbox(request, self.backends)
        except SandboxRefusedError as error:
            return ExecutionStatus.REFUSED, None, str(error), None, False
        except ValueError as error:
            return ExecutionStatus.INVALID_PARAMS, None, f"{spec.id}: {error}", None, False

        enforced = result.enforced.timeout
        if result.outcome is Outcome.OK:
            return ExecutionStatus.SUCCEEDED, result.value, None, result.backend, enforced
        if result.outcome is Outcome.CANCELLED:
            return (
                ExecutionStatus.CANCELLED, None, f"{spec.id} was stopped on request",
                result.backend, enforced,
            )  # fmt: skip
        if result.outcome is Outcome.TIMEOUT:
            return (
                ExecutionStatus.TIMED_OUT, None,
                f"{spec.id} did not finish within {handler.timeout_s:g} s and was stopped",
                result.backend, enforced,
            )  # fmt: skip
        if result.outcome is Outcome.CRASHED:
            return (
                ExecutionStatus.CRASHED, None,
                f"{spec.id} crashed without producing a result ({result.error_message})",
                result.backend, enforced,
            )  # fmt: skip
        if result.error_type == PRECONDITION_ERROR:
            return (
                ExecutionStatus.PRECONDITION_FAILED, None,
                f"{spec.id} cannot run on this input: {result.error_message}",
                result.backend, enforced,
            )  # fmt: skip
        return (
            ExecutionStatus.FAILED, None,
            f"{spec.id} failed: {result.error_type}: {result.error_message}",
            result.backend, enforced,
        )  # fmt: skip


# ---------------------------------------------------------------------- gates
def _refusal(spec: CapabilitySpec) -> str | None:
    if spec.status is not Status.ACTIVE:
        return f"{spec.id} is {spec.status} and is not run"
    if spec.capability_class is CapabilityClass.COMPOSITE:
        return f"{spec.id} is a COMPOSITE; run it with core.composite.CompositeRunner"
    if spec.handler is None:
        return f"{spec.id} has no handler"
    if not spec.handler.sandbox and _declared_file_outputs(spec):
        return (
            f"{spec.id} runs in process but declares file outputs; an in-process handler "
            "cannot be confined to its run directory, so it may not write files"
        )
    return None


def validate_params(spec: CapabilitySpec, params: Mapping[str, Any]) -> dict[str, Any]:
    """Check a call against the input schema and fill literal defaults.

    Defaults written as a template (``'<source>.docx'``) are derived by the handler
    and not filled here. Raises ParameterError listing every problem.
    """
    schema = spec.input_schema
    properties: Mapping[str, Any] = schema.get("properties", {})
    problems: list[str] = []

    unknown = sorted(set(params) - set(properties))
    if unknown:
        problems.append(f"unknown parameter(s) {', '.join(unknown)}")

    clean: dict[str, Any] = {}
    for name, prop in properties.items():
        if name in params:
            value = params[name]
        elif "default" in prop:
            default = prop["default"]
            if isinstance(default, str) and "<" in default and ">" in default:
                continue  # a derived default, computed by the handler
            value = default
        else:
            if name in schema.get("required", ()):
                problems.append(f"missing required parameter {name}")
            continue

        problem = _check_value(name, prop, value)
        if problem:
            problems.append(problem)
            continue
        clean[name] = str(value) if isinstance(value, Path) else value

    if problems:
        raise ParameterError(problems)
    return clean


def _check_value(name: str, prop: Mapping[str, Any], value: Any) -> str | None:
    expected = prop.get("type")
    type_ok = {
        "string": isinstance(value, str | Path),
        "file": isinstance(value, str | Path),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, int | float) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "array": isinstance(value, list | tuple),
        "object": isinstance(value, Mapping),
    }.get(expected, True)
    if not type_ok:
        return f"{name} should be {expected}, got {type(value).__name__}"

    choices = prop.get("enum")
    if choices is not None and value not in choices:
        return f"{name} must be one of {', '.join(map(str, choices))}, not {value!r}"

    fmt = prop.get("format")
    # An optional path left at its empty default means "not given", not a relative path.
    if fmt in {"file-path", "dir-path"} and value == "" and prop.get("default") == "":
        return None
    if fmt in {"file-path", "dir-path"}:
        path = Path(value)
        if not path.is_absolute():
            return (
                f"{name} must be a full path, not {str(value)!r}; vesper never guesses "
                "which folder a relative path means"
            )
        if prop.get("must_exist"):
            exists = path.is_file() if fmt == "file-path" else path.is_dir()
            if not exists:
                kind = "file" if fmt == "file-path" else "folder"
                return f"{name}: no such {kind}: {path}"
    if fmt == "url" and not str(value).startswith(("http://", "https://")):
        return f"{name} must be an http(s) URL"
    return None


def check_preconditions(
    spec: CapabilitySpec,
    params: Mapping[str, Any],
    *,
    offline: bool,
    secrets_present: Iterable[str] | None,
    disk_root: Path,
) -> list[str]:
    """Every unmet precondition, as a sentence. Empty means the capability may run."""
    found = unmet_conditions(
        spec, params, offline=offline, secrets_present=secrets_present, disk_root=disk_root
    )
    return list(dict.fromkeys(sentence for _, _, sentence in found))


def unmet_conditions(
    spec: CapabilitySpec,
    params: Mapping[str, Any],
    *,
    offline: bool,
    secrets_present: Iterable[str] | None,
    disk_root: Path,
) -> list[tuple[str, Any, str]]:
    """(kind, the argument as declared, the sentence) for every unmet precondition.

    The argument as declared (``{source_path}``, ``soffice``) says whether the condition is
    about the request or about the machine (``capabilities.health.environment_condition``).
    """
    from vesper.safety.secrets import how_to_add

    known_secrets = None if secrets_present is None else set(secrets_present)
    unmet: list[tuple[str, Any, str]] = []

    for name in spec.requires_secrets:
        if known_secrets is None or name not in known_secrets:
            why = f"it needs the secret {name}; {how_to_add(name)}"
            unmet.append(("secret_available", name, why))
    if spec.requires_network and offline:
        unmet.append(("network_available", True, "it needs the network and vesper is offline"))

    for condition in spec.preconditions:
        ((kind, argument),) = condition.items()
        try:
            target = argument.format_map(params) if isinstance(argument, str) else argument
        except KeyError as missing:
            unmet.append((kind, argument, f"{kind}: parameter {missing} was not given"))
            continue
        if kind == "file_exists" and not Path(target).is_file():
            unmet.append((kind, argument, f"no such file: {target}"))
        elif kind == "dir_exists" and not Path(target).is_dir():
            unmet.append((kind, argument, f"no such folder: {target}"))
        elif kind == "binary_available":
            try:
                resolve_binary(target)
            except BinaryUnavailableError as error:
                unmet.append((kind, argument, str(error)))
        elif kind == "service_available":
            try:
                ensure_service(target)  # starts it when it is down
            except ServiceUnavailableError as error:
                unmet.append((kind, argument, f"the {target} service is unavailable: {error}"))
        elif kind == "disk_free_mb":
            probe = disk_root if disk_root.exists() else disk_root.anchor or Path.cwd()
            free_mb = shutil.disk_usage(probe).free // (1024 * 1024)
            if free_mb < target:
                why = f"it needs {target} MB free and only {free_mb} MB are available"
                unmet.append((kind, argument, why))
        elif kind == "network_available" and target and offline:
            unmet.append((kind, argument, "it needs the network and vesper is offline"))
        elif kind == "secret_available" and (known_secrets is None or target not in known_secrets):
            why = f"it needs the secret {target}; {how_to_add(str(target))}"
            unmet.append((kind, argument, why))
    return unmet


def environment_labels(found: Sequence[tuple[str, Any, str]]) -> tuple[str, ...]:
    """The unmet conditions that are about this machine, as ``kind:argument`` labels."""
    from vesper.capabilities.health import environment_condition, label

    return tuple(
        dict.fromkeys(
            label(kind, argument)
            for kind, argument, _ in found
            if environment_condition(kind, argument)
        )  # fmt: skip
    )


# ---------------------------------------------------------------------- helpers
def _declared_file_outputs(spec: CapabilitySpec) -> list[str]:
    properties = spec.output_schema.get("properties", {})
    return [name for name, prop in properties.items() if prop.get("type") == "file"]


def _input_paths(spec: CapabilitySpec, params: Mapping[str, Any]) -> list[Path]:
    properties = spec.input_schema.get("properties", {})
    return [
        Path(params[name])
        for name, prop in properties.items()
        if prop.get("must_exist") and prop.get("format") == "file-path" and name in params
    ]


def _place_file_outputs(
    spec: CapabilitySpec, value: Mapping[str, Any], directory: Path
) -> dict[str, Any] | str:
    """Resolve file outputs against the attempt directory and keep them inside it.

    Returns the result with absolute file paths, or an error sentence.
    """
    placed = dict(value)
    root = directory.resolve()
    for name in _declared_file_outputs(spec):
        raw = placed.get(name)
        if not isinstance(raw, str | Path):
            continue  # a missing or mistyped field is the verifier's to report
        path = Path(raw)
        path = (root / path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(root):
            return (
                f"{spec.id} reported writing {name} to {path}, outside its run directory "
                f"{root}; tools may only create files inside it"
            )
        placed[name] = str(path)
    return placed


def _run_in_process(
    spec: CapabilitySpec,
    params: Mapping[str, Any],
    timeout_s: float,
    *,
    request_id: str | None = None,
) -> tuple[ExecutionStatus, Any, str | None, str | None, bool]:
    """Call a non-sandboxed handler on a worker thread.

    The timeout stops the *wait*, not the work: a Python thread cannot be killed.
    The attempt says so (``timeout_enforced=False``), which is why sandboxed
    handlers are the default and in-process ones are kept to fast, read-only work.
    """
    try:
        function = resolve_entrypoint(spec)
    except SpecError as error:
        return ExecutionStatus.FAILED, None, "; ".join(error.problems), "in-process", False

    box: dict[str, Any] = {}

    def run() -> None:
        try:
            metadata = (
                {"_request_id": request_id}
                if getattr(function, "accepts_request_id", False)
                else {}
            )
            box["value"] = function(**params, **metadata)
        except BaseException as error:  # noqa: BLE001  reported below as a structured failure
            box["error"] = error

    # The handler sees the request's context (its mode, its folder in front: core/workfolder),
    # which a new thread would not inherit on its own (2026-11-27).
    context = contextvars.copy_context()
    worker = threading.Thread(target=context.run, args=(run,), name=f"vesper-{spec.id}",
                              daemon=True)  # fmt: skip
    worker.start()
    worker.join(timeout_s)
    if worker.is_alive():
        return (
            ExecutionStatus.TIMED_OUT, None,
            f"{spec.id} did not finish within {timeout_s:g} s; vesper stopped waiting, but "
            "in-process work cannot be killed",
            "in-process", False,
        )  # fmt: skip
    error = box.get("error")
    if error is None:
        return ExecutionStatus.SUCCEEDED, box.get("value"), None, "in-process", False
    if type(error).__name__ == PRECONDITION_ERROR:
        return (
            ExecutionStatus.PRECONDITION_FAILED, None,
            f"{spec.id} cannot run on this input: {error}", "in-process", False,
        )  # fmt: skip
    return (
        ExecutionStatus.FAILED, None,
        f"{spec.id} failed: {type(error).__name__}: {error}", "in-process", False,
    )  # fmt: skip


def _constraints(handler: Any, params: Mapping[str, Any]) -> dict[str, Any]:
    """A MODEL handler's optional answer schema (top-tier B4): ``schema(params)`` and
    ``schema_name``, which the runtime hands the local rung as a grammar. None declared, none
    passed, so a runtime that takes no schema is asked exactly as before."""
    schema = getattr(handler, "schema", None)
    if not callable(schema):
        return {}
    return {"schema": schema(params), "schema_name": getattr(handler, "schema_name", "answer")}
