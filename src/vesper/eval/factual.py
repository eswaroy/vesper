"""The trusted-sources slice: `vesper eval --reference [--live]` (2026-10-24, core/factual.py).

Offline: the necessity gate on questions labelled by whether a reference can settle them (a
question that should not be sent and is, is the failure that matters). Live: every fact asked
twice through the free-tier ladder, **with the sources** (the real gate, sources, verified call)
and **without them** (the same persona, the question alone), and each answer's text checked for
the fact. Paced for the free tiers; NORMAL content only.
"""

import re
import statistics
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "reference.yaml"
_BETWEEN_DIGITS = re.compile(r"(?<=\d)[\s,  ](?=\d)")


def load_slice(path: Path = SLICE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def holds(text: str, phrases: Sequence[str]) -> bool:
    """Whether the answer states one of the phrases; digits compared without the spaces or
    commas a source or a model puts between them."""
    flat = _BETWEEN_DIGITS.sub("", text).lower()
    return any(_BETWEEN_DIGITS.sub("", phrase).lower() in flat for phrase in phrases)


def score_gate(slice_: dict[str, Any]) -> dict[str, Any]:
    from vesper.core.factual import needed
    from vesper.core.sources import LOOKUP_SOURCES

    gate = slice_["gate"]
    sent = [q for q in gate["ground"] if needed(q, on=LOOKUP_SOURCES)[0] is not None]
    leaked = [q for q in gate["keep"] if needed(q, on=LOOKUP_SOURCES)[0] is not None]
    facts = [f for f in slice_["facts"] if needed(f["question"], on=LOOKUP_SOURCES)[0]]
    return {"ground": (len(sent), len(gate["ground"])), "keep_sent": leaked,
            "keep": (len(gate["keep"]) - len(leaked), len(gate["keep"])),
            "facts_through": (len(facts), len(slice_["facts"]))}  # fmt: skip


def format_gate(scored: dict[str, Any]) -> str:
    lines = [
        "trusted sources, the gate (golden/reference.yaml, rules only)",
        "  questions of fact sent to the sources   {}/{}".format(*scored["ground"]),
        "  questions kept from them                {}/{}".format(*scored["keep"]),
        "  slice facts the gate lets through       {}/{}".format(*scored["facts_through"]),
    ]
    lines += [f"  SENT, should not be: {q!r}" for q in scored["keep_sent"]]
    return "\n".join(lines)


def live(slice_: dict[str, Any], runtime: Any, *, pace_s: float = 4.5,
         sleep: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:  # fmt: skip
    """Each fact with the sources and without them; per fact what each answer holds."""
    from dataclasses import replace

    from vesper.core import factual
    from vesper.core.cascade import Check
    from vesper.core.persona import PERSONA
    from vesper.core.sources import LOOKUP_SOURCES
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    gate = EgressGate(Redactor())
    rows: list[dict[str, Any]] = []
    for fact in slice_["facts"]:
        question, phrases = fact["question"], fact["contains"]
        row: dict[str, Any] = {"id": fact["id"]}
        started = time.perf_counter()
        need, why = factual.needed(question, on=LOOKUP_SOURCES)
        if need is None:
            row |= {"gate": False, "why": why}
        else:
            excerpts, report, fetch_ms = factual.gather(need)
            kept, _ = factual.admissible(excerpts, gate)
            found = factual.answer(question, kept, providers=runtime.ladder,
                                   runtime_for=lambda rungs: replace(runtime, ladder=list(rungs)),
                                   preamble=PERSONA)  # fmt: skip
            reached = sorted(name for name, how in report.items() if "error" not in how)
            row |= {"gate": True, "sources": list(need.sources), "excerpts": len(kept),
                    "fetch_ms": round(fetch_ms), "status": found.status,
                    "cited": len(found.cited), "right": holds(found.text, phrases),
                    "sources_hold": any(holds(e["text"], phrases) for e in kept),
                    "reached": reached}  # fmt: skip
        row["ms"] = round((time.perf_counter() - started) * 1000)
        sleep(pace_s)
        started = time.perf_counter()
        plain = runtime.complete(
            [{"role": "system", "content": PERSONA}, {"role": "user", "content": question}],
            lambda text: Check(bool(text.strip()), "an answer", value=text.strip()),
            max_tokens=factual.MAX_TOKENS,
        )  # fmt: skip
        value = str(plain.result.value) if plain.result is not None and plain.result.succeeded \
            else ""  # fmt: skip
        row |= {"plain_right": holds(value, phrases), "plain_ms": round(
            (time.perf_counter() - started) * 1000), "plain_answered": bool(value)}  # fmt: skip
        rows.append(row)
        sleep(pace_s)
    return rows


def _p(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * len(ordered)) - 1))]


def format_live(rows: Sequence[dict[str, Any]]) -> str:
    through = [r for r in rows if r.get("gate")]
    grounded_ms = [r["ms"] for r in through]
    plain_ms = [r["plain_ms"] for r in rows if r.get("plain_answered")]
    fetch_ms = [r["fetch_ms"] for r in through]
    p50 = statistics.median(grounded_ms) if grounded_ms else 0
    plain_p50 = statistics.median(plain_ms) if plain_ms else 0
    fetch_p50 = statistics.median(fetch_ms) if fetch_ms else 0
    both = [r for r in through if r.get("plain_answered")]
    wins = [r["id"] for r in both if r["right"] and not r["plain_right"]]
    losses = [r["id"] for r in both if r["plain_right"] and not r["right"]]
    lines = [
        "trusted sources, live (each fact with the sources, then without them; free tier)",
        f"  facts                                {len(rows)}",
        f"  through the gate                     {len(through)}",
        f"  sources held the fact                {sum(r['sources_hold'] for r in through)}",
        f"  right with the sources               {sum(r['right'] for r in through)}"
        f"   (cited a source: {sum(1 for r in through if r['cited'])})",
        f"  right without them                   {sum(r['plain_right'] for r in rows)}",
        f"  right only with the sources          {len(wins)}  {' '.join(wins)}",
        f"  right only without them              {len(losses)}  {' '.join(losses)}",
        f"  with the sources, ms p50/p95         {p50:.0f} / {_p(grounded_ms, 0.95):.0f}"
        f"  (sources alone p50 {fetch_p50:.0f})",
        f"  without them, ms p50/p95             {plain_p50:.0f} / {_p(plain_ms, 0.95):.0f}",
    ]  # fmt: skip
    return "\n".join(lines)


__all__ = ["format_gate", "format_live", "holds", "live", "load_slice", "score_gate"]
