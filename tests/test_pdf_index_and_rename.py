"""pdf.index_and_rename and the Phase 4 exit: a new PDF catalogued and renamed, unattended.

Every file is a copy in a temporary folder; the journal's Recycle Bin is a fake; the watcher
runs on a fake clock; nothing touches the owner's Downloads.
"""

import shutil
from pathlib import Path

import pymupdf
import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import pdfs
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.orchestrator import run_request
from vesper.core.resolver import Resolver
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

FIXTURES = Path(__file__).parent / "fixtures"
PAPER_TITLE = "Counting Sheep at Scale"


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def folder(tmp_path):
    work = tmp_path / "Downloads here"  # a space in the path, as real folders have
    work.mkdir()
    return work


def copy(name, folder, as_name=None):
    target = folder / (as_name or name)
    shutil.copy(FIXTURES / name, target)
    return target


def made_pdf(path, *, metadata_title="", heading="", body="Body text of the document. " * 20):
    document = pymupdf.open()
    page = document.new_page()
    if heading:
        page.insert_text((72, 90), heading, fontsize=22)
    page.insert_text((72, 140), body[:90], fontsize=10)
    if metadata_title:
        document.set_metadata({"title": metadata_title})
    document.save(path)
    return path


# ------------------------------------------------------------------ the plan (read-only)
def test_a_paper_is_catalogued_and_planned_by_its_title(folder):
    source = copy("paper_sample.pdf", folder, "download (3).pdf")
    before = source.read_bytes()
    plan = pdfs.plan_index_and_rename(str(source))
    assert source.read_bytes() == before  # planning changes nothing
    catalogue = plan.catalogue
    assert catalogue["title"] == PAPER_TITLE and catalogue["title_source"] == "layout"
    assert catalogue["pages"] == 3 and catalogue["text_layer"] and catalogue["sha256"]
    (change,) = plan.changes
    assert change.operation == "move" and change.target.name == f"{PAPER_TITLE}.pdf"
    assert plan.as_trace_detail()["catalogue"]["new_name"] == f"{PAPER_TITLE}.pdf"


def test_the_metadata_title_wins_and_placeholders_do_not(folder):
    stated = made_pdf(folder / "a.pdf", metadata_title="Quarterly Plan 2026", heading="Other")
    assert pdfs.plan_index_and_rename(str(stated)).catalogue["title_source"] == "metadata"
    placeholder = made_pdf(folder / "b.pdf", metadata_title="Microsoft Word - draft.docx",
                           heading="Real Heading Here")  # fmt: skip
    catalogue = pdfs.plan_index_and_rename(str(placeholder)).catalogue
    assert catalogue["title"] == "Real Heading Here" and catalogue["title_source"] == "layout"


def test_no_clear_title_or_no_text_keeps_the_name(folder):
    for name, why in (("three_page.pdf", "no clear title"), ("scanned.pdf", "no text layer")):
        plan = pdfs.plan_index_and_rename(str(copy(name, folder)))
        assert plan.changes == [] and why in plan.catalogue["why_not"]
        assert plan.catalogue["sha256"]  # still catalogued


def test_a_taken_name_gets_a_number_never_an_overwrite(folder):
    (folder / f"{PAPER_TITLE}.pdf").write_bytes(b"someone else's file")
    (folder / f"{PAPER_TITLE} (2).pdf").write_bytes(b"and another")
    plan = pdfs.plan_index_and_rename(str(copy("paper_sample.pdf", folder, "x.pdf")))
    assert plan.changes[0].target.name == f"{PAPER_TITLE} (3).pdf"


def test_already_named_is_nothing_to_do(folder):
    plan = pdfs.plan_index_and_rename(str(copy("paper_sample.pdf", folder, f"{PAPER_TITLE}.pdf")))
    assert plan.changes == [] and "already" in plan.catalogue["why_not"]


def test_refusals(folder):
    text = folder / "notes.txt"
    text.write_text("not a pdf", encoding="utf-8")
    with pytest.raises(PlanError, match="not a PDF"):
        pdfs.plan_index_and_rename(str(text))
    broken = folder / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 this is not really a pdf")
    with pytest.raises(PlanError):
        pdfs.plan_index_and_rename(str(broken))
    locked = folder / "locked.pdf"
    document = pymupdf.open()
    document.new_page().insert_text((72, 90), "Secret Title Here", fontsize=22)
    document.save(locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    with pytest.raises(PlanError, match="password"):
        pdfs.plan_index_and_rename(str(locked))


@pytest.mark.parametrize(
    ("title", "stem"),
    [
        ('Plans: "Q3" <draft>/final?', "Plans Q3 draft final"),
        ("CON", ""),
        ("12 34", ""),
        ("Über die Zeit — ein Versuch", "Über die Zeit — ein Versuch"),
        ("x" * 200, "x" * 80),
        ("Trailing dots...", "Trailing dots"),
    ],
)
def test_titles_become_safe_windows_names(title, stem):
    assert pdfs.safe_stem(title) == stem


# ------------------------------------------------------------------ the request path
def request(text, registry, tmp_path, writer, store, journal, cwd, **extra):
    return run_request(
        text, registry=registry, embedder=RealisticEmbedder(),
        executor=Executor(runs_root=tmp_path / "runs"), writer=writer, store=store,
        gate=EgressGate(Redactor()), cwd=cwd, journal=journal, **extra,
    )  # fmt: skip


@pytest.fixture
def traces(tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo", trash=lambda path: None) as journal,
    ):
        yield writer, store, journal


def test_a_pdf_saved_over_while_the_question_was_open_is_not_renamed(registry, tmp_path, folder,
                                                                    traces):  # fmt: skip
    """W02: a change to a confirmed target is detected before acting. The person said yes to
    renaming the file the gate showed; a file saved over it since is not that file."""
    writer, store, journal = traces
    source = copy("paper_sample.pdf", folder, "paper.pdf")

    def saved_meanwhile(gate):
        with source.open("ab") as handle:
            handle.write(b"\n% saved again while the question was open\n")
        return True

    outcome = request("rename paper.pdf to its title", registry, tmp_path, writer, store,
                      journal, folder, confirm=saved_meanwhile)  # fmt: skip
    assert outcome.status != "executed"
    assert source.exists() and not (folder / f"{PAPER_TITLE}.pdf").exists()  # untouched
    writer.flush()
    row = store.get(outcome.trace_id)
    assert "changed since it was planned" in str(row["error"] or "")
    assert journal.undoable() == []  # nothing was changed, so nothing to take back


def test_typed_it_asks_renames_verifies_and_undoes(registry, tmp_path, folder, traces):
    writer, store, journal = traces
    source = copy("paper_sample.pdf", folder, "paper.pdf")
    asked = []
    outcome = request("rename paper.pdf to its title", registry, tmp_path, writer, store,
                      journal, folder, confirm=lambda gate: asked.append(gate) or True)  # fmt: skip
    assert outcome.status == "executed", outcome.reason
    assert asked and any("rename" in w for w in asked[0].writes)  # the exact rename was shown
    renamed = folder / f"{PAPER_TITLE}.pdf"
    assert renamed.is_file() and not source.exists()
    writer.flush()
    row = store.get(outcome.trace_id)
    assert row["plan_json"]["catalogue"]["title"] == PAPER_TITLE
    assert row["verifier_score"] == 1.0
    journal.undo(outcome.trace_id)
    assert source.is_file() and not renamed.exists()  # vesper undo puts the old name back


def test_a_dry_run_records_the_exact_planned_rename(registry, tmp_path, folder, traces):
    writer, store, journal = traces
    copy("paper_sample.pdf", folder, "paper.pdf")
    outcome = request("rename paper.pdf to its title", registry, tmp_path, writer, store,
                      journal, folder, dry_run=True)  # fmt: skip
    assert outcome.status == "dry_run"
    writer.flush()
    (change,) = store.get(outcome.trace_id)["plan_json"]["changes"]
    assert change["operation"] == "move" and change["target"].endswith(f"{PAPER_TITLE}.pdf")
    assert (folder / "paper.pdf").is_file()


def test_a_rename_to_a_given_name_is_never_this_capability(registry):
    """golden v15 neg-43: the anti-trigger rule, not a threshold, keeps it out of reach."""
    embedder = RealisticEmbedder()
    text = "rename report.pdf to final.pdf"
    resolution = Resolver(registry).resolve(text, embedder.embed([text])[0])
    assert resolution.capability is None or resolution.capability.id not in (
        "pdf.index_and_rename", "doc.convert",
    )  # fmt: skip
    assert "pdf.index_and_rename" in resolution.held_back_by_rule
    assert "doc.convert" in resolution.held_back_by_rule


def test_an_example_refused_by_its_own_rule_does_not_load():
    import yaml

    from vesper.capabilities.loader import default_specs_root
    from vesper.capabilities.spec import CapabilitySpec, SpecError

    data = yaml.safe_load(
        (default_specs_root() / "actions" / "pdf_index_and_rename.yaml").read_text("utf-8")
    )
    data["intent"]["examples"].append("rename invoice.pdf to paid.pdf")
    with pytest.raises(SpecError, match="refused by its own anti_triggers"):
        CapabilitySpec.from_mapping(data)


# ------------------------------------------------------------------ the exit scenario
def test_a_new_pdf_in_downloads_is_handled_unattended(registry, tmp_path, folder, traces,
                                                      monkeypatch):  # fmt: skip
    """The Phase 4 exit, with fakes: a watched folder, a finished new PDF, the trigger at AUTO
    (set directly in a test store; on the owner's machine only promotion gets there), the rename
    journalled and undoable, traced as trigger:downloads.new_pdf, and the renamed file ignored
    by the loop guard when the watcher sees it appear."""
    from vesper.cli.session import Session
    from vesper.cli.triggers import make_fire
    from vesper.triggers.bus import Event, TriggerBus
    from vesper.triggers.spec import load_triggers
    from vesper.triggers.store import TriggerStore
    from vesper.triggers.watchers import FolderWatcher, journal_writer

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    writer, store, journal = traces
    session = Session(registry, RealisticEmbedder(), Executor(runs_root=tmp_path / "runs"),
                      writer, store, EgressGate(Redactor()), journal, None, "cli")  # fmt: skip
    specs, problems = load_triggers()
    assert problems == []
    (spec,) = [s for s in specs if s.id == "downloads.new_pdf"]
    assert not spec.planned and not spec.enabled  # active, and off until the owner enables it
    told: list[tuple[str, str]] = []
    triggers = TriggerStore(tmp_path / "triggers")
    bus = TriggerBus([spec], triggers, make_fire(session, journal_dir=tmp_path / "undo"),
                     notify=lambda t, m: told.append((t, m)), registry=registry,
                     self_write=journal_writer(tmp_path / "undo" / "journal.sqlite"))  # fmt: skip
    triggers.set_state(spec.id, enabled=True, autonomy="AUTO")

    def on_file(path):
        bus.handle(Event(spec.id, "created", {"path": str(path), "name": path.name,
                                               "folder": str(path.parent)}))  # fmt: skip

    class Clock:
        now = 0.0

        def __call__(self):
            return self.now

    clock = Clock()
    watcher = FolderWatcher(folder, list(spec.config["patterns"]), on_file,
                            debounce_ms=int(spec.config["debounce_ms"]), clock=clock)  # fmt: skip
    watcher.poll()  # the baseline
    arrived = copy("paper_sample.pdf", folder, "2609.01234v1.pdf")  # the download lands
    watcher.poll()
    clock.now += 5
    watcher.poll()  # finished and still: the trigger fires

    renamed = folder / f"{PAPER_TITLE}.pdf"
    assert renamed.is_file() and not arrived.exists()
    (run,) = triggers.runs(spec.id)
    assert run["outcome"] == "ran" and run["autonomy"] == "AUTO"
    writer.flush()
    row = store.get(run["trace_id"])
    assert row["entry_point"] == "trigger:downloads.new_pdf" and row["outcome"] == "executed"
    assert row["plan_json"]["catalogue"]["pages"] == 3
    assert row["decision_detail"]["trigger"]["autonomy"] == "AUTO"
    assert told and "did" in told[0][0]

    clock.now += 5
    watcher.poll()  # the renamed file appears as a new name ...
    clock.now += 5
    watcher.poll()
    outcomes = [r["outcome"] for r in triggers.runs(spec.id)]
    assert outcomes.count("self_write") == 1 and outcomes.count("ran") == 1  # ... and is ignored

    journal.undo(run["trace_id"])  # vesper undo takes it back
    assert arrived.is_file() and not renamed.exists()


def test_the_explorer_shows_the_planned_rename_and_the_catalogue(registry, tmp_path, folder,
                                                                 traces):  # fmt: skip
    from vesper.memory import explorer

    writer, store, journal = traces
    copy("paper_sample.pdf", folder, "paper.pdf")
    outcome = request("rename paper.pdf to its title", registry, tmp_path, writer, store,
                      journal, folder, dry_run=True)  # fmt: skip
    writer.flush()
    text = explorer.explain({**store.get(outcome.trace_id), "children": []})
    assert f"would change   move paper.pdf -> {PAPER_TITLE}.pdf" in text
    assert "3 page(s)" in text and "(from layout)" in text
    hidden = explorer.explain({**store.get(outcome.trace_id), "children": []}, show_text=False)
    assert PAPER_TITLE not in hidden and "3 page(s)" in hidden
