"""The first metrics report (Phase 6): tool coverage %, and the feedback the traces already hold.

**Tool coverage %** (plan sections 32 and 36, the strategic fork): the share of the person's
requests handled with **zero model calls**. Every live top-level request the person typed or
spoke is put in exactly one kind, from stored columns only:

| kind | counted | covered | what it means |
|---|---|---|---|
| ``tool`` | yes | **yes** | a TOOL or ACTION ran, no model anywhere in its tree |
| ``rule`` | yes | **yes** | answered by a rule ("what can you do", this session) |
| ``assisted`` | yes | no | a capability ran after a model call (interpreter, ...) |
| ``model`` | yes | no | a model answered |
| ``cache`` | yes | **no** | a model's earlier answer served again (never coverage) |
| ``asked`` | yes | no | a question back: a missing parameter, a close call |
| ``unmet`` | yes | no | nothing did it: the wish list, or no model available |
| ``stopped`` | yes | no | declined at the gate, blocked, cancelled |
| ``failed`` | yes | no | tried and did not work |
| ``dry_run`` | **no** | - | the person asked not to run it |
| ``unrecorded`` | **no** | - | before outcomes were recorded (migration 4) |

Left out of the person's mix and counted apart: vesper's own commands (``vesper undo``, index
runs, maintenance reports), ``vesper compare`` rows (measurement, not use) and ambient trigger
firings (the person asked for nothing; shown in their own table). A model call is any row in the
request's tree at a model tier (local, hosted, specialist, frontier); shadow runs are never part
of handling and are not counted. Imported history never enters (``traces_live``).

**Feedback** (deliverable 4): collection exists since Phases 0-4 (``:good``/``:bad``/``vesper
rate`` -> ``explicit_feedback``; the next request -> ``implicit_signals.next_request_after_s`` and
``re_asked``; ``vesper undo`` -> ``undone``); this is the analysis: re-ask rate by kind, explicit
ratings, the undo rate of every ACTION that ran, the confirmation gate's answers and the cache's
false hits, each with its count. From 2026-10-18 (feature 11 of the engineer features) a rating
says how it was given (``implicit_signals.rated_via``: key, button, command, voice; "unrecorded"
before), and the shadow runs a training set needs are counted against the answers sampled for
one (``decision_detail.shadow``).

Read-only and content-free: no request text, output, parameter or error is read. Off the
always-run path: ``vesper metrics`` only.
"""

import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

# ui*: the web page, typed or spoken into on the laptop or on the paired phone
PERSON = frozenset(
    {
        "cli",
        "shell",
        "voice",
        "hotkey",
        "ui",
        "ui_voice",
        "ui_remote",
        "ui_remote_voice",
        "signal",
        "telegram",
        "telegram_voice",
        "vscode",
    }
)
MODEL_TIERS = ("local", "hosted", "specialist", "frontier")
OWN_COMMANDS = frozenset(
    {
        "vesper.undo",
        "humanize.review",
        "profile.learn",
        "profile.review",
        "conversation.resume",  # the page's Continue: a press, read as context only
        "corpus.index",
        "conversations.index",
        "google.auth",
        "evals.run",
        "reader.teach",  # top-tier C3: the reader's teacher pass
        "factory.propose",
        "factory.approve",
        "factory.rollback",
        "remote.on",
        "remote.off",
        "remote.pair",
        "remote.voice_on",
        "remote.voice_off",
        "remote.stay",
        "remote.startup",
        "remote.revoke",
        "remote.push",
        "remote.passkey",
        "remote.app_setup",  # top-tier E6: the Android wrapper's kit
        "remote.app_build",  # and its build
        "preferences.train",  # top-tier C5: the reward head
        "inbox.capture",
        "recover.settle",  # W03: the owner settled an interrupted operation
    }
)
# recovered (W03): a retry that found the earlier, interrupted request's change in place and
# said so by rule, running nothing and calling no model
HANDLED = frozenset({"executed", "nothing_to_do", "answered", "recovered"})
# The gate's answers that ran nothing (safety/confirm.py): a no, nobody to ask, what always asks
# reached by voice or from the paired phone.
DECLINED = ("rejected", "no_terminal", "not_by_voice", "not_from_the_phone")
KINDS = ("tool", "rule", "assisted", "model", "cache", "asked", "unmet", "stopped", "failed")
COVERED = frozenset({"tool", "rule"})
EXCLUDED = ("dry_run", "unrecorded")
# The plan's fork (section 36): above 40% lean into Flywheel A; below 15% Flywheel B matters more.
FORK = ((0.40, "above 40%: lean into Flywheel A, the model tier a genuine fallback"),
        (0.15, "15-40%: balanced, both flywheels as planned"),
        (0.0, "below 15%: the mix is open-ended reasoning, Flywheel B matters more"))  # fmt: skip

# Content-free columns only: never raw_text, output_text, params_json, error or outcome_reason.
_ROWS_SQL = (
    "SELECT id, ts, entry_point, route, outcome, executed, tier, cost_usd, latency_ms_total, "
    "json_extract(latency_by_stage, '$.\"12_confirmation\"') AS confirm_ms, "
    "explicit_feedback, undone, escalated, repaired, "
    "json_extract(implicit_signals, '$.rated_via') AS rated_via, "
    "json_extract(decision_detail, '$.shadow.sampled') AS shadow_sampled, "
    "json_extract(decision_detail, '$.shadow.why') AS shadow_why, "
    "(SELECT count(*) FROM traces s WHERE s.parent_id = traces_live.id AND s.is_shadow = 1) "
    "AS shadows, "
    "json_extract(implicit_signals, '$.re_asked') AS re_asked, "
    "json_extract(implicit_signals, '$.compare') IS NOT NULL AS compare, "
    "json_extract(side_effect_detail, '$.gate.required') AS gate_required, "
    "json_extract(side_effect_detail, '$.gate.answer') AS gate_answer, "
    # The talk plan's measures (2026-12-18): fixed labels, counts and booleans out of the
    # stored detail. The reading's notes are tested for vesper's own rule names in SQL and
    # never returned (a note can hold an error's message).
    "resolution_path, "
    "json_extract(decision_detail, '$.interpreter.kind') AS reading, "
    "json_extract(decision_detail, '$.interpreter.form') AS reading_form, "
    "json_extract(decision_detail, '$.interpreter.words') AS reading_words, "
    "instr(coalesce(json_extract(decision_detail, '$.interpreter.notes'), ''), "
    "'\"rule: missing') > 0 AS reading_template, "
    "(instr(coalesce(json_extract(decision_detail, '$.interpreter.notes'), ''), '\"rule: ') > 0 "
    "AND instr(coalesce(json_extract(decision_detail, '$.interpreter.notes'), ''), "
    "'\"rule: missing') = 0) AS reading_rule, "
    "json_extract(decision_detail, '$.screen') IS NOT NULL AS screen, "
    "json_extract(decision_detail, '$.screen.steps') AS screen_steps, "
    "json_extract(decision_detail, '$.screen.refused.why') AS screen_refused, "
    "json_extract(decision_detail, '$.screen.refused.kinds') AS screen_refused_kinds, "
    "json_extract(decision_detail, '$.plan.outcome') AS plan_outcome, "
    "json_extract(decision_detail, '$.conversation.shown') AS conv_shown, "
    "json_extract(decision_detail, '$.conversation.withheld') AS conv_withheld, "
    "instr(coalesce(json_extract(side_effect_detail, '$.moods'), ''), '\"instruction\"') > 0 "
    "AS instructed "
    "FROM traces_live WHERE parent_id IS NULL AND ts >= ? ORDER BY ts"
)
# A helper model call's refusals (P0): where the gate refused it and the kinds, in counts.
_REFUSED_SQL = (
    "SELECT parent_id, json_extract(params_json, '$.refused') AS refused FROM traces_live "
    "WHERE parent_id IS NOT NULL AND ts >= ? AND json_extract(params_json, '$.refused') "
    "IS NOT NULL"
)
# Whether any row of a request's tree ran at a model tier (MODEL_TIERS), grandchildren included.
_MODEL_CALLS_SQL = (
    "WITH RECURSIVE tree(root, id) AS ("
    "SELECT id, id FROM traces_live WHERE parent_id IS NULL AND ts >= ? "
    "UNION ALL SELECT tree.root, t.id FROM traces_live t JOIN tree ON t.parent_id = tree.id) "
    "SELECT tree.root, max(coalesce(t.tier, '') IN "
    "('local', 'hosted', 'specialist', 'frontier')) AS model_calls "
    "FROM tree JOIN traces_live t ON t.id = tree.id GROUP BY tree.root"
)


def load(conn: Any, since: float = 0.0) -> list[dict[str, Any]]:
    """Every live top-level request since ``since``, with whether its tree called a model.

    Content-free columns only; the recursive walk reaches grandchildren (an interpreter's own
    provider attempts), and ``traces_live`` leaves shadow rows out.
    """
    called = {row[0]: bool(row[1]) for row in conn.execute(_MODEL_CALLS_SQL, (since,))}
    rows = conn.execute(_ROWS_SQL, (since,)).fetchall()
    return [dict(row) | {"model_calls": called.get(row["id"], False)} for row in rows]


def refused_calls(conn: Any, since: float = 0.0) -> dict[str, list[dict[str, Any]]]:
    """Each request's helper model calls the gate refused (P0): the request's id to the
    refusals' details (where, the level, the kinds in counts). No words: only that field of
    the helper rows is read."""
    found: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for parent, refused in conn.execute(_REFUSED_SQL, (since,)):
        try:
            items = json.loads(refused)
        except (TypeError, ValueError):
            continue
        found[parent].extend(item for item in items if isinstance(item, dict))
    return dict(found)


def kind(row: Mapping[str, Any]) -> str:
    """One request's kind (the module docstring's table). Pure: tests hand it rows."""
    executed = row.get("executed") or ""
    if executed in OWN_COMMANDS or executed.startswith("maintenance."):
        return "own_command"
    if row.get("compare"):
        return "compare"
    outcome = row.get("outcome")
    if outcome is None:
        return "unrecorded"
    if outcome == "dry_run":
        return "dry_run"
    if row.get("route") == "cache":
        return "cache"
    if outcome in HANDLED:
        ran_capability = "@" in executed
        if row.get("model_calls"):
            return "assisted" if ran_capability and row.get("route") != "model" else "model"
        return "tool" if ran_capability or outcome == "nothing_to_do" else "rule"
    if outcome in {"needs_input", "ambiguous"}:
        return "asked"
    if outcome in {"no_capability", "unavailable"}:
        return "unmet"
    if outcome in {"declined", "blocked", "cancelled", "interrupted"}:
        return "stopped"  # interrupted (W03): a Ctrl+C or a crash; the row cannot tell which
    if outcome == "failed":
        return "failed"
    return "unrecorded"  # an outcome this code does not know: never guessed into a kind


@dataclass(slots=True)
class Coverage:
    """Tool coverage over a set of the person's requests."""

    counts: Counter = field(default_factory=Counter)

    @property
    def denominator(self) -> int:
        return sum(self.counts[k] for k in KINDS)

    @property
    def covered(self) -> int:
        return sum(self.counts[k] for k in COVERED)

    @property
    def rate(self) -> float | None:
        return self.covered / self.denominator if self.denominator else None

    @property
    def handled(self) -> int:
        return sum(self.counts[k] for k in ("tool", "rule", "assisted", "model", "cache"))

    @property
    def rate_of_handled(self) -> float | None:
        return self.covered / self.handled if self.handled else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "requests": self.denominator,
            "covered": self.covered,
            "tool_coverage": _round(self.rate),
            "handled": self.handled,
            "coverage_of_handled": _round(self.rate_of_handled),
            "kinds": {k: self.counts[k] for k in (*KINDS, *EXCLUDED)},
        }


def fork(rate: float | None) -> str:
    if rate is None:
        return "no requests to measure"
    return next(text for floor, text in FORK if rate > floor or floor == 0.0)


@dataclass(slots=True)
class MetricsReport:
    since: date | None
    until: date
    overall: Coverage
    weeks: list[tuple[date, Coverage]]
    ambient: Counter
    excluded: Counter
    feedback: dict[str, Any]
    latency: dict[str, Any]
    cost: dict[str, Any]
    days_used: int
    understanding: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat(),
            "days_used": self.days_used,
            "coverage": self.overall.as_dict() | {"fork": fork(self.overall.rate)},
            "weeks": [{"week_of": start.isoformat()} | c.as_dict() for start, c in self.weeks],
            "ambient": dict(sorted(self.ambient.items())),
            "left_out": dict(sorted(self.excluded.items())),
            "feedback": self.feedback,
            "latency_ms": self.latency,
            "cost": self.cost,
            "understanding": self.understanding,
        }


def build(
    rows: Sequence[Mapping[str, Any]],
    *,
    since: date | None = None,
    today: date,
    undo_by_capability: Mapping[str, tuple[int, int]] | None = None,
    refused_calls: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
) -> MetricsReport:
    """The report from ``load``'s rows (and ``refused_calls``'s). Pure: tests hand it rows."""
    overall = Coverage()
    by_week: dict[date, Coverage] = defaultdict(Coverage)
    ambient: Counter = Counter()
    excluded: Counter = Counter()
    kinds: dict[str, str] = {}
    days: set[date] = set()
    for row in rows:
        what = kind(row)
        kinds[row["id"]] = what
        if what in {"own_command", "compare"}:
            excluded[what] += 1
            continue
        if row.get("entry_point") not in PERSON:
            ambient[f"{_ambient_name(row)}: {what}"] += 1
            continue
        day = datetime.fromtimestamp(row["ts"]).date()
        days.add(day)
        overall.counts[what] += 1
        by_week[day - timedelta(days=day.weekday())].counts[what] += 1
    person = [r for r in rows if kinds[r["id"]] in KINDS and r.get("entry_point") in PERSON]
    return MetricsReport(
        since=since,
        until=today,
        overall=overall,
        weeks=sorted(by_week.items()),
        ambient=ambient,
        excluded=excluded,
        feedback=feedback(person, kinds, undo_by_capability or {}),
        latency=latency(person, kinds),
        cost=cost(rows),
        days_used=len(days),
        understanding=understanding(person, refused_calls or {}),
    )


def feedback(
    rows: Iterable[Mapping[str, Any]],
    kinds: Mapping[str, str],
    undo_by_capability: Mapping[str, tuple[int, int]],
) -> dict[str, Any]:
    """Explicit ratings, re-asks, the gate's answers and cache false hits, each with its n."""
    rows = list(rows)
    rated = [r for r in rows if r.get("explicit_feedback") in (1, -1)]
    answers = [r for r in rows if kinds[r["id"]] in {"model", "cache"}]
    reasked = [r for r in answers if r.get("re_asked")]
    cache = [r for r in rows if kinds[r["id"]] == "cache"]
    asked = [r for r in rows if r.get("gate_required") in (1, True)]
    answered_at_gate = Counter(str(r.get("gate_answer")) for r in asked)
    drawn = [r for r in rows if r.get("shadow_sampled") is not None]
    return {
        "explicit": {
            "rated": len(rated),
            "good": sum(1 for r in rated if r["explicit_feedback"] == 1),
            "bad": sum(1 for r in rated if r["explicit_feedback"] == -1),
            "of_requests": len(rows),
            "via": dict(
                sorted(Counter(str(r.get("rated_via") or "unrecorded") for r in rated).items())
            ),
        },
        "shadows": {
            "written": sum(int(r.get("shadows") or 0) for r in rows),
            "drawn": len(drawn),  # answers whose draw is on their row (from 2026-10-18)
            "sampled": sum(1 for r in drawn if r["shadow_sampled"] in (1, True)),
            # C1 (2026-11-27): answers never drawn, by the reason on their row; a row from
            # before the reason was written is "unrecorded"
            "not_drawn": dict(
                sorted(
                    Counter(
                        str(r.get("shadow_why") or "unrecorded")
                        for r in rows
                        if kinds[r["id"]] == "model" and r.get("shadow_sampled") is None
                    ).items()
                )
            ),
        },
        "re_asked": {
            "model_answers": len(answers),
            "re_asked": len(reasked),
            "rate": _round(len(reasked) / len(answers)) if answers else None,
        },
        "cache": {
            "hits": len(cache),
            "false_hits": sum(
                1 for r in cache if r.get("re_asked") or r.get("explicit_feedback") == -1
            ),
        },
        "gate": {
            "asked": len(asked),
            "answers": dict(sorted(answered_at_gate.items())),
            "decline_rate": _round(sum(answered_at_gate[a] for a in DECLINED) / len(asked))
            if asked
            else None,
        },
        "undo": {
            capability: {"executed": ran, "undone": undone, "rate": _round(undone / ran)}
            for capability, (ran, undone) in sorted(undo_by_capability.items())
            if ran
        },
    }


# ------------------------------------------------------------------ the talk plan's measures
# documents/understanding-permission-memory-plan.md, step 1 (U0, P0, M0; 2026-12-18): how the
# reader, the screen route, the gate and the conversation memory treated the person's requests,
# counted from fixed labels and numbers on their rows. Section 1 of the plan is the baseline.
SENTENCE = frozenset({"chat", "wish"})  # a reading that answers with a sentence, running nothing
LONG_ENOUGH = 3  # words: "open excel" is an instruction, "ok go" is not counted as one
RAN = frozenset({"executed", "nothing_to_do", "recovered"})
RETRY_S = 90  # the next request at the same front door this soon after one that ran nothing


def understanding(
    rows: Sequence[Mapping[str, Any]], refused: Mapping[str, Sequence[Mapping[str, Any]]]
) -> dict[str, Any]:
    """The talk plan's measures over the person's requests. Pure: tests hand it rows."""
    from vesper.memory.conversation_memory import FAMILIES

    rows = sorted(rows, key=lambda r: float(r.get("ts") or 0.0))
    readings = [r for r in rows if r.get("reading")]
    template = [bool(r.get("reading_template")) for r in readings]
    instructions = [
        r for r in readings
        if r.get("reading_form") == "instruction"
        and int(r.get("reading_words") or 0) >= LONG_ENOUGH
    ]  # fmt: skip
    sentence = [r for r in instructions if r["reading"] in SENTENCE]
    screens = [r for r in rows if r.get("screen")]
    screen_kinds: Counter = Counter()
    for r in screens:
        if r.get("screen_refused"):
            screen_kinds.update(_kinds(r.get("screen_refused_kinds")))
    ids = {r["id"] for r in rows}
    hit = {rid: found for rid, found in refused.items() if rid in ids}
    refused_kinds: Counter = Counter()
    refused_to: Counter = Counter()
    for found in hit.values():
        refused_kinds.update({k for item in found for k in (item.get("kinds") or {})})
        refused_to.update({str(item.get("to")) for item in found})
    remembered = [r for r in rows if r.get("conv_shown") is not None or r.get("conv_withheld")]
    return {
        "readings": len(readings),
        "reading_kinds": _tally(str(r["reading"]) for r in readings),
        "instructions": {
            "read": len(instructions),
            "answered_with_a_sentence": len(sentence),
            "by_the_model": sum(
                1 for r in sentence if not r.get("reading_template") and not r.get("reading_rule")
            ),
            "said_how_to_phrase_it": sum(1 for r in sentence if r.get("reading_template")),
            "a_rules_reply": sum(
                1 for r in sentence if r.get("reading_rule") and not r.get("reading_template")
            ),
            "form_unrecorded": sum(1 for r in readings if r.get("reading_form") is None),
        },
        "said_how_to_phrase_it": sum(template),
        "screen": {
            "read": len(screens),
            "planned": sum(1 for r in screens if int(r.get("screen_steps") or 0) > 0),
            "refused": _tally(str(r["screen_refused"]) for r in screens if r.get("screen_refused")),
            "kinds": dict(sorted(screen_kinds.items())),
        },
        "refused_calls": {
            "requests": len(hit),
            "kinds": dict(sorted(refused_kinds.items())),
            "to": dict(sorted(refused_to.items())),
        },
        "chosen_by_a_model": _tally(
            str(r.get("outcome")) for r in rows if r.get("resolution_path") == "model"
        ),
        "plans": _tally(str(r["plan_outcome"]) for r in rows if r.get("plan_outcome")),
        "memory": {
            "answers": len(remembered),
            "with_turns_withheld": sum(1 for r in remembered if int(r.get("conv_withheld") or 0)),
            "turns_shown": sum(int(r.get("conv_shown") or 0) for r in remembered),
            "turns_withheld": sum(int(r.get("conv_withheld") or 0) for r in remembered),
        },
        "quick_retries": _quick_retries(rows, FAMILIES),
    }


def _tally(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))


def _kinds(value: Any) -> set[str]:
    """The kinds named in a stored ``{"kind": count}`` (JSON text from SQLite, or a dict)."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return set()
    return set(value) if isinstance(value, dict) else set()


def _quick_retries(
    rows: Sequence[Mapping[str, Any]], families: Mapping[str, tuple[str, ...]]
) -> dict[str, int]:
    """Instructions that ran nothing, and how many the person followed at the same front door
    within ``RETRY_S``: a proxy for saying it again another way (an upper bound: some are new
    requests). Never a hello or an "okay", which the mood reader calls instructions."""
    group = [tuple(families.get(str(r.get("entry_point")), (str(r.get("entry_point")),)))
             for r in rows]  # fmt: skip
    tried = retried = 0
    for i, r in enumerate(rows):
        if not r.get("instructed") or r.get("outcome") in RAN:
            continue
        if r.get("reading_form") in ("acknowledgement", "greeting"):
            continue
        tried += 1
        later = next((rows[j] for j in range(i + 1, len(rows)) if group[j] == group[i]), None)
        if later is not None and float(later["ts"]) - float(r["ts"]) <= RETRY_S:
            retried += 1
    return {"instructions_that_ran_nothing": tried, "retried": retried, "within_s": RETRY_S}


def format_understanding(found: Mapping[str, Any]) -> list[str]:
    """The talk plan's lines (counts and fixed labels only)."""
    if not found:
        return []
    ins, screen, calls, memory = (found["instructions"], found["screen"], found["refused_calls"],
                                  found["memory"])  # fmt: skip
    retries = found["quick_retries"]

    def joined(counts: Mapping[str, int]) -> str:
        return ", ".join(f"{k.replace('_', ' ')} {n}" for k, n in counts.items()) or "-"

    refused = sum(screen["refused"].values())
    lines = [
        "",
        "understanding (the talk plan's measures: labels and counts, never words)",
        f"  the reader            {found['readings']} reading(s): {joined(found['reading_kinds'])}",
        f"  instructions answered with a sentence  {ins['answered_with_a_sentence']} of "
        f"{ins['read']} instruction(s) of {LONG_ENOUGH}+ words it read: by the model "
        f"{ins['by_the_model']}, said how to phrase it {ins['said_how_to_phrase_it']}, a rule's "
        f"reply {ins['a_rules_reply']}"
        + (
            f"; read before the form was recorded {ins['form_unrecorded']}"
            * bool(ins["form_unrecorded"])
        ),
        f"  said how to phrase it {found['said_how_to_phrase_it']} reply(ies) in all",
        f"  the screen            {screen['read']} read, {screen['planned']} planned"
        + (
            f"; refused {refused} ({joined(screen['refused'])}): {joined(screen['kinds'])}"
            if refused
            else ""
        ),  # fmt: skip
        f"  refused before sending  {calls['requests']} request(s)"
        + (f": {joined(calls['kinds'])} (to {joined(calls['to'])})" if calls["requests"] else ""),
        f"  chosen by a model     {joined(found['chosen_by_a_model'])}",
        f"  plans asked for       {joined(found['plans'])}",
        f"  conversation memory   {memory['answers']} answer(s): turns shown "
        f"{memory['turns_shown']}, withheld {memory['turns_withheld']} (in "
        f"{memory['with_turns_withheld']})",
        f"  quick retries         {retries['retried']} of "
        f"{retries['instructions_that_ran_nothing']} instruction(s) that ran nothing were "
        f"followed within {retries['within_s']} s",
    ]
    return lines


def undo_counts(conn: Any, since: float = 0.0) -> dict[str, tuple[int, int]]:
    """(ACTION runs that executed, of them undone), by capability, live only."""
    found: dict[str, tuple[int, int]] = {}
    for capability, ran, undone in conn.execute(
        "SELECT substr(executed, 1, instr(executed, '@') - 1), count(*), sum(undone) "
        "FROM traces_live WHERE parent_id IS NULL AND tier = 'action' AND outcome = 'executed' "
        "AND instr(executed, '@') > 0 AND ts >= ? GROUP BY 1",
        (since,),
    ):
        found[capability] = (int(ran), int(undone or 0))
    return found


def latency(rows: Iterable[Mapping[str, Any]], kinds: Mapping[str, str]) -> dict[str, Any]:
    """p50 and p95 by kind, without the person's own time at the confirmation gate."""
    by: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        total = row.get("latency_ms_total")
        if total is None:
            continue
        by[kinds[row["id"]]].append(max(0.0, float(total) - float(row.get("confirm_ms") or 0)))
    return {
        what: {"n": len(values), "p50": round(statistics.median(values)), "p95": _p95(values)}
        for what, values in sorted(by.items())
    }


def cost(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    spent = [float(r["cost_usd"]) for r in rows if r.get("cost_usd") is not None]
    return {"requests_with_cost": len(spent), "usd": round(sum(spent), 4)}


def history_projection(conn: Any, *, registry: Any, embedder: Any) -> dict[str, Any]:
    """The imported history decided again by today's rules: what share would a tool take?

    The owner's chat history is what they ask assistants, never what they asked vesper, so it
    never enters the live numbers above; it answers a different question, the plan's own: how
    much of this person's real mix could deterministic capabilities handle at all. Each
    distinct NORMAL question is resolved with its stored vector (``eval/replay.py``: no model,
    nothing written, nothing printed). A dispatch counts as zero-model only to a TOOL or an
    ACTION; and it is an upper bound, because whether each dispatch was *right* is unlabelled
    (the held-out slice, which draws 35 of its requests from this history, will say).
    """
    from vesper.eval import replay

    rows, seen = [], set()
    for row in conn.execute(
        "SELECT id, ts, raw_text, route, resolution_path, matched_capability, match_score, "
        "sensitivity, decision_detail, text_hash FROM traces WHERE is_bootstrap = 1 "
        "AND parent_id IS NULL AND raw_text IS NOT NULL AND raw_text != '' "
        "AND sensitivity = 'NORMAL' ORDER BY ts"
    ):
        item = dict(row)
        if item["text_hash"] not in seen:
            seen.add(item["text_hash"])
            rows.append(item)
    decided = replay.replay(rows, conn, registry=registry, embedder=embedder)
    classes = {spec.id: str(spec.capability_class) for spec in registry.specs}
    dispatched = Counter(r.now.capability for r in decided if r.now.capability)
    zero_model = sum(n for cap, n in dispatched.items() if classes.get(cap) in {"TOOL", "ACTION"})
    return {
        "questions": len(decided),
        "routes": dict(Counter(r.now.route for r in decided).most_common()),
        "dispatched": dict(dispatched.most_common()),
        "zero_model_dispatches": zero_model,
        "projected_coverage": _round(zero_model / len(decided)) if decided else None,
    }


def format_history(found: Mapping[str, Any]) -> str:
    routes = ", ".join(f"{k} {v}" for k, v in found["routes"].items())
    top = ", ".join(f"{k} {v}" for k, v in list(found["dispatched"].items())[:6])
    return "\n".join([
        f"your imported history, decided again by today's rules ({found['questions']} distinct "
        f"questions, {found.get('seconds', '?')} s)",
        f"  {_pct(found['projected_coverage'])} would go to a tool or an action with no model "
        f"({found['zero_model_dispatches']}): an upper bound, unlabelled",
        f"  routes: {routes}",
        f"  dispatched to: {top}",
    ])  # fmt: skip


def _ambient_name(row: Mapping[str, Any]) -> str:
    entry = str(row.get("entry_point") or "?")
    return entry.split(":", 1)[0] if ":" in entry else entry


def _p95(values: Sequence[float]) -> int:
    ordered = sorted(values)
    return round(ordered[max(0, round(0.95 * len(ordered)) - 1)])


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def format_report(report: MetricsReport) -> str:
    """Text for a person: the headline first, then what it is made of."""
    c = report.overall
    window = f"since {report.since}" if report.since else "all live history"
    lines = [
        f"tool coverage ({window}, to {report.until}; {report.days_used} day(s) with use)",
        f"  {_pct(c.rate)} of {c.denominator} request(s) handled with zero model calls "
        f"({c.covered}: {c.counts['tool']} by a capability, {c.counts['rule']} by a rule)",
        f"  {_pct(c.rate_of_handled)} of the {c.handled} that were handled at all",
        f"  fork: {fork(c.rate)}",
        "",
        "  what the requests became",
    ]
    for what in KINDS:
        share = c.counts[what] / c.denominator if c.denominator else None
        lines.append(f"    {what:9} {c.counts[what]:5}  {_pct(share)}")
    lines.append(
        "    not counted: "
        + ", ".join(f"{k} {c.counts[k]}" for k in EXCLUDED)
        + "".join(f", {k} {n}" for k, n in sorted(report.excluded.items()))
    )
    if report.weeks:
        lines += ["", "  by week     requests  coverage"]
        for start, week in report.weeks:
            lines.append(f"    {start}  {week.denominator:8}  {_pct(week.rate)}")
    if report.ambient:
        lines += ["", "  ambient (the person asked for nothing; not in the numbers above)"]
        lines += [f"    {name:28} {n}" for name, n in sorted(report.ambient.items())]
    fb = report.feedback
    lines += [
        "",
        "feedback",
        f"  explicit ratings      {fb['explicit']['rated']} of {fb['explicit']['of_requests']} "
        f"requests ({fb['explicit']['good']} good, {fb['explicit']['bad']} bad)"
        + (
            ": by " + ", ".join(f"{via} {n}" for via, n in fb["explicit"]["via"].items())
            if fb["explicit"]["via"]
            else ""
        ),
        f"  shadow runs           {fb['shadows']['written']} written; "
        f"{fb['shadows']['sampled']} of {fb['shadows']['drawn']} answers sampled since the "
        "draw is recorded" + _never_drawn(fb["shadows"].get("not_drawn") or {}),
        f"  re-asked              {fb['re_asked']['re_asked']} of "
        f"{fb['re_asked']['model_answers']} model answers ({_pct(fb['re_asked']['rate'])})",
        f"  cache                 {fb['cache']['hits']} hit(s), {fb['cache']['false_hits']} false",
        f"  confirmation gate     asked {fb['gate']['asked']} time(s): "
        + (", ".join(f"{a} {n}" for a, n in fb["gate"]["answers"].items()) or "-")
        + f" (declined {_pct(fb['gate']['decline_rate'])})",
        "  undo, by action that ran",
    ]
    lines += [
        f"    {cap:24} {u['undone']} of {u['executed']} undone ({_pct(u['rate'])})"
        for cap, u in fb["undo"].items()
    ] or ["    no action has run"]
    lines += ["", "latency without the person's time at the gate (ms)"]
    lines += [
        f"  {what:9} n {v['n']:4}   p50 {v['p50']:7}   p95 {v['p95']:7}"
        for what, v in report.latency.items()
    ]
    lines += ["", f"model spend in the window: ${report.cost['usd']:.4f} "
              f"over {report.cost['requests_with_cost']} costed request(s)"]  # fmt: skip
    lines += format_understanding(report.understanding)
    return "\n".join(lines)


def _never_drawn(found: Mapping[str, int]) -> str:
    """C1: answers never drawn for a shadow, and why (a fixed word each)."""
    if not found:
        return ""
    reasons = ", ".join(f"{why} {n}" for why, n in found.items())
    return f"; never drawn: {sum(found.values())} ({reasons})"


def _pct(value: float | None) -> str:
    return "  -  " if value is None else f"{value * 100:5.1f}%"


def as_json(report: MetricsReport) -> str:
    return json.dumps(report.as_dict(), indent=2, sort_keys=True)
