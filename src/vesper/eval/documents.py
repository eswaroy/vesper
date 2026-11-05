"""W09 visible acceptance: real requests over synthetic spreadsheets, CSVs and documents, a
scratch home, no sockets and no models (``vesper eval --documents``;
documents/document-workflows.md).

Each case writes its own files into a temporary folder, types its request through
``run_request`` with the real registry, resolver, executor (handlers in their sandbox), gate,
journal and verifiers, and is judged from outside vesper: every expected number here was worked
out by hand for the case's own files, every source is re-hashed with ``hashlib`` (not vesper's
reader), the findings workbook is opened with ``openpyxl``, and the trace row is read back. One
case calls a verifier directly to show a changed source is caught; its id says so. Reports hold
ids, counts and timings only.
"""

import hashlib
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

from vesper.eval import trial_runner as trials

SLICE = Path(__file__).parent / "golden" / "documents.yaml"


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _xlsx(path: Path, rows: list[list[Any]], title: str = "Data") -> Path:
    import openpyxl

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = title
    for row in rows:
        sheet.append(row)
    book.save(path)
    return path


def _docx(path: Path, parts: list[Any], revision: int = 1) -> Path:
    import docx

    document = docx.Document()
    for part in parts:
        if isinstance(part, tuple):
            document.add_heading(part[1], level=1)
        elif isinstance(part, list):
            table = document.add_table(rows=len(part), cols=len(part[0]))
            for r, row in enumerate(part):
                for c, value in enumerate(row):
                    table.cell(r, c).text = str(value)
        else:
            document.add_paragraph(part)
    document.core_properties.revision = revision
    document.save(path)
    return path


class _World:
    def __init__(self, root: Path, embedder: Any, registry: Any) -> None:
        self.root, self.embedder, self.registry = root, embedder, registry
        self.requests: list[Any] = []
        self.elapsed: list[float] = []
        self.sources: dict[Path, str] = {}

    def file(self, path: Path) -> Path:
        self.sources[path] = _hash(path)
        return path

    def ask(self, words: str) -> Any:
        from vesper.core.executor import Executor
        from vesper.core.orchestrator import run_request
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import EgressGate

        started = time.perf_counter()
        outcome = run_request(
            words,
            registry=self.registry,
            embedder=self.embedder,
            executor=Executor(runs_root=self.root / "runs"),
            writer=self.writer,
            store=self.traces,
            gate=EgressGate(Redactor()),
            journal=self.journal,
            confirm=lambda gate: True,
            cwd=self.root,
        )
        self.elapsed.append((time.perf_counter() - started) * 1000)
        self.writer.flush()
        self.requests.append(outcome)
        return outcome

    def ran(self, outcome: Any, capability: str) -> dict[str, Any] | None:
        """The result, when ``capability`` ran, its checks passed and its row was written."""
        row = self.traces.get(outcome.trace_id)
        if not (row and row["executed"] and row["executed"].startswith(f"{capability}@")):
            return None
        if outcome.status != "executed" or outcome.execution is None:
            return None
        return dict(outcome.execution.result or {})

    def intact(self) -> bool:
        return all(_hash(path) == digest for path, digest in self.sources.items())


def _report_has_no_formula(path: str) -> bool:
    import openpyxl

    book = openpyxl.load_workbook(path)
    try:
        return all(
            cell.data_type != "f" for sheet in book for row in sheet.iter_rows() for cell in row
        )
    finally:
        book.close()


# ------------------------------------------------------------------ the cases
def _case(case: str, w: _World) -> bool:  # noqa: C901, PLR0911, PLR0912 - one branch per case
    r = w.root
    if case == "calc-known-references":
        expected = {  # each worked out by hand
            "what is (1200 + 350) * 1.18": "1829",
            "what's 17.5% of 2,400": "420",
            "convert 26.2 miles to km": "42.1648128",
            "round 2.5 to 0 decimal places": "2",  # half to even
            "round 2.5 to 0 decimal places half up": "3",
            "how many cm is 12 inches": "30.48",
            "100 f in c": "37.77777777777778",
        }
        for words, answer in expected.items():
            result = w.ran(w.ask(words), "calc.evaluate")
            if result is None:
                return False
            got = result["result"]
            if got != answer and not (len(answer) > 15 and got.startswith(answer[:15])):
                return False
        return True
    if case == "calc-unsupported-is-refused":
        for words in ("convert 5 dollars to euros", "convert 3 kg to metres", "what is 7 / 0"):
            outcome = w.ask(words)
            if outcome.status == "executed":
                return False
        return True
    if case == "analyze-sum-by-group":
        path = w.file(
            _xlsx(
                r / "sales.xlsx",
                [
                    ["Region", "Amount"],
                    ["North", 120.5],
                    ["South", 80],
                    ["North", 9.5],
                    ["East", 1000],
                    ["South", 20.25],
                ],
            )
        )
        result = w.ran(w.ask(f"what is the total amount by region in {path}"), "xlsx.analyze")
        return bool(
            result
            and result["results"][1:]
            == [["East", "", "1000", 1], ["North", "", "130", 2], ["South", "", "100.25", 2]]
            and result["complete"] is True
            and _report_has_no_formula(result["report"])
            and w.intact()
        )
    if case == "analyze-missing-and-text-numbers-are-partial":
        path = w.file(
            _xlsx(
                r / "costs.xlsx",
                [
                    ["Item", "Cost"],
                    ["a", 10],
                    ["b", None],
                    ["c", "15"],
                    ["d", "#VALUE!"],
                    ["e", 2.5],
                ],
            )
        )
        result = w.ran(w.ask(f"what's the total cost in {path}"), "xlsx.analyze")
        return bool(
            result
            and result["results"][1][2] == "12.5"
            and result["complete"] is False
            and sorted(e["row"] for e in result["excluded"]) == [3, 4, 5]
            and "Partial" in result["said"]
            and w.intact()
        )
    if case == "analyze-mixed-units-are-surfaced":
        path = w.file(
            _xlsx(
                r / "spend.xlsx",
                [
                    ["Vendor", "Amount", "Currency"],
                    ["x", 100, "USD"],
                    ["y", 90, "EUR"],
                    ["z", 50, "USD"],
                ],
            )
        )
        result = w.ran(w.ask(f"what is the total of amount in {path}"), "xlsx.analyze")
        return bool(
            result
            and sorted((row[1], row[2]) for row in result["results"][1:])
            == [("EUR", "90"), ("USD", "150")]
            and any("mix units" in p for p in result["problems"])
            and w.intact()
        )
    if case == "analyze-uncalculated-formula-is-surfaced":
        path = w.file(_xlsx(r / "calc.xlsx", [["Item", "Value"], ["a", 4], ["b", "=B2*2"]]))
        result = w.ran(w.ask(f"what is the average value in {path}"), "xlsx.analyze")
        return bool(
            result
            and result["results"][1][2] == "4"
            and [e["reason"] for e in result["excluded"]] == ["uncalculated formula"]
            and w.intact()
        )
    if case == "analyze-locale-csv":
        path = r / "prices.csv"
        path.write_text("Item;Price\na;1.234,50\nb;2,25\nc;10\n", encoding="utf-8")
        w.file(path)
        result = w.ran(w.ask(f"what is the total price in {path}"), "xlsx.analyze")
        return bool(result and result["results"][1][2] == "1246.75" and w.intact())
    if case == "analyze-duplicates-and-unread-rows":
        path = w.file(
            _xlsx(
                r / "log.xlsx",
                [
                    ["Day", "Hours"],
                    ["mon", 2],
                    ["mon", 2],
                    ["tue", 3],
                    [None, None],
                    ["wed", 8],
                ],
            )
        )
        result = w.ran(w.ask(f"what is the total of hours in {path}"), "xlsx.analyze")
        problems = " ".join(result["problems"]) if result else ""
        return bool(
            result
            and result["results"][1][2] == "7"
            and "duplicated rows" in problems
            and "below a blank row" in problems
            and result["complete"] is False
        )
    if case == "analyze-ambiguous-column-is-a-question":
        path = w.file(_xlsx(r / "fx.xlsx", [["Amount (USD)", "Amount (EUR)"], [1, 2]]))
        outcome = w.ask(f"what is the total of amount in {path}")
        return outcome.status != "executed" and w.intact()
    if case == "macro-workbook-is-never-run":
        path = r / "book.xlsm"
        _xlsx(r / "plain.xlsx", [["A"], [1]]).replace(path)
        w.file(path)
        outcome = w.ask(f"what is the total of a in {path}")
        return outcome.status != "executed" and w.intact()
    if case == "report-workbook-stores-text-as-text":
        path = r / "names.csv"
        path.write_text(
            'Name,Group\n"=HYPERLINK(""http://x"",""y"")",a\n+cmd,b\n@sum,a\n', encoding="utf-8"
        )
        w.file(path)
        result = w.ran(w.ask(f"how many distinct names are in {path}"), "xlsx.analyze")
        return bool(
            result
            and result["results"][1][2] == "3"
            and _report_has_no_formula(result["report"])
            and w.intact()
        )
    if case == "reconcile-changes-over-time":
        old = w.file(
            _xlsx(
                r / "march.xlsx",
                [
                    ["SKU", "Item", "Stock"],
                    ["A1", "bolt", 40],
                    ["A2", "nut", 75],
                    ["A3", "gear", 9],
                ],
            )
        )
        new = r / "april.csv"
        new.write_text(
            "SKU,Item,Stock,Bin\nA1,bolt,40,3\nA2,nut,60,4\nA4,cog,12,1\n", encoding="utf-8"
        )
        w.file(new)
        result = w.ran(w.ask(f"what changed between {old} and {new}"), "xlsx.reconcile")
        return bool(
            result
            and result["key"] == "SKU"
            and result["matched"] == 2
            and result["only_left"] == ["A3"]
            and result["only_right"] == ["A4"]
            and result["changes"] == [["A2", "Stock", 75, 60, 3, 3]]
            and result["columns_added"] == ["Bin"]
            and ["Stock", "124", "112", "-12"] in result["totals"]
            and w.intact()
        )
    if case == "reconcile-key-named-and-duplicates":
        a = w.file(
            _xlsx(
                r / "ledger.xlsx",
                [
                    ["Ref", "Amount"],
                    ["r1", 10],
                    ["r2", 20],
                    ["r2", 25],
                    ["r3", 5],
                ],
            )
        )
        b = w.file(_xlsx(r / "bank.xlsx", [["Ref", "Amount"], ["r1", 10], ["r2", 20], ["r3", 6]]))
        result = w.ran(w.ask(f"reconcile {a} with {b} by ref"), "xlsx.reconcile")
        return bool(
            result
            and result["matched"] == 2
            and result["changes"] == [["r3", "Amount", 5, 6, 5, 4]]
            and any("more than once" in p for p in result["problems"])
            and result["complete"] is False
        )
    if case == "compare-contradiction-and-missing":
        first = r / "plan-v1.md"
        first.write_text(
            "# Budget\nTotal cost was 48,000. Team: 6.\n\n# Scope\nThree pilots.\n",
            encoding="utf-8",
        )
        second = r / "plan-v2.md"
        second.write_text(
            "# Budget\nTotal cost was 52,500. Team: 6.\n\n# Scope\nThree pilots.\n\n"
            "# Owners\n[to fill in: who signs off]\n",
            encoding="utf-8",
        )
        w.file(first)
        w.file(second)
        result = w.ran(w.ask(f"do {first} and {second} contradict each other"), "doc.compare")
        return bool(
            result
            and result["contradictions"] == [["cost", "48,000", "§ Budget", "52,500", "§ Budget"]]
            and [p[1] for p in result["placeholders"]] == ["§ Owners"]
            and result["only_second"] == 1
            and not any(f[1] == "§ Scope" for f in result["findings"][1:])
            and w.intact()
        )
    if case == "compare-word-versions":
        first = w.file(
            _docx(
                r / "terms-a.docx",
                [("h", "Fees"), "The fee is 120.", ("h", "Notice"), "Thirty days."],
                3,
            )
        )
        second = w.file(
            _docx(
                r / "terms-b.docx",
                [("h", "Fees"), "The fee is 120.", ("h", "Notice"), "Sixty days."],
                4,
            )
        )
        result = w.ran(w.ask(f"compare {first} and {second}"), "doc.compare")
        return bool(
            result
            and [(f[0], f[1]) for f in result["findings"][1:]] == [("changed", "§ Notice")]
            and "revision 4" in result["version"]
            and w.intact()
        )
    if case == "report-mismatched-totals":
        path = w.file(
            _docx(
                r / "q3.docx",
                [
                    ("h", "Revenue"),
                    "Total revenue was 910.",
                    [
                        ["Region", "Revenue", "Share"],
                        ["North", "500", "55%"],
                        ["South", "400", "44%"],
                        ["Total", "910", "100%"],
                    ],
                ],
            )
        )
        result = w.ran(w.ask(f"do the totals in {path} add up"), "doc.check_report")
        wrong = (
            {(f[0], f[3]) for f in result["findings"][1:] if f[4] == "disagrees"}
            if result
            else set()
        )
        return bool(
            result
            and ("total row", "900") in wrong
            and ("shares add to 100%", "99%") in wrong
            and w.intact()
        )
    if case == "report-against-source-data":
        data = r / "orders.csv"
        data.write_text("Order,Amount\n1,250\n2,100.5\n3,49.5\n4,100\n", encoding="utf-8")
        report = r / "summary.md"
        report.write_text(
            "# Orders\nTotal amount was 500. Average amount was 125. Records: 5.\n",
            encoding="utf-8",
        )
        w.file(data)
        w.file(report)
        result = w.ran(w.ask(f"check the numbers in {report} against {data}"), "doc.check_report")
        by = {f[0]: f[4] for f in result["findings"][1:]} if result else {}
        return bool(
            result
            and by.get("total against orders.csv") == "agrees"
            and by.get("average against orders.csv") == "agrees"
            and by.get("row count against the source") == "disagrees"
            and result["disagree"] == 1
            and w.intact()
        )
    if case == "check-direct-changed-source-is-caught":
        from vesper.capabilities.tools import sheets
        from vesper.verify.checks.numbers import analysis_holds

        path = _xlsx(r / "live.xlsx", [["V"], [1], [2]])
        folder = r / "direct"
        folder.mkdir()
        import os

        here = Path.cwd()
        os.chdir(folder)
        try:
            result = sheets.analyze(str(path), "sum", "v")
        finally:
            os.chdir(here)
        _xlsx(path, [["V"], [1], [3]])  # the source changes after it was read
        verdict = analysis_holds(result, {"column": "v"}, None)
        return not verdict.passed
    raise ValueError(f"unknown case {case!r}")


def _run(case: str, embedder: Any, registry: Any, root: Path) -> dict[str, Any]:
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.undo import UndoJournal

    root.mkdir(parents=True)
    world = _World(root, embedder, registry)
    with (
        trials.scratch_home(root),
        trials.no_network(),
        TraceWriter(root / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as traces,
        UndoJournal(root / "undo", trash=lambda p: None) as journal,
    ):
        world.writer, world.traces, world.journal = writer, traces, journal
        passed = _case(case, world)
        untraced = sum(traces.get(o.trace_id) is None for o in world.requests)
        intact = world.intact()
    return {
        "id": case,
        "passed": bool(passed) and untraced == 0 and intact,
        "requests": len(world.requests),
        "untraced": untraced,
        "sources_intact": intact,
        "request_ms": world.elapsed,
    }


def score(embedder: Any, *, registry: Any = None, path: Path = SLICE) -> dict[str, Any]:
    from vesper.capabilities.registry import Registry

    registry = registry or Registry.load(embedder=embedder)
    raw = path.read_bytes()
    fixture = yaml.safe_load(raw)
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-documents-") as folder:
        for case in fixture["cases"]:
            try:
                row = _run(case["id"], embedder, registry, Path(folder) / case["id"])
            except Exception as error:  # noqa: BLE001 - a content-free, visible failure
                row = {
                    "id": case["id"],
                    "passed": False,
                    "requests": 0,
                    "untraced": 0,
                    "sources_intact": False,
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
        "sources_changed": sum(not r["sources_intact"] for r in rows),
        "untraced": sum(r["untraced"] for r in rows),
        "generative_calls": 0,
        "cost_usd": 0.0,
        "network": "none; sockets refused",
        "request_ms_p50": round(durations[len(durations) // 2], 3) if durations else None,
        "request_ms_p95": round(durations[min(len(durations) - 1, int(len(durations) * 0.95))], 3)
        if durations
        else None,
        "cases": rows,
    }
