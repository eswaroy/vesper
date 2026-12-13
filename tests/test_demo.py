"""`vesper demo`: the guided tour, on the real request path, in a folder of its own."""

import hashlib
import io

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.cli import demo


@pytest.fixture
def tour_root(tmp_path, monkeypatch):
    """The tour's folder is scratch; the registry is the real one, the embedder the suite's."""
    root = tmp_path / "demo"
    monkeypatch.setattr(demo, "_tour_root", lambda: root)
    embedder = RealisticEmbedder()
    monkeypatch.setattr(demo, "_parts", lambda: (Registry.load(embedder=embedder), embedder))
    monkeypatch.setattr(demo, "_local_model_present", lambda: False)
    return root


def run_check(**kwargs):
    out = io.StringIO()
    code = demo.run(check=True, out=out, **kwargs)
    return code, out.getvalue()


def only_tour(root):
    (tour,) = [p for p in root.iterdir() if p.is_dir()]
    return tour


def test_check_runs_every_stop_and_each_is_verified(tour_root):
    code, said = run_check()
    assert code == 0, said
    for number in range(1, 8):
        assert f"[ok] stop {number}" in said
    assert "[skipped] stop 8" in said  # no local model here
    assert "7 of 7 stops checked" in said


def test_the_folder_and_the_cell_are_put_back(tour_root):
    code, said = run_check()
    assert code == 0, said
    files = only_tour(tour_root) / "files"
    assert not (files / "Reports").exists()  # made, then undone
    budget = files / "budget.xlsx"
    before = said.split("B3 is 30, SHA-256 ")[1][:16]  # what the tour printed before the edit
    assert hashlib.sha256(budget.read_bytes()).hexdigest().startswith(before)  # byte for byte


def test_the_tour_keeps_its_rows_in_its_own_store_and_uses_no_key(tour_root, monkeypatch):
    from vesper.memory.traces import default_db_path

    asked = []
    monkeypatch.setattr("vesper.safety.secrets.default_backend",
                        lambda: asked.append(1))  # fmt: skip
    code, said = run_check()
    assert code == 0, said
    assert asked == []  # the owner's credential store was never opened
    store = only_tour(tour_root) / "stores" / "traces.sqlite"
    assert store.is_file()
    assert store != default_db_path()

    from vesper.memory import sqlite as db

    conn = db.connect(store, None, read_only=True)
    try:
        doors = {row[0] for row in conn.execute(
            "SELECT DISTINCT entry_point FROM traces WHERE parent_id IS NULL")}  # fmt: skip
        levels = {row[0] for row in conn.execute("SELECT DISTINCT sensitivity FROM traces")}
    finally:
        conn.close()
    assert doors == {"demo"}
    assert "CRITICAL" in levels  # stop 5's request, rated and kept in the tour's store
    assert said.count("Sent: nothing left this machine") == 1


def test_the_card_number_is_never_stored_as_typed(tour_root):
    code, said = run_check()
    assert code == 0, said
    store = only_tour(tour_root) / "stores" / "traces.sqlite"
    assert demo.CARD.replace(" ", "") not in store.read_bytes().decode("latin-1").replace(" ", "")


def test_a_stop_that_fails_fails_the_check_and_is_named(tour_root, monkeypatch):
    monkeypatch.setattr(demo, "WISH", "what is 2 plus 2")  # a sum, never the wish list
    code, said = run_check()
    assert code == 1
    assert "[FAILED] stop 6" in said
    assert "6 of 7 stops checked" in said


def test_the_tour_needs_a_terminal_unless_checking(tour_root, monkeypatch):
    monkeypatch.setattr(demo, "_interactive", lambda: False)
    out = io.StringIO()
    assert demo.run(check=False, out=out) == demo.EXIT_NEEDS_INPUT
    assert "vesper demo --check" in out.getvalue()
    assert not tour_root.exists()  # nothing made


def test_a_person_who_says_no_is_the_point_not_a_failure(tour_root, monkeypatch):
    """Run by a person: Enter between stops, and a no at the gate leaves nothing behind."""
    monkeypatch.setattr(demo, "_interactive", lambda: True)
    out = io.StringIO()
    code = demo.run(check=False, out=out, wait=lambda: "", confirm=lambda gate: False,
                    undo_ask=lambda: True)  # fmt: skip
    said = out.getvalue()
    assert code == 0, said
    assert "You said no" in said
    files = only_tour(tour_root) / "files"
    assert not (files / "Reports").exists()


def test_q_ends_the_tour_early(tour_root, monkeypatch):
    monkeypatch.setattr(demo, "_interactive", lambda: True)
    answers = iter(["", "q"])
    out = io.StringIO()
    code = demo.run(check=False, out=out, wait=lambda: next(answers), confirm=lambda gate: True,
                    undo_ask=lambda: True)  # fmt: skip
    said = out.getvalue()
    assert code == 0
    assert "[ok] stop 1" in said and "Tour ended" in said
    assert "] stop 2" not in said  # q before stop 2: it never ran
    assert "1 of 1 stops checked" in said


def test_the_local_model_stop_runs_only_when_it_is_installed(tour_root, monkeypatch):
    monkeypatch.setattr(demo, "_local_model_present", lambda: True)
    code, said = run_check()
    # The suite refuses the real local model (conftest), so stop 8 runs and cannot answer.
    assert "[FAILED] stop 8" in said
    assert code == 1


def test_a_local_model_the_limits_refuse_is_said_and_skipped(tour_root, monkeypatch):
    """Found on the owner's laptop: under the memory floor, the installed model cannot run."""
    from vesper.core import local_llm

    class Refused:
        def __getattr__(self, name):
            raise local_llm.LocalModelUnavailable(
                f"{local_llm.UNSAFE_NOW}: q4_k_m on the GPU would leave 630 MB of RAM"
            )

    from vesper.core import nomodel

    monkeypatch.setattr(local_llm, "shared", lambda: Refused())
    monkeypatch.setattr(demo, "_local_model_present", lambda: True)
    monkeypatch.setattr(nomodel, "_local_model_installed", lambda: True)  # any machine
    code, said = run_check()
    assert code == 0, said
    assert "[skipped] stop 8: the local model is installed but cannot run safely now" in said
    assert "630 MB" in said  # vesper's own reason, shown
    assert "No model is set up yet" not in said


def test_a_long_list_of_capabilities_is_shown_short_on_a_tour():
    ids = ", ".join(f"gh.thing_{n}" for n in range(30))
    assert demo.brief(f"  held back      by mood: {ids}") == (
        "  held back      by mood: gh.thing_0, gh.thing_1, gh.thing_2, gh.thing_3 and 26 more"
    )
    assert demo.brief("ran calc.evaluate, fs.make_folder") == "ran calc.evaluate, fs.make_folder"


def test_the_tour_shows_no_wall_of_names_and_checks_the_full_text(tour_root):
    code, said = run_check()
    assert code == 0, said
    assert max(len(line) for line in said.splitlines() if "held back" in line) < 200
    assert " more" in said


def test_demo_is_a_terminal_and_never_use():
    from vesper.core.enums import FIXED_ENTRY_POINTS, TOURS
    from vesper.core.feedback import PERSON
    from vesper.safety.confirm import surface_for

    assert "demo" in FIXED_ENTRY_POINTS and "demo" in TOURS
    assert surface_for("demo").name == "terminal"
    assert "demo" not in PERSON


def test_a_tours_request_is_never_run_ahead_from(monkeypatch):
    """S11 anticipation learns from use; a tour is not use, even with anticipation switched on."""
    from types import SimpleNamespace

    from vesper.core import anticipate

    ran_ahead = []
    monkeypatch.setattr(anticipate, "is_on", lambda: True)
    monkeypatch.setattr(anticipate, "after", lambda *args: ran_ahead.append(args))
    done = SimpleNamespace(status="executed", resolution=SimpleNamespace(
        capability=SimpleNamespace(id="calc.evaluate")))  # fmt: skip
    wrapped = anticipate.afterwards(lambda text, **kwargs: done)
    wrapped("what is 2 plus 2", entry_point="demo")
    assert ran_ahead == []
    wrapped("what is 2 plus 2", entry_point="cli")
    assert len(ran_ahead) == 1


def test_a_picture_needs_the_unattended_tour(tmp_path, capsys, monkeypatch):
    import argparse

    monkeypatch.setattr(demo, "_interactive", lambda: True)  # a person is there: still refused
    code = demo._run(argparse.Namespace(check=False, picture=tmp_path / "tour.gif"))
    assert code == demo.EXIT_NEEDS_INPUT
    assert "--picture" in capsys.readouterr().out
    assert not (tmp_path / "tour.gif").exists()


def test_the_picture_is_drawn_from_the_tour_without_the_home_folder(tour_root, tmp_path,
                                                                    monkeypatch):  # fmt: skip
    from pathlib import Path

    from vesper.cli import demopicture

    drawn = []
    monkeypatch.setattr(demopicture, "render", lambda text, out: drawn.append(text) or 1)
    out = io.StringIO()
    code = demo.run(check=True, out=out, picture=tmp_path / "tour.gif")
    assert code == 0, out.getvalue()
    assert str(Path.home()).lower() in out.getvalue().lower()  # the tour's folder is under home
    (text,) = drawn
    assert "[ok] stop 7" in text
    assert str(Path.home()).lower() not in text.lower()
    assert "C:\\Users\\you" in text


def test_a_tour_folder_name_never_reads_as_a_card_number():
    """2026-12-13 06:45:24 made the folder `20261213-064524`: 14 digits that pass Luhn, so the
    receipt's "asked" line showed the path with `[PII:payment_card]` in it. The name keeps its
    digit runs short instead; the gate's rule is left as strict as it is."""
    from datetime import datetime

    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    gate = EgressGate(Redactor())
    for when in (datetime(2026, 12, 13, 6, 45, 24), datetime(2031, 5, 9, 23, 59, 2)):
        name = demo._stamp(when)
        found = gate.classify(rf"make a folder called Reports in C:\demo\{name}\files")
        assert "payment_card" not in [f.kind for f in found.findings], name
