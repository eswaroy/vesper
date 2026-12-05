"""The reader's teacher (top-tier C3): Groq's gpt-oss-120b reads what no rule can label.

The owner's answer (2026-12-04): **Groq alone is the teacher, never Gemini**. It is asked exactly
what the interpreter asks (``interpreter.messages_for`` over the request's short list), its answer
held to ``interpreter.parse`` as on the request path, and it reads only the golden set's words and
the specs' anti-examples (``reader.needs_teacher``), never the owner's own requests. Words the
egress gate rates above NORMAL are never sent (the free tier is NORMAL only).

Paced for the free tier (``PACE_S``; Groq allows about 8,000 tokens a minute, a reading's prompt
is about 1,300), kept one line a reading in vesper's own data folder by the words' hash (never the
words), so a stopped pass resumes where it was. Persistent refusals stop the pass.
"""

import json
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.training import reader

TEACHER = "groq"  # the owner's answer, 2026-12-04: never Gemini
PACE_S = 10.0  # between readings: under Groq's free tier's tokens a minute
GIVE_UP_AFTER = 3  # refusals in a row (a 429, the breaker): the quota is spent, stop


class NotTheTeacher(ValueError):
    """A runtime that could ask anyone but Groq."""


@dataclass(slots=True)
class Taught:
    read: int = 0
    already: int = 0  # read by an earlier pass
    unusable: int = 0  # answered, but not a reading the interpreter would accept
    refused: int = 0  # no answer (quota, network): not kept, asked again next pass
    skipped: int = 0  # words above NORMAL: never sent
    stopped: bool = False  # the teacher kept refusing; the pass ended early

    def as_dict(self) -> dict[str, Any]:
        return {"read": self.read, "already": self.already, "unusable": self.unusable,
                "refused": self.refused, "skipped": self.skipped,
                "stopped": self.stopped}  # fmt: skip


def load(path: Path) -> dict[str, dict[str, Any]]:
    """Every reading kept, by the words' hash (the shape ``reader.build`` takes)."""
    found: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return found
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            found[row["key"]] = row["reading"]
    return found


def _only_groq(runtime: Any) -> None:
    providers = [config.name for config in runtime.ladder]
    if providers != [TEACHER]:
        raise NotTheTeacher(f"the teacher is {TEACHER} alone, not {providers}")


def _reading(parsed: Any) -> dict[str, Any]:
    if parsed.kind == "capability":
        return {"kind": "capability", "capability": parsed.capability}
    if parsed.kind in ("chat", "wish"):
        return {"kind": parsed.kind, "reply": parsed.reply}
    return {"kind": parsed.kind}


def teach(
    texts: Iterable[str], *, short: Callable[[str], Sequence[Any]], runtime: Any, path: Path,
    sleep: Callable[[float], None] = time.sleep, limit: int | None = None,
    progress: Callable[[Taught], None] | None = None,
    on_call: Callable[[Any, float], None] | None = None,
) -> Taught:  # fmt: skip
    """Ask the teacher about every text not yet read, ``PACE_S`` apart; keep each reading."""
    from vesper.core import interpreter
    from vesper.core.cascade import Check

    _only_groq(runtime)
    done = Taught()
    kept = load(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    asked = refusals = 0
    for text in texts:
        if reader.key(text) in kept:
            done.already += 1
            continue
        if reader._above_normal(text):
            done.skipped += 1
            continue
        if limit is not None and asked >= limit:
            break
        choices: Mapping[str, Any] = {spec.id: spec for spec in short(text)}

        def check(answer: str, text: str = text, choices: Mapping[str, Any] = choices) -> Check:
            parsed, why = interpreter.parse(answer, text, choices)
            if parsed is None:
                return Check(False, why, repairable=True)
            return Check(True, parsed.kind, value=parsed)

        if asked:
            sleep(PACE_S)
        asked += 1
        started = time.perf_counter()
        call = runtime.complete(interpreter.messages_for(text, choices.values()), check,
                                max_tokens=interpreter.MAX_TOKENS)  # fmt: skip
        if on_call is not None:  # every call is traced, answered or not (invariant 1)
            on_call(call, (time.perf_counter() - started) * 1000)
        result = call.result
        answered = result is not None and (bool(getattr(result, "outputs", ()))
                                           or result.config is not None)  # fmt: skip
        if not answered:
            done.refused += 1
            refusals += 1
            if refusals >= GIVE_UP_AFTER:
                done.stopped = True
                break
            continue
        refusals = 0
        if not result.succeeded or result.value is None:
            done.unusable += 1
            continue
        if result.config.name != TEACHER:  # the ladder is Groq alone; never trust a reading
            raise NotTheTeacher(f"a reading came from {result.config.name}")
        row = {"key": reader.key(text), "reading": _reading(result.value), "model": TEACHER,
               "ms": round((time.perf_counter() - started) * 1000)}  # fmt: skip
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        kept[row["key"]] = row["reading"]
        done.read += 1
        if progress is not None:
            progress(done)
    return done
