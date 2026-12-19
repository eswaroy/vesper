import pytest

from vesper.memory import sqlite as store_driver
from vesper.memory.traces import TraceStore, TraceWriter


@pytest.fixture(autouse=True)
def never_the_owners_communication_sources(monkeypatch, tmp_path):
    from vesper.cli import contacts as contacts_cli
    from vesper.memory import contacts, drafts
    from vesper.memory.corpus import store as corpus_store

    monkeypatch.setattr(contacts, "default_path", lambda: tmp_path / "contacts.sqlite")
    monkeypatch.setattr(contacts, "store_key", lambda: None)
    monkeypatch.setattr(drafts, "default_path", lambda: tmp_path / "drafts.sqlite")
    monkeypatch.setattr(drafts, "store_key", lambda: None)
    monkeypatch.setattr(corpus_store, "default_path", lambda: tmp_path / "corpus.sqlite")
    monkeypatch.setattr(corpus_store, "store_key", lambda trace_db=None: None)
    monkeypatch.setattr(contacts_cli, "trace_path", lambda: tmp_path / "contact-traces.sqlite")


@pytest.fixture(autouse=True)
def never_the_real_credential_manager(monkeypatch):
    """No test may fetch the trace store key from the real Credential Manager.

    Code under test must be handed its key (or a vault built on tests/fakes.py); falling
    back to ``stored_key()`` is a bug the suite should show, not a lookup it should make.
    """

    def refuse():
        raise store_driver.StoreLockedError(
            "a test reached stored_key(): pass the key or an in-memory vault instead"
        )

    monkeypatch.setattr(store_driver, "stored_key", refuse)


@pytest.fixture(autouse=True)
def reproducible_model_choices(monkeypatch):
    """No exploration and no shadow runs unless a test asks for them.

    The front doors explore the model rung 5% of the time and shadow 5% of answers
    (core/policy.py, core/shadow.py). A test that did either by chance would fail by chance.
    """
    from vesper.cli import ask as ask_cli
    from vesper.core.policy import DETERMINISTIC

    monkeypatch.setattr(ask_cli, "policy_factory", lambda: DETERMINISTIC)
    monkeypatch.setattr(ask_cli, "shadow_rate", 0.0)
    # Nor a model reading undispatched requests (core/interpreter.py): an extra call a test's
    # recorded providers did not expect. Tests of the interpreter turn it on.
    from vesper.cli import request as request_cli

    monkeypatch.setattr(request_cli, "UNDERSTAND", False)
    # Nor the trusted sources (core/factual.py): they are on the internet. Tests of them pass
    # recorded clients through ``references=`` themselves.
    monkeypatch.setattr(request_cli, "REFERENCES", False)


@pytest.fixture(autouse=True)
def never_the_owners_sites_or_bookmarks(monkeypatch, tmp_path):
    """Sites by name (core/sites.py): a test writes its switch in a scratch folder and never
    reads the owner's real browser bookmarks (found 2026-10-24: a test had written the owner's
    data/sites/settings.json). A test that wants bookmarks passes its own files."""
    from vesper.core import sites

    folder = tmp_path / "sites-home"
    monkeypatch.setattr(sites, "default_dir", lambda: folder)
    monkeypatch.setattr(sites, "bookmark_files", lambda local_appdata=None: [])
    monkeypatch.setattr(sites, "_BOOKMARK_CACHE", {"stamp": None, "names": {}})


@pytest.fixture(autouse=True)
def never_this_machines_apps_in_the_frame(monkeypatch):
    """The reader's frame (core/context.py) names installed apps the words name: a test reads no
    machine's catalogue, so it decides the same anywhere. A test of it passes ``installed=``."""
    from vesper.core import context

    monkeypatch.setattr(context, "installed_names", lambda: {})


@pytest.fixture(autouse=True)
def never_the_owners_routines(monkeypatch, tmp_path):
    """The routines the owner kept and approved (data/routines/) are theirs: a test's are
    scratch and unencrypted (memory/routines.py)."""
    from vesper.memory import routines

    monkeypatch.setattr(routines, "default_dir", lambda: tmp_path / "routines-home")
    monkeypatch.setattr(routines, "default_path",
                        lambda: tmp_path / "routines-home" / routines.FILENAME)  # fmt: skip
    monkeypatch.setattr(routines, "store_key", lambda: None)


@pytest.fixture(autouse=True)
def never_the_owners_browser_bridge(monkeypatch, tmp_path):
    """The browser bridge (core/browserbridge.py): a test's host records and launcher are
    scratch, the registry is an in-memory stand-in (never HKEY_CURRENT_USER), the key is read
    only from a vault the test hands in (never Credential Manager), and the window in front is
    nobody's."""
    from vesper.api import browserhost
    from vesper.cli import browser as browser_cli
    from vesper.core import browserbridge

    def no_vault():
        raise AssertionError("tests never read the owner's vault for the bridge: inject one")

    monkeypatch.setattr(browser_cli, "vault_factory", no_vault)

    class Registry:
        values: dict[str, str] = {}

        def set(self, path, value):
            self.values[path] = value

        def get(self, path):
            return self.values.get(path)

        def delete(self, path):
            self.values.pop(path, None)

    Registry.values = {}
    real_key = browserhost.bridge_key
    monkeypatch.setattr(browserhost, "hosts_dir", lambda: tmp_path / "browser" / "hosts")
    monkeypatch.setattr(browserhost, "bridge_key",
                        lambda vault=None: None if vault is None else real_key(vault))  # fmt: skip
    monkeypatch.setattr(browserbridge, "_WindowsRegistry", Registry)
    monkeypatch.setattr(browserbridge, "front_browser", lambda: None)
    # The extension's switches, browsing memory and watched pages (2026-11-21): a test's own.
    from vesper.core import browserprefs
    from vesper.memory import browsing, pagewatch

    monkeypatch.setattr(browserprefs, "path", lambda: tmp_path / "browser" / "settings.json")
    monkeypatch.setattr(browsing, "default_path", lambda: tmp_path / "browser" / "memory.sqlite")
    monkeypatch.setattr(pagewatch, "default_path", lambda: tmp_path / "browser" / "watch.sqlite")
    from vesper.memory import tabsets

    monkeypatch.setattr(tabsets, "default_path", lambda: tmp_path / "browser" / "tabsets.sqlite")


@pytest.fixture(autouse=True)
def never_the_owners_exposure(monkeypatch, tmp_path):
    """S6: the exposure map's defaults (the owner's Downloads and Documents) and its private
    reports are a scratch folder's in every test (safety/exposure.py)."""
    from vesper.safety import exposure

    scratch = tmp_path / "exposure-home"
    monkeypatch.setattr(exposure, "known_folder", lambda name: scratch / name.capitalize())
    monkeypatch.setattr(exposure, "reports_dir", lambda: scratch / "reports")


@pytest.fixture(autouse=True)
def never_the_owners_anticipation(monkeypatch, tmp_path):
    """S11: anticipation's switch, model and run log are a scratch folder's: off, unless a test
    turns it on (core/anticipate.py)."""
    from vesper.core import anticipate

    monkeypatch.setattr(anticipate, "_folder", lambda: tmp_path / "anticipate")
    anticipate.reset()


@pytest.fixture(autouse=True)
def never_the_owners_guard(monkeypatch, tmp_path):
    """S5: the guard's policy file is a scratch folder's in every test (safety/guard.py)."""
    from vesper.safety import guard

    monkeypatch.setattr(guard, "policy_path", lambda: tmp_path / "guard" / "policy.json")


@pytest.fixture(autouse=True)
def never_the_owners_envelopes(monkeypatch, tmp_path):
    """S7: the envelopes switch is a scratch folder's in every test: off, unless a test turns
    it on (safety/envelope.py)."""
    from vesper.safety import envelope

    monkeypatch.setattr(envelope, "_settings", lambda: tmp_path / "envelopes" / "settings.json")


@pytest.fixture(autouse=True)
def never_the_owners_night_shift(monkeypatch, tmp_path):
    """S10: the night shift's switch, budget and run log are a scratch folder's; off, as on the
    owner's machine until they type `vesper nightshift on` (jobs/nightshift.py)."""
    from vesper.jobs import nightshift

    monkeypatch.setattr(nightshift, "default_dir", lambda: tmp_path / "nightshift-home")


@pytest.fixture(autouse=True)
def never_the_owners_ledger_key(monkeypatch):
    """S1: the ledger's signing key is read from one in-memory vault per test, empty unless the
    test makes a key; never the owner's Credential Manager (safety/ledger.py)."""
    from fakes import InMemoryBackend
    from vesper.safety import ledger
    from vesper.safety.secrets import SecretsVault

    vault = SecretsVault(InMemoryBackend())
    monkeypatch.setattr(ledger, "vault_factory", lambda: vault)
    ledger.forget_signer()
    yield
    ledger.forget_signer()


@pytest.fixture(autouse=True)
def never_the_owners_canaries(monkeypatch, tmp_path):
    """S2: the planted canaries, their sightings and their alarm are a scratch folder's and a
    recorder's, never the owner's (safety/canaries.py)."""
    from vesper.safety import canaries

    monkeypatch.setattr(canaries, "default_dir", lambda: tmp_path / "canaries-home")
    monkeypatch.setattr(canaries, "ALARM", lambda title, text: None)
    canaries.forget_cache()


@pytest.fixture(autouse=True)
def never_the_owners_sources(monkeypatch, tmp_path):
    """The owner's trusted-sources switches and the public tables kept in data/sources/: a test
    reads and writes a scratch folder (core/sources.py)."""
    from vesper.core import sources

    folder = tmp_path / "sources-home"
    monkeypatch.setattr(sources, "default_dir", lambda: folder)


@pytest.fixture(autouse=True)
def never_the_owners_strong_model(monkeypatch, tmp_path):
    """The owner's choice of a paid stronger model (data/models/strong.json, top-tier B6): a test
    reads and writes a scratch file, so no test can ever ask a paid model the owner chose."""
    from vesper.core import strongmodel

    path = tmp_path / "strong-home" / "strong.json"
    monkeypatch.setattr(strongmodel, "default_path", lambda: path)


@pytest.fixture(autouse=True)
def never_the_owners_self_model(monkeypatch, tmp_path):
    """What vesper noted as already seen: a test reads and writes a scratch file."""
    from vesper.core import selfmodel

    target = tmp_path / "selfmodel-home" / "last_seen.json"
    monkeypatch.setattr(selfmodel, "last_seen_path", lambda: target)


@pytest.fixture(autouse=True)
def never_the_owners_uploads(monkeypatch, tmp_path):
    """Files handed to the page (memory/uploads.py): a test keeps them in a scratch folder."""
    from vesper.memory import uploads

    monkeypatch.setattr(uploads, "default_dir", lambda: tmp_path / "uploads-home")


@pytest.fixture(autouse=True)
def never_the_owners_profile(monkeypatch, tmp_path):
    """Profile candidates: a test reads and writes a scratch store."""
    from vesper.memory import profile

    monkeypatch.setattr(profile, "default_path", lambda: tmp_path / "profile-home" / "p.sqlite")


@pytest.fixture(autouse=True)
def never_the_owners_voice(monkeypatch, tmp_path):
    """The humanizer's voice profile: a test reads and writes a scratch file."""
    from vesper.core.humanize import voice

    monkeypatch.setattr(voice, "path", lambda: tmp_path / "humanize-home" / "voice.json")


@pytest.fixture(autouse=True)
def never_the_owners_knowledge(monkeypatch, tmp_path):
    """The knowledge library: a test reads and writes a scratch store."""
    from vesper.memory.knowledge import store

    folder = tmp_path / "knowledge-home"
    monkeypatch.setattr(store, "default_dir", lambda: folder)
    monkeypatch.setattr(store, "default_path", lambda: folder / "knowledge.sqlite")
    monkeypatch.setattr(store, "store_key", lambda: None)


@pytest.fixture(autouse=True)
def online_unless_a_test_says_otherwise(monkeypatch):
    """Offline mode (core/network.py) asks Windows whether a connection is up; a test must not
    pass or fail by this machine's Wi-Fi. Tests of offline mode pass ``offline=True``."""
    from vesper.core import network

    monkeypatch.setattr(network, "offline_now", lambda clock=None: False)


@pytest.fixture(autouse=True)
def never_the_real_local_model(monkeypatch):
    """No test may start llama-server on the owner's GPU (core/local_llm.py). The local rung is
    refused as if it could not run safely; tests of it build a LocalModel with fakes."""
    from vesper.core import local_llm

    class Refused:
        @staticmethod
        def serving(model=None):  # any family, specialists included (2026-10-07)
            raise local_llm.LocalModelUnavailable("tests never start the local model")

        @staticmethod
        def status():
            return {}

    monkeypatch.setattr(local_llm, "shared", lambda: Refused())


@pytest.fixture(autouse=True)
def never_the_owners_voice_settings(monkeypatch, tmp_path):
    """The wake threshold and speech level ``vesper voice tune`` saves are the owner's; a test
    reading them would pass or fail by what was measured on this machine."""
    from vesper.core import voice

    monkeypatch.setattr(voice, "settings_path", lambda: tmp_path / "voice-settings.json")
    from vesper.core import speech

    monkeypatch.setattr(speech, "personal_words", lambda: None)  # never the owner's contacts
    from vesper.core import telugutranslate

    # E5: the owner's marks on the Telugu slice are theirs to make
    monkeypatch.setattr(telugutranslate, "review_path", lambda: tmp_path / "telugu-review.json")


@pytest.fixture(autouse=True)
def never_a_real_voice(monkeypatch, tmp_path):
    """No test plays sound, loads a neural voice or reads the owner's voice files
    (core/voices.py): the audio device refuses, the model folder is scratch, and no engine is
    left loaded from one test to the next. A test passes its own fakes."""
    from vesper.core import speaker_id, voices

    def refused(*args, **kwargs):
        raise AssertionError("tests never play sound: pass a fake stream or player")

    monkeypatch.setattr(voices, "_output_stream", refused)
    monkeypatch.setattr(voices, "models_dir", lambda: tmp_path / "tools-models")
    monkeypatch.setattr(voices, "_ENGINES", {})
    # The owner's voiceprint and the store's key are theirs (core/speaker_id.py, 2026-10-16).
    monkeypatch.setattr(speaker_id, "models_dir", lambda: tmp_path / "tools-models")
    monkeypatch.setattr(speaker_id, "path", lambda: tmp_path / "voice" / "voiceprint.json")
    monkeypatch.setattr(speaker_id, "store_key", lambda: None)


@pytest.fixture(autouse=True)
def never_the_owners_conversations(monkeypatch, tmp_path):
    """The owner's past-conversations index (memory/corpus/conversations.py) holds their private
    history: no test may open it. Every test sees a scratch path, absent unless it builds one."""
    from vesper.memory.corpus import conversations

    monkeypatch.setattr(conversations, "default_path", lambda: tmp_path / "conversations.sqlite")


@pytest.fixture(autouse=True)
def never_the_owners_real_questions(monkeypatch, tmp_path):
    """The owner's real-question slice (eval/realquestions.py) is theirs: no test reads it."""
    from vesper.eval import realquestions

    monkeypatch.setattr(realquestions, "default_path", lambda: tmp_path / "rq" / "real.json")


@pytest.fixture(autouse=True)
def never_the_owners_held_out_slice(monkeypatch, tmp_path):
    """The held-out golden slice (eval/holdout.py) is labelled by the owner and seen by no one:
    no test may read it, and `vesper eval` in a test scores no slice unless the test builds one."""
    from vesper.eval import holdout

    monkeypatch.setattr(holdout, "default_path", lambda: tmp_path / "held-out" / "held-out.json")


@pytest.fixture(autouse=True)
def never_the_owners_quality_set(monkeypatch, tmp_path):
    """The answer-quality set (eval/quality.py) holds the owner's questions and their blind
    picks, and its sealed part is reported in aggregate only: no test may read or write it, or
    append to the committed results."""
    from vesper.eval import quality

    monkeypatch.setattr(quality, "default_path", lambda: tmp_path / "quality" / "quality.json")
    monkeypatch.setattr(quality, "results_path", lambda: tmp_path / "quality-results.jsonl")


@pytest.fixture(autouse=True)
def never_the_owners_health_marks(monkeypatch, tmp_path):
    """What `vesper health` set aside on the owner's machine (capabilities/health.py) must not
    change a test's routing, and no test may set the owner's capabilities aside."""
    from vesper.capabilities import health

    monkeypatch.setattr(health, "default_path", lambda: tmp_path / "health" / "status.json")


@pytest.fixture(autouse=True)
def never_the_committed_results(monkeypatch, tmp_path):
    """`vesper eval --record` appends to eval/results/golden.jsonl, the project's measurement
    history in git: no test may write it. A test that records sees a scratch file."""
    from vesper.eval import results

    monkeypatch.setattr(results, "RESULTS", tmp_path / "results" / "golden.jsonl")


@pytest.fixture(autouse=True)
def never_the_owners_ocr_setting(monkeypatch, tmp_path):
    """OCR is the owner's to turn on (core/ocr.py); a test sees it off unless it enables it here,
    and enabling it here never writes the owner's own setting."""
    from vesper.core import ocr

    monkeypatch.setattr(ocr, "settings_path", lambda: tmp_path / "ocr-settings.json")


@pytest.fixture(autouse=True)
def never_the_owners_google_sign_in(monkeypatch, tmp_path):
    """What Google granted the owner (capabilities/tools/google.py, data/google/grant.json) is
    never read or written by a test; a test's sign-in writes a scratch file."""
    from vesper.capabilities.tools import google

    monkeypatch.setattr(google, "grant_path", lambda: tmp_path / "google" / "grant.json")


@pytest.fixture(autouse=True)
def never_the_owners_conversation_memory_setting(monkeypatch, tmp_path):
    """Whether and how much of the conversation a model is given is the owner's setting
    (memory/conversation_memory.py, data/memory/conversation.json): a test sees the defaults
    (on), and changing them writes scratch."""
    from vesper.memory import conversation_memory

    monkeypatch.setattr(conversation_memory, "settings_path",
                        lambda: tmp_path / "conversation-memory.json")  # fmt: skip


@pytest.fixture(autouse=True)
def never_the_owners_alert_setting(monkeypatch, tmp_path):
    """Whether reminders are said when due is the owner's setting (core/alarms.py,
    data/reminders/alerts.json): a test sees the defaults, and changing them writes scratch."""
    from vesper.core import alarms, morning

    monkeypatch.setattr(alarms, "settings_path", lambda: tmp_path / "alerts.json")
    # The morning briefing's switch and each day's claim (data/briefing/) are the owner's too,
    # and its day is read from the owner's Google account and reminders: a test passes its own.
    monkeypatch.setattr(alarms, "morning_path", lambda: tmp_path / "briefing" / "morning.json")
    # Calendar alerts' switch and claims (data/google/) likewise (feature 6).
    monkeypatch.setattr(alarms, "calendar_path",
                        lambda: tmp_path / "google" / "calendar-alerts.json")  # fmt: skip

    def refused():
        raise AssertionError("tests never read the owner's Google account: pass a session")

    monkeypatch.setattr(morning, "_google_session", refused)
    monkeypatch.setattr(morning, "_reminder_store", lambda: None)
    monkeypatch.setattr(morning, "_run_store", lambda: None)
    monkeypatch.setattr(morning, "_briefing_report", lambda since: refused())
    # When a briefing was last given (cli/briefing.py, data/briefing/last.json): the owner's.
    from vesper.cli import briefing

    monkeypatch.setattr(briefing, "_state_path", lambda: tmp_path / "briefing" / "last.json")


@pytest.fixture(autouse=True)
def never_the_owners_kaggle(monkeypatch, tmp_path):
    """The owner's Kaggle sign-in and the runs vesper started there (data/kaggle/) are theirs:
    a test's run registry and alert switch are scratch, and no test reaches the real vault or
    Kaggle (a test injects its own vault and recorded answers)."""
    from vesper.capabilities.tools import kaggle
    from vesper.memory import kaggleruns

    monkeypatch.setattr(kaggleruns, "default_path", lambda: tmp_path / "kaggle" / "runs.sqlite")
    monkeypatch.setattr(kaggleruns, "store_key", lambda: None)

    def refused():
        raise AssertionError("tests never read the owner's Kaggle sign-in: inject a vault")

    monkeypatch.setattr(kaggle, "vault_factory", refused)


@pytest.fixture(autouse=True)
def never_the_owners_experiments(monkeypatch, tmp_path):
    from vesper.core import experiments
    from vesper.memory import experiments as store
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    monkeypatch.setattr(store, "default_path", lambda: tmp_path / "experiments.sqlite")
    monkeypatch.setattr(store, "store_key", lambda: None)
    monkeypatch.setattr(experiments, "gate_factory", lambda: EgressGate(Redactor()))


@pytest.fixture(autouse=True)
def never_the_owners_research(monkeypatch, tmp_path):
    """The topics the owner follows and what the radar showed them (data/research/) are theirs:
    a test's store is scratch, and no test reaches arXiv, Hugging Face or GitHub (a test sets
    ``research.client_factory`` to recorded answers)."""
    from vesper.capabilities.tools import research as radar
    from vesper.memory import research

    monkeypatch.setattr(research, "default_dir", lambda: tmp_path / "research")
    monkeypatch.setattr(research, "store_key", lambda: None)

    def refused(accept):
        raise AssertionError("tests never reach the radar's sources: set client_factory")

    monkeypatch.setattr(radar, "client_factory", refused)


@pytest.fixture(autouse=True)
def never_the_owners_projects(monkeypatch, tmp_path):
    """The owner's projects, the one active and the decisions they logged (data/projects/) are
    theirs: a test's store is scratch, so no test reads or changes which project is active
    (GitHub's reads and the key scan take it as their default)."""
    from vesper.memory import projects

    monkeypatch.setattr(projects, "default_dir", lambda: tmp_path / "projects")
    monkeypatch.setattr(projects, "store_key", lambda: None)


@pytest.fixture(autouse=True)
def never_the_owners_commitments(monkeypatch, tmp_path):
    """The owner's commitments, repeats, candidates and booked blocks (W07; beside their
    reminders in data/reminders/) are theirs: a test that does not pass a store gets scratch,
    and the risk alarm's switch is scratch too."""
    from vesper.core import alarms
    from vesper.memory import commitments, reminders

    # The reminders' own file too (W07: found when `vesper reminders done N` in a test opened
    # the owner's store, read-only, through the command's default path): every default path
    # and key of the shared store is scratch, and the commitments follow it as they do live.
    monkeypatch.setattr(reminders, "default_path",
                        lambda: tmp_path / "reminders" / "reminders.sqlite")  # fmt: skip
    monkeypatch.setattr(reminders, "store_key", lambda: None)
    monkeypatch.setattr(commitments, "store_key", lambda: None)
    monkeypatch.setattr(alarms, "commitment_alerts_path",
                        lambda: tmp_path / "commitments" / "risk-alerts.json")  # fmt: skip


@pytest.fixture(autouse=True)
def never_the_owners_facts(monkeypatch, tmp_path):
    """Current-memory queries and maintenance use scratch statements, never the owner's."""
    from fakes import vault_with_keys
    from vesper.capabilities.tools import memory
    from vesper.memory import facts, maintenance

    monkeypatch.setattr(facts, "default_path", lambda: tmp_path / "memory" / "facts.sqlite")
    monkeypatch.setattr(facts, "store_key", lambda: None)
    monkeypatch.setattr(maintenance, "trace_path", lambda: tmp_path / "memory" / "traces.sqlite")
    monkeypatch.setattr(memory, "vault_factory", vault_with_keys)


@pytest.fixture(autouse=True)
def never_the_owners_google_extras(monkeypatch, tmp_path):
    """Deeper Google (feature 9) is the owner's: their Drive mirror and the folders they added
    (data/corpus/drive/), the links between their reminders and Google Tasks, and the last inbox
    sort in their trace store. A test sees scratch folders, and one that reaches Drive, Google
    Tasks or the trace store without its own fake is refused, never answered from the real ones."""
    from vesper.capabilities.actions import gtasks
    from vesper.capabilities.tools import gdrive, mailtriage

    def refused():
        raise RuntimeError("tests never read the owner's Google or trace store: pass a fake")

    monkeypatch.setattr(gdrive, "home_dir", tmp_path / "google-drive")
    monkeypatch.setattr(gdrive, "session_factory", refused)
    monkeypatch.setattr(gtasks, "links_file", tmp_path / "google" / "tasks.json")
    monkeypatch.setattr(gtasks, "session_factory", refused)
    monkeypatch.setattr(mailtriage, "store_factory", refused)


@pytest.fixture(autouse=True)
def never_the_owners_model_folders(monkeypatch, tmp_path):
    """The owner's model folders (models/, tools/models/: tokenizers, config.json files) and their
    GPU are theirs: data.inspect and ml.memory_estimate see an empty scratch folder in a test, and
    a test that asks about "my GPU" passes its own reader."""
    from vesper.capabilities.tools import datasets, gpumemory

    monkeypatch.setattr(datasets, "tokenizer_roots", lambda: [tmp_path / "no-models"])
    monkeypatch.setattr(gpumemory, "model_roots", lambda: [tmp_path / "no-models"])

    def no_gpu():
        raise AssertionError("tests never read this machine's GPU: set gpumemory.gpu_reader")

    monkeypatch.setattr(gpumemory, "gpu_reader", no_gpu)


@pytest.fixture(autouse=True)
def never_the_owners_evals(monkeypatch, tmp_path):
    """The owner's eval runs and their apps' answers (data/evals/) are theirs: a test's store is
    scratch; a test's runs use recorded providers and its own endpoint."""
    from vesper.memory import appevals

    monkeypatch.setattr(appevals, "default_dir", lambda: tmp_path / "evals")
    monkeypatch.setattr(appevals, "store_key", lambda: None)


@pytest.fixture(autouse=True)
def never_the_owners_mcp(monkeypatch, tmp_path):
    """The MCP servers the owner registered (data/mcp/servers.json) are theirs: a test's
    registry is scratch, and the servers a test starts are its own stand-ins."""
    from vesper.core import mcp

    monkeypatch.setattr(mcp, "default_dir", lambda: tmp_path / "mcp")


@pytest.fixture(autouse=True)
def scratch_git_identity(monkeypatch, tmp_path_factory):
    """core/gitrun reads the owner's global git config for who commits: every test reads a
    scratch one instead (eswaroy, an example address), never the owner's ~/.gitconfig."""
    from vesper.core import gitrun

    config = tmp_path_factory.mktemp("gitconfig") / "owner.gitconfig"
    config.write_text("[user]\n\tname = eswaroy\n\temail = eswaroy@example.com\n", encoding="utf-8")
    monkeypatch.setattr(gitrun, "owner_config_path", lambda: config)
    return config


@pytest.fixture(autouse=True)
def never_the_owners_github(monkeypatch, tmp_path):
    """The owner's GitHub token and the CI runs they asked to watch (data/github/) are theirs: a
    test's store and alert switch are scratch, and no test reaches the real vault or GitHub (a
    test injects its own vault and recorded answers)."""
    from vesper.capabilities.tools import github
    from vesper.memory import ciwatch

    monkeypatch.setattr(ciwatch, "default_dir", lambda: tmp_path / "github")
    monkeypatch.setattr(ciwatch, "store_key", lambda: None)

    def no_vault():
        raise AssertionError("tests never read the owner's vault for GitHub: inject one")

    def no_network():
        raise AssertionError("tests never reach GitHub: set github.client_factory")

    monkeypatch.setattr(github, "vault_factory", no_vault)
    monkeypatch.setattr(github, "client_factory", no_network)


@pytest.fixture(autouse=True)
def never_the_owners_claude_code(monkeypatch, tmp_path):
    """No test starts the owner's Claude Code (it spends their plan), reads their record of
    hand-overs (data/agents/) or makes a copy where theirs are: a test passes a stand-in agent and
    gets a scratch registry and work folder."""
    from vesper.capabilities.actions import codeagent
    from vesper.memory import agentruns

    monkeypatch.setattr(agentruns, "default_dir", lambda: tmp_path / "agents")
    monkeypatch.setattr(agentruns, "work_root", lambda: tmp_path / "agent-copies")
    monkeypatch.setattr(agentruns, "store_key", lambda: None)

    def refused(*args, **kwargs):
        raise AssertionError("tests never start the owner's Claude Code: set codeagent.launch")

    monkeypatch.setattr(codeagent, "launch", refused)


@pytest.fixture(autouse=True)
def never_the_owners_builds(monkeypatch, tmp_path):
    """No test reads the owner's record of builds or makes a workspace where theirs are."""
    from vesper.jobs.build import pipeline
    from vesper.memory import builds

    monkeypatch.setattr(builds, "default_path", lambda: tmp_path / "builds" / "builds.sqlite")
    monkeypatch.setattr(pipeline, "work_root", lambda: tmp_path / "build-workspaces")


@pytest.fixture(autouse=True)
def never_the_owners_triggers(monkeypatch, tmp_path):
    """The owner's trigger state and kill switch (data/triggers/) are never read or written by a
    test (2026-10-10: requests in words can now change them); a default store is a scratch one."""
    from vesper.triggers import store

    monkeypatch.setattr(store, "default_triggers_dir", lambda: tmp_path / "triggers")


@pytest.fixture(autouse=True)
def never_the_owners_attention(monkeypatch, tmp_path):
    from vesper.memory import attention

    monkeypatch.setattr(attention, "default_path", lambda: tmp_path / "attention.sqlite")
    monkeypatch.setattr(attention, "store_key", lambda: None)


@pytest.fixture(autouse=True)
def never_a_real_docker(monkeypatch, tmp_path):
    """No test starts a container or asks the owner's Docker anything (2026-10-18, the factory):
    by default Docker is "not installed"; a test hands a backend its own docker and runner, and
    the one live test opts in with VESPER_TEST_DOCKER=1. The factory's own folders are scratch."""
    from vesper.factory import store
    from vesper.safety.sandbox import docker

    monkeypatch.setattr(docker, "binary", lambda: None)
    monkeypatch.setattr(store, "default_dir", lambda: tmp_path / "factory")
    monkeypatch.setattr(store, "store_key", lambda: None)


@pytest.fixture(autouse=True)
def never_the_owners_remote_access(monkeypatch, tmp_path):
    """Whether the owner switched remote access on (data/remote/settings.json) is theirs
    (2026-10-18, the phone): a test's switch is scratch, and Tailscale is "not installed" here
    unless a test hands its own stand-in."""
    from vesper.api import remote
    from vesper.core import binaries

    monkeypatch.setattr(remote, "default_dir", lambda: tmp_path / "remote")
    from vesper.capabilities.actions import signin

    class InMemory:  # the sign-in entry is the owner's: no test reads or writes their registry
        value = None

        def get(self):
            return self.value

        def set(self, command):
            self.value = command

        def delete(self):
            self.value = None

    monkeypatch.setattr(signin, "registry", InMemory())
    monkeypatch.setattr(signin, "core_registry", InMemory())
    from vesper.memory import inbox

    monkeypatch.setattr(inbox, "default_dir", lambda: tmp_path / "inbox")
    from vesper.memory import learning

    # W16: the owner's goals, answers and corrections are theirs; a test's are scratch
    monkeypatch.setattr(learning, "default_dir", lambda: tmp_path / "learning")
    monkeypatch.setitem(
        binaries.KNOWN_BINARIES, "powercfg", lambda: tmp_path / "no-powercfg" / "powercfg.exe"
    )
    monkeypatch.setitem(
        binaries.KNOWN_BINARIES, "tailscale", lambda: tmp_path / "no-tailscale" / "tailscale.exe"
    )
    # vesper setup: a test never runs Windows Installer (it would unpack an MSI for real)
    monkeypatch.setitem(
        binaries.KNOWN_BINARIES, "msiexec", lambda: tmp_path / "no-msiexec" / "msiexec.exe"
    )


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "traces.sqlite"


@pytest.fixture
def writer(db_path):
    with TraceWriter(db_path) as trace_writer:
        yield trace_writer


@pytest.fixture
def store(db_path):
    with TraceStore(db_path) as trace_store:
        yield trace_store


@pytest.fixture(autouse=True)
def never_the_owners_core(monkeypatch, tmp_path):
    """vesper core (core/gateway.py, 2026-11-22) is the owner's process: a test never finds or
    stops the one running on their machine, and never becomes one itself."""
    from vesper.core import gateway

    monkeypatch.setattr(gateway, "core_dir", lambda: tmp_path / "core")
    monkeypatch.setattr(gateway, "IN_CORE", False)
    from vesper.memory import orders

    monkeypatch.setattr(orders, "default_path", lambda: tmp_path / "orders" / "orders.sqlite")
    # Signal (core/signalchannel.py) and the channels' counts (core/channels.py): the owner's
    # link, switch and account data are never read or written by a test.
    from vesper.capabilities.tools import telegram
    from vesper.core import channels, signalchannel, telegramchannel

    monkeypatch.setattr(signalchannel, "folder", lambda: tmp_path / "signal")
    # Telegram: the owner's binding and switch, and never their bot's token.
    monkeypatch.setattr(telegramchannel, "folder", lambda: tmp_path / "telegram")

    def no_bot_token():
        raise AssertionError("a test reached for the owner's Telegram bot token")

    monkeypatch.setattr(telegram, "_vault", no_bot_token)
    monkeypatch.setattr(channels, "path", lambda: tmp_path / "channels" / "refused.json")
    from vesper.core import nodes  # the places the owner named, each phone's abilities

    monkeypatch.setattr(nodes, "folder", lambda: tmp_path / "nodes")
    from vesper.core import modes  # the owner's modes and which front door is in which

    monkeypatch.setattr(modes, "path", lambda: tmp_path / "modes" / "modes.json")
    channels._pending.clear()
    channels._written["at"] = 0.0
