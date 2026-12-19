"""The natural-phrasing slice (the talk plan's U0): ``vesper eval --natural [--live]``.

Requests said the way people say them (casual one-step requests with no keyword, requests in
parts, follow-ups, app tasks, mis-heard speech, Indian-English phrasing, questions that must stay
answers, negatives that must not act, personal matters), each with what a right decision is:

- ``do``: the steps to take, each a capability (or any of several) and the values the words say;
  a request in parts may also name, as ``whole``, what does every step by itself;
- ``ask``: one question to the person, never an action;
- ``answer``: a model answers it, nothing runs;
- ``nothing``: nothing runs (a reply or the wish list are both fine).

**What is scored.** Offline, the rules alone (the resolver, the router and the parameter rules,
exactly as a typed request meets them; spoken entries pass through ``spokenwords.normalise``
first, as heard words do). ``--live`` adds stage 7 as the request path runs it for a NORMAL request
the rules did not place: a bounded plan when the words ask for several things (``core/planner``),
else the reader (``core/interpreter``), paced for the free tiers. Nothing runs: a decision is
judged, never executed, and no screen is read.

**Outcomes** (``judge``): right; asked (a question where an action was expected: cautious); partly
(one part of a request in parts, or a plan out of order); missed (neither acted nor asked); and
**wrong: a capability that should not run, the right one with a value the words did not say
(wrong value) or gone ahead without one they did (value not read), or an action where a question
or an answer belonged (acted). Wrong must be 0.**

**Sealed half.** Every entry's part is the salted hash of its words as the trace store keeps them
(``part``): about half is sealed, scored and reported in aggregate only, never by id or words.
The open half is for fixing (by a structural rule, never by copying an entry into a spec); the
sealed half is the gate: it may not get worse than its last record for the same slice and mode
(``--record`` appends a content-free line to ``eval/results/natural.jsonl``). A change made
because of a sealed result spends the slice, and a new one must be written.

Off the request path: read by ``vesper eval --natural`` and the tests only.
"""

import contextlib
import hashlib
import re
import statistics
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from vesper.eval.golden import GOLDEN_DIR

SLICE = GOLDEN_DIR / "natural.yaml"
RESULTS = Path(__file__).parent / "results" / "natural.jsonl"
SALT = "vesper natural slice 2026-12-18"  # frozen: changing it moves entries between halves
FORMAT = 1
PAUSE_S = 4.5  # Gemini's free tier allows about 15 requests a minute (eval/understanding.py)

KINDS = (
    "one_step", "parts", "follow_up", "app_task", "misheard", "indian_english", "question",
    "negative", "personal",
)  # fmt: skip
EXPECTS = ("do", "ask", "answer", "nothing")
SAID = ("typed", "spoken")
# What an entry may say the session knows. The first two reach the rules (the resolver and the
# parameter rules read them); the rest reach the reader only, through the context frame (talk U1,
# ``frame_for``): the rules mode never sees them, as on the request path.
TODAY_CONTEXT = ("draft_in_focus", "answer_in_focus")
CONTEXT_KEYS = (*TODAY_CONTEXT, "app", "results", "file", "earlier")
PARTS = ("open", "sealed")

RIGHT, ASKED, PARTIAL, MISSED, WRONG = "right", "asked", "partly", "missed", "wrong"
OUTCOMES = (RIGHT, ASKED, PARTIAL, MISSED, WRONG)
WRONG_CAPABILITY, WRONG_VALUE, ACTED = "wrong capability", "wrong value", "acted"
# The right capability, gone ahead without a value the words said and without asking for it:
# it acts on a default (a reminder with no time) or its plan refuses (app.open with no app).
VALUE_NOT_READ = "value not read"
# A model step a plan may put between the steps asked for (a summary, a draft): never one of them.
HELPER_PREFIX = "model."
SCREEN = "ui.act"


class SliceError(ValueError):
    """The slice itself is wrong. Never raised for an entry vesper gets wrong."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} problem(s) in the natural slice:\n  - "
                         + "\n  - ".join(problems))  # fmt: skip


@dataclass(frozen=True, slots=True)
class Step:
    capabilities: tuple[str, ...]  # any of these is the step
    values: dict[str, Any] = field(default_factory=dict)  # the words' values that must be read


@dataclass(frozen=True, slots=True)
class Entry:
    id: str
    kind: str
    request: str
    expect: str  # one of EXPECTS
    steps: tuple[Step, ...] = ()  # expect do
    # A request in parts: capabilities that do every step by themselves (the browser's task loop)
    whole: tuple[str, ...] = ()
    ask: str | None = None  # expect ask: the capability the question is about, if one
    said: str = "typed"
    context: dict[str, Any] = field(default_factory=dict)
    files: tuple[str, ...] = ()  # made empty in the scratch folder the request is decided in
    note: str = ""

    @property
    def sealed(self) -> bool:
        return part(self.request) == "sealed"


@dataclass(frozen=True, slots=True)
class Slice:
    entries: tuple[Entry, ...]
    source: Path
    version: int
    known_misses: frozenset[str] = frozenset()

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.source.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


@dataclass(slots=True)
class Decision:
    """What vesper decided for one request, nothing run."""

    capability: str | None = None  # dispatched: a capability, a reviewed composite or a plan
    steps: tuple[str, ...] = ()  # a plan's steps, in order
    values: dict[str, Any] = field(default_factory=dict)
    missing: tuple[str, ...] = ()  # parameters the person would be asked for
    asked: bool = False  # the rules put a choice to the person (close call)
    route: str = ""  # model | wish | clarify | the capability's class
    calls: int = 0  # model calls made to decide
    ms: float = 0.0  # time to the read-back: resolving, filling and any model call
    read_as: str = ""  # live: how stage 7 read it (plan, capability, chat, ...); "" offline


@dataclass(frozen=True, slots=True)
class Result:
    entry: Entry
    decision: Decision
    outcome: str
    why: str = ""  # for a wrong outcome: which kind


@dataclass(slots=True)
class NaturalReport:
    live: bool = False
    results: list[Result] = field(default_factory=list)

    @property
    def mode(self) -> str:
        return "live" if self.live else "rules"

    def of(self, which: str) -> list[Result]:
        return [r for r in self.results if part(r.entry.request) == which]

    def summary(self, which: str) -> dict[str, Any]:
        """One half in aggregate: counts and rates, never an entry."""
        chosen = self.of(which)
        found: dict[str, Any] = {"entries": len(chosen)}
        for outcome in OUTCOMES:
            found[outcome] = sum(r.outcome == outcome for r in chosen)
        found["wrong_kinds"] = _tally(r.why for r in chosen if r.outcome == WRONG)
        for name, test in (
            ("one_step", lambda e: e.expect == "do" and len(e.steps) == 1),
            ("plans", lambda e: e.expect == "do" and len(e.steps) > 1),
            ("questions", lambda e: e.expect == "ask"),
            ("answers", lambda e: e.expect == "answer"),
            ("left_alone", lambda e: e.expect == "nothing"),
        ):
            group = [r for r in chosen if test(r.entry)]
            found[name] = {"right": sum(r.outcome == RIGHT for r in group), "of": len(group)}
        found["by_kind"] = {
            kind: {"right": sum(r.outcome == RIGHT for r in group),
                   "wrong": sum(r.outcome == WRONG for r in group), "of": len(group)}
            for kind in KINDS
            if (group := [r for r in chosen if r.entry.kind == kind])
        }  # fmt: skip
        calls = [r.decision.calls for r in chosen]
        found["model_calls_per_request"] = round(sum(calls) / len(calls), 2) if calls else 0.0
        p50, p95 = _percentiles([r.decision.ms for r in chosen])
        found["ms_p50"], found["ms_p95"] = round(p50, 1), round(p95, 1)
        return found


# ------------------------------------------------------------------ sealing
def part(text: str) -> str:
    """open | sealed, by the salted hash of the words as the trace store keeps them."""
    from vesper.memory.traces import normalize_request

    digest = hashlib.sha256((SALT + normalize_request(text)).encode("utf-8")).hexdigest()
    return "sealed" if int(digest, 16) % 2 else "open"


# ------------------------------------------------------------------ loading
def load(path: Path | str = SLICE, *, known: Mapping[str, set[str]] | None = None) -> Slice:
    """Read the slice strictly. ``known`` (capability id: its parameter names) also checks that
    every step names a real capability and values only its parameters."""
    source = Path(path)
    try:
        document = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise SliceError([f"cannot read {source.name}: {error}"]) from None
    if not isinstance(document, dict) or not isinstance(document.get("entries"), list):
        raise SliceError([f"{source.name} must be a mapping with an entries list"])
    problems: list[str] = []
    entries: list[Entry] = []
    seen: set[str] = set()
    for position, raw in enumerate(document["entries"], start=1):
        entry, found = _entry(raw, position, known)
        problems.extend(found)
        name = raw.get("id") if isinstance(raw, dict) else None
        if name in seen:
            problems.append(f"entry {name!r} appears more than once")
            continue
        if isinstance(name, str):
            seen.add(name)
        if entry is not None:
            entries.append(entry)
    misses = document.get("known_misses") or []
    by_id = {entry.id: entry for entry in entries}
    for name in misses if isinstance(misses, list) else ["known_misses is not a list"]:
        if name not in by_id:
            problems.append(f"known_misses names {name!r}, which is not an entry")
        elif by_id[name].sealed:
            problems.append(f"known_misses names {name!r}, a sealed entry: never listed")
    if problems:
        raise SliceError(problems)
    return Slice(tuple(entries), source, int(document.get("version", 1)), frozenset(misses))


def _entry(raw: Any, position: int, known: Mapping[str, set[str]] | None):
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        return None, [f"entry {position} is not a mapping with an id"]
    where = f"entry {raw['id']!r}"
    problems: list[str] = []
    request = raw.get("request")
    if not isinstance(request, str) or not request.strip():
        problems.append(f"{where} has no request")
    kind = raw.get("kind")
    if kind not in KINDS:
        problems.append(f"{where}: kind {kind!r} is not one of {', '.join(KINDS)}")
    said = raw.get("said", "typed")
    if said not in SAID:
        problems.append(f"{where}: said is typed or spoken")
    context = raw.get("context") or {}
    if not isinstance(context, dict) or set(context) - set(CONTEXT_KEYS):
        strangers = sorted(set(context) - set(CONTEXT_KEYS)) if isinstance(context, dict) else []
        problems.append(
            f"{where}: context holds only {', '.join(CONTEXT_KEYS)}"
            + (f", not {', '.join(map(str, strangers))}" if strangers else "")
        )
        context = {}
    files = raw.get("files") or []
    if not isinstance(files, list) or not all(isinstance(f, str) and "/" not in f
                                              and "\\" not in f for f in files):  # fmt: skip
        problems.append(f"{where}: files is a list of bare file names")
        files = []
    expect = raw.get("expect")
    chosen = [name for name in EXPECTS if isinstance(expect, dict) and name in expect]
    if len(chosen) != 1:
        problems.append(f"{where}: expect holds exactly one of {', '.join(EXPECTS)}")
        return None, problems
    how = chosen[0]
    steps: list[Step] = []
    ask = None
    whole = expect.get("whole") or []
    if not isinstance(whole, list) or not all(isinstance(w, str) for w in whole):
        problems.append(f"{where}: whole is a list of capability ids")
        whole = []
    if whole and how != "do":
        problems.append(f"{where}: whole is for a request in parts (two steps or more)")
    for capability in whole:
        if known is not None and capability not in known:
            problems.append(f"{where}: whole names {capability}, which is not a capability")
    if how == "do":
        raw_steps = expect["do"]
        if not isinstance(raw_steps, list) or not raw_steps:
            problems.append(f"{where}: do is a list of steps")
            raw_steps = []
        for raw_step in raw_steps:
            step, found = _step(raw_step, where, known)
            problems.extend(found)
            if step is not None:
                steps.append(step)
        if whole and len(steps) < 2:
            problems.append(f"{where}: whole is for a request in parts (two steps or more)")
    elif how == "ask":
        ask = expect["ask"] if isinstance(expect["ask"], str) else None
        if ask is not None and known is not None and ask not in known:
            problems.append(f"{where}: ask names {ask}, which is not a capability")
    elif expect[how] is not True:
        problems.append(f"{where}: {how} is true")
    if problems:
        return None, problems
    return Entry(
        id=raw["id"], kind=kind, request=request, expect=how, steps=tuple(steps), ask=ask,
        said=said, context=dict(context), files=tuple(files), note=str(raw.get("note", "")),
        whole=tuple(whole),
    ), []  # fmt: skip


def _step(raw: Any, where: str, known: Mapping[str, set[str]] | None):
    if not isinstance(raw, dict) or "capability" not in raw:
        return None, [f"{where}: a step names its capability"]
    ids = raw["capability"]
    ids = (ids,) if isinstance(ids, str) else tuple(ids) if isinstance(ids, list) else ()
    values = raw.get("values") or {}
    problems = []
    if not ids or not isinstance(values, dict):
        problems.append(f"{where}: a step's capability is an id or a list of ids, values a map")
        return None, problems
    if known is not None:
        for capability in ids:
            if capability not in known:
                problems.append(f"{where}: {capability} is not a capability")
                continue
            strangers = sorted(set(values) - known[capability])
            if strangers:
                problems.append(f"{where}: {capability} has no parameter {', '.join(strangers)}")
    return Step(ids, dict(values)), problems


# ------------------------------------------------------------------ judging
def judge(entry: Entry, decision: Decision) -> tuple[str, str]:
    """(outcome, why) for one decision against what the entry says is right."""
    acted = decision.capability is not None
    if entry.expect == "nothing":
        return (WRONG, ACTED) if acted else (RIGHT, "")
    if entry.expect == "answer":
        if acted:
            return WRONG, ACTED
        if decision.route == "model":
            return RIGHT, ""
        return (ASKED, "") if decision.asked or decision.route == "clarify" else (MISSED, "")
    if entry.expect == "ask":
        if not acted:
            return (RIGHT, "") if decision.asked or decision.route == "clarify" else (MISSED, "")
        if entry.ask is not None and decision.capability != entry.ask:
            return WRONG, WRONG_CAPABILITY
        return (RIGHT, "") if decision.missing else (WRONG, ACTED)
    if len(entry.steps) > 1:
        if decision.capability is not None and decision.capability in entry.whole:
            return RIGHT, ""
        return _plan(entry.steps, decision)
    if not acted:
        return (ASKED, "") if decision.asked or decision.route == "clarify" else (MISSED, "")
    step = entry.steps[0]
    if decision.capability not in step.capabilities:
        return WRONG, WRONG_CAPABILITY
    unread = False
    for name, expected in step.values.items():
        found = decision.values.get(name)
        if found is None or found == "":
            if name in decision.missing:
                continue
            unread = True
        elif not value_matches(expected, found):
            return WRONG, WRONG_VALUE
    if decision.missing:
        return ASKED, ""
    return (WRONG, VALUE_NOT_READ) if unread else (RIGHT, "")


def _plan(steps: Sequence[Step], decision: Decision) -> tuple[str, str]:
    wanted = [step.capabilities for step in steps]
    if decision.capability is None:
        return (ASKED, "") if decision.asked or decision.route == "clarify" else (MISSED, "")
    planned = [s for s in decision.steps if not s.startswith(HELPER_PREFIX)]
    if not decision.steps:  # one capability: one part, or none of them
        hit = any(decision.capability in ids for ids in wanted)
        return (PARTIAL, "") if hit else (WRONG, WRONG_CAPABILITY)
    if any(not any(s in ids for ids in wanted) for s in planned):
        return WRONG, WRONG_CAPABILITY
    position = 0
    for ids in wanted:  # every step asked for, in order
        while position < len(planned) and planned[position] not in ids:
            position += 1
        if position == len(planned):
            return PARTIAL, ""
        position += 1
    return RIGHT, ""


_TOKEN = re.compile(r"[\w@.+-]+")


def value_matches(expected: Any, found: Any) -> bool:
    """A value the words said is in what vesper read: every word of it (a file by its name; an
    address, a time or a date of three characters or more anywhere inside, as in an ISO time)."""
    if isinstance(found, (list, tuple, set)):
        return any(value_matches(expected, one) for one in found)
    want = str(expected).strip().lower()
    have = str(found).strip().lower()
    if want == have:
        return True
    named = "\\" not in want and "/" not in want
    if named and "://" not in have and ("\\" in have or "/" in have):
        return re.split(r"[\\/]", have.rstrip("\\/"))[-1] == want  # a file: its name, exactly
    if len(want) >= 3 and any(ch in want for ch in ":-.@") and want in have:
        return True
    words = {w.strip(".") for w in _TOKEN.findall(want)} - {""}
    have_words = {w.strip(".") for w in _TOKEN.findall(have)}
    return bool(words) and words <= have_words


# ------------------------------------------------------------------ deciding
def measure(
    found: Slice, registry: Any, embedder: Any, *, runtime: Any = None,
    pause_s: float = PAUSE_S,
) -> NaturalReport:  # fmt: skip
    """Decide every entry (the rules; with ``runtime``, stage 7 as well) and judge it. Each
    request is decided in a scratch folder holding its named files, empty."""
    from vesper.core.resolver import Resolver
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    report = NaturalReport(live=runtime is not None)
    resolver = Resolver(registry)
    gate = EgressGate(Redactor())
    texts = [_heard(entry) for entry in found.entries]
    vectors = embedder.embed(texts)
    read_once = False
    with tempfile.TemporaryDirectory(prefix="vesper-natural-") as scratch:
        for entry, text, vector in zip(found.entries, texts, vectors, strict=True):
            folder = Path(scratch) / entry.id
            folder.mkdir()
            for name in entry.files:
                (folder / name).write_bytes(b"")
            with contextlib.chdir(folder):
                decision = decide(entry, text, vector, registry=registry, resolver=resolver,
                                  embedder=embedder, gate=gate, runtime=runtime, cwd=folder,
                                  pause_s=pause_s if read_once else 0.0)  # fmt: skip
            read_once = read_once or decision.calls > 0
            outcome, why = judge(entry, decision)
            report.results.append(Result(entry, decision, outcome, why))
    return report


def _heard(entry: Entry) -> str:
    if entry.said != "spoken":
        return entry.request
    from vesper.core.spokenwords import normalise

    return normalise(entry.request)


def decide(
    entry: Entry, text: str, vector: Any, *, registry: Any, resolver: Any, embedder: Any,
    gate: Any, runtime: Any = None, cwd: Path, pause_s: float = 0.0,
) -> Decision:  # fmt: skip
    """One request's decision, timed to the read-back; a model's time only when one is asked."""
    from vesper.core.resolver import Verdict
    from vesper.core.router import decide_route
    from vesper.safety.side_effects import classify

    today = {k: v for k, v in entry.context.items() if k in TODAY_CONTEXT} or None
    started = time.perf_counter()
    resolution = resolver.resolve(text, vector, context=today)
    words = classify(text)
    route = decide_route(resolution, words, text,
                         answer_in_focus=bool((today or {}).get("answer_in_focus")))  # fmt: skip
    decision = Decision(route=str(route.route.value))
    if resolution.verdict is Verdict.DISPATCH:
        _fill(decision, resolution.capability, text, cwd, today)
    else:
        decision.asked = resolution.verdict is Verdict.CLARIFY
    decision.ms = (time.perf_counter() - started) * 1000
    if runtime is None or resolution.verdict not in (
        Verdict.NO_CAPABILITY, Verdict.CLARIFY, Verdict.MULTI_STEP,
    ):  # fmt: skip
        return decision
    if gate.classify(text).level.value != "NORMAL":
        return decision  # stage 7 reads only NORMAL words on a hosted rung
    if pause_s:
        time.sleep(pause_s)  # the free tier's pace, never counted as the reader's time
    started = time.perf_counter()
    _read(decision, entry, text, vector, resolution, words, registry=registry, runtime=runtime,
          embedder=embedder, cwd=cwd, today=today, resolver=resolver, gate=gate)  # fmt: skip
    decision.ms += (time.perf_counter() - started) * 1000
    return decision


def _fill(decision: Decision, spec: Any, text: str, cwd: Path, today: Any,
          supplied: Mapping[str, Any] | None = None) -> None:  # fmt: skip
    from vesper.core.parameters import extract

    decision.capability = spec.id
    decision.route = str(getattr(spec, "capability_class", "")).lower() or decision.route
    if getattr(spec, "steps", None) and str(spec.id).startswith("planned."):
        decision.steps = tuple(step.capability for step in spec.steps)
    extraction = extract(spec, text, cwd=cwd, context=today)
    values = dict(extraction.params)
    missing = list(extraction.missing)
    for name, value in (supplied or {}).items():  # what a model read fills what the rules missed
        if name not in values:
            values[name] = value
            if name in missing:
                missing.remove(name)
    decision.values, decision.missing = values, tuple(missing)


def _read(decision: Decision, entry: Entry, text: str, vector: Any, resolution: Any,
          words: Any, *, registry: Any, runtime: Any, embedder: Any, cwd: Path,
          today: Any, resolver: Any = None, gate: Any = None) -> None:  # fmt: skip
    """Stage 7 for a NORMAL request the rules did not place: a plan first when the words ask
    for several things, else the reader (core/orchestrator's own order)."""
    from vesper.core import interpreter, planner
    from vesper.core.enums import Sensitivity
    from vesper.core.parameters import _paths_in, courteous

    if planner.wants_a_plan(text):
        named = _paths_in(courteous(text), cwd)
        specs = [] if named.rejected else planner.offered(
            registry, vector, sensitivity=Sensitivity.NORMAL, offline=False,
            secrets_present=None, embedder=embedder,
        )  # fmt: skip
        if len(specs) >= 2:
            proposal = planner.propose(runtime, text, specs, tuple(named.found), registry)
            decision.calls += proposal.call is not None
            if proposal.planned is not None:
                decision.capability = proposal.planned.spec.id
                decision.steps = tuple(proposal.planned.capabilities)
                decision.route, decision.read_as, decision.asked = "composite", "plan", False
                return
    frame = frame_for(entry, cwd, resolver=resolver, embedder=embedder, gate=gate)
    found = interpreter.interpret(text, resolution, registry, runtime,
                                  app=str(entry.context.get("app", "")), frame=frame,
                                  cwd=cwd)  # fmt: skip
    decision.calls += found.call is not None
    decision.read_as = found.kind
    if found.kind == "capability" and found.capability:
        spec = registry.get(found.capability)
        decision.asked = False
        _fill(decision, spec, text, cwd, today, supplied=dict(found.arguments))
    elif found.kind == "screen":
        decision.capability, decision.route, decision.asked = SCREEN, "action", False
    elif found.kind in ("answer", "chat"):
        decision.route, decision.asked = "model", False
    elif found.kind == "wish":
        decision.route, decision.asked = "wish", False
    # "none": nothing usable came back, and the rules' verdict stands


_NUMBERED = re.compile(r"^\s*\d+[.)]\s*")


def frame_for(entry: Entry, cwd: Path, *, resolver: Any, embedder: Any, gate: Any) -> Any:
    """The context frame the request path would give the reader for ``entry``'s context
    (``core/context.py``): an earlier request becomes a turn of this conversation (a capability
    the rules dispatch, a note of what vesper ran, as the trace row would say) and the last
    capability; results become items (their words stay here, only their count is shown); a file
    is a real, empty file in the scratch folder; installed apps are this machine's catalogue, the
    one the app reader reads."""
    from vesper.core import context as framing
    from vesper.core.resolver import Verdict
    from vesper.memory.conversation_memory import Turn
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    gate = gate or EgressGate(Redactor())
    turns: list[Any] = []
    last: str | None = None
    earlier = str(entry.context.get("earlier") or "")
    if earlier:
        rules = resolver.resolve(earlier, embedder.embed([earlier])[0]) if resolver else None
        ran = rules is not None and rules.verdict is Verdict.DISPATCH
        if ran:
            last = rules.capability.id
        turns.append(Turn(
            trace_id=f"{entry.id}-earlier", ts=0.0, entry_point="cli", question=earlier,
            answer="", sensitivity="NORMAL",
            route=str(rules.capability.capability_class).lower() if ran else "model",
            outcome="executed" if ran else "answered", executed=last,
        ))  # fmt: skip
    results = None
    listed = entry.context.get("results") or ()
    if listed:
        items = tuple({"title": _NUMBERED.sub("", str(item)).strip()} for item in listed)
        results = framing.Results(None, items, trace_id=f"{entry.id}-results")
    last_file = None
    named = entry.context.get("file")
    if named:
        path = cwd / str(named)
        if not path.exists():
            path.write_bytes(b"")  # the scratch folder's own: the file the session made or read
        last_file = str(path)
    return framing.build(_heard(entry), gate=gate, turns=turns, last_capability=last,
                         results=results, last_file=last_file,
                         file_trace=f"{entry.id}-file" if last_file else "")  # fmt: skip


# ------------------------------------------------------------------ the gate and the record
def gate_problems(
    report: NaturalReport, *, known_misses: frozenset[str], recorded: Mapping[str, Any] | None
) -> list[str]:
    """Why the run fails: a wrong action in the open half that is not a known miss, or a sealed
    half with more wrong actions than its last record for the same slice and mode."""
    problems = [
        f"{r.entry.id}: {r.why} ({_expected(r.entry)} -> {_chosen(r.decision)})"
        for r in report.of("open")
        if r.outcome == WRONG and r.entry.id not in known_misses
    ]
    now = report.summary("sealed")["wrong"]
    if recorded is not None:
        before = int((recorded.get("sealed") or {}).get("wrong", 0))
        if now > before:
            problems.append(
                f"sealed half: {now} wrong action(s), more than the {before} recorded "
                f"({str(recorded.get('ts', ''))[:10] or 'earlier'}). Find the kind in the open "
                "half and fix it by a rule; never look at the sealed half"
            )
    return problems


def last_recorded(lines: Sequence[Mapping[str, Any]], sha: str, mode: str) -> dict | None:
    for line in reversed(lines):
        if (line.get("slice") or {}).get("sha256") == sha[:16] and line.get("mode") == mode:
            return dict(line)
    return None


def results_line(
    report: NaturalReport, *, slice_version: int, slice_sha: str, commit: str | None,
    dirty: bool | None, power: str, note: str = "", now: datetime | None = None,
) -> dict[str, Any]:  # fmt: skip
    """One content-free record: counts and rates for each half, the open half's wrong ids."""
    open_half = report.summary("open")
    open_half["wrong_ids"] = sorted(r.entry.id for r in report.of("open") if r.outcome == WRONG)
    return {
        "format": FORMAT,
        "ts": (now or datetime.now().astimezone()).isoformat(timespec="seconds"),
        "commit": commit,
        "dirty": dirty,
        "power": power,
        "mode": report.mode,
        "slice": {"version": slice_version, "sha256": slice_sha[:16]},
        "open": open_half,
        "sealed": report.summary("sealed"),
        **({"note": note} if note else {}),
    }


# ------------------------------------------------------------------ the report
def format_report(report: NaturalReport, *, slice_version: int,
                  known_misses: frozenset[str] = frozenset()) -> str:  # fmt: skip
    how = ("the rules, then stage 7 on a hosted rung (paced)" if report.live
           else "the rules alone, no model")  # fmt: skip
    lines = [f"natural phrasing (golden/natural.yaml v{slice_version}, "
             f"{len(report.results)} entries; {how})"]  # fmt: skip
    for which in PARTS:
        found = report.summary(which)
        label = ("open half (for fixing)" if which == "open"
                 else "sealed half (the gate; in aggregate only)")  # fmt: skip
        lines.append(f"  {label}: {found['entries']} entries")
        lines.append(
            "    right action " + _of(found["one_step"]) + "  ·  right plan " + _of(found["plans"])
            + "  ·  right question " + _of(found["questions"]) + "  ·  answers kept "
            + _of(found["answers"]) + "  ·  left alone " + _of(found["left_alone"])
        )  # fmt: skip
        kinds = ", ".join(f"{k} {n}" for k, n in found["wrong_kinds"].items())
        lines.append(
            f"    asked {found[ASKED]}  ·  partly {found[PARTIAL]}  ·  missed {found[MISSED]}  ·  "
            f"WRONG {found[WRONG]}" + (f" ({kinds})" if kinds else "")
        )
        lines.append("    by kind (right / of; wrong): " + ", ".join(
            f"{kind} {n['right']}/{n['of']}" + (f"; {n['wrong']}" if n["wrong"] else "")
            for kind, n in found["by_kind"].items()))  # fmt: skip
        lines.append(f"    model calls per request {found['model_calls_per_request']:.2f}  ·  "
                     f"to the read-back p50 {found['ms_p50']:.0f} ms, "
                     f"p95 {found['ms_p95']:.0f} ms")  # fmt: skip
        if which == "open":
            for result in report.of("open"):
                if result.outcome != WRONG:
                    continue
                known = "  (known miss)" if result.entry.id in known_misses else ""
                lines.append(
                    f"    wrong: {result.entry.id}: {result.why}: "
                    f"{_expected(result.entry)} -> {_chosen(result.decision)}{known}"
                )
            unplaced = [r.entry.id for r in report.of("open") if r.outcome == MISSED]
            if unplaced:
                lines.append(f"    missed: {', '.join(unplaced)}")
    return "\n".join(lines)


def _of(group: Mapping[str, int]) -> str:
    return f"{group['right']}/{group['of']}"


def _expected(entry: Entry) -> str:
    if entry.expect == "do":
        return " then ".join("|".join(step.capabilities) for step in entry.steps)
    return {"ask": "a question", "answer": "an answer", "nothing": "nothing"}[entry.expect]


def _chosen(decision: Decision) -> str:
    if decision.steps:
        return "plan " + " then ".join(decision.steps)
    return decision.capability or decision.route or "nothing"


def _tally(items: Any) -> dict[str, int]:
    found: dict[str, int] = {}
    for item in items:
        found[item] = found.get(item, 0) + 1
    return dict(sorted(found.items()))


def _percentiles(values: Sequence[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    ordered = sorted(values)
    return statistics.median(ordered), ordered[max(0, round(0.95 * len(ordered)) - 1)]
