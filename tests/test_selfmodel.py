"""P1: vesper knows what it can do on this machine today, from the running system, never a model.

Pure over a stated ``Machine`` (the same shape the slice states), plus the words reader. Runs no
model, no network and nothing from the owner's machine (``read_machine`` runs on a scratch home).
"""

import pytest

from vesper.capabilities.registry import Registry
from vesper.core import selfmodel, selfwords
from vesper.core.selfmodel import Machine

FULL = Machine(
    secrets=frozenset({"gemini_api_key", "groq_api_key", "tavily_api_key", "google_client_id",
                       "google_client_secret", "google_refresh_token", "kaggle_username",
                       "kaggle_key", "bluesky_handle", "bluesky_app_password", "github_token"}),
    google_scopes=frozenset({"events", "mail_read", "mail_send", "drive", "tasks", "contacts"}),
    programs=frozenset({"soffice", "ffmpeg", "pandoc", "rg", "git", "llama_server", "nvidia_smi",
                        "claude_code", "docker", "tailscale"}),
    docker_running=True, browser_extension=True, local_model=True,
    switches=frozenset(selfmodel.SWITCHES), degraded={},
)  # fmt: skip
BARE = Machine(frozenset(), frozenset(), frozenset({"ffmpeg", "pandoc", "rg", "git"}),
               False, False, False, frozenset(), {})  # fmt: skip


class Echo:
    """A stand-in embedder: the vector search is exercised by the eval, not these tests."""

    def embed(self, texts):
        raise AssertionError("no vector search expected here")


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


@pytest.mark.parametrize(
    ("words", "kind"),
    [("what is switched off", "off"), ("which features are turned off", "off"),
     ("what do you need from me", "needs"), ("what are you missing", "needs"),
     ("what can't you do", "cannot"), ("what are your limits", "cannot"),
     ("what's new", "new"), ("anything new in vesper", "new"),
     ("can you read my email", "can"), ("are you able to organise folders", "can"),
     ("how do i connect my google account", "how")],
)  # fmt: skip
def test_the_question_forms_are_read(words, kind):
    assert selfwords.parse(words).kind == kind


@pytest.mark.parametrize(
    "words",
    ["what is off side in football", "what is new in python 3.13", "what can't dogs eat",
     "what do you need to bake bread", "can you convert report.pdf to word",
     "can you open excel and make a budget", "can you set a reminder for 5pm",
     "can you turn on bluetooth now", "can you read this for me: the quick brown fox",
     "can you send an email to sam at example.com saying hello",
     "what's new with the james webb telescope"],
)  # fmt: skip
def test_requests_and_other_questions_are_left_alone(words):
    assert selfwords.parse(words) is None


def test_a_capability_needing_a_key_says_the_command(registry):
    found = selfmodel.state_of("web.search", BARE, registry)
    assert found.state == "needs_setup"
    assert "vesper secrets set tavily_api_key" in found.command


def test_google_capabilities_need_the_sign_in_then_the_scope(registry):
    assert selfmodel.state_of("gmail.read", BARE, registry).command == "vesper google auth"
    assert selfmodel.state_of("gmail.read", FULL, registry).state == "ready"
    partly = Machine(FULL.secrets, frozenset({"events", "mail_read", "mail_send"}), FULL.programs,
                     True, True, True, frozenset(), {})  # fmt: skip
    assert selfmodel.state_of("tasks.sync_google", partly, registry).command == (
        "vesper google auth --with tasks"
    )


def test_degraded_says_why(registry):
    machine = Machine(FULL.secrets, FULL.google_scopes, FULL.programs, True, True, True,
                      frozenset(), {"doc.convert": "soffice is not installed"})  # fmt: skip
    found = selfmodel.state_of("doc.convert", machine, registry)
    assert found.state == "degraded" and "soffice" in found.why


def test_a_switch_is_off_until_typed():
    found = selfmodel.feature_state("alerts.calendar", BARE)
    assert found.state == "off" and found.command == "vesper google alerts on"
    assert selfmodel.feature_state("alerts.calendar", FULL).state == "ready"


def test_a_composite_needs_what_its_steps_need(registry):
    assert selfmodel.state_of("mail.compose", BARE, registry).state == "needs_setup"


def test_every_command_named_exists(registry):
    for command in selfmodel.commands_named(registry):
        assert selfmodel.command_exists(command), command


def test_what_needs_the_owner_lists_commands_and_causes(registry):
    machine = Machine(FULL.secrets, FULL.google_scopes, FULL.programs - {"soffice"}, True, True,
                      True, frozenset(), {"doc.convert": "soffice is not installed"})  # fmt: skip
    answer = selfmodel.needs(machine, registry)
    assert any("soffice" in item for item in answer.commands)


def test_what_is_off_is_only_what_is_off(registry):
    answer = selfmodel.off(FULL)
    assert not answer.abilities
    answer = selfmodel.off(BARE)
    assert "alerts.calendar" in answer.abilities and "phone" in answer.abilities


def test_what_it_cannot_do_is_a_stated_list():
    answer = selfmodel.cannot()
    assert answer.not_built and "smart home" in " ".join(answer.not_built).lower()


def test_whats_new_compares_with_what_was_seen(registry):
    answer = selfmodel.new_since(frozenset({"fs.search"}), registry)
    assert "web.search" in answer.abilities and "fs.search" not in answer.abilities


def test_the_compact_list_holds_names_and_states_only(registry):
    lines = selfmodel.compact(FULL, registry)
    assert lines and all(set(entry) == {"id", "state"} for entry in lines)


def test_not_built_is_said_for_the_stated_things(registry):
    question = selfwords.parse("can you control my smart lights")
    answer = selfmodel.answer(question, BARE, registry, Echo())
    assert answer.state == "not_built" and "wish list" in answer.text


def test_a_question_about_a_feature_answers_from_its_switch(registry):
    question = selfwords.parse("can i talk to you from my phone")
    answer = selfmodel.answer(question, BARE, registry, Echo())
    assert answer.state == "off" and answer.command == "vesper remote on"


def test_read_machine_reads_a_scratch_home_by_name_only():
    machine = selfmodel.read_machine(vault_factory=lambda: _NoSecrets())
    assert machine.secrets == frozenset() and isinstance(machine.degraded, dict)


class _NoSecrets:
    def names(self):
        return ()


def test_local_only_models_are_kept_in_step(registry):
    from vesper.capabilities.loader import resolve_entrypoint

    declared = {
        spec.id
        for spec in registry.specs
        if str(spec.capability_class) == "MODEL"
        and getattr(resolve_entrypoint(spec), "local_only", False)
    }
    assert declared == set(selfmodel.LOCAL_ONLY_MODELS)
