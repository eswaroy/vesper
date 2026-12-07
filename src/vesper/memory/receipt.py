"""W02: the activity receipt (``vesper trace ID --receipt``).

What a request asked, what ran, whether its goal was met and on what evidence, what changed,
what left the machine and where, what it cost, what is left to do, and the real way back. The
roadmap's acceptance: receipts accurately distinguish journalled file undo, application undo and
irreversible operations.

Every line is read, never recomputed (the explorer's rule, ``memory/explorer.py``):

- from the request's own row: the outcome, what ran, its checks, the goal verdict
  (``decision_detail.goal``), the cited sources (``plan_json``), what left and where
  (``sensitivity_detail.sends_to`` and the rows of hosted model calls), the cost;
- from the gate's record (``side_effect_detail.gate``): the way back it showed, kept at decision
  time as a code (``reversal``) beside the sentence (``undo``) since 2026-10-27;
- from the undo journal's own rows: what changed, on this machine (``undo_journal``) and on
  another service (``remote_changes``), and whether each change is still undoable, already
  undone, or was started and never finished.

``show_text=False`` keeps the receipt and leaves out the request's words, paths and the
services' descriptions: the view for anything but the owner's own screen.
"""

import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RECORDED_FROM = "2026-10-27"  # the day the gate began keeping the way back
_LEAVES = frozenset({"hosted", "frontier", "specialist"})  # tiers whose calls leave the machine
_DID_SOMETHING = frozenset({"executed", "answered", "failed", "cancelled"})
_ORIGINS = {  # verify/goal.Origin, in words; "report" is never evidence
    "check": "a check on the output",
    "artifact": "the file re-read",
    "readback": "read back where it lives",
    "quality": "a quality assessment",
}


@dataclass(frozen=True, slots=True)
class Effect:
    """One change the undo journal holds for a request, as its row says."""

    kind: str  # "file" (undo_journal) or "remote" (remote_changes)
    operation: str
    status: str  # pending, done, failed, reversed or expired
    reversible: bool
    what: str  # the path as the change left it, or the service's own summary
    service: str = ""  # remote only: the service, by name


def journal_effects(journal_path: Path, trace_id: str) -> list[Effect] | None:
    """The journal's rows for ``trace_id``, files then another service's changes, oldest first;
    None with no journal. Read-only, straight from its tables (opening it through
    ``UndoJournal`` would create one where none exists)."""
    from vesper.safety.undo import SERVICE_NAMES

    path = Path(journal_path)
    if not path.is_file():
        return None
    from vesper.memory import sqlite as db
    from vesper.safety.undo import open_read_only

    try:
        conn = open_read_only(path)
    except (db.Error, db.StoreLockedError):
        return None
    try:
        files = conn.execute(
            "SELECT operation, status, reversible, target_path FROM undo_journal "
            "WHERE trace_id = ? ORDER BY id",
            (trace_id,),
        ).fetchall()
        try:
            remote = conn.execute(
                "SELECT service, operation, status, reversible, summary FROM remote_changes "
                "WHERE trace_id = ? ORDER BY id",
                (trace_id,),
            ).fetchall()
        except db.OperationalError:  # a journal from before remote changes (2026-10-09)
            remote = []
    except db.Error:
        return None
    finally:
        conn.close()
    found = [Effect("file", op, status, bool(rev), str(where)) for op, status, rev, where in files]
    found += [
        Effect("remote", op, status, bool(rev), str(summary), SERVICE_NAMES.get(svc, svc))
        for svc, op, status, rev, summary in remote
    ]
    return found


def render(node: dict[str, Any], effects: Sequence[Effect], *, show_text: bool = True) -> list[str]:
    """The receipt for one request: ``node`` from ``explorer.tree``, ``effects`` from
    ``journal_effects`` (empty when the journal holds nothing for it)."""
    return _Receipt(node, list(effects), show_text).lines()


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


class _Receipt:
    def __init__(self, node: dict[str, Any], effects: list[Effect], show_text: bool) -> None:
        self.row = node
        self.effects = effects
        self.show_text = show_text
        self.gate = ((node.get("side_effect_detail") or {}).get("gate")) or {}
        self.goal = (node.get("decision_detail") or {}).get("goal") or {}
        self.out: list[str] = []

    def line(self, label: str, value: str) -> None:
        self.out.append(f"  {label:<14} {value}")

    def lines(self) -> list[str]:
        row = self.row
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(row.get("ts") or 0)))
        self.out.append(f"RECEIPT  {str(row.get('id', ''))[:8]}  {row.get('entry_point') or '-'}"
                        f"  {when}")  # fmt: skip
        words = str(row.get("raw_text") or "")
        self.line("asked", words if self.show_text else f"[{len(words)} characters, hidden]")
        self.ran()
        self.goal_lines()
        self.changed()
        self.sent()
        self.cost()
        self.line("way back", self.way_back())
        return self.out

    # ------------------------------------------------------------------ what ran, and its goal
    def ran(self) -> None:
        row = self.row
        outcome = str(row.get("outcome") or "-")
        if not row.get("executed"):
            self.line("ran", f"nothing: {outcome}")
            return
        said = f"{row['executed']}: {outcome}"
        detail = row.get("verifier_detail")
        checks = (detail or {}).get("checks") or [] if isinstance(detail, dict) else []
        if checks:
            passed = sum(1 for check in checks if check.get("outcome") == "passed")
            said += f", checks {passed}/{len(checks)} passed"
        self.line("ran", said)

    def goal_lines(self) -> None:
        if self.goal:
            self.line("goal", str(self.goal.get("status") or "-"))
        requirements = self.goal.get("requirements") or []
        left = [f"{r.get('id', '-')} ({r.get('state', '-')})"
                for r in requirements if r.get("state") != "met"]  # fmt: skip
        if left:
            self.line("left to do", ", ".join(left))
        evidence = []
        origins = dict.fromkeys(
            str(origin) for r in requirements if r.get("state") == "met"
            for origin in r.get("origins") or [] if str(origin) in _ORIGINS
        )  # fmt: skip
        evidence += [_ORIGINS[origin] for origin in origins]
        plan = self.row.get("plan_json") or {}
        corpus = (plan.get("corpus") or {}) if isinstance(plan, dict) else {}
        if corpus.get("sources"):
            evidence.append(f"{_plural(len(corpus['sources']), 'excerpt')} of your files cited")
        reference = (plan.get("reference") or {}) if isinstance(plan, dict) else {}
        if reference.get("cited"):
            evidence.append(f"{_plural(len(reference['cited']), 'trusted source')} cited")
        if evidence:
            self.line("evidence", ", ".join(evidence))

    # ------------------------------------------------------------------ what changed, and sent
    def changed(self) -> None:
        here = [e for e in self.effects if e.kind == "file"]
        there = [e for e in self.effects if e.kind == "remote"]
        said = []
        if here:
            said.append(f"{_plural(len(here), 'change')} on this machine: {self._listed(here)}")
        for service in dict.fromkeys(e.service for e in there):
            mine = [e for e in there if e.service == service]
            said.append(f"{_plural(len(mine), 'change')} on your {service}: {self._listed(mine)}")
        plan = self.row.get("plan_json") or {}
        steps = (plan.get("ui") or []) if isinstance(plan, dict) else []
        if steps and self.row.get("outcome") in _DID_SOMETHING:
            listed = "; ".join(str(s.get("target", "-")) for s in steps) if self.show_text \
                else _plural(len(steps), "step")  # fmt: skip
            said.append(f"inside an application: {listed}")
        if said:
            self.line("changed", "; ".join(said))

    def _listed(self, effects: list[Effect]) -> str:
        """Each change with what it touched; without the words, its kind counted."""
        if self.show_text:
            return "; ".join(f"{e.operation} {e.what}" for e in effects)
        return ", ".join(f"{n} {op}" for op, n in Counter(e.operation for e in effects).items())

    def sent(self) -> None:
        said = []
        hosts = (self.row.get("sensitivity_detail") or {}).get("sends_to") or []
        if hosts:
            said.append("to " + ", ".join(str(host) for host in hosts))
        models = dict.fromkeys(self._hosted(self.row, shadow=False))
        if models:
            said.append("the words to " + ", ".join(models))
        if not said:
            said.append("nothing left this machine")
        self.line("sent", "; ".join(said))

    def _hosted(self, node: dict[str, Any], *, shadow: bool) -> list[str]:
        """Every hosted model call under ``node``, the request's own included: what left."""
        found = []
        shadow = shadow or bool(node.get("is_shadow"))
        if node.get("tier") in _LEAVES and node.get("executed"):
            found.append(f"{node['executed']} ({node['tier']}{', a shadow' if shadow else ''})")
        for child in node.get("children") or []:
            found += self._hosted(child, shadow=shadow)
        return found

    def cost(self) -> None:
        row = self.row
        cost = row.get("cost_usd")
        tokens = ""
        if row.get("tokens_in") is not None or row.get("tokens_out") is not None:
            tokens = f" - tokens {row.get('tokens_in') or 0} in, {row.get('tokens_out') or 0} out"
        self.line("cost", (f"${cost:.4f}" if cost is not None else "no model cost") + tokens)

    # ------------------------------------------------------------------ the way back
    def way_back(self) -> str:
        if self.effects:
            return self._from_the_journal()
        outcome = self.row.get("outcome")
        if outcome == "nothing_to_do":
            return "nothing to take back: there was nothing to change"
        if outcome == "recovered":  # W03: the retry ran nothing; the earlier request made it
            found = (self.row.get("decision_detail") or {}).get("recovery") or {}
            return (f"nothing done here: the interrupted request {str(found.get('earlier'))[:8]} "
                    "made the change, and its receipt has the way back")  # fmt: skip
        if outcome == "interrupted":  # W03: written at recovery; nothing in the journal for it
            return ("unknown: it was interrupted before its record was written (vesper recover "
                    "shows what was found)")  # fmt: skip
        if outcome not in _DID_SOMETHING:
            return "nothing to take back: nothing was done"
        reversal = self.gate.get("reversal")
        undo = str(self.gate.get("undo") or "")
        if reversal is None:
            if not self.row.get("executed") or self.row.get("route") == "model":
                return "nothing to undo: an answer changes nothing"
            if not self.gate:  # vesper's own commands (remote.on, google.auth): no gate decides
                return "not recorded: no gate decided this request"
            return f"not recorded for this request (before {RECORDED_FROM})"
        if reversal == "journal":
            return "nothing of yours was changed: the journal holds no change for it"
        if reversal == "application":
            return "not by vesper: undo it in the application itself"
        if reversal == "irreversible":
            return f"none: {undo}" if self.show_text and undo else "none: it cannot be taken back"
        if reversal == "vesper_store":
            kept = undo if self.show_text and undo else "its own command takes it back"
            return f"kept in vesper's own store: {kept}"
        if reversal == "run_folder":
            return "nothing of yours changed: the output stays in vesper's run folder"
        return "nothing to undo: it changed nothing"

    def _from_the_journal(self) -> str:
        """What the journal says now: the truth about what changed and what is left."""
        undoable = sum(1 for e in self.effects if e.status == "done" and e.reversible)
        final = sum(1 for e in self.effects if e.status == "done" and not e.reversible)
        reversed_ = sum(1 for e in self.effects if e.status == "reversed")
        unfinished = sum(1 for e in self.effects if e.status in ("pending", "failed"))
        expired = sum(1 for e in self.effects if e.status == "expired")
        said = []
        if undoable:
            said.append(f"vesper undo puts it back: {_plural(undoable, 'change')} still undoable")
        if reversed_:
            said.append(f"already undone: {_plural(reversed_, 'change')} reversed")
        if final:
            said.append(f"{_plural(final, 'change')} cannot be taken back")
        if expired:
            said.append(f"{_plural(expired, 'change')} can no longer be undone (its backup "
                        "expired)")  # fmt: skip
        if unfinished:
            verb = "was" if unfinished == 1 else "were"
            said.append(f"{_plural(unfinished, 'change')} {verb} started and not finished: see "
                        "vesper undo --list")  # fmt: skip
        return "; ".join(said)
