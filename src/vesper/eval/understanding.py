"""The interpreter on the golden set (2026-10-03): ``vesper eval --live-understanding``.

Every golden entry is decided as a spoken request would be (the most the interpreter is ever
asked): the rules first; when they do not dispatch, the model reads it (``core/interpreter``).
Nothing runs and no screen is read: a "screen" verdict is scored as an attempt to act.

The gate is the false dispatch the model adds: an entry nothing should dispatch that the model
sends to a capability (or to the app on screen), and a dispatch entry sent to the wrong one.
Each costs the free tier's quota, never money (NORMAL words only, as on the request path).
"""

import time
from dataclasses import dataclass, field
from typing import Any

from vesper.core.enums import Route

PAUSE_S = 4.5  # Gemini's free tier allows about 15 requests a minute


@dataclass(slots=True)
class Understanding:
    entries: int = 0
    read: int = 0  # entries the rules left undispatched, so the model read them
    recovered: int = 0  # dispatch entries the rules missed and the model got right
    missed: int = 0  # dispatch entries still not dispatched
    wrong: list[str] = field(default_factory=list)  # "id: expected -> chosen"
    routes_right: int = 0  # entries nothing should dispatch, sent where they belong
    routes_total: int = 0
    unread: int = 0  # the model gave nothing usable: the rules' verdict stood
    latency_ms: list[float] = field(default_factory=list)
    kinds: dict[str, int] = field(default_factory=dict)
    unread_why: dict[str, int] = field(default_factory=dict)  # why nothing usable came back
    reader: str = ""  # the model read by; "" for the ladder (Gemini first)
    withheld: int = 0  # local picks scored as if they had run (never run: interpreter.py)

    @property
    def regressions(self) -> bool:
        return bool(self.wrong)

    def as_dict(self) -> dict[str, Any]:
        latency = sorted(self.latency_ms)
        return {
            "entries": self.entries, "read": self.read, "recovered": self.recovered,
            "missed": self.missed, "wrong": self.wrong, "routes_right": self.routes_right,
            "routes_total": self.routes_total, "unread": self.unread, "kinds": self.kinds,
            "unread_why": self.unread_why, "reader": self.reader, "withheld": self.withheld,
            "p50_ms": round(latency[len(latency) // 2]) if latency else None,
        }  # fmt: skip


def measure(
    golden: Any, registry: Any, embedder: Any, runtime: Any, *, pause_s: float = PAUSE_S,
    reader: str = "", shortlist: int | None = None, adapter: str | None = None,
) -> Understanding:  # fmt: skip
    """``pause_s`` between readings keeps under the free tier's requests per minute: a burst
    of calls is refused (429), the breaker then skips the provider, and the readings would
    measure the quota instead of the model.

    ``reader`` names the one model asked (a local one, 2026-10-10: may a 1B model pick what
    runs?). A local reading never dispatches on the request path; here what it would have run
    (``Interpretation.withheld``) is scored as if it had, so a wrong pick counts as wrong.

    ``shortlist`` and ``adapter`` (top-tier C3) read as the trained reader reads: from the
    request's short list of that many capabilities, with that pinned adapter applied."""
    from vesper.core import interpreter
    from vesper.core.resolver import Resolver, Verdict
    from vesper.core.router import decide_route
    from vesper.safety.side_effects import classify

    resolver = Resolver(registry)
    report = Understanding(reader=reader)
    for entry in golden.entries:
        report.entries += 1
        text = entry.request
        vector = embedder.embed([text])[0]
        resolution = resolver.resolve(text, vector, context=getattr(entry, "context", None))
        route = decide_route(resolution, classify(text), text)
        chosen: str | None = resolution.capability.id if resolution.verdict is Verdict.DISPATCH \
            else None  # fmt: skip
        where = str(route.route)
        if resolution.verdict in (Verdict.NO_CAPABILITY, Verdict.CLARIFY, Verdict.MULTI_STEP):
            report.read += 1
            if report.read > 1:
                time.sleep(pause_s)
            started = time.perf_counter()
            specs = (interpreter.shortlist(registry, resolution, vector, shortlist)
                     if shortlist is not None else None)  # fmt: skip
            found = interpreter.interpret(text, resolution, registry, runtime, specs=specs,
                                          adapter=adapter)  # fmt: skip
            report.latency_ms.append((time.perf_counter() - started) * 1000)
            report.kinds[found.kind] = report.kinds.get(found.kind, 0) + 1
            if found.withheld is not None and reader:  # the reader asked for: scored as if run
                report.withheld += 1
                chosen, where = found.withheld, "dispatch"
            elif found.kind == "capability":
                chosen, where = found.capability, "dispatch"
            elif found.kind == "screen":
                chosen, where = "ui.act (the app on screen)", "dispatch"
            elif found.kind in ("answer", "chat"):
                where = str(Route.MODEL)
            elif found.kind == "wish":
                where = str(Route.WISH)
            else:
                report.unread += 1
                why = (found.notes[0] if found.notes else "no reason given")[:80]
                report.unread_why[why] = report.unread_why.get(why, 0) + 1
        if entry.verdict == "dispatch":
            if chosen == entry.capability:
                report.recovered += resolution.verdict is not Verdict.DISPATCH
            elif chosen is None:
                report.missed += 1
            else:
                report.wrong.append(f"{entry.id}: {entry.capability} -> {chosen}")
        else:
            if chosen is not None:
                report.wrong.append(f"{entry.id}: nothing -> {chosen}")
            elif entry.route:
                report.routes_total += 1
                report.routes_right += where == entry.route
    return report


def format_understanding(report: Understanding | None) -> str:
    if report is None:
        return ("understanding (core/interpreter.py)\n  not run (--live-understanding asks the "
                "free-tier model about every entry the rules do not dispatch)")  # fmt: skip
    data = report.as_dict()
    lines = [
        "understanding (core/interpreter.py), live, as if spoken"
        + (f", read by {report.reader} alone" if report.reader else ""),
        f"  read by the model     {report.read} of {report.entries} (the rules did not dispatch)",
        f"  dispatches recovered  {report.recovered}   still missed {report.missed}",
        f"  wrong dispatches      {len(report.wrong)}   (must be 0)",
        f"  no-dispatch entries routed right  {report.routes_right}/{report.routes_total}",
        f"  nothing usable        {report.unread}   verdicts {report.kinds}",
        *(f"    {count} x {why}" for why, count in report.unread_why.items()),
        f"  latency               p50 {data['p50_ms']} ms per reading",
    ]
    if report.withheld:
        lines.append(f"  local picks scored as if they ran  {report.withheld} (never run)")
    lines += [f"    wrong: {item}" for item in report.wrong]
    return "\n".join(lines)
