"""Write imported history into the trace store.

Each ImportedRequest becomes:
- a parent trace: ``entry_point = import:<source>``, ``is_bootstrap = 1``, the request
  text, the final answer as ``output_text``, and the signals derived from the export;
- one child trace per tool the assistant used (``executed = <source>/tool/<name>``),
  mirroring the provider-attempt rows of live requests.

The same egress-gate classification used for live requests runs here, locally: CRITICAL
values (credentials, card, Aadhaar, PAN, SSN) are masked before anything is stored, in
both the question and the answer. Nothing is sent anywhere.

Re-running an import is safe: trace ids derive from the export's own message ids, and
traces that already exist are skipped. Two requests in one run that reduce to the same
id are counted and reported, never silently merged.
"""

import hashlib
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from vesper.core.enums import RetentionClass
from vesper.memory.bootstrap import ImportedRequest, stable_id
from vesper.memory.traces import Embedder, TraceRecord, TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate, exceeds


@dataclass(slots=True)
class ImportReport:
    source: str
    requests_found: int = 0
    imported: int = 0
    already_present: int = 0
    duplicate_ids: int = 0
    tool_calls: int = 0
    failed: int = 0
    first_ts: float | None = None
    last_ts: float | None = None
    sensitivity: Counter[str] = field(default_factory=Counter)
    signals: Counter[str] = field(default_factory=Counter)
    embedded: int = 0
    seconds: float = 0.0


def entry_point_for(source: str) -> str:
    return f"import:{source}"


def import_requests(
    requests: Iterable[ImportedRequest],
    *,
    source: str,
    writer: TraceWriter | None,
    store: TraceStore | None,
    gate: EgressGate,
    dry_run: bool = False,
) -> ImportReport:
    """Build and submit traces. With ``dry_run`` nothing is written; the report is the same."""
    started = time.perf_counter()
    report = ImportReport(source=source)
    existing = store.ids_for_entry_point(entry_point_for(source)) if store else set()
    seen: set[str] = set()

    for request in requests:
        report.requests_found += 1
        records = build_records(request, gate)
        parent = records[0]
        report.first_ts = min(filter(None, (report.first_ts, request.ts)))
        report.last_ts = max(filter(None, (report.last_ts, request.ts)))
        report.sensitivity[str(parent.sensitivity)] += 1
        report.signals.update(k for k in request.signals if not k.endswith("_s"))  # flags only

        if parent.id in existing:
            report.already_present += 1
            continue
        if parent.id in seen:
            # Two requests that reduce to one id would silently become one trace, and
            # the second would look like it had already been imported. Say so instead.
            report.duplicate_ids += 1
            continue
        seen.add(parent.id)
        report.imported += 1
        report.tool_calls += len(records) - 1
        if not dry_run and writer is not None:
            for record in records:
                writer.submit(record)

    if not dry_run and writer is not None:
        writer.flush()
        stats = writer.stats()
        report.failed = stats.get("failed", 0) + stats.get("dropped", 0)
    report.seconds = time.perf_counter() - started
    return report


def build_records(request: ImportedRequest, gate: EgressGate) -> list[TraceRecord]:
    entry_point = entry_point_for(request.source)
    question = gate.classify(request.text)
    answer = gate.classify(request.answer) if request.answer else None
    level = question.level
    if answer is not None and exceeds(answer.level, level):
        level = answer.level  # a row is as sensitive as its most sensitive field

    session_id = stable_id("import", request.source, "conversation", request.conversation_id)
    parent = TraceRecord(
        id=stable_id("import", request.source, "message", request.message_id),
        entry_point=entry_point,
        is_bootstrap=True,
        ts=request.ts,
        session_id=session_id,
        raw_text=question.mask_critical(request.text),
        sensitivity=level,
        retention_class=RetentionClass(level.value),
        implicit_signals=dict(request.signals) or None,
    )
    if request.answer and answer is not None:
        masked_answer = answer.mask_critical(request.answer)
        parent.output_text = masked_answer
        parent.output_preview = masked_answer
        parent.output_hash = hashlib.sha256(masked_answer.encode("utf-8")).hexdigest()

    records = [parent]
    for call in request.tool_calls:
        records.append(
            TraceRecord(
                id=stable_id("import", request.source, "tool", request.message_id, call.call_id),
                entry_point=entry_point,
                is_bootstrap=True,
                parent_id=parent.id,
                session_id=session_id,
                ts=call.ts,
                executed=f"{request.source}/tool/{call.name}",
                error="tool reported an error" if call.is_error else None,
                sensitivity=level,
                retention_class=RetentionClass(level.value),
            )
        )
    return records


def embed_imported(
    store: TraceStore, embedder: Embedder, on_progress: Callable[[int, int], None] | None = None
) -> int:
    """Embed every trace still missing a vector (imports and any live traces)."""
    total = store.pending_embedding_count()
    if total == 0:
        return 0
    return store.embed_pending(
        embedder, on_progress=(lambda done: on_progress(done, total)) if on_progress else None
    )
