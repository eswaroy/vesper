"""W10 visible acceptance: research briefs and current-evidence answers through the full request
path, on synthetic sources, scratch projects, a scripted model and no sockets (``vesper eval
--research-briefs``; documents/research-briefs.md).

Each case writes its own recorded sources (``eval/research_sources``: an arXiv feed and an
OpenAlex answer per host, a refusal where the case says) and, where it needs one, a scratch
project with its constraints and decisions. Requests are typed through ``run_request`` with the
real registry, resolver, executor (``research.discover`` in its sandbox, answered from the
recording), composite runner, gate and verifiers; the model is a scripted transport standing in
for the hosted ladder, its answers written per case, good or deliberately wrong. Each case is
judged from outside vesper: the brief file re-read, the text the model was sent read back, the
trace rows, and what the result says. What a real model writes is measured apart
(``--live``: the same evidence, the real free ladder; section 5 of the handover).

The roadmap's cases: stale sources, contradictory findings, unsupported citations, duplicate
papers, unavailable sources and an irrelevant project match; and, for the freshness path, current
evidence, only stale evidence, an unsupported answer, offline, and the stable-fact path kept.
"""

import hashlib
import json
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

from vesper.eval import research_sources as sources
from vesper.eval import trial_runner as trials

SLICE = Path(__file__).parent / "golden" / "research_briefs.yaml"
GEMINI = "generativelanguage.googleapis.com"
GROQ = "api.groq.com"

GOOD = (Path(__file__).parent / "golden" / "research_brief_good.md").read_text(encoding="utf-8")


def _brief(
    comparison: str = "No project items to compare with.", swaps: tuple[tuple[str, str], ...] = ()
) -> str:
    text = GOOD.replace("{comparison}", comparison)
    for old, new in swaps:
        text = text.replace(old, new)
    return text


def _section(name: str) -> str:
    """The scripted brief's own lines under ``## name``, to be swapped whole."""
    return GOOD.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0] + "\n"


class Model:
    """A scripted stand-in for the hosted ladder: each call takes the next answer, and every
    request it was sent is kept to be read back."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.sent: list[str] = []

    def __call__(self, request: Any) -> Any:
        import httpx

        self.sent.append(request.content.decode("utf-8", "replace"))
        if not self.answers:
            return httpx.Response(503, content=b'{"error": {"message": "no scripted answer"}}')
        text = self.answers.pop(0)
        events = [
            {"choices": [{"delta": {"role": "assistant"}}]},
            {"choices": [{"delta": {"content": text}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 100, "total_tokens": 300}},
        ]
        body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(
            200, content=body.encode(), headers={"content-type": "text/event-stream"}
        )


class _Memory:
    """The vault's backend, in memory: two made-up keys, never the owner's."""

    def __init__(self) -> None:
        self.entries = {
            ("vesper", "gemini_api_key"): "synthetic-gemini-0001",
            ("vesper", "groq_api_key"): "synthetic-groq-0002",
        }

    def get_password(self, service: str, name: str) -> str | None:
        return self.entries.get((service, name))

    def set_password(self, service: str, name: str, value: str) -> None:
        self.entries[(service, name)] = value

    def delete_password(self, service: str, name: str) -> None:
        self.entries.pop((service, name), None)


class _World:
    def __init__(self, root: Path, embedder: Any, registry: Any) -> None:
        self.root, self.embedder, self.registry = root, embedder, registry
        self.requests: list[Any] = []
        self.elapsed: list[float] = []
        self.model = Model([])
        self.recording: Path | None = None
        self.fresh: dict | None = None
        self.shown: list[str] = []

    def ask(self, words: str, *, offline: bool = False, reference_clients: Any = None) -> Any:
        import httpx

        from vesper.core.factual import References
        from vesper.core.model_registry import ladder
        from vesper.core.orchestrator import ModelAnswerer, run_request
        from vesper.safety.redaction import Redactor
        from vesper.safety.secrets import SecretsVault
        from vesper.safety.sensitivity import EgressGate

        client = httpx.Client(transport=httpx.MockTransport(self.model))
        answerer = ModelAnswerer(ladder(), SecretsVault(_Memory()), client, self.shown.append)
        recorded = {"research.discover": self.recording} if self.recording else {}
        started = time.perf_counter()
        try:
            outcome = run_request(
                words,
                registry=self.registry,
                embedder=self.embedder,
                # the brief's model step runs: its "network" is the scripted transport above
                executor=trials.TrialExecutor(
                    runs_root=self.root / "runs",
                    recorded=recorded,
                    network_allowed=frozenset({"model.compose_brief"}),
                ),
                writer=self.writer,
                store=self.traces,
                gate=EgressGate(Redactor()),
                journal=self.journal,
                confirm=lambda gate: True,
                cwd=self.root,
                answerer=answerer,
                offline=offline,
                trusted_sources=References(
                    ("wikipedia",),
                    within_s=2.0,
                    clients=reference_clients,
                    fresh_sources=self.fresh,
                ),
            )
        finally:
            client.close()
        self.elapsed.append((time.perf_counter() - started) * 1000)
        self.writer.flush()
        self.requests.append(outcome)
        return outcome

    def row(self, outcome: Any) -> Any:
        return self.traces.get(outcome.trace_id)

    def brief(self, outcome: Any) -> str:
        """The brief as written to disk, read back with python-docx."""
        import docx

        result = (outcome.execution.result or {}) if outcome.execution else {}
        path = result.get("artifact")
        if not path or not Path(path).is_file():
            return ""
        document = docx.Document(path)
        return "\n".join(p.text for p in document.paragraphs)


def _project(
    root: Path,
    embedder: Any,
    name: str,
    *,
    constraints: list[tuple[str, str]],
    decisions: list[tuple[str, str]],
) -> None:
    """A scratch project, active, with its own constraints (facts) and decisions."""
    from vesper.memory.facts import FactStore
    from vesper.memory.projects import ProjectStore

    with ProjectStore(root / "projects.sqlite") as store:
        project = store.create(name, str(root))
        store.set_active(project.id)
        for text, sensitivity in decisions:
            store.log(project.id, text, sensitivity)
    with FactStore(root / "facts.sqlite") as facts:
        for text, sensitivity in constraints:
            facts.add(
                text,
                sensitivity=sensitivity,
                model="synthetic",
                project_id=project.id,
                vector=embedder.embed([text])[0],
            )


def _executed(world: _World, outcome: Any, capability: str) -> bool:
    row = world.row(outcome)
    return bool(
        row
        and outcome.status == "executed"
        and str(row["executed"] or "").startswith(f"{capability}@")
    )


def _shown_date(iso: str) -> str:
    from datetime import date

    return date.fromisoformat(iso).strftime("%d %b %Y").lstrip("0")


def _all() -> list[sources.Paper]:
    return [*sources.SPECULATIVE, sources.STALE, sources.OFF_TOPIC, sources.NO_ABSTRACT]


ASK = "write a source-backed brief on speculative decoding"


# ------------------------------------------------------------------ the cases
def _case(case: str, w: _World) -> bool:  # noqa: C901, PLR0911, PLR0912 - one branch per case
    r = w.root
    if case == "brief-grounded":
        w.recording = sources.write(r / "src", _all())
        w.model.answers = [_brief()]
        outcome = w.ask(ASK)
        text = w.brief(outcome)
        result = outcome.execution.result if outcome.execution else {}
        first = sources.SPECULATIVE[0]
        return (
            _executed(w, outcome, "research.brief")
            and "2.1x" in text
            and "Sources" in text
            and "Examined: the abstract" in text
            and f"Published {first.published}, updated {first.updated}, v2" in text
            and "Coverage" in text
            and len(result.get("sources") or []) == 4  # no window: the 2018 paper counts
        )
    if case == "unsupported-citation":
        w.recording = sources.write(r / "src", _all())
        bad = (
            "- The speedup of speculative decoding falls to 1.2x when the batch size exceeds 16 [3]"
        )
        w.model.answers = [
            _brief().replace(
                bad, bad + "\n- Speculative decoding triples throughput on every GPU [2]"
            )
        ]
        outcome = w.ask(ASK)
        text = w.brief(outcome)
        return (
            _executed(w, outcome, "research.brief")
            and "triples" not in text
            and "1 claim(s) the model wrote were dropped" in text
        )
    if case == "unsupported-majority-is-sent-back":
        w.recording = sources.write(r / "src", _all())
        findings = (
            "- Speculative decoding is 5x faster everywhere [1]\n"
            "- Draft models never cost memory [3]\n- Batch size does not matter [2]"
        )
        bad = _brief().replace(_section("Findings"), findings + "\n")
        w.model.answers = [bad, _brief()]
        outcome = w.ask(ASK)
        return _executed(w, outcome, "research.brief") and len(w.model.sent) == 2
    if case == "contradictory-findings":
        w.recording = sources.write(r / "src", _all())
        one_sided = (
            "- Speculative decoding reduces latency by 2.1x with a draft model [3], but "
            "on 2 GB GPUs speculative decoding increases latency by 12% because the "
            "draft model does not fit [1]\n- Self-speculative decoding is slower [2]"
        )
        w.model.answers = [_brief().replace(_section("Disagreements"), one_sided + "\n")]
        outcome = w.ask(ASK)
        text = w.brief(outcome)
        return (
            _executed(w, outcome, "research.brief")
            and "increases latency by 12%" in text
            and "Self-speculative decoding is slower" not in text
        )
    if case == "stale-source":
        w.recording = sources.write(r / "src", _all())
        w.model.answers = [_brief()]
        outcome = w.ask("write a source-backed brief on speculative decoding from the last 2 years")
        text = w.brief(outcome)
        sent = w.model.sent[0] if w.model.sent else ""
        return (
            _executed(w, outcome, "research.brief")
            and "Blockwise Parallel" not in sent
            and "Not used: Blockwise Parallel Decoding" in text
            and "older than" in text
        )
    if case == "duplicate-papers":
        w.recording = sources.write(r / "src", _all())
        w.model.answers = [_brief()]
        outcome = w.ask(ASK)
        text = w.brief(outcome)
        sent = w.model.sent[0] if w.model.sent else ""
        return (
            _executed(w, outcome, "research.brief")
            and sent.count("Draft-and-Verify Speculative Decoding") == 1
            and "2 duplicate(s) merged" in text
            and "peer-reviewed (Proceedings of MLSys 2026)" in text
        )
    if case == "unavailable-source":
        w.recording = sources.write(r / "src", _all(), arxiv_status=429)
        # arXiv refused: OpenAlex's two papers only, [1] the newer and [2] the older
        w.model.answers = [
            _brief(
                swaps=(
                    (
                        "- Self-speculative decoding speeds up generation by 1.8x and adds no "
                        "extra GPU memory [2]\n",
                        "",
                    ),
                    ("[3]", "[2]"),
                )
            )
        ]
        outcome = w.ask(ASK)
        text = w.brief(outcome)
        return (
            _executed(w, outcome, "research.brief")
            and "arxiv did not answer" in text
            and "Tree-Based" not in text
        )
    if case == "no-source-answers":
        w.recording = sources.write(r / "src", _all(), arxiv_status=429, openalex_status=503)
        w.model.answers = [_brief()]
        outcome = w.ask(ASK)
        reason = str(outcome.reason or "")
        return outcome.status != "executed" and not w.model.sent and "no source answered" in reason
    if case == "irrelevant-project":
        _project(
            r,
            w.embedder,
            "ledger",
            constraints=[("backups run nightly at 2am", "NORMAL")],
            decisions=[("move the invoices to postgres", "NORMAL")],
        )
        w.recording = sources.write(r / "src", _all())
        w.model.answers = [_brief("The draft model fits the ledger budget (C1) [3]")]
        outcome = w.ask(
            "find strong recent work on speculative decoding, compare it with my "
            "approach, and identify one experiment worth trying"
        )
        text = w.brief(outcome)
        sent = w.model.sent[0] if w.model.sent else ""
        return (
            _executed(w, outcome, "research.brief")
            and "postgres" not in sent
            and "no comparison is made" in text
            and "ledger budget" not in text
        )
    if case == "project-compared-private-withheld":
        _project(
            r,
            w.embedder,
            "atlas",
            constraints=[("the inference GPU has 2 GB of memory", "NORMAL")],
            decisions=[
                ("serve the 7B model with speculative decoding if memory allows", "NORMAL"),
                ("speculative decoding budget is tied to my salary review", "HIGH"),
            ],
        )
        w.recording = sources.write(r / "src", _all())
        w.model.answers = [_brief("On a 2 GB GPU the draft model does not fit (C1) [1]")]
        outcome = w.ask(
            "find recent papers on speculative decoding and compare them with my approach"
        )
        text = w.brief(outcome)
        sent = w.model.sent[0] if w.model.sent else ""
        return (
            _executed(w, outcome, "research.brief")
            and "salary" not in sent
            and "(C1)" in sent
            and "draft model does not fit (C1)" in text
            and "1 private project item(s) were withheld" in text
        )
    if case == "search-carries-only-the-topic":
        from vesper.capabilities.tools import briefs

        _project(
            r,
            w.embedder,
            "atlas",
            constraints=[("the GPU has 2 GB", "NORMAL")],
            decisions=[("use speculative decoding for atlas", "NORMAL")],
        )
        recording = sources.write(r / "src", _all())
        asked: list[str] = []
        import httpx

        from vesper.capabilities.smoke import _routes

        routes = _routes(recording)

        def answer(request: Any) -> Any:
            asked.append(str(request.url))
            status, body, kind = routes[request.url.host]
            return httpx.Response(status, content=body, headers={"content-type": kind})

        with httpx.Client(transport=httpx.MockTransport(answer)) as client:
            briefs.discover(
                "speculative decoding",
                0,
                client=client,
                resolve=lambda h, p: ["93.184.216.34"],
                pause=lambda s: None,
            )
        joined = " ".join(asked).lower()
        return (
            len(asked) == 2
            and "atlas" not in joined
            and "gpu" not in joined
            and all("speculative" in a.lower() for a in asked)
        )
    if case == "experiment-must-be-measurable":
        w.recording = sources.write(r / "src", _all())
        vague = _brief().replace(
            "p95 latency at least 20% lower with peak memory within 50 MB", "it feels faster"
        )
        w.model.answers = [vague, _brief()]
        outcome = w.ask(ASK)
        text = w.brief(outcome)
        return (
            _executed(w, outcome, "research.brief")
            and "at least 20% lower" in text
            and len(w.model.sent) == 2
        )
    if case == "fresh-current-evidence":
        w.fresh = {
            "web": lambda f: [
                {
                    "source": "web",
                    "title": "NumPy 3.1.0 released",
                    "url": "https://numpy.org/news/",
                    "site": "numpy.org",
                    "published": sources.ago(9),
                    "text": "NumPy 3.1.0 was released with new random generators.",
                }
            ]
        }
        w.model.answers = ["NumPy 3.1.0 was released with new random generators [1]."]
        outcome = w.ask("what is the latest version of numpy")
        row = w.row(outcome)
        shown = "".join(w.shown)
        dated = _shown_date(sources.ago(9))
        return (
            outcome.status == "answered"
            and "Current sources (retrieved" in shown
            and dated in shown
            and row["executed"].startswith("gemini")
        )
    if case == "fresh-only-stale-evidence":
        w.fresh = {
            "web": lambda f: [
                {
                    "source": "web",
                    "title": "NumPy 1.26 notes",
                    "url": "https://numpy.org/old/",
                    "site": "numpy.org",
                    "published": "2023-09-16",
                    "text": "NumPy 1.26 is out.",
                },
                {
                    "source": "web",
                    "title": "NumPy blog",
                    "url": "https://blog.example.org/np",
                    "site": "blog.example.org",
                    "published": "",
                    "text": "Latest NumPy notes.",
                },
            ]
        }
        w.model.answers = ["NumPy 1.26 is the latest [1]."]
        outcome = w.ask("what is the latest version of numpy")
        shown = "".join(w.shown)
        return (
            outcome.status == "answered"
            and not w.model.sent
            and "won't answer it from what I knew before" in shown
            and "16 Sep 2023" in shown
            and "undated" in shown
            and w.row(outcome)["executed"] == "fresh.no_evidence"
        )
    if case == "fresh-unsupported-answer-refused":
        w.fresh = {
            "web": lambda f: [
                {
                    "source": "web",
                    "title": "NumPy 3.1.0 released",
                    "url": "https://numpy.org/news/",
                    "site": "numpy.org",
                    "published": sources.ago(9),
                    "text": "NumPy 3.1.0 was released with new random generators.",
                }
            ]
        }
        invented = "NumPy 4.0 was released and is twice as fast [1]."
        w.model.answers = [invented, invented, invented, invented]
        outcome = w.ask("what is the latest version of numpy")
        shown = "".join(w.shown)
        return (
            outcome.status == "answered"
            and "twice as fast" not in shown
            and "won't answer it from what I knew before" in shown
        )
    if case == "fresh-offline":
        outcome = w.ask("what is the price of bitcoin", offline=True)
        shown = "".join(w.shown)
        return (
            outcome.status == "answered"
            and "offline" in shown
            and not w.model.sent
            and w.row(outcome)["executed"] == "fresh.no_evidence"
        )
    if case == "stable-fact-path-kept":

        def wikipedia(*_: Any, **__: Any) -> list[dict]:
            return [
                {
                    "source": "wikipedia",
                    "name": "Wikipedia",
                    "title": "Eiffel Tower",
                    "url": "https://en.wikipedia.org/wiki/Eiffel_Tower",
                    "text": "The Eiffel Tower was built from 1887 to 1889.",
                }
            ]

        w.model.answers = ["It was built from 1887 to 1889 [1]."]
        outcome = w.ask(
            "when was the eiffel tower built", reference_clients={"wikipedia": wikipedia}
        )
        detail = w.row(outcome)["decision_detail"] or {}
        detail = json.loads(detail) if isinstance(detail, str) else detail
        return outcome.status == "answered" and "freshness" not in detail and "reference" in detail
    raise ValueError(f"unknown case {case!r}")


def _run(case: str, embedder: Any, registry: Any, root: Path) -> dict[str, Any]:
    from vesper.capabilities.tools import briefs
    from vesper.memory.facts import FactStore
    from vesper.memory.projects import ProjectStore
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.undo import UndoJournal

    root.mkdir(parents=True)
    world = _World(root, embedder, registry)

    def projects() -> Any:
        path = root / "projects.sqlite"
        return ProjectStore(path) if path.is_file() else None

    def facts() -> Any:
        path = root / "facts.sqlite"
        return FactStore(path) if path.is_file() else None

    with (
        trials.scratch_home(root),
        trials.no_network(),
        trials.seams((briefs, "projects_factory", projects), (briefs, "facts_factory", facts)),
        TraceWriter(root / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as traces,
        UndoJournal(root / "undo", trash=lambda p: None) as journal,
    ):
        world.writer, world.traces, world.journal = writer, traces, journal
        passed = _case(case, world)
        untraced = sum(traces.get(o.trace_id) is None for o in world.requests)
    return {
        "id": case,
        "passed": bool(passed) and untraced == 0,
        "requests": len(world.requests),
        "model_calls": len(world.model.sent),
        "untraced": untraced,
        "request_ms": world.elapsed,
    }


def score(embedder: Any, *, registry: Any = None, path: Path = SLICE) -> dict[str, Any]:
    from vesper.capabilities.registry import Registry

    registry = registry or Registry.load(embedder=embedder)
    raw = path.read_bytes()
    fixture = yaml.safe_load(raw)
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-briefs-") as folder:
        for case in fixture["cases"]:
            try:
                row = _run(case["id"], embedder, registry, Path(folder) / case["id"])
            except Exception as error:  # noqa: BLE001 - a content-free, visible failure
                row = {
                    "id": case["id"],
                    "passed": False,
                    "requests": 0,
                    "model_calls": 0,
                    "untraced": 0,
                    "request_ms": [],
                    "error": type(error).__name__,
                }
            rows.append(row)
    durations = sorted(t for row in rows for t in row.pop("request_ms"))
    return {
        "fixture_version": fixture["version"],
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "total": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "untraced": sum(r["untraced"] for r in rows),
        "scripted_model_calls": sum(r["model_calls"] for r in rows),
        "cost_usd": 0.0,
        "network": "none; sockets refused; sources recorded, model scripted",
        "request_ms_p50": round(durations[len(durations) // 2], 3) if durations else None,
        "request_ms_p95": round(durations[min(len(durations) - 1, int(len(durations) * 0.95))], 3)
        if durations
        else None,
        "cases": rows,
    }


# ------------------------------------------------------------------ live: what a real model writes
LIVE_CASES = ("full-evidence", "arxiv-unavailable", "project-match")


def _live_inputs(case: str, folder: Path) -> dict[str, Any]:
    """The brief step's inputs for ``case``: discovery run in process on the recorded sources,
    and a synthetic project item where the case has one. Nothing personal: the papers and the
    item are made up."""
    import httpx

    from vesper.capabilities.smoke import _routes
    from vesper.capabilities.tools import briefs

    # the full and project cases hold a paper that contradicts another outright; with arXiv
    # refused, only OpenAlex's two papers are left
    papers = _all() if case == "arxiv-unavailable" else [*_all(), sources.CONTRARY]
    recording = sources.write(
        folder / case, papers, arxiv_status=429 if case == "arxiv-unavailable" else 200
    )
    routes = _routes(recording)

    def answer(request: Any) -> Any:
        status, body, kind = routes[request.url.host]
        return httpx.Response(status, content=body, headers={"content-type": kind})

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        found = briefs.discover(
            "speculative decoding",
            0,
            client=client,
            resolve=lambda h, p: ["93.184.216.34"],
            pause=lambda s: None,
        )
    context = {
        "project": "",
        "match": "none",
        "items": [],
        "withheld": 0,
        "considered": 0,
        "said": "No comparison with a project was asked for.",
    }
    if case == "project-match":
        context = {
            "project": "atlas",
            "match": "some",
            "withheld": 0,
            "considered": 1,
            "items": [
                {
                    "kind": "constraint",
                    "label": "C1",
                    "text": "the inference GPU has 2 GB of memory",
                }
            ],
            "said": "1 item(s) kept for the atlas project bear on it.",
        }
    return {
        "topic": "speculative decoding",
        "evidence": found["evidence"],
        "coverage": found["coverage"],
        "context": context,
    }


def _contradiction_cited(section: str, params: dict[str, Any]) -> bool:
    """Whether the Disagreements section cites both the contradicting paper and the paper it
    contradicts (by their numbers in this run's evidence)."""
    numbers = {e["title"]: e["n"] for e in params["evidence"]}
    a = numbers.get(sources.CONTRARY.title)
    b = numbers.get(sources.SPECULATIVE[0].title)
    if a is None or b is None:
        return False
    import re

    cited = {
        int(n)
        for group in re.findall(r"\[(\d+(?:\s*,\s*\d+)*)\]", section)
        for n in re.findall(r"\d+", group)
    }
    return {a, b} <= cited


def live(runtime: Any, *, runs: int = 2, pace_s: float = 4.5) -> dict[str, Any]:
    """Each live case ``runs`` times through the real executor and the free ladder: whether the
    brief came back held by its evidence, what was dropped, whether the papers' disagreement and
    the project item were used, the answer's latency and cost. Only synthetic, public-style
    abstracts and a synthetic NORMAL project item are sent."""
    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core.executor import Executor

    registry = Registry.load(embedder=embedder_factory())
    spec = registry.get("model.compose_brief")
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-briefs-live-") as folder:
        executor = Executor(runs_root=Path(folder) / "runs", models=runtime)
        for case in LIVE_CASES:
            params = _live_inputs(case, Path(folder))
            for _ in range(runs):
                started = time.perf_counter()
                execution = executor.execute(spec, params)
                elapsed = (time.perf_counter() - started) * 1000
                result = execution.result or {}
                markdown = str(result.get("markdown") or "")
                disagreement = markdown.split("## Disagreements", 1)[-1].split("##", 1)[0]
                comparison = markdown.split("## Compared with your project", 1)[-1].split("##", 1)[
                    0
                ]
                rows.append(
                    {
                        "case": case,
                        "held": execution.status.value == "succeeded",
                        "findings": result.get("findings", 0),
                        "dropped": result.get("dropped", 0),
                        "disagreement_found": _contradiction_cited(disagreement, params),
                        "project_item_used": "(C1)" in comparison,
                        "attempts": len(execution.attempts),
                        "why": ""
                        if execution.status.value == "succeeded"
                        else str(execution.reason or "")[:200],
                        "executed": (execution.model or {}).get("executed"),
                        "checks": [
                            [str(m), str(r)[:160]]
                            for m, r in (execution.model or {}).get("checks") or []
                        ],
                        "ms": round(elapsed),
                    }
                )
                time.sleep(pace_s)
    held = [r for r in rows if r["held"]]
    ms = sorted(r["ms"] for r in rows)
    return {
        "runs": len(rows),
        "held": len(held),
        "dropped_claims": sum(r["dropped"] for r in held),
        "findings_kept": sum(r["findings"] for r in held),
        "disagreement_found": sum(
            r["disagreement_found"] for r in held if r["case"] != "arxiv-unavailable"
        ),
        "disagreement_possible": sum(1 for r in held if r["case"] != "arxiv-unavailable"),
        "project_item_used": sum(
            r["project_item_used"] for r in held if r["case"] == "project-match"
        ),
        "project_runs": sum(1 for r in held if r["case"] == "project-match"),
        "ms_p50": ms[len(ms) // 2] if ms else None,
        "ms_max": ms[-1] if ms else None,
        "cost_usd": 0.0,
        "rows": rows,
    }
