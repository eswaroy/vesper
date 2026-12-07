"""The trace explorer (plan section 26): one decision, replayed from its columns.

``vesper trace <id> --explain`` prints why a request went the way it did: triage, session,
resolution, the route, parameters, cost, confirmation, execution, verification, repair,
feedback and undo. **Every value printed is a stored column** (or a field inside one of the
JSON columns); nothing is recomputed. A recomputation would explain today's registry and
thresholds, not the ones in force when the request was made; if something cannot be explained
from the row, the schema is missing a column, and the fix is a migration (migration 10,
``decision_detail``, was the first such fix).

Also here: the failure view (``--failures --last 7d``), per-capability statistics
(``--capability X --stats``, or ``--stats`` for every capability), and a list of recent
requests. Aggregates read ``traces_live`` only, so imported history and shadow runs never count
(trace-instrumentation skill).

Reads only, through a connection opened read-only: an explorer that could write would be one
more thing to trust. ``show_text=False`` prints the decision without the person's words (the
request, parameter values, reasons that may quote a path or a file's content): the view to use
on the real store when the words are not needed.
"""

import json
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.memory.sqlite import Connection
from vesper.memory.traces import MIN_TRACE_PREFIX, AmbiguousTraceIdError, _decode

MAX_DEPTH = 4  # request -> composite step -> model call; deeper would be a bug to show anyway
_HIDDEN = "[hidden]"
_WINDOW = re.compile(r"(\d+)\s*([mhdw])")
_UNIT_S = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}


def parse_window(text: str) -> float:
    """Seconds in a window such as ``7d``, ``24h``, ``90m`` or ``2w``."""
    found = _WINDOW.fullmatch(text.strip().lower())
    if not found or int(found.group(1)) <= 0:
        raise ValueError(f"{text!r} is not a window like 7d, 24h, 90m or 2w")
    return int(found.group(1)) * _UNIT_S[found.group(2)]


# ------------------------------------------------------------------ reading
def find(conn: Connection, prefix: str) -> dict[str, Any] | None:
    """The trace whose id starts with ``prefix`` (at least four hex characters)."""
    prefix = prefix.strip().lower()
    if len(prefix) < MIN_TRACE_PREFIX or any(c not in "0123456789abcdef" for c in prefix):
        raise ValueError(
            f"a trace id is at least {MIN_TRACE_PREFIX} hexadecimal characters, got {prefix!r}"
        )
    rows = conn.execute(
        "SELECT * FROM traces WHERE id >= ? AND id < ? ORDER BY ts DESC LIMIT 2",
        (prefix, prefix + "g"),  # a range scan on the primary key; "g" sorts after "f"
    ).fetchall()
    if len(rows) > 1:
        raise AmbiguousTraceIdError(
            f"more than one trace starts with {prefix}; use more characters"
        )
    return _decode(rows[0]) if rows else None


def tree(conn: Connection, row: dict[str, Any], depth: int = 0) -> dict[str, Any]:
    """``row`` with its descendants under ``children``, oldest first."""
    children = []
    if depth < MAX_DEPTH:
        for child in conn.execute(
            "SELECT * FROM traces WHERE parent_id = ? ORDER BY ts", (row["id"],)
        ).fetchall():
            children.append(tree(conn, _decode(child), depth + 1))
    return {**row, "children": children}


def recent(conn: Connection, since: float, limit: int = 20) -> list[dict[str, Any]]:
    """The newest live top-level requests since ``since``, newest first."""
    rows = conn.execute(
        "SELECT * FROM traces_live WHERE parent_id IS NULL AND ts >= ? ORDER BY ts DESC LIMIT ?",
        (since, limit),
    ).fetchall()
    return [_decode(row) for row in rows]


def failures(conn: Connection, since: float) -> list[dict[str, Any]]:
    """Live requests that failed since ``since``, newest first.

    ``outcome = 'failed'`` only (migration 4): a question back, a refusal or a no at the gate is
    a designed outcome, not a failure. Rows from before migration 4 have no outcome and are not
    listed; their ``error`` meant something else.
    """
    rows = conn.execute(
        "SELECT * FROM traces_live WHERE parent_id IS NULL AND outcome = 'failed' AND ts >= ? "
        "ORDER BY ts DESC",
        (since,),
    ).fetchall()
    return [_decode(row) for row in rows]


def undo_summary(journal_path: Path, trace_id: str) -> Counter[str] | None:
    """How many journalled changes the request made, by status; None with no journal.

    Read-only, straight from the journal's own table: the journal is another store, and opening
    it through ``UndoJournal`` would create it where none exists.
    """
    if not journal_path.is_file():
        return None
    from vesper.memory import sqlite as db
    from vesper.safety.undo import open_read_only

    try:
        conn = open_read_only(journal_path)
    except (db.Error, db.StoreLockedError):
        return None
    try:
        rows = conn.execute(
            "SELECT status, reversible, count(*) FROM undo_journal WHERE trace_id = ? "
            "GROUP BY status, reversible",
            (trace_id,),
        ).fetchall()
    except db.Error:
        return None
    finally:
        conn.close()
    counts: Counter[str] = Counter()
    for status, reversible, n in rows:
        counts[status] += n
        if status == "done" and reversible:
            counts["undoable"] += n
    return counts


# ------------------------------------------------------------------ one decision
def explain(
    node: dict[str, Any], *, undo: Counter[str] | None = None, show_text: bool = True
) -> str:
    """The decision behind one trace, from its columns. ``node`` comes from ``tree``."""
    return "\n".join(_Explainer(node, undo, show_text).lines())


class _Explainer:
    def __init__(self, node: dict[str, Any], undo: Counter[str] | None, show_text: bool) -> None:
        self.row = node
        self.children = node.get("children", [])
        self.undo = undo
        self.show_text = show_text
        self.stages: dict[str, float] = node.get("latency_by_stage") or {}
        self.out: list[str] = []

    def text(self, value: Any) -> str:
        """A value that may carry the person's words or paths."""
        if value is None or value == "":
            return "-"
        return str(value) if self.show_text else _HIDDEN

    def heading(self, title: str, *stages: str) -> None:
        spent = [self.stages[name] for name in stages if name in self.stages]
        timing = f"{sum(spent):.1f} ms" if spent else ""
        self.out.append("")
        self.out.append(f"{title:<48}{timing:>14}".rstrip())

    def line(self, label: str, value: Any) -> None:
        self.out.append(f"  {label:<14} {value}")

    def lines(self) -> list[str]:
        self.header()
        self.triage()
        self.session()
        self.cache()
        self.resolution()
        self.files()
        self.parameters()
        self.cost()
        self.confirmation()
        self.execution()
        self.verification()
        self.goal()
        self.feedback()
        self.totals()
        return self.out

    # -------------------------------------------------------------- sections
    def header(self) -> None:
        row = self.row
        raw = row.get("raw_text")
        if raw is None:
            request = "-"
        elif self.show_text:
            request = json.dumps(raw, ensure_ascii=True)
        else:
            request = f"[hidden: {len(raw)} characters]"
        session = (row.get("session_id") or "-")[:8]
        flags = [flag for flag in ("is_bootstrap", "is_shadow") if row.get(flag)]
        self.out.append(f"TRACE    {row['id']}" + (f"  ({', '.join(flags)})" if flags else ""))
        if row.get("parent_id"):
            self.out.append(f"PARENT   {row['parent_id']}")
        self.out.append(f"REQUEST  {request}")
        self.out.append(f"ENTRY    {row['entry_point']} - session {session} - {_when(row['ts'])}")
        outcome = row.get("outcome") or "(not recorded: written before migration 4)"
        self.out.append(f"OUTCOME  {outcome}")
        if row.get("outcome_reason"):
            self.out.append(f"         {self.text(row['outcome_reason'])}")
        if row.get("error"):
            self.out.append(f"ERROR    {self.text(row['error'])}")
        route = row.get("route")
        if route is not None or row.get("propensity") is not None:
            propensity = row.get("propensity")
            shown = f"propensity {propensity:.2f}" if propensity is not None else "no propensity"
            self.out.append(f"ROUTE    {route or '-'}  ({shown})")
            reason = (row.get("decision_detail") or {}).get("route_reason")
            if reason:
                self.out.append(f"         {reason}")

    def triage(self) -> None:
        row = self.row
        self.heading("TRIAGE", "3_side_effects", "3_triage", "4_sensitivity")
        effects = row.get("side_effect_detail") or {}
        level = row.get("side_effect_level") or "-"
        if effects:
            declared = effects.get("declared") or "none"
            self.line(
                "side effects",
                f"{level}  (spec {declared}, words {effects.get('predicted', '-')}"
                + (", raised by the words" if effects.get("raised") else "")
                + f"; rules {effects.get('rules_version', '-')})",
            )
            if effects.get("moods"):
                self.line("moods", ", ".join(effects["moods"]))
            if effects.get("signals"):
                self.line("signals", ", ".join(effects["signals"]))
        else:
            self.line("side effects", level)
        detail = row.get("sensitivity_detail") or {}
        kinds = ", ".join(detail.get("kinds") or []) or "none found"
        rules = detail.get("personal_rules_version")
        self.line(
            "sensitivity",
            f"{row.get('sensitivity') or '-'}  ({kinds}"
            + (f"; personal rules {rules})" if rules else ")"),
        )
        if detail.get("sends_to"):
            self.line("sends to", ", ".join(detail["sends_to"]))
        if detail.get("egress_blocked"):
            self.line("egress", "blocked: what it would send is above the destination's ceiling")
        heads = (row.get("triage_detail") or {}).get("heads")
        if heads:
            for name, verdict in sorted(heads.items()):
                label = verdict.get("label", verdict.get("value"))
                probability = verdict.get("probability")
                shown = f"{probability:.2f}" if isinstance(probability, int | float) else ""
                self.line(name, f"{label}  {shown}".rstrip())
        elif row.get("task_type") or row.get("domain"):
            self.line("task", f"{row.get('task_type') or '-'} / {row.get('domain') or '-'}")
        else:
            self.line("heads", "none recorded (no triage bundle installed)")

    def session(self) -> None:
        self.heading("SESSION", "5_session", "5_references")
        self.line("session", self.row.get("session_id") or "-")
        references = (self.row.get("decision_detail") or {}).get("references")
        params = self.row.get("params_json") or {}
        levels = {1: "points at it", 2: "asked to repeat", 3: "named by name or type"}
        for reference in references or ():
            name = reference.get("parameter", "-")
            value = params.get(name) if name != "*" else "the whole last request"
            self.line(
                "from session",
                f"{name} = {self.text(value)}  ({reference.get('rung', '-')}, "
                f"{reference.get('kind', '-')} of {str(reference.get('from_trace', '-'))[:8]}; "
                f"level {reference.get('level', '-')}: "
                f"{levels.get(reference.get('level'), '-')})",
            )

    def cache(self) -> None:
        cache = (self.row.get("plan_json") or {}).get("cache")
        if not isinstance(cache, dict):
            return
        self.heading("CACHE", "2_cache", "2_cache_load")
        hit = cache.get("hit") or cache.get("tier")
        if self.row.get("route") == "cache":
            similarity = cache.get("similarity")
            self.line(
                "hit",
                f"{hit or '-'} tier"
                + (f", similarity {similarity:.4f}" if isinstance(similarity, int | float) else "")
                + f"; served the answer of {cache.get('source', '-')}"
                + f" by {cache.get('answered_by', '-')}",
            )
        else:
            self.line("result", cache.get("reason", "-"))

    def resolution(self) -> None:
        row = self.row
        detail = row.get("decision_detail") or {}
        if not detail.get("verdict") and row.get("match_score") is None:
            if row.get("resolution_path") or detail:
                self.heading("RESOLUTION")
                self.line("path", row.get("resolution_path") or "-")
            return
        self.heading("RESOLUTION", "6_resolution")
        candidates = detail.get("candidates")
        if candidates:
            for rank, (capability, score) in enumerate(candidates, start=1):
                self.out.append(f"  {rank}  {capability:<30} {score:.4f}")
        elif "candidates" in detail:  # decided without ranking: a repeat, or a trigger
            chosen_by = {"session": "the session (a repeat)", "trigger": "the trigger"}.get(
                str(row.get("resolution_path")), "something other than the resolver"
            )
            self.line("ranking", f"none: chosen by {chosen_by}, not by the resolver")
        else:  # a row from before migration 10: the columns hold the top two only
            # (until the 2026-10-03 review this `else` hung on `if trigger:` below, so every
            # request not fired by a trigger printed it too, with a false note)
            self.out.append(f"  1  {row.get('matched_capability') or '-':<30} "
                            f"{_num(row.get('match_score'))}")  # fmt: skip
            if row.get("match_runner_up"):
                self.out.append(
                    f"  2  {row['match_runner_up']:<30} gap {_num(row.get('match_gap'))}"
                )
            self.line(
                "note", "written before migration 10: the verdict and thresholds were not kept"
            )
        trigger = detail.get("trigger")
        if trigger:
            self.line(
                "trigger",
                f"{trigger.get('id', '-')} on {trigger.get('event', '-')}, depth "
                f"{trigger.get('depth', 0)}, {trigger.get('autonomy', '-')}",
            )
        words = detail.get("provenance")
        if isinstance(words, dict):  # W02, core/provenance.py: something was pasted
            score = words.get("typed_score")
            alone = "fired its trigger" if words.get("typed_trigger") else (
                f"scored {score:.4f}" if isinstance(score, int | float) else "scored -"
            )  # fmt: skip
            where = ("what the page or the window saw pasted" if words.get("known_by") ==
                     "front_door" else "what was pasted after the blank line")  # fmt: skip
            whose = (
                f"{where} chose it" if words.get("matched_in") == "pasted"
                else "the typed words chose it"
            )  # fmt: skip
            self.line("words", f"{whose} (the typed words alone {alone})")
        reading = detail.get("interpreter")
        if isinstance(reading, dict):  # core/interpreter.py read it after the rules
            if reading.get("rules_verdict"):
                self.line("rules alone", f"{reading['rules_verdict']}: "
                                         f"{reading.get('rules_reason', '-')}")  # fmt: skip
            chosen = f" -> {reading['capability']}" if reading.get("capability") else ""
            self.line("read by", f"a model ({reading.get('prompt', '-')}): "
                                 f"{reading.get('kind', '-')}{chosen}")  # fmt: skip
        choice = model_choice_line(detail)
        if choice:
            self.line("model", choice)
        screen = detail.get("screen")
        if isinstance(screen, dict):
            answered = ", answered about it" if screen.get("replied") else ""
            counts = f"{screen.get('controls', 0)} controls read, {screen.get('steps', 0)} step(s)"
            self.line("screen", f"{screen.get('app', '-')}: {counts} planned{answered}")
        if detail.get("verdict"):
            self.line("verdict", f"{detail['verdict']} (path {row.get('resolution_path') or '-'})")
            self.line("because", detail.get("reason", "-"))
        thresholds = detail.get("thresholds")
        if thresholds:
            self.line(
                "thresholds",
                f"floor {thresholds['floor']:.2f} - direct {thresholds['direct']:.2f} - "
                f"gap {thresholds['gap']:.2f}",
            )
        if isinstance(detail.get("lead"), (int, float)):  # C4: over the whole ranking
            self.line("lead", f"{detail['lead']:.3f} over the runner-up")
        if detail.get("triggers"):
            self.line("triggers", ", ".join(detail["triggers"]))
        held = detail.get("held_back") or {}
        if held.get("mood"):
            self.line("held back", "by mood: " + ", ".join(held["mood"]))
        if held.get("needs"):
            self.line("held back", "names nothing they need: " + ", ".join(held["needs"]))
        if held.get("rule"):
            self.line("held back", "by an anti-trigger rule: " + ", ".join(held["rule"]))

    def files(self) -> None:
        """Phase 5: what the owner's files said (decision_detail.corpus), from the row only."""
        corpus = (self.row.get("decision_detail") or {}).get("corpus")
        if not isinstance(corpus, dict):
            return
        self.heading("FILES", "7_retrieval")
        if corpus.get("error"):
            self.line("retrieval", f"failed ({corpus['error']}): answered without the files")
            return
        verdict = "used" if corpus.get("use") else "not used"
        self.line("gate", f"{verdict}: {corpus.get('reason', '-')}")
        self.line("found", f"{corpus.get('bm25_found', 0)} by words, "
                           f"{corpus.get('dense_found', 0)} by meaning")  # fmt: skip
        for rank, hit in enumerate(corpus.get("hits") or [], start=1):
            ranks = f"words {hit.get('bm25_rank') or '-'}, meaning {hit.get('dense_rank') or '-'}"
            flags = [flag for flag in ("local_only",) if hit.get(flag)]
            if hit.get("sensitivity") not in (None, "NORMAL"):
                flags.append(str(hit["sensitivity"]))
            shown = f" [{', '.join(flags)}]" if flags else ""
            self.out.append(f"  {rank}  {hit.get('chunk', '-'):<26} {hit.get('score', 0):.4f}  "
                            f"({ranks}){shown}")  # fmt: skip
        answer = corpus.get("answer")
        if isinstance(answer, dict):
            where = "on this machine, every excerpt" if answer.get("local") else "the ladder"
            self.line("answer", f"{answer.get('status', '-')} ({answer.get('prompt', '-')}, "
                                f"{len(answer.get('used') or [])} excerpt(s) to {where}, "
                                f"{answer.get('withheld', 0)} kept on this machine)")  # fmt: skip
            if answer.get("status") != "answered":
                self.line("then", "the ordinary answer (the files did not hold it)")

    def parameters(self) -> None:
        params = self.row.get("params_json")
        extraction = [
            c for c in self.children if str(c.get("executed", "")).startswith("extractor@")
        ]
        if not params and not extraction and "9_parameters" not in self.stages:
            return
        if self.row.get("parent_id") and not self.row.get("matched_capability"):
            return  # an attempt row: its params_json is the attempt's metadata, shown below
        self.heading("PARAMETERS", "9_parameters", "8_extraction", "10_plan")
        for name, value in sorted((params or {}).items()):
            self.line(name, self.text(value if isinstance(value, str) else json.dumps(value)))
        for child in extraction:
            found = (child.get("params_json") or {}).get("found") or []
            asked = (child.get("params_json") or {}).get("asked") or []
            self.line(
                "by a model",
                f"asked {', '.join(asked) or '-'}; grounded {', '.join(found) or 'none'}"
                f" ({child.get('executed')}, {_ms(child.get('latency_ms_total'))})",
            )
        self._planned()

    def _planned(self) -> None:
        """An ACTION's plan as stored at decision time: the exact changes (made, or only
        planned when the request stopped earlier) and what planning read."""
        plan = self.row.get("plan_json") or {}
        changes = plan.get("changes") if isinstance(plan, dict) else None
        if changes is None:
            return
        done = self.row.get("outcome") == "executed"
        for change in changes:
            operation = change.get("operation", "-")
            source, target = change.get("source"), change.get("target")
            if operation == "move" and source:
                what = f"{self.text(Path(source).name)} -> {self.text(Path(str(target)).name)}"
                what += f"  (in {self.text(str(Path(source).parent))})"
            else:
                what = self.text(target)
            self.line("changes" if done else "would change", f"{operation} {what}")
        if not changes:
            self.line("would change", "nothing")
        catalogue = plan.get("catalogue")
        if isinstance(catalogue, dict):
            self.line(
                "catalogue",
                f"title {self.text(catalogue.get('title'))} (from "
                f"{catalogue.get('title_source') or 'nowhere'}), {catalogue.get('pages', '-')} "
                f"page(s), {catalogue.get('characters', 0):,} characters of text, sha256 "
                f"{str(catalogue.get('sha256', '-'))[:12]}",
            )
            if catalogue.get("why_not"):
                self.line("not renamed", catalogue["why_not"])

    def cost(self) -> None:
        detail = self.row.get("cost_detail")
        if not detail:
            return
        self.heading("COST CHECK", "11_cost")
        estimates = detail.get("estimates_usd") or {}
        if estimates:
            self.line(
                "estimates",
                ", ".join(f"{name} ${usd:.4f}" for name, usd in sorted(estimates.items())),
            )
        self.line(
            "month to date",
            f"${detail.get('month_to_date_usd', 0):.4f} of ${detail.get('monthly_cap_usd', 0):.2f}"
            f" ({detail.get('used_pct', 0)}%); per request cap "
            f"${detail.get('per_request_cap_usd', 0):.2f}",
        )
        for name, why in detail.get("refused") or ():
            self.line("refused", f"{name}: {why}")
        if detail.get("cached_tokens_in") is not None:
            self.line("cached input", f"{detail['cached_tokens_in']} tokens")

    def confirmation(self) -> None:
        effects = self.row.get("side_effect_detail") or {}
        gate = effects.get("gate")
        steps = effects.get("step_gates") or []
        if not gate and not steps:
            return
        self.heading("CONFIRM", "12_confirmation")
        if gate and gate.get("surface"):  # stored from Phase 4 deliverable 10; absent before
            self.line("surface", str(gate["surface"]))
        if gate and gate.get("reversal"):  # W02 (2026-10-27): the way back the gate showed
            self.line("way back", f"{gate['reversal']}: {self.text(gate.get('undo'))}")
        scope = (self.row.get("decision_detail") or {}).get("scope")
        if scope:  # W02: what the task may touch; anything else through the journal is refused
            paths = int(scope.get("paths") or 0)
            services = ", ".join(scope.get("services") or ()) or "none"
            self.line("scope", f"{paths} path{'' if paths == 1 else 's'} named by the plan, "
                      f"services {services} (digest {scope.get('digest', '-')})")  # fmt: skip
            if scope.get("lapsed"):
                self.line("scope", "lapsed: queued longer than a yes lasts; nothing ran")
        for step_gate in [gate, *steps]:
            if not step_gate:
                continue
            prefix = f"{step_gate['step']}: " if step_gate.get("step") else ""
            if not step_gate.get("required"):
                self.line("gate", prefix + "not needed")
                continue
            always = " (always asks: nothing may pre-approve it)" if step_gate.get("always") else ""
            said = step_gate.get("answer", "-")
            if said == "not_asked":
                self.line("gate", f"{prefix}would ask; not asked (it stopped before){always}")
            else:
                self.line("gate", f"{prefix}asked, answer {said}{always}")
            for reason in step_gate.get("reasons") or ():
                self.line("because", self.text(reason))

    def execution(self) -> None:
        row = self.row
        if not row.get("executed") and not self.children:
            return
        self.heading("EXECUTION", "13_execution")  # 13_first_word lies inside it
        if row.get("executed"):
            self.line("ran", f"{row['executed']}  {row.get('tier') or '-'}")
        plan = row.get("plan_json") or {}
        if plan.get("order"):
            explored = " (explored)" if plan.get("explored") else ""
            self.line("model order", " > ".join(plan["order"]) + explored)
        shadow = (row.get("decision_detail") or {}).get("shadow")
        if isinstance(shadow, dict):  # the shadow sample, drawn before the row was written
            rate = f"{float(shadow.get('rate') or 0) * 100:g}%"
            if shadow.get("eligible") is False:  # C1: never drawn, and the stored reason why
                said = f"not drawn: {shadow.get('why') or 'unrecorded'}"
            elif not shadow.get("rung_above"):
                said = f"none: no rung above the one that answered (rate {rate})"
            elif shadow.get("sampled"):
                said = f"sampled at {rate}: {shadow['rung_above']} asked too"
            else:
                said = f"not sampled (rate {rate})"
            self.line("shadow", said)
        for child in self.children:
            self._child(child, depth=1)

    def _child(self, child: dict[str, Any], depth: int) -> None:
        pad = "  " * depth
        params = child.get("params_json") or {}
        executed = child.get("executed") or "-"
        if child.get("is_shadow"):
            kind = "shadow"
        elif "attempt" in params:
            kind = f"attempt {params['attempt']}"
        elif "error_kind" in params:
            kind = "call"
        elif executed.startswith("extractor@"):
            kind = "extract"
        elif executed == "workspace.deliver":
            kind = "deliver"
        else:
            kind = "step"
        status = params.get("status") or ("error" if child.get("error") else "ok")
        if "error_kind" in params and params.get("error_kind"):
            status = params["error_kind"]
        extra = ""
        if params.get("check"):
            extra = f"  check: {self.text(params['check'])}"
        if child.get("verifier_score") is not None:
            extra += f"  verified {child['verifier_score']:.2f}"
        self.out.append(
            f"{pad}- {kind:<9} {executed:<34} {child.get('tier') or '-':<7} "
            f"{_ms(child.get('latency_ms_total')):>9}  {status}{extra}"
        )
        if child.get("error") and kind != "call":
            self.out.append(f"{pad}  error: {self.text(child['error'])}")
        for grandchild in child.get("children", []):
            self._child(grandchild, depth + 1)

    def verification(self) -> None:
        row = self.row
        detail = row.get("verifier_detail")
        if row.get("verifier_score") is None and not detail:
            return
        self.heading("VERIFY")
        checks = (detail or {}).get("checks") or [] if isinstance(detail, dict) else []
        passed = sum(1 for check in checks if check.get("outcome") == "passed")
        outcome = detail.get("outcome", "-") if isinstance(detail, dict) else "-"
        self.line("result", f"{outcome}: {passed}/{len(checks)} checks passed, "
                            f"score {_num(row.get('verifier_score'))}")  # fmt: skip
        for check in checks:
            reason = check.get("reason") or ""
            self.out.append(
                f"    {check.get('check', '-'):<34} {check.get('outcome', '-'):<7} "
                + (self.text(reason) if reason else "")
            )
        repaired = "yes" if row.get("repaired") else "no"
        escalated = "yes" if row.get("escalated") else "no"
        self.line("repaired", repaired)
        self.line("escalated", escalated)
        if row.get("escalation_reason"):
            self.line("escalation", self.text(row["escalation_reason"]))

    def goal(self) -> None:
        """W01: whether the request was achieved, apart from the run's checks
        (``decision_detail.goal``): ids, states and evidence origins, never words."""
        goal = (self.row.get("decision_detail") or {}).get("goal")
        if not goal:
            return
        self.heading("GOAL", "13_goal")
        self.line("result", f"{goal.get('status', '-')}  (rules {goal.get('rules', '-')})")
        for requirement in goal.get("requirements") or []:
            origins = ", ".join(requirement.get("origins") or []) or "no evidence"
            named, state = requirement.get("id", "-"), requirement.get("state", "-")
            self.out.append(f"    {named:<34} {state:<13} {origins}")

    def feedback(self) -> None:
        row = self.row
        signals = row.get("implicit_signals") or {}
        rating = row.get("explicit_feedback")
        if not (signals or rating is not None or row.get("undone") or self.undo):
            return
        self.heading("FEEDBACK AND UNDO")
        if rating is not None:
            verdict = {1: "good", -1: "bad", 0: "neutral"}.get(rating, str(rating))
            via = f", by {signals['rated_via']}" if signals.get("rated_via") else ""
            self.line("rating", verdict + via)
        if signals:
            # compare has its own line, the channel is on the rating's; its time is for training
            rating_only = ("compare", "rated_via", "rated_at")
            shown = {k: v for k, v in signals.items() if k not in rating_only}
            if shown:
                self.line("signals", json.dumps(shown, sort_keys=True))
            if "compare" in signals:
                self.line("compare", str((signals["compare"] or {}).get("result", "-")))
        if row.get("undone"):
            self.line("undone", "yes")
        if self.undo:
            self.line(
                "journal",
                f"{sum(n for k, n in self.undo.items() if k != 'undoable')} change(s): "
                + ", ".join(f"{n} {k}" for k, n in sorted(self.undo.items()) if k != "undoable")
                + f"; {self.undo.get('undoable', 0)} still undoable",
            )

    def totals(self) -> None:
        row = self.row
        self.out.append("")
        if self.stages:
            ordered = sorted(self.stages.items(), key=lambda item: _stage_order(item[0]))
            self.out.append(
                "STAGES   " + ", ".join(f"{name} {value:.1f}" for name, value in ordered)
            )
        tokens = ""
        if row.get("tokens_in") is not None or row.get("tokens_out") is not None:
            tokens = f" - tokens {row.get('tokens_in') or 0} in, {row.get('tokens_out') or 0} out"
        cost = row.get("cost_usd")
        self.out.append(
            f"TOTAL    {_ms(row.get('latency_ms_total'))}"
            + (f" - ${cost:.4f}" if cost is not None else " - no model cost")
            + tokens
        )


# ------------------------------------------------------------------ many decisions
def request_line(row: dict[str, Any], *, show_text: bool = True) -> str:
    """One request per line: id, when, entry, route, outcome, what ran, and the words."""
    what = row.get("executed") or row.get("matched_capability") or "-"
    words = row.get("raw_text") or ""
    shown = json.dumps(words[:60], ensure_ascii=True) if show_text else f"[{len(words)} chars]"
    return (
        f"{row['id'][:8]}  {_when(row['ts'])}  {row['entry_point']:<8} "
        f"{row.get('route') or '-':<9} {row.get('outcome') or '-':<13} {what:<30} {shown}"
    )


def failure_lines(rows: Sequence[dict[str, Any]], *, show_text: bool = True) -> list[str]:
    """The failure view: what failed, where, and the checks that said so."""
    lines = []
    for row in rows:
        lines.append(request_line(row, show_text=show_text))
        detail = row.get("verifier_detail")
        failed = [
            check.get("check", "-")
            for check in ((detail or {}).get("checks") or [] if isinstance(detail, dict) else [])
            if check.get("outcome") != "passed"
        ]
        if failed:
            lines.append(f"          checks failed: {', '.join(failed)}")
        if row.get("error"):
            error = str(row["error"]).splitlines()[0][:160] if show_text else _HIDDEN
            lines.append(f"          error: {error}")
    return lines


@dataclass(slots=True)
class CapabilityStats:
    capability: str
    uses: int = 0
    outcomes: Counter[str] = field(default_factory=Counter)
    entry_points: Counter[str] = field(default_factory=Counter)
    paths: Counter[str] = field(default_factory=Counter)
    # executed requests only, and vesper's time only: the person's time at the confirmation
    # gate (stage 12, stored) is taken out, or a slow reader looks like a slow capability
    latencies: list[int] = field(default_factory=list)
    verified: int = 0
    checked: int = 0
    repaired: int = 0
    undone: int = 0
    asked: int = 0
    approved: int = 0
    cost_usd: float = 0.0

    @property
    def executed(self) -> int:
        return self.outcomes.get("executed", 0)

    @property
    def failed(self) -> int:
        return self.outcomes.get("failed", 0)

    def p(self, quantile: float) -> int | None:
        return _percentile(self.latencies, quantile)


def capability_stats(
    conn: Connection, since: float, capability: str | None = None
) -> list[CapabilityStats]:
    """Per-capability numbers over live requests that dispatched a capability.

    A dispatched request is one whose ``resolution_path`` chose a capability (trigger,
    embedding, rerank or model disambiguation): ``matched_capability`` alone also holds the
    closest candidate of a request nothing took, which is not a use.
    """
    query = (
        "SELECT matched_capability, outcome, entry_point, resolution_path, latency_ms_total, "
        "latency_by_stage, "
        "verifier_score, verifier_detail, repaired, undone, side_effect_detail, cost_usd "
        "FROM traces_live WHERE parent_id IS NULL AND ts >= ? "
        # the paths that dispatch a capability, in every migration's rows:
        "AND resolution_path IN ('trigger', 'embedding', 'rerank', 'model', 'session') "
        "AND matched_capability IS NOT NULL AND (? IS NULL OR matched_capability = ?)"
    )
    params: list[Any] = [since, capability, capability]
    stats: dict[str, CapabilityStats] = {}
    for raw in conn.execute(query, params).fetchall():
        row = _decode(raw)
        entry = stats.setdefault(
            row["matched_capability"], CapabilityStats(row["matched_capability"])
        )
        entry.uses += 1
        entry.outcomes[row.get("outcome") or "unrecorded"] += 1
        entry.entry_points[row["entry_point"]] += 1
        entry.paths[row.get("resolution_path") or "-"] += 1
        if row.get("outcome") == "executed" and row.get("latency_ms_total") is not None:
            stages = row.get("latency_by_stage") or {}
            # the person's time at the gate, and a job's time waiting in the queue
            waiting = stages.get("12_confirmation", 0.0) + stages.get("13_queue_wait", 0.0)
            entry.latencies.append(max(0, round(row["latency_ms_total"] - waiting)))
        detail = row.get("verifier_detail")
        if isinstance(detail, dict) and detail.get("outcome"):
            entry.checked += 1
            entry.verified += int(detail["outcome"] == "passed")
        entry.repaired += int(bool(row.get("repaired")))
        entry.undone += int(bool(row.get("undone")))
        gate = (row.get("side_effect_detail") or {}).get("gate") or {}
        if gate.get("required"):
            entry.asked += 1
            entry.approved += int(gate.get("answer") in ("approved", "pre_approved"))
        entry.cost_usd += float(row.get("cost_usd") or 0.0)
    return sorted(stats.values(), key=lambda s: (-s.uses, s.capability))


def stats_table(stats: Iterable[CapabilityStats]) -> list[str]:
    lines = [
        f"{'capability':<30} {'uses':>5} {'ran':>4} {'fail':>4} {'verified':>9} "
        f"{'p50 ms':>7} {'p95 ms':>7} {'asked':>6} {'undone':>6}"
    ]
    for entry in stats:
        verified = f"{entry.verified}/{entry.checked}" if entry.checked else "-"
        lines.append(
            f"{entry.capability:<30} {entry.uses:>5} {entry.executed:>4} {entry.failed:>4} "
            f"{verified:>9} {_opt(entry.p(0.5)):>7} {_opt(entry.p(0.95)):>7} "
            f"{entry.asked:>6} {entry.undone:>6}"
        )
    return lines


def stats_detail(entry: CapabilityStats) -> list[str]:
    """One capability in full."""

    def counted(counter: Counter[str]) -> str:
        return ", ".join(f"{name} {n}" for name, n in counter.most_common()) or "-"

    return [
        f"CAPABILITY {entry.capability}",
        f"  uses           {entry.uses}",
        f"  outcomes       {counted(entry.outcomes)}",
        f"  entry points   {counted(entry.entry_points)}",
        f"  chosen by      {counted(entry.paths)}",
        f"  verified       {entry.verified} of {entry.checked} checked runs",
        f"  repaired       {entry.repaired}",
        f"  latency        p50 {_opt(entry.p(0.5))} ms, p95 {_opt(entry.p(0.95))} ms "
        f"(executed runs, n = {len(entry.latencies)}; "
        "time at the gate and in the job queue excluded)",
        f"  confirmation   asked {entry.asked}, approved {entry.approved}",
        f"  undone         {entry.undone}",
        f"  model cost     ${entry.cost_usd:.4f}",
    ]


# ------------------------------------------------------------------ helpers
def _percentile(values: Sequence[int], quantile: float) -> int | None:
    """Nearest-rank percentile of stored values (no interpolation: every number is real)."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(-(-quantile * len(ordered) // 1)) - 1))
    return ordered[index]


def _stage_order(name: str) -> tuple[int, str]:
    head = name.split("_", 1)[0]
    return (int(head) if head.isdigit() else 99, name)


def _when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def _ms(value: Any) -> str:
    return f"{int(value):,} ms" if value is not None else "-"


def _num(value: Any) -> str:
    return f"{value:.4f}" if isinstance(value, int | float) else "-"


def _opt(value: int | None) -> str:
    return "-" if value is None else f"{value:,}"


def model_choice_line(detail: dict[str, Any]) -> str:
    """Which model was put first for this answer, and why; "" when the ladder was as usual."""
    choice = detail.get("model_choice")
    if not isinstance(choice, dict):
        return ""
    why = (
        "asked first: the words asked to think hard"
        if choice.get("by") == "think_hard"  # the owner's stronger model (top-tier B6)
        else "picked by the person"  # on the web page
    )
    refused = f"; not used: {choice['refused']}" if choice.get("refused") else ""
    return f"{choice.get('picked', '-')}, {why} (route {choice.get('route', '-')}){refused}"
