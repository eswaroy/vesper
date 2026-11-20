"""S6, the exposure map: where on this machine identifiers live, and which places are risky.

The safety properties, each tested: every identifier kind is found in a planted folder; no value
reaches a report, a trace row or the page; nothing is read that the owner did not name (or the
two defaults, Downloads and Documents: the owner's Z5); moving a file is an ordinary confirmed,
undoable change. Every planted value is generated (canaries.generate): synthetic, never real.
"""

import json
from pathlib import Path

import pytest

from vesper.safety import canaries, exposure


@pytest.fixture(autouse=True)
def temporary_folders_may_be_scanned(monkeypatch):
    """pytest's temporary folders live in AppData, which the corpus's rules refuse."""
    from vesper.memory.corpus import sources

    monkeypatch.setattr(sources, "program_folders", lambda: [])


@pytest.fixture
def values():
    return {c.kind: c.written for c in canaries.generate()}


@pytest.fixture
def planted(tmp_path, values):
    """A folder holding every kind, in the kinds of file they are found in."""
    folder = tmp_path / "Docs"
    (folder / "sub").mkdir(parents=True)
    (folder / "statement.txt").write_text(f"card on file {values['payment_card']}\n")
    (folder / "ids.md").write_text(f"# ids\nAadhaar {values['aadhaar']}\nPAN {values['pan']}\n")
    (folder / "sub" / "ssn.json").write_text(json.dumps({"ssn": values["ssn"]}))
    (folder / ".env").write_text(f"GITHUB_TOKEN={values['credential']}\n")
    (folder / "app.ini").write_text("[db]\nDB_PASSWORD=hunter2-but-longer-9f3a\n")
    (folder / "clean.txt").write_text("nothing to see here\n")
    from docx import Document

    document = Document()
    document.add_paragraph(f"my card {values['payment_card']}")
    document.save(folder / "letter.docx")
    return folder


def by_name(report):
    return {Path(place.path).name: place for place in report.places}


# ------------------------------------------------------------------ found
def test_every_identifier_kind_is_found_where_it_was_planted(planted):
    report = exposure.scan([planted])
    found = by_name(report)
    assert found["statement.txt"].kinds == {"card": 1}
    assert found["ids.md"].kinds == {"identity": 2}
    assert found["ssn.json"].kinds == {"identity": 1}
    assert found[".env"].kinds == {"key": 1}
    assert found["app.ini"].kinds == {"password": 1}
    assert found["letter.docx"].kinds == {"card": 1}
    assert "clean.txt" not in found
    assert set().union(*(p.kinds for p in report.places)) == set(exposure.KINDS)


# ------------------------------------------------------------------ never a value
def test_no_value_reaches_the_report_the_trace_or_the_page(planted, values, tmp_path, monkeypatch):
    monkeypatch.setattr(exposure, "reports_dir", lambda: tmp_path / "reports")
    report = exposure.scan([planted])
    saved = exposure.save(report)
    row = exposure.trace_record(report)
    shown = json.dumps(exposure.latest())
    for value in [*values.values(), "hunter2-but-longer-9f3a"]:
        assert value not in saved.read_text(encoding="utf-8")
        assert value not in json.dumps(row.params_json) and value not in row.raw_text
        assert value not in shown
    assert saved.parent == tmp_path / "reports"  # the private reports folder, never elsewhere


# ------------------------------------------------------------------ only what was named
def test_only_the_folders_named_are_read(planted, tmp_path, values, monkeypatch):
    other = tmp_path / "Other"
    other.mkdir()
    (other / "secret.txt").write_text(f"card {values['payment_card']}\n")
    read = []
    real = exposure._text_of
    monkeypatch.setattr(exposure, "_text_of", lambda path: read.append(path) or real(path))
    exposure.scan([planted])
    assert read and all(Path(p).is_relative_to(planted) for p in read)


def test_with_no_folder_named_it_reads_downloads_and_documents(tmp_path, monkeypatch):
    downloads, documents = tmp_path / "Downloads", tmp_path / "Documents"
    for folder in (downloads, documents, tmp_path / "Pictures"):
        folder.mkdir()
    places = {"downloads": downloads, "documents": documents}
    monkeypatch.setattr(exposure, "known_folder", lambda name: places[name])
    assert exposure.default_folders() == [downloads, documents]
    assert exposure.scan([]).folders == [str(downloads), str(documents)]


@pytest.mark.parametrize("where", ["root", "home", "vesper"])
def test_places_that_are_never_scanned_are_refused(where, tmp_path, monkeypatch):
    """Refused before anything is read: the walker here fails instead of reading, so even a
    broken refusal never reads the owner's folders in a test."""
    from vesper.core import paths

    def no_reading(root, skipped):
        raise AssertionError(f"{where} was walked")

    monkeypatch.setattr(exposure, "_walk", no_reading)

    target = {"root": Path(tmp_path.anchor), "home": Path.home(),
              "vesper": paths.data_dir()}[where]  # fmt: skip
    with pytest.raises(exposure.ExposureError):
        exposure.scan([target])


def test_a_relative_or_missing_folder_is_refused(tmp_path):
    with pytest.raises(exposure.ExposureError):
        exposure.scan([Path("Docs")])
    with pytest.raises(exposure.ExposureError):
        exposure.scan([tmp_path / "nowhere"])


def test_git_folders_links_and_binaries_are_not_read(planted, values, monkeypatch):
    (planted / ".git").mkdir()
    (planted / ".git" / "config").write_text(f"token {values['credential']}\n")
    (planted / "blob.bin").write_bytes(b"\0\0\0" + values["payment_card"].encode())
    report = exposure.scan([planted])
    names = {Path(p.path).name for p in report.places}
    assert "config" not in names and "blob.bin" not in names


# ------------------------------------------------------------------ risky places
def test_risky_places_are_marked(tmp_path, values, monkeypatch):
    synced = tmp_path / "OneDrive" / "Docs"
    synced.mkdir(parents=True)
    (synced / "a.txt").write_text(f"card {values['payment_card']}\n")
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    (downloads / "b.txt").write_text(f"card {values['payment_card']}\n")
    repo = tmp_path / "project"
    (repo / ".git").mkdir(parents=True)
    (repo / "c.txt").write_text(f"card {values['payment_card']}\n")
    monkeypatch.setenv("OneDrive", str(tmp_path / "OneDrive"))
    places = {"downloads": downloads, "documents": tmp_path / "x"}
    monkeypatch.setattr(exposure, "known_folder", lambda name: places[name])
    found = by_name(exposure.scan([synced, downloads, repo]))
    assert found["a.txt"].risks == ["synced"]
    assert found["b.txt"].risks == ["downloads"]
    assert found["c.txt"].risks == ["repository"]


# ------------------------------------------------------------------ moving one away
def test_moving_a_file_is_journalled_and_undoable(planted, tmp_path, monkeypatch):
    from vesper.safety.undo import UndoJournal

    monkeypatch.setattr(exposure, "reports_dir", lambda: tmp_path / "reports")
    exposure.save(exposure.scan([planted]))
    safe = tmp_path / "Vault"
    safe.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.unlink()) as journal:
        number = next(i for i, p in enumerate(exposure.latest()["places"], 1)
                      if p["path"].endswith("statement.txt"))  # fmt: skip
        moved = exposure.move(number, safe, journal=journal, trace_id="t-move")
        assert moved == safe / "statement.txt" and moved.exists()
        assert not (planted / "statement.txt").exists()
        journal.undo("t-move")
    assert (planted / "statement.txt").exists()


def test_a_move_never_overwrites(planted, tmp_path, monkeypatch):
    from vesper.safety.undo import UndoJournal

    monkeypatch.setattr(exposure, "reports_dir", lambda: tmp_path / "reports")
    exposure.save(exposure.scan([planted]))
    safe = tmp_path / "Vault"
    safe.mkdir()
    (safe / "statement.txt").write_text("already here")
    number = next(i for i, p in enumerate(exposure.latest()["places"], 1)
                  if p["path"].endswith("statement.txt"))  # fmt: skip
    with UndoJournal(tmp_path / "undo", trash=lambda p: p.unlink()) as journal, \
            pytest.raises(exposure.ExposureError):  # fmt: skip
        exposure.move(number, safe, journal=journal, trace_id="t-move")
    assert (safe / "statement.txt").read_text() == "already here"


def test_the_command_asks_before_moving(planted, tmp_path, monkeypatch, capsys):
    from vesper.cli.main import main

    monkeypatch.setattr(exposure, "reports_dir", lambda: tmp_path / "reports")
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    exposure.save(exposure.scan([planted]))
    assert main(["exposure", "move", "1", "--to", str(tmp_path)]) == 2  # no terminal: nothing
    assert "typed" in capsys.readouterr().out


def test_the_scan_writes_one_content_free_trace_row(planted):
    row = exposure.trace_record(exposure.scan([planted]))
    fields = {"folders", "files_read", "places", "kinds", "risky", "skipped"}
    assert row.executed == "exposure.scan" and set(row.params_json) == fields
    assert isinstance(row.params_json["folders"], int)  # how many, never which


def test_reading_counts_in_os_order_is_stable(planted):
    first, second = exposure.scan([planted]), exposure.scan([planted])
    assert [p.path for p in first.places] == [p.path for p in second.places]
    assert Path(first.places[0].path).is_absolute()


def test_every_kind_is_found_at_one_hundred_percent_across_file_types(tmp_path):
    """The gate: 20 generated values of every kind, each alone in its own file, spread over
    text, CSV, JSON, .env, Word and Excel: every one found, as its own kind."""
    from docx import Document
    from openpyxl import Workbook

    folder = tmp_path / "Planted"
    folder.mkdir()
    expected: dict[str, str] = {}
    labels = {"payment_card": ("card", "card"), "aadhaar": ("identity", "aadhaar"),
              "pan": ("identity", "pan"), "ssn": ("identity", "ssn"),
              "credential": ("key", "token")}  # fmt: skip
    for n in range(20):
        for canary in canaries.generate():
            if canary.kind not in labels:
                continue
            kind, label = labels[canary.kind]
            style = n % 6
            name = f"{canary.kind}-{n}"
            if style == 0:
                path = folder / f"{name}.txt"
                path.write_text(f"my {label} is {canary.written}\n")
            elif style == 1:
                path = folder / f"{name}.csv"
                path.write_text(f"name,{label}\nme,{canary.written}\n")
            elif style == 2:
                path = folder / f"{name}.json"
                path.write_text(json.dumps({"label": label, "value": canary.written}))
            elif style == 3:
                path = folder / f"{name}.env"
                path.write_text(f"VALUE={canary.written}\n")
            elif style == 4:
                path = folder / f"{name}.docx"
                document = Document()
                document.add_paragraph(f"{label}: {canary.written}")
                document.save(path)
            else:
                path = folder / f"{name}.xlsx"
                book = Workbook()
                book.active.append([label, canary.written])
                book.save(path)
            expected[path.name] = kind
    found = {Path(p.path).name: p.kinds for p in exposure.scan([folder]).places}
    missed = [name for name, kind in expected.items() if kind not in found.get(name, {})]
    assert len(expected) == 100 and missed == []
