"""Synthetic rows for tests/test_conversation_resume.py."""

from vesper.memory import conversation_memory as memory
from vesper.memory.traces import TraceRecord, TraceWriter

NOW = 1_800_000_000.0


def answered(text, answer, *, ts, entry_point="ui", tier="hosted", sensitivity="NORMAL"):
    return TraceRecord(entry_point=entry_point, raw_text=text, output_text=answer, ts=ts,
                       route="model", outcome="answered", executed="gemini/flash-lite", tier=tier,
                       sensitivity=sensitivity)  # fmt: skip


def ran(text, capability, *, ts, entry_point="ui"):
    return TraceRecord(entry_point=entry_point, raw_text=text, ts=ts, route="tool",
                       outcome="executed", executed=f"{capability}@1.0.0",
                       matched_capability=capability, sensitivity="NORMAL")  # fmt: skip


def resume(trace_id, *, ts, entry_point="ui"):
    return memory.resume_record(trace_id, entry_point=entry_point, ts=ts)


def write(path, *records):
    with TraceWriter(path) as writer:
        for record in records:
            writer.submit(record)
    return path
