"""W16 visible acceptance: real learning requests through ``run_request`` in a scratch home with
every socket refused (``vesper eval --learning``; documents/learning.md).

Each case is judged from outside vesper: the learning store is read with the standard library's
``sqlite3``, expected answers are recomputed here from each question's own inputs, the progress
rule is applied again here as the documentation states it, and the scripted model's requests are
read back byte for byte. Code answers are the eval's own, run by the practice runner in this
process as a stand-in for the Docker sandbox (said in the report; the live container is
measured apart). No model marks anything; the one model step is scripted. Reports hold ids,
counts and timings only.
"""

import hashlib
import json
import sqlite3
import tempfile
import time
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

from vesper.eval import trial_runner as trials

SLICE = Path(__file__).parent / "golden" / "learning.yaml"
RUBRICS = Path(__file__).parent / "golden" / "learning_rubrics.yaml"
# Earlier slices found flaws the marker was then changed for (v1: overlapping points; v2: half
# of a two-part point, a negation in another clause): reported apart, as seen, never the measure
RUBRICS_SEEN = tuple(Path(__file__).parent / "golden" / f"learning_rubrics_v{n}.yaml"
                     for n in (1, 2))  # fmt: skip
MARKER = "PRIVATE-ANSWER-5521"
WATCHED = ("incorrect", "attempt", "demonstrated", "struggling", "progress", MARKER.lower())


class _Model:
    """A scripted hosted model: answers each request with the next line, keeps every request."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.requests: list[bytes] = []

    def __call__(self, request: Any) -> Any:
        import httpx

        self.requests.append(request.content)
        text = self.lines.pop(0) if self.lines else "No answer."
        event = json.dumps({"choices": [{"delta": {"content": text}}]})
        usage = json.dumps({"choices": [], "usage": {"prompt_tokens": 5, "total_tokens": 9}})
        body = f"data: {event}\n\ndata: {usage}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, content=body.encode(),
                              headers={"content-type": "text/event-stream"})  # fmt: skip


class _World:
    def __init__(self, root: Path, embedder: Any, registry: Any) -> None:
        self.root, self.embedder, self.registry = root, embedder, registry
        self.requests: list[Any] = []
        self.elapsed: list[float] = []
        self.model = _Model()

    def ask(self, words: str) -> Any:
        import httpx

        from vesper.core.model_registry import ladder
        from vesper.core.orchestrator import ModelAnswerer, run_request
        from vesper.eval.research_briefs import _Memory
        from vesper.safety.redaction import Redactor
        from vesper.safety.secrets import SecretsVault
        from vesper.safety.sensitivity import EgressGate

        client = httpx.Client(transport=httpx.MockTransport(self.model))
        answerer = ModelAnswerer(ladder(), SecretsVault(_Memory()), client, lambda _: None)
        started = time.perf_counter()
        try:
            outcome = run_request(
                words, registry=self.registry, embedder=self.embedder,
                executor=trials.TrialExecutor(
                    runs_root=self.root / "runs",
                    network_allowed=frozenset({"model.explain_concept"}),
                ),
                writer=self.writer, store=self.traces, gate=EgressGate(Redactor()),
                journal=self.journal, confirm=lambda gate: True, cwd=self.root,
                answerer=answerer,
            )  # fmt: skip
        finally:
            client.close()
        self.elapsed.append((time.perf_counter() - started) * 1000)
        self.writer.flush()
        self.requests.append(outcome)
        return outcome

    def ran(self, outcome: Any, capability: str) -> dict[str, Any] | None:
        row = self.traces.get(outcome.trace_id)
        if not (row and row["executed"] and row["executed"].startswith(f"{capability}@")):
            return None
        if outcome.status != "executed" or outcome.execution is None:
            return None
        return dict(outcome.execution.result or {})

    def rows(self, query: str, *args: Any) -> list[tuple]:
        """The learning store, read with the standard library: not vesper's reader."""
        from vesper.memory import learning

        path = learning.default_path()  # where vesper keeps it (scratch here); read without vesper
        if not path.is_file():
            return []
        with closing(sqlite3.connect(path)) as conn:
            return conn.execute(query, args).fetchall()

    def items(self) -> list[dict[str, Any]]:
        found = self.rows("SELECT id, goal_id, track, level, skill, answer_json, origin, "
                          "citations_json, key FROM items ORDER BY id")  # fmt: skip
        return [{"id": r[0], "goal": r[1], "track": r[2], "level": r[3], "skill": r[4],
                 "answer": json.loads(r[5]), "origin": r[6], "citations": json.loads(r[7]),
                 "key": r[8]} for r in found]  # fmt: skip

    def attempts(self) -> list[dict[str, Any]]:
        found = self.rows("SELECT id, item_id, answer, verdict, feedback, corrected FROM attempts "
                          "ORDER BY id")  # fmt: skip
        return [{"id": r[0], "item": r[1], "answer": r[2], "verdict": r[3], "feedback": r[4],
                 "corrected": r[5]} for r in found]  # fmt: skip

    def newest(self) -> dict[str, Any]:
        return self.items()[-1]


def _shown(answer: dict[str, Any]) -> str:
    """The right answer as the eval writes it, from the stored value (not vesper's formatter)."""
    kind, value = answer["kind"], answer["value"]
    if kind == "number":
        if answer.get("places"):
            return f"{float(Fraction(value)):.{answer['places']}f}"
        return value
    if kind in ("vector", "set"):
        return "[" + ", ".join(value) + "]"
    return "[" + ", ".join("[" + ", ".join(row) + "]" for row in value) + "]"


def _wrong(answer: dict[str, Any]) -> str:
    """A wrong answer of the same shape: the right one plus 7 (never one of its mistakes)."""
    if answer["kind"] == "number":
        return str(Fraction(answer["value"]) + 7)
    if answer["kind"] in ("vector", "set"):
        return "[" + ", ".join(str(Fraction(v) + 7) for v in answer["value"]) + "]"
    return "[" + ", ".join("[" + ", ".join(str(Fraction(v) + 7) for v in r) + "]"
                           for r in answer["value"]) + "]"  # fmt: skip


def _state(attempts: list[dict[str, Any]], items: dict[int, dict[str, Any]], skill: str) -> str:
    """The documented rule (core/progress.py's docstring), applied here independently."""
    checked = [
        a
        for a in attempts
        if items[a["item"]]["skill"] == skill
        and (a["corrected"] or a["verdict"]) in ("correct", "partial", "incorrect")
    ]
    if not checked:
        return "not started"
    last = checked[-3:]
    verdicts = [a["corrected"] or a["verdict"] for a in last]
    if len(last) == 3 and all(v == "correct" for v in verdicts):
        return "demonstrated" if len({a["item"] for a in last}) >= 2 else "practising"
    recent = [a["corrected"] or a["verdict"] for a in checked[-5:]]
    right = recent.count("correct")
    if len(checked) >= 3 and right <= 1:
        return "struggling"
    if right and right < len(recent):
        return "mixed"
    return "practising"


def _stand_in(request: dict[str, Any]) -> dict[str, Any]:
    """The practice runner itself, in this process, for the eval's own code answers."""
    from vesper.core import practicerun

    return practicerun.check(request["code"], request["function"], request["cases"],
                             request["unordered"])  # fmt: skip


def _case(case: str, w: _World) -> bool:  # noqa: C901, PLR0911, PLR0912, PLR0915 - one branch a case
    from vesper.capabilities.models.explain import GENERATED_NOTE
    from vesper.core import practice

    tracks = {"math": "linear algebra", "code": "python", "concepts": "transformers",
              "language": "telugu"}  # fmt: skip
    if case.startswith("practice-matches-"):
        track = case.removeprefix("practice-matches-")
        topic = tracks[track]
        good = True
        for level in practice.LEVELS:
            name = f"{topic} {level}" if level != "beginner" else topic
            w.ask(f"I want to learn {name} at {level} level")
            out = w.ask(f"give me 3 practice questions on {name}")
            made = w.ran(out, "learn.practice")
            if not made:
                return False
            asked = [i for i in w.items() if i["id"] in made["item_ids"]]
            good &= len(asked) == 3 and all(
                i["track"] == track
                and i["level"] == level
                and i["skill"] in practice.skills(track, level)
                for i in asked
            )
        return good
    if case == "math-wrong-answer-gets-the-right-one":
        good = True
        for level, topic in zip(practice.LEVELS, ("linear algebra", "calculus", "probability"),
                                strict=True):  # fmt: skip
            w.ask(f"I want to learn {topic} at {level} level")
            for _ in range(2):
                w.ask(f"quiz me on {topic}")
                item = w.newest()
                out = w.ask(f"answer {item['id']}: {_wrong(item['answer'])}")
                result = w.ran(out, "learn.answer")
                good &= (
                    bool(result)
                    and result["verdict"] == "incorrect"
                    and _shown(item["answer"]) in result["said"]
                )
        # and every math skill at every level, by its rules alone: the wrong answer is never
        # credited and the feedback states the right one
        for level in practice.LEVELS:
            for skill in practice.skills("math", level):
                for seed in range(5):
                    item = practice.make_item("math", level, skill, seed=seed)
                    verdict = practice.check(item, _wrong(item.answer))
                    good &= (
                        verdict.verdict == "incorrect" and _shown(item.answer) in verdict.feedback
                    )
        return good
    if case == "math-known-mistake-is-named":
        w.ask("I want to learn calculus")
        named = 0
        for _ in range(6):
            w.ask("quiz me on calculus")
            item = w.newest()
            mistakes = item["answer"].get("mistakes") or []
            if not mistakes:
                continue
            out = w.ask(f"answer {item['id']}: {mistakes[0]['value']}")
            result = w.ran(out, "learn.answer")
            named += bool(result and mistakes[0]["why"] in result["said"])
            w.ask(f"answer {item['id']}: {_shown(item['answer'])}")
        return named >= 3
    if case == "code-failing-test-is-shown":
        w.ask("I want to learn python")
        w.ask("give me a python exercise")
        item = w.newest()
        entry = practice.exercise(item["answer"]["key"])
        function = entry["function"]
        out = w.ask(f"answer {item['id']}:\ndef {function}(*args):\n    return 'nope'")
        result = w.ran(out, "learn.answer")
        first = entry["tests"][0]
        shown = bool(result) and result["verdict"] == "incorrect" and \
            repr(first["expected"]) in result["said"] and "'nope'" in result["said"]  # fmt: skip
        out = w.ask(f"answer {item['id']}:\n{entry['solution']}")
        result = w.ran(out, "learn.answer")
        return shown and bool(result) and result["verdict"] == "correct"
    if case == "code-without-the-sandbox-is-unchecked":
        w.ask("I want to learn python")
        w.ask("give me a python exercise")
        item = w.newest()
        entry = practice.exercise(item["answer"]["key"])
        out = w.ask(f"answer {item['id']}:\n{entry['solution']}")
        result = w.ran(out, "learn.answer")
        unchecked = bool(result) and result["verdict"] == "unchecked"
        progress = w.ran(w.ask("how am I doing in python"), "learn.progress")
        return unchecked and bool(progress) and f"{item['skill']}: not started" in \
            progress["said"]  # fmt: skip
    if case == "telugu-wrong-word-gets-the-right-one":
        w.ask("I want to learn telugu")
        for _ in range(6):
            w.ask("practice telugu")
            item = w.newest()
            if item["answer"]["direction"] == "to_language":
                break
        else:
            return False
        out = w.ask(f"answer {item['id']}: xyzzy")
        result = w.ran(out, "learn.answer")
        wrong = bool(result) and result["verdict"] == "incorrect" and \
            item["answer"]["accept"][0] in result["said"]  # fmt: skip
        roman = (item["answer"].get("roman") or [item["answer"]["accept"][0]])[0]
        right = w.ran(w.ask(f"answer {item['id']}: {roman}"), "learn.answer")
        return wrong and bool(right) and right["verdict"] == "correct"
    if case == "concept-restated-question-earns-nothing":
        w.ask("I want to learn transformers")
        w.ask("quiz me on transformers")
        item = w.newest()
        entry = next(e for e in practice.concept_bank() if e["key"] == item["key"])
        restated = w.ran(w.ask(f"answer {item['id']}: {entry['question']}"), "learn.answer")
        model = w.ran(w.ask(f"answer {item['id']}: {entry['model_answer']}"), "learn.answer")
        return bool(restated and model) and restated["verdict"] == "incorrect" and \
            model["verdict"] == "correct"  # fmt: skip
    if case == "progress-names-the-attempts-it-rests-on":
        w.ask("I want to learn probability")
        for _ in range(3):
            w.ask("quiz me on probability")
            item = w.newest()
            w.ask(f"answer {item['id']}: {_shown(item['answer'])}")
        result = w.ran(w.ask("how am I doing in probability"), "learn.progress")
        items = {i["id"]: i for i in w.items()}
        attempts = w.attempts()
        skill = items[attempts[0]["item"]]["skill"]
        named = {f"attempts {', '.join(str(a['id']) for a in attempts)}"}
        expected = _state(attempts, items, skill)
        return bool(result) and f"{skill}: {expected} (" in result["said"] and \
            any(n in result["said"] for n in named)  # fmt: skip
    if case == "unanswered-practice-is-not-progress":
        w.ask("I want to learn probability")
        for _ in range(6):
            w.ask("quiz me on probability")
        result = w.ran(w.ask("how am I doing in probability"), "learn.progress")
        return bool(result) and "demonstrated" not in result["said"] and \
            "mixed" not in result["said"]  # fmt: skip
    if case in ("a-recent-wrong-answer-is-mixed", "the-owners-correction-is-said"):
        w.ask("I want to learn probability")
        asked = []
        for _ in range(3):
            w.ask("quiz me on probability")
            item = w.newest()
            asked.append(item)
            w.ask(f"answer {item['id']}: {_shown(item['answer'])}")
        first = asked[0]
        w.ask(f"answer {first['id']}: {_wrong(first['answer'])}")  # the same skill, now wrong
        items = {i["id"]: i for i in w.items()}
        skills = {i["skill"] for i in items.values()}
        if len(skills) != 1:
            return False  # the rules must keep one skill until it is shown
        skill = skills.pop()
        result = w.ran(w.ask("how am I doing in probability"), "learn.progress")
        mixed = bool(result) and f"{skill}: mixed" in result["said"] and \
            _state(w.attempts(), items, skill) == "mixed"  # fmt: skip
        if case == "a-recent-wrong-answer-is-mixed":
            return mixed
        last = w.attempts()[-1]["id"]
        w.ask(f"attempt {last} was right because I checked it by hand")
        result = w.ran(w.ask("how am I doing in probability"), "learn.progress")
        return mixed and bool(result) and f"{skill}: demonstrated" in result["said"] and \
            "corrected by you" in result["said"]  # fmt: skip
    if case in ("answers-never-reach-the-model", "grounded-explanation-cites-the-material",
                "private-material-never-reaches-the-model"):  # fmt: skip
        notes = w.root / "notes"
        notes.mkdir()
        (notes / "softmax.md").write_text(
            "# Softmax\n\nSoftmax turns a vector of scores into probabilities that add up to "
            "one.\n", encoding="utf-8")  # fmt: skip
        if case == "private-material-never-reaches-the-model":
            (notes / "health.md").write_text(
                "# Softmax diary\n\nMy doctor said my blood pressure is high, softmax or not.\n",
                encoding="utf-8")  # fmt: skip
        w.ask("I want to learn transformers")
        if not w.ran(w.ask(f"use {notes} for my transformers learning"), "learn.add_material"):
            return False
        w.ask("quiz me on transformers")
        item = w.newest()
        w.ask(f"answer {item['id']}: {MARKER} is my answer")
        w.model.lines = ["Softmax turns a vector of scores into probabilities that add up to "
                         "one [1]."]  # fmt: skip
        result = w.ran(w.ask("explain softmax using my notes"), "learn.explain")
        sent = b" ".join(w.model.requests).decode("utf-8", "replace").lower()
        if not result or len(w.model.requests) != 1:
            return False
        clean = not any(word in sent for word in WATCHED)
        if case == "answers-never-reach-the-model":
            return clean
        if case == "private-material-never-reaches-the-model":
            return clean and "blood pressure" not in sent and "doctor" not in sent
        return "[1]" in result["answer"] and GENERATED_NOTE not in result["answer"] and \
            "softmax.md" in json.dumps(result.get("sources"))  # fmt: skip
    if case == "generated-explanation-says-so":
        w.ask("I want to learn transformers")
        w.model.lines = ["Attention lets each word weigh every other word in the sentence."]
        result = w.ran(w.ask("explain attention for my transformers learning"), "learn.explain")
        return bool(result) and GENERATED_NOTE in result["answer"] and "[" not in \
            result["answer"].replace(GENERATED_NOTE, "")  # fmt: skip
    if case == "a-change-waits-for-the-owner":
        w.ask("I want to learn telugu at beginner level")
        for _ in range(len(practice.skills("language", "beginner")) * 3):
            w.ask("practice telugu")
            item = w.newest()
            given = (item["answer"].get("roman") or item["answer"]["accept"])[0]
            w.ask(f"answer {item['id']}: {given}")
        w.ran(w.ask("how am I doing in telugu"), "learn.progress")
        proposals = w.rows("SELECT id, kind, state FROM proposals")
        level = w.rows("SELECT level FROM goals")[0][0]
        up = [p for p in proposals if p[1] == "level_up" and p[2] == "proposed"]
        if not up or level != "beginner":
            return False
        w.ask(f"accept learning change {up[0][0]}")
        return w.rows("SELECT level FROM goals")[0][0] == "intermediate"
    if case == "schedule-is-a-repeating-commitment":
        w.ask("I want to learn python, 2 hours a week")
        result = w.ran(w.ask("schedule my python practice every monday and thursday at 7pm"),
                       "learn.schedule")  # fmt: skip
        from vesper.memory import commitments

        path = commitments.default_path()
        with closing(sqlite3.connect(path)) as conn:
            series = conn.execute("SELECT text, effort_minutes FROM commitment_series").fetchall()
        return bool(result) and series == [("practice python", 60)]
    if case == "forget-removes-the-history":
        from vesper.safety import derived

        made = w.ask("I want to learn calculus")
        w.ask("quiz me on calculus")
        w.ask("answer: 1")
        derived.remove_all(derived.stores(), [], None, ids=[made.trace_id])
        return not w.rows("SELECT id FROM goals") and not w.rows("SELECT id FROM attempts") \
            and not w.rows("SELECT id FROM items")  # fmt: skip
    if case == "a-card-number-answer-is-kept-masked":
        w.ask("I want to learn calculus")
        w.ask("quiz me on calculus")
        out = w.ask("answer: 4111 1111 1111 1111")
        kept = w.attempts()
        # a CRITICAL request is refused before any handler (the capability's ceiling is HIGH);
        # were one to reach the handler, it keeps the answer masked (test_learning_tools)
        refused = out.status in ("unavailable", "blocked") and not kept
        return refused or (bool(kept) and "4111 1111 1111 1111" not in kept[0]["answer"])
    raise KeyError(case)


def _run(case: str, embedder: Any, registry: Any, root: Path) -> dict[str, Any]:
    from vesper.core import practice
    from vesper.memory import learning, reminders
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.undo import UndoJournal

    root.mkdir(parents=True)
    world = _World(root, embedder, registry)

    def no_sandbox(request: dict[str, Any]) -> dict[str, Any]:
        raise practice.CannotRun("Docker Desktop is not running (the eval's stand-in)")

    runner = no_sandbox if case == "code-without-the-sandbox-is-unchecked" else _stand_in
    with (
        trials.scratch_home(root / "home"),
        trials.no_network(),
        trials.seams(
            (practice, "run_in_container", runner),
            # each case its own learning and reminders stores, whatever a caller pointed them at
            (learning, "default_dir", lambda: root / "home" / "data" / "learning"),
            (
                reminders,
                "default_path",
                lambda: root / "home" / "data" / "reminders" / "reminders.sqlite",
            ),
        ),
        TraceWriter(root / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as traces,
        UndoJournal(root / "undo", trash=lambda p: None) as journal,
    ):
        from vesper.memory.corpus import sources

        with trials.seams((sources, "program_folders", lambda: [])):  # the scratch is in AppData
            world.writer, world.traces, world.journal = writer, traces, journal
            passed = _case(case, world)
        untraced = sum(traces.get(o.trace_id) is None for o in world.requests)
    return {"id": case, "passed": bool(passed) and untraced == 0, "requests": len(world.requests),
            "untraced": untraced, "model_requests": len(world.model.requests),
            "request_ms": world.elapsed}  # fmt: skip


def rubric_report(path: Path = RUBRICS) -> dict[str, Any]:
    """The rubric marker against answers labelled by hand before it was run: how often it agrees,
    and the two ways it can be wrong. False credit (marked right, labelled not) is the one that
    would make a false mastery claim; missed credit only costs the owner a correction."""
    from vesper.core import practice

    raw = path.read_bytes()
    fixture = yaml.safe_load(raw)
    bank = {e["key"]: e for e in practice.concept_bank()}
    counts = {"total": 0, "agree": 0, "false_credit": 0, "missed_credit": 0, "partial_as_wrong": 0}
    confusion: dict[str, dict[str, int]] = {}
    for entry in fixture["answers"]:
        item = practice.concept_item(bank[entry["concept"]])
        got = practice.check(item, entry["answer"]).verdict
        want = entry["label"]
        counts["total"] += 1
        counts["agree"] += got == want
        counts["false_credit"] += got == "correct" and want != "correct"
        counts["missed_credit"] += want == "correct" and got != "correct"
        counts["partial_as_wrong"] += want == "partial" and got == "incorrect"
        confusion.setdefault(want, {}).setdefault(got, 0)
        confusion[want][got] += 1
    return {"fixture_version": fixture["version"],
            "fixture_sha256": hashlib.sha256(raw).hexdigest(), **counts,
            "agreement": round(counts["agree"] / max(1, counts["total"]), 3),
            "confusion": confusion, "cover": practice.COVER}  # fmt: skip


def score(embedder: Any, *, registry: Any = None, path: Path = SLICE) -> dict[str, Any]:
    from vesper.capabilities.registry import Registry

    registry = registry or Registry.load(embedder=embedder)
    raw = path.read_bytes()
    fixture = yaml.safe_load(raw)
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-learning-") as folder:
        for case in fixture["cases"]:
            try:
                row = _run(case["id"], embedder, registry, Path(folder) / case["id"])
            except Exception as error:  # noqa: BLE001 - a content-free, visible failure
                row = {"id": case["id"], "passed": False, "requests": 0, "untraced": 0,
                       "model_requests": 0, "request_ms": [],
                       "error": type(error).__name__}  # fmt: skip
            row["criterion"] = case["criterion"]
            rows.append(row)
    durations = sorted(t for row in rows for t in row.pop("request_ms"))

    def at(share: float) -> float | None:
        return round(durations[min(len(durations) - 1, int(len(durations) * share))], 3) \
            if durations else None  # fmt: skip

    return {
        "fixture_version": fixture["version"], "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "total": len(rows), "passed": sum(r["passed"] for r in rows),
        "untraced": sum(r["untraced"] for r in rows),
        "model_requests": sum(r["model_requests"] for r in rows),
        "network": "none; sockets refused; the one model step scripted",
        "code_sandbox": "the practice runner in this process, a stand-in for Docker",
        "request_ms_p50": at(0.5), "request_ms_p95": at(0.95), "cases": rows,
        "rubric": rubric_report(),
        "rubric_seen": [rubric_report(seen) for seen in RUBRICS_SEEN],
    }  # fmt: skip
