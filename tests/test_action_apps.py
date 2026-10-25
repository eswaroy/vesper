"""app.open: open a file or a folder, or start Excel, Word, PowerPoint or Notepad.

No test starts a real program: the launch itself is replaced by a recorder, and the
application lookup by a fake install, so nothing here opens a window on the machine.
"""

import sys
from pathlib import Path

import pytest

from vesper.capabilities.actions import apps, known_folders
from vesper.capabilities.actions.apps import OPENABLE, plan_open
from vesper.capabilities.actions.apps import installed_applications as _real_installed_applications
from vesper.capabilities.actions.filesystem import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.core.executor import Executor
from vesper.core.parameters import extract
from vesper.core.resolver import Resolver, Verdict
from vesper.safety.confirm import decide
from vesper.safety.side_effects import classify, combine
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.actions import opened_what_was_asked


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as opened:
        yield opened


@pytest.fixture
def launched(monkeypatch):
    """Record every launch instead of making one."""
    calls: list[tuple[Path, Path | None, bool]] = []
    monkeypatch.setattr(
        apps, "_launch", lambda target, exe, *, opens_file: calls.append((target, exe, opens_file))
    )
    return calls


@pytest.fixture(autouse=True)
def empty_catalog(monkeypatch):
    """No test here depends on this machine's real installed applications (the registry
    and Start Menu scan) unless it injects its own catalog — the curated four stay real."""
    monkeypatch.setattr(apps, "installed_applications", lambda: {})


@pytest.fixture
def fake_office(tmp_path, monkeypatch):
    """Excel and Word "installed"; PowerPoint and Notepad are not."""
    installed = {}
    for key, name in (("excel", "EXCEL.EXE"), ("word", "WINWORD.EXE")):
        exe = tmp_path / "Office" / name
        exe.parent.mkdir(exist_ok=True)
        exe.write_bytes(b"MZ")
        installed[key] = exe
    monkeypatch.setattr(apps, "application_path", lambda key: installed.get(key))
    return installed


@pytest.fixture
def docs(tmp_path):
    folder = tmp_path / "Docs ñ"  # a space and a non-ASCII letter, as real paths have
    folder.mkdir()
    for name in ("budget.xlsx", "letter.docx", "slides.pptx", "notes.txt", "photo.png"):
        (folder / name).write_bytes(b"x")
    return folder


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


# ------------------------------------------------------------------ the plan
def test_a_file_opens_with_its_default_program(docs):
    plan = plan_open(str(docs / "budget.xlsx"))
    (change,) = plan.changes
    assert change.operation == "open" and change.target == docs / "budget.xlsx"
    assert "default program" in change.describe()
    assert plan.launches == [(docs / "budget.xlsx", None)]


def test_a_folder_opens_in_the_file_explorer(docs):
    plan = plan_open(str(docs))
    assert plan.launches == [(docs, None)]


def test_a_file_opens_with_a_named_application(docs, fake_office):
    plan = plan_open(str(docs / "budget.xlsx"), "excel")
    assert plan.launches == [(docs / "budget.xlsx", fake_office["excel"])]
    assert "with Excel" in plan.changes[0].describe()


def test_an_application_starts_on_its_own(fake_office):
    plan = plan_open("", "word")
    assert plan.launches == [(fake_office["word"], None)]
    assert plan.changes[0].describe().startswith("start Word")


def test_an_application_that_is_not_installed_is_named(docs, fake_office):
    with pytest.raises(PreconditionError, match="PowerPoint is not installed"):
        plan_open("", "powerpoint")


def test_an_application_is_not_asked_for_a_file_it_does_not_handle(docs, fake_office):
    with pytest.raises(PreconditionError, match="Word is not asked to open .xlsx"):
        plan_open(str(docs / "budget.xlsx"), "word")


def test_an_application_does_not_open_a_folder(docs, fake_office):
    with pytest.raises(PreconditionError, match="opens files, not the folder"):
        plan_open(str(docs), "excel")


def test_nothing_named_is_refused():
    with pytest.raises(PreconditionError, match="say what to open"):
        plan_open("", "none")


def test_an_unknown_application_is_refused(docs):
    with pytest.raises(PreconditionError, match="chrome is not installed"):
        plan_open(str(docs / "notes.txt"), "chrome")


def test_a_forgotten_application_is_refused_by_name(docs, fake_office, tmp_path, monkeypatch):
    forgotten = tmp_path / "forgotten.json"
    monkeypatch.setattr(apps, "_forgotten_path", lambda: forgotten)
    apps.forget_application("excel")
    with pytest.raises(PreconditionError, match="asked me to forget Excel"):
        plan_open(str(docs / "budget.xlsx"), "excel")


@pytest.mark.parametrize("name", ["setup.exe", "run.bat", "x.ps1", "s.vbs", "link.lnk", "a.py"])
def test_programs_and_scripts_are_refused(tmp_path, name):
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(PreconditionError, match="program or script"):
        plan_open(str(tmp_path / name))


@pytest.mark.parametrize("name", ["macros.xlsm", "report.docm", "deck.pptm"])
def test_macro_enabled_files_are_refused(tmp_path, name):
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(PreconditionError, match="macros"):
        plan_open(str(tmp_path / name))


@pytest.mark.parametrize("name", ["page.html", "data.bin", "archive.iso", "noext", "logo.svg"])
def test_a_type_that_is_not_listed_is_refused(tmp_path, name):
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(PreconditionError, match="documents, images, audio and video"):
        plan_open(str(tmp_path / name))


@pytest.mark.parametrize(
    "where", ["https://example.com/a.docx", "\\\\server\\share\\a.docx", "//server/share/a.docx"]
)
def test_web_addresses_and_network_locations_are_refused(where):
    with pytest.raises(PreconditionError, match="web address or a network location"):
        plan_open(where)


def test_a_relative_path_is_never_guessed():
    with pytest.raises(PreconditionError, match="not a full path"):
        plan_open("budget.xlsx")


def test_a_file_that_is_not_there_is_refused(tmp_path):
    with pytest.raises(PreconditionError, match="does not exist"):
        plan_open(str(tmp_path / "gone.docx"))


def test_the_allowlist_holds_no_program_or_script_type():
    assert not (OPENABLE & apps._RUNS) and not (OPENABLE & apps._MACRO_TYPES)


# ------------------------------------------------------------------ apply
def test_apply_opens_exactly_the_plan(docs, launched, journal):
    plan = plan_open(str(docs / "letter.docx"))
    result = apps.open_app.apply(plan, journal=journal, trace_id="t1")
    assert launched == [(docs / "letter.docx", None, True)]
    assert result["planned"] == 1 and result["skipped"] == []
    assert result["opened"][0]["target"] == str(docs / "letter.docx")


def test_the_plan_is_checked_again_when_it_opens(docs, launched, journal):
    """The disk can change between the person's yes and the launch."""
    plan = plan_open(str(docs / "letter.docx"))
    (docs / "letter.docx").unlink()
    result = apps.open_app.apply(plan, journal=journal, trace_id="t1")
    assert launched == [] and result["opened"] == []
    assert "does not exist" in result["skipped"][0]["reason"]


def test_a_launch_windows_refuses_is_reported_not_raised(docs, monkeypatch, journal):
    def refuse(target, exe, *, opens_file):
        raise OSError("no application is associated with this file")

    monkeypatch.setattr(apps, "_launch", refuse)
    plan = plan_open(str(docs / "letter.docx"))
    result = apps.open_app.apply(plan, journal=journal, trace_id="t")
    assert result["opened"] == [] and "would not open it" in result["skipped"][0]["reason"]


# ------------------------------------------------------------------ through the executor
def test_open_confirmed_and_verified(registry, docs, launched, journal, tmp_path):
    spec = registry.get("app.open")
    executor = Executor(runs_root=tmp_path / "runs")
    params = {"path": str(docs / "budget.xlsx"), "application": "none"}
    planned = executor.plan_action(spec, params)
    assert planned.planned, planned.reason
    execution = executor.execute(spec, params, journal=journal, trace_id="t1", plan=planned.plan)
    assert execution.succeeded, execution.reason
    assert launched == [(docs / "budget.xlsx", None, True)]
    assert {c.name for c in execution.verification.runs} >= {"opened_what_was_asked"}
    assert journal.entries("t1") == []  # nothing on disk changed, so nothing is journalled


def test_a_refusal_while_planning_reaches_the_person(registry, tmp_path, journal):
    (tmp_path / "setup.exe").write_bytes(b"MZ")
    planned = Executor(runs_root=tmp_path / "runs").plan_action(
        registry.get("app.open"), {"path": str(tmp_path / "setup.exe"), "application": "none"}
    )
    assert not planned.planned and "program or script" in planned.reason


def test_the_check_catches_the_wrong_file_being_opened(docs):
    result = {"planned": 1, "opened": [{"target": str(docs / "letter.docx")}], "skipped": []}
    outcome = opened_what_was_asked(result, {"path": str(docs / "budget.xlsx")}, None)
    assert not outcome.passed and "was asked for" in outcome.reason


def test_the_check_catches_nothing_being_opened(docs):
    outcome = opened_what_was_asked({"planned": 1, "opened": [], "skipped": []}, {"path": ""}, None)
    assert not outcome.passed and "expected one thing" in outcome.reason


# ------------------------------------------------------------------ the gate
def test_the_gate_always_asks_and_does_not_promise_an_undo(registry, docs):
    spec = registry.get("app.open")
    plan = plan_open(str(docs / "budget.xlsx"))
    words = classify("open my budget spreadsheet")
    decision = decide(spec, combine(words, spec.side_effects), plan.params, changes=plan.changes)
    assert decision.required and not decision.always  # asks; --yes may pre-approve a plain open
    assert len(decision.opens) == 1 and decision.writes == ()
    assert "vesper undo" not in decision.undo and "close the program yourself" in decision.undo
    assert decision.reversible is False


def test_the_spec_is_honest_about_what_it_is(registry):
    spec = registry.get("app.open")
    assert str(spec.side_effects) == "APP_STATE" and spec.reversible is False
    assert str(spec.confirmation) == "CONFIRM"  # APP_STATE may never be AUTO


# ------------------------------------------------------------------ from the request
@pytest.fixture
def my_folders(monkeypatch, docs):
    monkeypatch.setattr(
        known_folders, "location", lambda name: docs if name == "Downloads" else None
    )
    return docs


def test_a_known_folder_in_words(registry, my_folders):
    extraction = extract(registry.get("app.open"), "open my downloads folder")
    assert extraction.complete
    assert extraction.params == {"path": str(my_folders)}


def test_an_application_by_name(registry):
    extraction = extract(registry.get("app.open"), "launch excel")
    assert extraction.params == {"application": "excel"}


def test_a_file_written_out_and_an_application(registry, docs):
    extraction = extract(registry.get("app.open"), f'open "{docs / "letter.docx"}" in word')
    assert extraction.params == {"path": str(docs / "letter.docx"), "application": "word"}


def test_this_document_without_naming_it_is_a_question_not_a_blank_word(registry):
    extraction = extract(registry.get("app.open"), "open this document in word")
    assert extraction.missing == ("path",)
    assert "without saying which" in extraction.problems[0]


def test_a_file_that_is_not_there_is_a_question(registry, tmp_path):
    extraction = extract(registry.get("app.open"), "open budget2026.xlsx", cwd=tmp_path)
    assert extraction.missing == ("path",)


def test_two_applications_are_a_question(registry):
    extraction = extract(registry.get("app.open"), "open the file in word or excel")
    assert "application" in extraction.missing and "more than one" in extraction.problems[-1]


# ------------------------------------------------------------------ resolution
@pytest.mark.parametrize(
    "text",
    [
        "open excel",
        "launch word",
        "start microsoft powerpoint",
        "open my downloads folder",
        "open D:\\Work\\Reports",
        "open this document in word",
        "open the budget in excel",
    ],
)
def test_the_requests_dispatch_by_trigger(registry, text):
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "app.open"


@pytest.mark.parametrize(
    "text",
    [
        "how do I open excel from the start menu",
        "how should I open a folder in the file explorer",
        "what does it mean to open a file in read only mode",
    ],
)
def test_a_question_about_it_opens_nothing(registry, text):
    assert Resolver(registry).resolve(text, None).verdict is not Verdict.DISPATCH


def test_neighbours_keep_their_own_requests(registry):
    for text, expected in (
        ("organise my downloads by type and date", "fs.organise"),
        ("create a new folder called Projects on my desktop", "fs.make_folder"),
    ):
        assert Resolver(registry).resolve(text, None).capability.id == expected


# ------------------------------------------------------------------ the live catalog (2026-10-03)
@pytest.fixture
def fake_catalog(monkeypatch):
    """One application the registry and curated list both know nothing about."""
    exe = Path("C:/Apps/Spotify/Spotify.exe")
    spotify = apps.InstalledApp("Spotify", exe, "start_menu")
    monkeypatch.setattr(apps, "installed_applications", lambda: {"spotify": spotify})
    return spotify


def test_normalise_name_folds_case_and_punctuation():
    exe_name = apps._normalise_name("visual-studio-code.exe")
    assert apps._normalise_name("Visual Studio Code") == exe_name
    assert apps._normalise_name("7-Zip") == "7zip"


def test_installed_applications_merges_both_sources_start_menu_wins_the_label(tmp_path):
    app_paths = {"code": apps.InstalledApp("code", Path("C:/code.exe"), "app_paths")}
    start_menu = {
        "code": apps.InstalledApp("Visual Studio Code", Path("C:/code.exe"), "start_menu"),
        "slack": apps.InstalledApp("Slack", Path("C:/slack.exe"), "start_menu"),
    }
    merged = _real_installed_applications(
        app_paths=lambda: app_paths,
        start_menu=lambda: start_menu,
        start_apps=lambda: {},
        marks=lambda: (),
        cache_path=tmp_path / "catalog_cache.json",
    )
    assert merged["code"].label == "Visual Studio Code"
    assert merged["slack"].label == "Slack"


def test_installed_applications_is_cached_until_it_is_stale(tmp_path):
    cache_path = tmp_path / "catalog_cache.json"
    calls = {"app_paths": 0, "start_menu": 0}

    def app_paths():
        calls["app_paths"] += 1
        return {"code": apps.InstalledApp("Code", Path("C:/code.exe"), "app_paths")}

    sources = {"start_menu": lambda: {}, "start_apps": lambda: {}, "marks": lambda: ()}
    first = _real_installed_applications(app_paths=app_paths, cache_path=cache_path, **sources)
    second = _real_installed_applications(app_paths=app_paths, cache_path=cache_path, **sources)
    assert first == second and calls["app_paths"] == 1  # the second call was served from disk

    fresh = _real_installed_applications(
        app_paths=app_paths, cache_path=cache_path, wait=True, **sources
    )
    assert fresh == first and calls["app_paths"] == 2  # wait=True scans while it waits


def test_resolve_application_name_is_exact_only_no_fuzzy_match(fake_catalog):
    assert apps.resolve_application_name("spotify") == "spotify"
    assert apps.resolve_application_name("Spotify") == "spotify"
    assert apps.resolve_application_name("excel") == "excel"
    assert apps.resolve_application_name("spot") is None  # no partial match
    assert apps.resolve_application_name("spotify music") is None  # no fuzzy match
    assert apps.resolve_application_name("") is None


def test_application_path_checks_curated_before_live(monkeypatch, fake_catalog):
    curated = Path("C:/Office/EXCEL.EXE")
    monkeypatch.setattr(apps, "_curated_application_path", lambda key: curated)
    assert apps.application_path("excel") == curated
    assert apps.application_path("spotify") == fake_catalog.executable
    assert apps.application_path("nothing") is None


def test_application_label_and_handles_for_a_live_only_application(fake_catalog):
    label, handles = apps.application_label_and_handles("spotify")
    assert label == "Spotify" and handles is None  # no restriction known: trust the word


# ------------------------------------------------------------------ "forget about" an application
def test_forgetting_and_unforgetting_round_trips(tmp_path):
    path = tmp_path / "forgotten.json"
    assert apps.forgotten_apps(path) == set()
    apps.forget_application("excel", path)
    assert apps.forgotten_apps(path) == {"excel"}
    apps.forget_application("word", path)
    assert apps.forgotten_apps(path) == {"excel", "word"}
    apps.unforget_application("excel", path)
    assert apps.forgotten_apps(path) == {"word"}


def test_a_missing_or_corrupt_forgotten_file_is_simply_empty(tmp_path):
    assert apps.forgotten_apps(tmp_path / "nope.json") == set()
    corrupt = tmp_path / "bad.json"
    corrupt.write_text("not json", encoding="utf-8")
    assert apps.forgotten_apps(corrupt) == set()


def test_plan_forget_and_its_already_cases(tmp_path, monkeypatch):
    forgotten = tmp_path / "forgotten.json"
    monkeypatch.setattr(apps, "_forgotten_path", lambda: forgotten)
    plan = apps.plan_forget("excel")
    assert plan.label == "Excel" and not plan.restore and not plan.already
    apps.forget_app.apply(plan, journal=None, trace_id="t1")
    assert apps.forgotten_apps(forgotten) == {"excel"}

    again = apps.plan_forget("excel")
    assert again.already  # forgetting it twice is a no-op, not an error

    restore = apps.plan_forget("excel", restore=True)
    assert restore.restore and not restore.already
    apps.forget_app.apply(restore, journal=None, trace_id="t2")
    assert apps.forgotten_apps(forgotten) == set()


def test_plan_forget_requires_a_named_application():
    with pytest.raises(PreconditionError, match="say which application"):
        apps.plan_forget("none")


def test_allow_action_always_restores(tmp_path, monkeypatch):
    forgotten = tmp_path / "forgotten.json"
    monkeypatch.setattr(apps, "_forgotten_path", lambda: forgotten)
    apps.forget_application("word", forgotten)
    plan = apps.allow_app.plan(application="word")
    assert plan.restore is True
    apps.allow_app.apply(plan, journal=None, trace_id="t1")
    assert apps.forgotten_apps(forgotten) == set()


def test_forget_took_effect_check_reads_the_file_back(tmp_path, monkeypatch):
    from vesper.verify.checks.actions import forget_took_effect

    forgotten = tmp_path / "forgotten.json"
    monkeypatch.setattr(apps, "_forgotten_path", lambda: forgotten)
    apps.forget_application("excel", forgotten)
    good = forget_took_effect(
        {"application": "excel", "restored": False, "already": False}, {}, None
    )
    assert good.passed
    bad = forget_took_effect({"application": "excel", "restored": True, "already": False}, {}, None)
    assert not bad.passed and "still on the forgotten list" in bad.reason


# ------------------------------------------------------------------ app_name_in_request
def test_app_name_extraction_finds_a_live_catalog_application(registry, fake_catalog):
    extraction = extract(registry.get("app.open"), "launch spotify")
    assert extraction.params == {"application": "spotify"}


def test_app_name_extraction_is_exact_no_substring_match(registry, fake_catalog):
    extraction = extract(registry.get("app.open"), "launch spot")
    assert "application" not in extraction.params


@pytest.fixture(scope="module")
def fake_embed_registry():
    """app.forget/app.allow have no trigger (a dynamic catalog cannot be a static regex),
    so dispatching them is tested through embedding, the same way gh.repo_info's own
    intent.needs test is (test_tool_lookup.py): a deterministic word-overlap embedder, fast
    and exact, standing in for bge-small (which `vesper eval` exercises for real)."""
    from test_request_path import RealisticEmbedder

    embedder = RealisticEmbedder()
    return Registry.load(embedder=embedder), embedder.embed


def test_forget_dispatches_and_extracts_the_application(fake_embed_registry, fake_catalog):
    registry, embed = fake_embed_registry
    text = "forget about spotify"
    resolution = Resolver(registry).resolve(text, embed([text])[0])
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "app.forget"
    extraction = extract(registry.get("app.forget"), text)
    assert extraction.params == {"application": "spotify"}


def test_allow_dispatches_and_extracts_the_application(fake_embed_registry, fake_catalog):
    registry, embed = fake_embed_registry
    text = "add spotify back"
    resolution = Resolver(registry).resolve(text, embed([text])[0])
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "app.allow"


def test_forget_is_not_offered_without_a_real_application_named(registry):
    resolution = Resolver(registry).resolve("forget about my exam tomorrow", None)
    assert resolution.capability is None or resolution.capability.id != "app.forget"


@pytest.fixture
def word_named_apps(monkeypatch):
    """Ordinary words installed as application names, as on the owner's machine."""
    catalog = {
        "code": apps.InstalledApp("Code", Path("C:/Apps/code.exe"), "start_menu"),
        "docs": apps.InstalledApp("Docs", Path("C:/Apps/chrome_proxy.exe"), "start_menu",
                                  Path("C:/Start/Docs.lnk")),
        "spotify": apps.InstalledApp("Spotify", Path("C:/Apps/Spotify.exe"), "start_menu"),
    }  # fmt: skip
    monkeypatch.setattr(apps, "installed_applications", lambda: catalog)
    return catalog


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("forget about spotify", "spotify"),
        ("vesper, forget the spotify app", "spotify"),
        ("don't let vesper open excel anymore", "excel"),
        ("add spotify back", "spotify"),
        ("stop forgetting about word", "word"),
        ("let vesper open notepad again", "notepad"),
        ("unforget code", "code"),
        # Phase 5 review: an application name inside the object is not the object.
        ("forget about the code review", None),
        ("forget about the docs for tomorrow", None),
        ("add the slides about code back", None),
        ("forget my last request", None),
    ],
)
def test_forget_and_allow_need_the_commands_whole_object(word_named_apps, text, key):
    from vesper.core.parameters import _app_object_key

    assert _app_object_key(text) == key


def test_a_word_named_application_does_not_offer_forget_for_a_sentence(word_named_apps):
    from vesper.core.parameters import named_in_request

    registry = Registry.load()
    spec = registry.get("app.forget")
    assert not named_in_request(spec, "application", "forget about the code review")
    assert named_in_request(spec, "application", "forget about code")


# ------------------------------------------------------------------ the catalog, Phase 5 review
def test_a_stale_catalog_is_answered_at_once_and_refreshed_later(tmp_path, monkeypatch):
    cache_path = tmp_path / "catalog_cache.json"
    first = _real_installed_applications(
        app_paths=lambda: {"a": apps.InstalledApp("A", Path("C:/a.exe"), "app_paths")},
        start_menu=lambda: {}, start_apps=lambda: {}, marks=lambda: (), cache_path=cache_path,
    )  # fmt: skip
    refreshes = []
    monkeypatch.setattr(apps, "_start_refresh", lambda *args: refreshes.append(args))

    def never(*args):
        raise AssertionError("a request must never wait for a scan once a catalog exists")

    served = _real_installed_applications(app_paths=never, start_menu=never, start_apps=never,
                                          marks=lambda: (), cache_path=cache_path,
                                          max_age_s=0)  # fmt: skip
    assert served == first and len(refreshes) == 1
    assert not served.behind  # only old: nothing says Windows' records changed


def test_an_old_catalog_version_is_rebuilt_and_shortcuts_survive_the_cache(tmp_path):
    import json

    cache_path = tmp_path / "catalog_cache.json"
    cache_path.write_text(json.dumps({"at": 9e12, "apps": {}}), encoding="utf-8")  # no version
    docs = apps.InstalledApp("Docs", Path("C:/chrome_proxy.exe"), "start_menu",
                             Path("C:/Start/Docs.lnk"))  # fmt: skip
    none = {"start_apps": lambda: {}, "marks": lambda: ()}
    rebuilt = _real_installed_applications(app_paths=lambda: {}, start_menu=lambda: {"docs": docs},
                                           cache_path=cache_path, **none)  # fmt: skip
    assert rebuilt == {"docs": docs}
    again = _real_installed_applications(app_paths=lambda: {}, start_menu=lambda: {},
                                         cache_path=cache_path, **none)  # fmt: skip
    assert again["docs"].shortcut == Path("C:/Start/Docs.lnk")


@pytest.mark.parametrize(
    ("names", "uninstaller"),
    [(("Uninstall Python 3.12",), True), (("unins000",), True), (("Zoom Uninstaller",), True),
     (("Python 3.12 (64-bit)",), False), (("Install Shield Wizard",), False)],
)  # fmt: skip
def test_uninstallers_are_not_applications(names, uninstaller):
    assert apps._is_uninstaller(*names) is uninstaller


def test_a_web_app_shortcut_is_launched_as_the_shortcut_and_opens_no_files(
    word_named_apps, tmp_path, monkeypatch
):
    monkeypatch.setattr(apps, "_forgotten_path", lambda: tmp_path / "forgotten.json")
    plan = plan_open(application="docs")
    assert plan.launches == [(Path("C:/Start/Docs.lnk"), None)]  # not bare chrome_proxy.exe
    note = tmp_path / "note.txt"
    note.write_text("x", encoding="utf-8")
    with pytest.raises(PreconditionError, match="opens Docs itself, not files"):
        plan_open(path=str(note), application="docs")


def test_the_forgotten_list_is_written_whole_or_not_at_all(tmp_path, monkeypatch):
    path = tmp_path / "forgotten.json"
    apps.forget_application("excel", path)

    def crash(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", crash)
    with pytest.raises(OSError):
        apps.forget_application("word", path)
    assert apps.forgotten_apps(path) == {"excel"}  # the old list is intact


# ------------------------------------------------------------------ every app in Start (2026-10-25)
# The owner's "open camera" (2026-10-25): Camera is a Store app, in neither App Paths nor the
# Start Menu's shortcut folders, only in Start's own list (shell:AppsFolder), as were 94 more
# here: Calculator, Settings, Photos, the Store, Clock, Paint, File Explorer, Control Panel.
CAMERA_ID = "Microsoft.WindowsCamera_8wekyb3d8bbwe!App"


def _camera() -> apps.InstalledApp:
    return apps.InstalledApp("Camera", None, "start_apps", app_id=CAMERA_ID, kind="store")


def _never(*args):
    raise AssertionError("a request must never wait for a scan once a catalog exists")


@pytest.fixture
def store_catalog(monkeypatch, tmp_path):
    camera = _camera()
    monkeypatch.setattr(apps, "installed_applications", lambda: {"camera": camera})
    monkeypatch.setattr(apps, "_forgotten_path", lambda: tmp_path / "forgotten.json")
    return camera


def test_starts_own_list_adds_the_apps_the_other_records_miss(tmp_path):
    code_shortcut = apps.InstalledApp("Visual Studio Code", Path("C:/code.exe"), "start_menu")
    code_in_start = apps.InstalledApp("Visual Studio Code", None, "start_apps",
                                      app_id="Microsoft.VisualStudioCode")  # fmt: skip
    merged = _real_installed_applications(
        app_paths=lambda: {}, start_menu=lambda: {"visualstudiocode": code_shortcut},
        start_apps=lambda: {"camera": _camera(), "visualstudiocode": code_in_start},
        marks=lambda: (), cache_path=tmp_path / "catalog_cache.json",
    )  # fmt: skip
    assert merged["camera"] == _camera()
    # Where both name an app, the shortcut's own executable wins: a file can be opened with it.
    assert merged["visualstudiocode"] == code_shortcut


def test_start_entries_are_apps_never_links_documents_or_uninstallers():
    program_files = "{6D809377-6AF0-444B-8957-A3773F02200E}"
    entries = [
        ("Camera", CAMERA_ID),
        ("YouTube", "Chrome._crx_agimnkijcaahngcdmfeangaknmldooml"),
        ("Word", "Microsoft.Office.WINWORD.EXE.15"),
        ("Git Bash", program_files + "\\Git\\git-bash.exe"),
        ("Python 3.12 Module Docs", "https://docs.python.org/3.12/"),
        ("Python 3.12 Manuals", program_files + "\\Python312\\Doc\\python312.chm"),
        ("Uninstall Foo", program_files + "\\Foo\\unins000.exe"),
        ("", "Nameless.App_8wekyb3d8bbwe!App"),
    ]
    found = apps._start_apps_from(entries, known_folder=lambda guid: Path("C:/Program Files"))
    assert sorted(found) == ["camera", "gitbash", "word", "youtube"]
    assert (found["camera"].kind, found["camera"].executable) == ("store", None)
    assert found["youtube"].kind == "web_app"  # a browser's web app: the site (browserwords)
    word = found["word"]
    assert (word.kind, word.app_id) == ("desktop", "Microsoft.Office.WINWORD.EXE.15")
    assert found["gitbash"].executable == Path("C:/Program Files/Git/git-bash.exe")


def test_a_store_app_starts_the_way_start_starts_it(store_catalog):
    plan = plan_open(application="camera")
    [change] = plan.changes
    assert str(change.target) == "shell:AppsFolder\\" + CAMERA_ID
    assert change.describe() == "start Camera"
    assert plan.launches == [(change.target, None)]


def test_a_store_app_is_found_by_the_persons_word(store_catalog):
    """The model reading "open camera" passes the word as said, not a catalog key."""
    assert plan_open(application="Camera").changes[0].via == "Camera"


def test_a_store_app_is_not_handed_a_file(store_catalog, docs):
    with pytest.raises(PreconditionError, match="Store app"):
        plan_open(path=str(docs / "photo.png"), application="camera")


def test_a_store_app_is_launched_through_the_shells_own_open(monkeypatch):
    opened = []
    monkeypatch.setattr(apps.os, "startfile", opened.append, raising=False)
    apps._launch(apps.start_address(CAMERA_ID), None, opens_file=False)
    assert opened == ["shell:AppsFolder\\" + CAMERA_ID]


def test_the_check_holds_for_a_store_app_still_in_start_and_fails_once_it_is_gone(
    store_catalog, monkeypatch
):
    opened = [{"operation": "open", "target": "shell:AppsFolder\\" + CAMERA_ID, "via": "Camera"}]
    params = {"path": "", "application": "camera"}
    assert opened_what_was_asked({"opened": opened}, params, None).passed
    monkeypatch.setattr(apps, "installed_applications", lambda: {})
    assert not opened_what_was_asked({"opened": opened}, params, None).passed


def test_the_catalog_keeps_starts_apps_on_disk(tmp_path):
    cache_path = tmp_path / "catalog_cache.json"
    sources = {"app_paths": lambda: {}, "start_menu": lambda: {}, "marks": lambda: ("m",)}
    _real_installed_applications(start_apps=lambda: {"camera": _camera()}, cache_path=cache_path,
                                 **sources)  # fmt: skip
    again = _real_installed_applications(start_apps=_never, cache_path=cache_path, **sources)
    assert again == {"camera": _camera()} and not again.behind


def test_an_install_is_noticed_at_once_not_five_minutes_later(tmp_path, monkeypatch):
    """Windows' own records changed (App Paths, the Store's package list, the Start Menu's
    folders): the catalog is behind and is refreshed now, whatever its age."""
    cache_path = tmp_path / "catalog_cache.json"
    _real_installed_applications(app_paths=lambda: {}, start_menu=lambda: {},
                                 start_apps=lambda: {}, marks=lambda: ("before",),
                                 cache_path=cache_path)  # fmt: skip
    refreshes = []
    monkeypatch.setattr(apps, "_start_refresh", lambda *args: refreshes.append(args))
    served = _real_installed_applications(app_paths=_never, start_menu=_never, start_apps=_never,
                                          marks=lambda: ("after",),
                                          cache_path=cache_path)  # fmt: skip
    assert served == {} and served.behind and len(refreshes) == 1


def test_a_name_missed_while_the_catalog_is_behind_is_found_once_it_catches_up(tmp_path):
    cache_path = tmp_path / "catalog_cache.json"
    zoom = apps.InstalledApp("Zoom", Path("C:/zoom.exe"), "start_menu")
    _real_installed_applications(app_paths=lambda: {}, start_menu=lambda: {},
                                 start_apps=lambda: {}, marks=lambda: ("before",),
                                 cache_path=cache_path)  # fmt: skip
    behind = _real_installed_applications(app_paths=lambda: {}, start_menu=lambda: {"zoom": zoom},
                                          start_apps=lambda: {}, marks=lambda: ("after",),
                                          cache_path=cache_path)  # fmt: skip
    assert behind.behind and "zoom" not in behind  # answered at once, from what it had
    assert behind.settle(5)["zoom"] == zoom  # the refresh it started, finished


def test_resolving_a_name_waits_only_when_the_catalog_is_behind(monkeypatch):
    zoom = apps.InstalledApp("Zoom", Path("C:/zoom.exe"), "start_menu")
    settled = []

    class Behind(dict):
        behind = True

        def settle(self, timeout):
            settled.append(timeout)
            return {"zoom": zoom}

    monkeypatch.setattr(apps, "installed_applications", lambda: Behind())
    assert apps.resolve_application_name("zoom") == "zoom" and len(settled) == 1
    monkeypatch.setattr(apps, "installed_applications", lambda: {})
    assert apps.resolve_application_name("zoom") is None  # a plain miss waits for nothing


def test_a_catalog_from_before_starts_list_is_served_and_brought_up_to_date(tmp_path, monkeypatch):
    import json

    cache_path = tmp_path / "catalog_cache.json"
    cache_path.write_text(json.dumps({"version": 2, "at": 9e12, "apps": {"spotify": {
        "label": "Spotify", "executable": "C:/spotify.exe", "source": "start_menu",
        "shortcut": None}}}), encoding="utf-8")  # fmt: skip
    refreshes = []
    monkeypatch.setattr(apps, "_start_refresh", lambda *args: refreshes.append(args))
    served = _real_installed_applications(app_paths=_never, start_menu=_never, start_apps=_never,
                                          marks=lambda: (), cache_path=cache_path)  # fmt: skip
    assert served["spotify"].executable == Path("C:/spotify.exe")
    assert served.behind and len(refreshes) == 1  # it lacks Start's own list: refreshed now


def test_a_store_app_is_an_app_and_a_browsers_web_app_is_the_site(monkeypatch):
    from vesper.core import browserwords

    whatsapp = apps.InstalledApp("WhatsApp", None, "start_apps", kind="store",
                                 app_id="5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App")  # fmt: skip
    youtube = apps.InstalledApp("YouTube", None, "start_apps", kind="web_app",
                                app_id="Chrome._crx_agimnkijcaahngcdmfeangaknmldooml")  # fmt: skip
    monkeypatch.setattr(apps, "installed_applications",
                        lambda: {"whatsapp": whatsapp, "youtube": youtube})  # fmt: skip
    assert browserwords._installed("whatsapp") and not browserwords._installed("youtube")


# ------------------------------------------------------------ "open camera", by rule (2026-10-25)
# Measured on this machine before: "open camera" 0.676, "open calculator" 0.716, "open whatsapp"
# 0.723 (under the floor: a model's reading), "open file explorer" 0.792 and "open microsoft
# store" 0.778 (a question). An app installed here, named whole, is now app.open's trigger.
@pytest.fixture
def start_apps_here(monkeypatch):
    from vesper.core import browserwords

    catalog = {
        "camera": _camera(),
        "microsoftstore": apps.InstalledApp("Microsoft Store", None, "start_apps", kind="store",
                                            app_id="Microsoft.WindowsStore_8wekyb3d8bbwe!App"),
        "settings": apps.InstalledApp("Settings", None, "start_apps", kind="store",
                                      app_id="windows.immersivecontrolpanel_cw5n1h2txyewy!a"),
        "youtube": apps.InstalledApp("YouTube", None, "start_apps", kind="web_app",
                                     app_id="Chrome._crx_agimnkijcaahngcdmfeangaknmldooml"),
    }  # fmt: skip
    monkeypatch.setattr(apps, "installed_applications", lambda: catalog)
    monkeypatch.setattr(
        browserwords,
        "_installed",
        lambda name: (
            apps.resolve_application_name(name) in catalog
            and catalog[apps.resolve_application_name(name)].kind != "web_app"
        ),
    )
    return catalog


@pytest.mark.parametrize(("text", "key"), [
    ("open camera", "camera"),
    ("open the camera app", "camera"),
    ("can you launch the microsoft store", "microsoftstore"),
    ("start camera please", "camera"),
])  # fmt: skip
def test_opening_an_app_installed_here_is_decided_by_rule(registry, start_apps_here, text, key):
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "app.open"
    assert extract(registry.get("app.open"), text).params == {"application": key}


@pytest.mark.parametrize("text", [
    "launch an investigation into the delay",  # names no application
    "open the camera roll folder",  # an app's name inside it is not the app
    "start a conversation with the team about deadlines",
    "open youtube",  # a browser's web app: the site (browser.open_url)
    "open settings",  # Windows' Settings: settings.open, its pages by name
])  # fmt: skip
def test_words_naming_no_app_here_or_anothers_are_not_this_rule(registry, start_apps_here, text):
    assert "app.open" not in [spec.id for spec in registry.triggers(text)]


def test_the_registry_loads_the_same_whatever_is_installed(monkeypatch):
    """The trigger collision check reads the curated four only: an app here named like another
    capability's example ("open youtube" as a desktop app) never stops the registry starting."""
    youtube = apps.InstalledApp("YouTube", Path("C:/yt.exe"), "start_menu")
    monkeypatch.setattr(apps, "installed_applications", lambda: {"youtube": youtube})
    assert Registry.load().get("app.open") is not None


# ------------------------------------------------------------------ this machine
@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_notepad_is_found_where_windows_keeps_it():
    found = apps.application_path("notepad")
    assert found is not None and found.name.lower() == "notepad.exe" and found.is_absolute()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_starts_own_list_is_read_as_start_shows_it():
    """Read-only (about 2.5 s here: the shell builds the list). Every entry can be started the
    way Start starts it; a Store app has no executable vesper could run by itself."""
    found = apps._scan_start_apps()
    assert found and all(app.app_id and app.source == "start_apps" for app in found.values())
    assert all(app.executable is None for app in found.values() if app.kind == "store")
    assert all(app.executable is None or app.executable.is_absolute() for app in found.values())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.parametrize("key", ["excel", "word", "powerpoint"])
def test_office_is_found_from_the_registry_or_reported_missing(key):
    found = apps.application_path(key)
    assert found is None or (found.is_absolute() and found.suffix.lower() == ".exe")
