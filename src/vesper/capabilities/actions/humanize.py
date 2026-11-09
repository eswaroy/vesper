"""humanize.apply (P8): the exact edited file is shown at the gate, then journalled.

The local model's rewriting happens in the plan, on this machine, so what you confirm is what is
written. Without a local model (or on a dry run) only the rules run, and the result says so. An
audit of every edit is written beside the file and kept out of the file itself.
"""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import FilePlan, PlanError, apply, result_of
from vesper.core.enums import Tier

MAX_BYTES = 400_000
VENUE_NOTE = "If this is for a journal or a conference, check what its rules say about AI editing."


def read_document(document: str) -> tuple[Path, str, str]:
    """The file, its text and its kind; a refusal says why."""
    from vesper.core.humanize import spans

    path = Path(document)
    if not path.is_absolute() or not path.is_file():
        raise PlanError(f"{document} is not a file vesper can see; give the full path")
    kind = spans.kind_of(path.suffix)
    if kind is None:
        raise PlanError(f"{path.name}: the humanizer reads .txt, .md, .rst, .tex and .py files")
    if path.stat().st_size > MAX_BYTES:
        raise PlanError(f"{path.name} is over {MAX_BYTES:,} bytes")
    try:
        return path, path.read_text(encoding="utf-8"), kind
    except UnicodeDecodeError as error:
        raise PlanError(f"{path.name} is not UTF-8 text") from error


def _rewriter(models: Any, calls: list[Any]) -> Any:
    """Asks the rung on this machine only; None without one."""
    if models is None:
        return None
    here = [p for p in models.ladder if getattr(p, "tier", None) is Tier.LOCAL]
    if not here:
        return None
    runtime = replace(models, ladder=here)

    def ask(messages: list[dict[str, str]]) -> str | None:
        from vesper.core.cascade import Check
        from vesper.core.humanize.pipeline import MAX_TOKENS

        call = runtime.complete(
            messages, lambda text: Check(True, "checked by rule", value=text), max_tokens=MAX_TOKENS
        )
        calls.append(call)
        done = call.result
        return str(done.value) if done is not None and done.succeeded else None

    return ask


def audit_path(path: Path) -> Path:
    target = path.with_name(f"{path.name}.humanize-audit.json")
    number = 2
    while target.exists():
        target = path.with_name(f"{path.name}.humanize-audit-{number}.json")
        number += 1
    return target


def audit(made: Any) -> bytes:
    from vesper.core.humanize.pipeline import PROMPT_VERSION

    return json.dumps({
        "prompt": PROMPT_VERSION,
        "tells_before": made.tells_before,
        "tells_after": made.tells_after,
        "refused": made.rejected,
        "edits": [{"line": e.line, "by": e.by, "tells": list(e.tells), "before": e.before,
                   "after": e.after, "checks": "spans, numbers, citations, names, meaning"}
                  for e in made.edits],
    }, indent=1, ensure_ascii=False).encode("utf-8")  # fmt: skip


class _Plan(FilePlan):
    """A FilePlan that also carries what the model did, for the trace."""


class Apply:
    plans_with_models = True

    def __call__(self, **params: Any) -> FilePlan:
        return self.plan(**params)

    def plan(self, document: str, asked: str = "", models: Any = None, **_: object) -> FilePlan:
        from vesper.core.humanize import pipeline, voice

        path, source, kind = read_document(document)
        calls: list[Any] = []
        made = pipeline.humanize(source, kind, voice=voice.load(), rewrite=_rewriter(models, calls))
        plan = _Plan()
        plan.humanize_calls, plan.humanize_made = calls, made  # read back in apply
        plan.humanize_kind = kind
        if made.text != source:
            rules = sum(edit.by == "rule" for edit in made.edits)
            note = (f"{len(made.edits)} edits ({rules} by rule, {len(made.edits) - rules} by the "
                    f"local model); tells {made.tells_before} to {made.tells_after}")  # fmt: skip
            plan.edit_file(path, made.text.encode("utf-8"), note=note)
            plan.create_file(audit_path(path), audit(made))
        return plan

    def apply(self, plan: FilePlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.core import taskloop

        applied, skipped = apply(plan, journal=journal, trace_id=trace_id)
        made = plan.humanize_made
        said = (f"{len(made.edits)} edits made; tells went from {made.tells_before} to "
                f"{made.tells_after}. `vesper undo` puts it back.")  # fmt: skip
        if not made.edits:
            said = "Nothing needed changing by the rules, and no edit passed every check."
        if made.rejected:
            said += f" {made.rejected} proposed edits failed a check and were left out."
        if made.left:
            said += f" {made.left} flagged sentences were not looked at."
        for note in made.notes:
            said += f" {note[0].upper()}{note[1:]}."
        if plan.humanize_kind == "tex":
            said += f" {VENUE_NOTE}"
        result: dict[str, Any] = dict(result_of(plan, applied, skipped, journal))
        result |= {
            "said": said, "edits": len(made.edits), "tells_before": made.tells_before,
            "tells_after": made.tells_after, "refused": made.rejected,
        }  # fmt: skip
        record = taskloop.model_record(plan.humanize_calls)
        if record is not None:
            result["_model"] = record  # the executor takes it for the trace; never shown
        return result


apply_humanize = Apply()
