"""Modes (2026-11-22; core/modes.py, capabilities/tools/modes.py, cli/modes.py): what a mode holds
back is taken out of what the request is offered, said when asked for, and a mode decides which
facts are used; a person's front door has a mode, nothing else does. Scratch settings only."""

from types import SimpleNamespace

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import modes as tool
from vesper.core import modes
from vesper.core.resolver import Resolver, Verdict
from vesper.verify.checks import modes as checks
from vesper.verify.contract import CheckContext


@pytest.fixture(scope="module")
def registry():
    return Registry.load()


def passes(name, result):
    return getattr(checks, name)(result, {}, CheckContext(spec=None)).passed


# ------------------------------------------------------------------ the settings
def test_two_modes_by_default_and_none_current():
    found = modes.modes()
    assert set(found) == {"work", "personal"} and modes.current() is None
    assert found["personal"].memory == "global" and "gh.*" in found["personal"].without
    assert found["work"].holds("social.post_bluesky") and not found["work"].holds("gh.ci_status")


def test_a_mode_is_used_bound_and_changed_by_the_owner():
    assert modes.use("work") is None and modes.current() == "work"
    assert modes.use(None) == "work" and modes.current() is None
    modes.bind("signal", "personal")
    assert modes.bindings() == {"signal": "personal"}
    with pytest.raises(modes.ModeError):
        modes.bind("schedule", "work")  # never a trigger's or an order's door
    with pytest.raises(modes.ModeError):
        modes.use("holiday")
    changed = modes.change("work", hold=("gmail.*",), allow=("learn.*",))
    assert "gmail.*" in changed.without and "learn.*" not in changed.without
    assert modes.change("work", memory="project:atlas").memory == "project:atlas"
    for bad in ("../x", "rm -rf", "*"):
        with pytest.raises(modes.ModeError):
            modes.checked_pattern(bad)
    with pytest.raises(modes.ModeError):
        modes.change("work", memory="anywhere")


def test_switching_out_of_a_mode_is_never_held_back():
    mode = modes.Mode("strict", ("*",), "global")
    assert mode.holds("gmail.send") and not mode.holds("mode.switch")


# ------------------------------------------------------------------ in words
@pytest.mark.parametrize(("words", "found"), [
    ("switch to work mode", "work"), ("please go back to personal mode", "personal"),
    ("personal mode now", "personal"), ("turn off work mode", "off"),
    ("switch the work mode off", "off"), ("can you switch to personal mode", "personal"),
    ("switch to dark mode", None), ("turn on airplane mode", None), ("exit mode", None),
    ("what is work mode in excel", None), ("dark mode", None),
])  # fmt: skip
def test_only_a_mode_that_exists_is_switched_to(words, found):
    from vesper.core.parameters import courteous

    assert modes.switch_asked(courteous(words)) == found


@pytest.mark.parametrize(("words", "asked"), [
    ("what mode am I in", True), ("which mode are we in", True), ("what's my current mode", True),
    ("what is the mode of 3, 5 and 5", False), ("what is dark mode", False),
])  # fmt: skip
def test_which_mode_is_asked_by_rule(words, asked):
    assert modes.which_asked(words) is asked


# ------------------------------------------------------------------ what is offered
def test_only_a_persons_front_door_takes_a_mode():
    modes.use("personal")
    assert modes.for_entry("cli").name == "personal"
    assert modes.for_entry("signal").name == "personal"
    for entry in ("schedule", "mcp", "api", "trigger:downloads.new_pdf"):
        assert modes.for_entry(entry) is None
    modes.bind("ui", "work")
    assert modes.for_entry("ui").name == "work"  # a binding wins over the current mode


def test_a_held_capability_is_taken_out_of_what_is_available_only_while_in_the_mode(registry):
    personal = modes.modes()["personal"]
    every = {s.id for s in registry.available()}
    with modes.applying(personal):
        inside = {s.id for s in registry.available()}
    assert "gh.ci_status" in every and "gh.ci_status" not in inside
    assert "kaggle.run" not in inside and "reminders.create" in inside
    assert {s.id for s in registry.available()} == every  # gone once the request is decided


def test_a_request_for_a_held_capability_is_told_so_never_answered_instead(registry):
    words = "is CI passing on eswaroy/vesper"
    assert Resolver(registry).resolve(words, None).capability.id == "gh.ci_status"
    with modes.applying(modes.modes()["personal"]):
        found = Resolver(registry).resolve(words, None)
    assert found.verdict is Verdict.UNAVAILABLE
    assert "held back in personal mode" in found.reason


def test_the_wrapper_sets_the_mode_for_the_request_and_clears_it(registry):
    modes.use("work")
    seen = []

    @modes.applied
    def run(text, **kwargs):
        seen.append((modes.active() and modes.active().name, modes.as_trace_detail()))
        return "done"

    assert run("x", entry_point="ui") == "done"
    assert run("x", entry_point="schedule") == "done"
    assert seen[0] == ("work", {"name": "work", "holds": 3, "memory": "active"})
    assert seen[1] == (None, None)
    assert modes.active() is None


def test_no_settings_file_is_no_mode_and_costs_one_read():
    assert not modes.path().exists() and modes.for_entry("cli") is None


# ------------------------------------------------------------------ which memory
def test_a_global_mode_uses_no_projects_facts_and_a_named_one_uses_that_project(tmp_path):
    from vesper.core.memorywords import FactError, active_project_id
    from vesper.memory import projects

    with projects.ProjectStore() as store:
        atlas = store.create("atlas", str(tmp_path))
        other = store.create("blog", str(tmp_path))
        store.set_active(other.id)
    assert active_project_id() == other.id
    with modes.applying(modes.Mode("personal", (), "global")):
        assert active_project_id() is None
    with modes.applying(modes.Mode("work", (), "project:atlas")):
        assert active_project_id() == atlas.id
    with modes.applying(modes.Mode("work", (), "project:gone")), pytest.raises(FactError):
        active_project_id()


# ------------------------------------------------------------------ the capabilities
def test_switching_in_words_sets_the_mode_and_reads_it_back():
    made = tool.switch("work")
    assert made["set"] == "work" and modes.current() == "work"
    assert "holding back social.*" in made["said"] and passes("mode_is_set", made)
    off = tool.switch("off")
    assert off["set"] == "off" and modes.current() is None and passes("mode_is_set", off)
    with pytest.raises(PreconditionError):
        tool.switch("holiday")


def test_a_bound_front_door_is_said_when_switching():
    modes.bind("signal", "personal")
    assert "signal is always in personal" in tool.switch("work")["said"]


def test_the_current_mode_is_said_and_checked():
    said = tool.current("what mode am I in")
    assert said["mode"] == "" and passes("mode_reported", said)
    modes.use("personal")
    said = tool.current("what mode am I in")
    assert said["mode"] == "personal" and "only the global facts" in said["said"]
    assert passes("mode_reported", said)


def test_the_parameter_reader_gives_the_switch_the_modes_name():
    from vesper.core import parameters

    assert parameters.found_by("mode_in_request", "please switch to work mode")
    assert not parameters.found_by("mode_in_request", "switch to dark mode")


def test_the_mode_command_refuses_what_is_not_a_mode(capsys):
    from vesper.cli import modes as cli

    assert cli._use(SimpleNamespace(name="holiday")) == cli.EXIT_FAILED
    assert cli._bind(SimpleNamespace(entry_point="schedule", name="work")) == cli.EXIT_FAILED
    assert cli._add(SimpleNamespace(name="study")) == 0
    assert "study" in modes.modes() and modes.modes()["study"].without == ()
    assert cli._change(SimpleNamespace(name="study", change="hold", patterns=["gh.*"])) == 0
    assert modes.modes()["study"].without == ("gh.*",)
