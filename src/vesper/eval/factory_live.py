"""`vesper eval --factory-live`: the capability factory's generator, live, on its synthetic slice
(2026-10-18, feature 10 of documents/engineer-features.md; ``golden/factory_generation.yaml``,
written before any model wrote a tool for it).

For each need, what ``vesper factory propose`` does, without a store: the free hosted models write
the tool from the requests' words (``generate``, prompt ``factory-2``, one repair and one rung up
inside the call), vesper scans it and validates it in the Docker sandbox (``validate``) with its
own tests, the mutation gate, and the slice's requests routed by today's resolver beside the new
tool and run on the slice's files (laid out in a scratch folder: the requests name them relative
to it, as a person names a file in the folder they are in); on a failure, one regeneration with
the reasons. Counted: written, passed, tests, mutants caught, requests reaching it, requests that
ran and answered, model and container seconds, calls. Paced for the free tiers.
"""

import contextlib
import os
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "factory_generation.yaml"
PAUSE_S = 4.5  # between model calls, as --live-understanding paces the free tiers


def load_slice(path: Path = SLICE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


@contextlib.contextmanager
def files_here(files: Mapping[str, str]) -> Any:
    """The slice's files in a scratch folder, which is the working folder meanwhile."""
    before = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="vesper-factory-live-") as scratch:
        for name, text in files.items():
            (Path(scratch) / name).write_text(text, encoding="utf-8")
        os.chdir(scratch)
        try:
            yield Path(scratch)
        finally:
            os.chdir(before)


def run_group(group: Mapping[str, Any], *, runtime: Any, known: set[str],
              route_factory: Callable[[Any], Any], backend: Any, known_specs: Any = (),
              embed: Callable[[list[str]], Any] | None = None, keep: Path | None = None,
              sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:  # fmt: skip
    """One need, as ``propose`` runs it: at most two writings, each validated. ``embed`` gives
    each request the vector the trace store would hold for it (the resolver's own)."""
    from vesper.factory import generate, validate

    requests = list(group["requests"])
    vectors = list(embed(requests)) if embed is not None else [None] * len(requests)
    cases = [validate.LoggedCase(f"{group['id']}-{n}", text, vector)
             for n, (text, vector) in enumerate(zip(requests, vectors, strict=True))]  # fmt: skip
    conversation = generate.messages(requests, known_ids=known, closest=[])
    row: dict[str, Any] = {"id": group["id"], "attempts": 0, "calls": 0, "status": "no answer",
                           "model_s": 0.0, "container_s": 0.0}  # fmt: skip
    for attempt in (1, 2):
        if attempt > 1 or row["calls"]:
            sleep(PAUSE_S)
        started = time.perf_counter()
        call = runtime.complete(
            conversation, lambda text: generate.check_answer(text, known_ids=known,
                                                             requests=requests,
                                                             known_specs=known_specs),
            max_tokens=generate.MAX_TOKENS,
        )  # fmt: skip
        row["model_s"] += time.perf_counter() - started
        result = call.result
        row["calls"] += len(result.attempts) if result is not None else 0
        row["attempts"] = attempt
        if result is None or not result.succeeded:
            row["status"] = "refused" if result is not None and any(
                reason.startswith("the model said") for _, reason in result.checks
            ) else "no draft"  # fmt: skip
            row["why"] = (result.error if result is not None else call.refused) or ""
            break
        draft = result.value
        row["model"] = result.config.name if result.config is not None else "?"
        row["repaired"] = bool(result.repaired)
        row["capability"] = draft.capability_id
        row.setdefault("repairs", []).extend(
            reason for _, reason in result.checks if reason != "pass")  # fmt: skip
        if keep is not None:
            generate.write_quarantine(keep / f"{group['id']}-{attempt}", draft,
                                      [f"{draft.capability_id}: --factory-live"])  # fmt: skip
        report = validate.validate(draft.module, draft.tests, generate.candidate(draft), cases,
                                   route=route_factory(generate.candidate(draft)),
                                   backend=backend)  # fmt: skip
        row["container_s"] += report.container_s or 0.0
        row["report"] = report.as_dict()
        row["status"] = "passed" if report.passed else "failed"
        if report.passed:
            break
        row.setdefault("first_failure", list(report.reasons[:2]))
        conversation = generate.with_feedback(conversation, result.completion.text,
                                              generate.feedback(report))  # fmt: skip
    return row


def format_rows(rows: list[dict[str, Any]], header: str) -> str:
    lines = [header]
    for row in rows:
        report = row.get("report") or {}
        tests = report.get("tests") or {}
        mutation = report.get("mutation") or {}
        cases = report.get("cases") or []
        ran = [c for c in cases if c.get("ran")]
        parts = [f"{row['status']} after {row['attempts']} writing(s)"]
        if row.get("capability"):
            parts.append(f"{row['capability']} by {row.get('model')}"
                         + (" (repaired)" if row.get("repaired") else ""))  # fmt: skip
        if tests:
            parts.append(f"tests {tests.get('passed', 0)}/{tests.get('total', 0)}")
        if mutation.get("total"):
            parts.append(f"mutants {mutation['killed']}/{mutation['total']}")
        if cases:
            parts.append(f"reach {sum(1 for c in cases if c.get('reached'))}/{len(cases)}")
            parts.append(f"ran and answered {sum(1 for c in ran if c.get('answered'))}/{len(ran)}")
        parts.append(f"model {row['model_s']:.1f} s, container {row['container_s']:.1f} s")
        lines.append(f"  {row['id']:<13} " + "; ".join(parts))
        for reason in report.get("reasons", [])[:2]:
            lines.append(f"      {reason[:150]}")
        for reason in row.get("repairs", [])[:2]:
            lines.append(f"      repaired: {reason[:150]}")
        if row["attempts"] > 1:
            for reason in row.get("first_failure", [])[:2]:
                lines.append(f"      first writing: {reason[:150]}")
        if row.get("why"):
            lines.append(f"      {row['why'][:150]}")
    passed = sum(1 for row in rows if row["status"] == "passed")
    lines.append(f"  passed {passed} of {len(rows)}; model calls {sum(r['calls'] for r in rows)}")
    return "\n".join(lines)
