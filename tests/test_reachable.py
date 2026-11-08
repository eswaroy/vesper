"""W13: staying reachable. Windows is a stand-in throughout: no setting, thread state or registry
value of the owner's is touched (conftest holds the sign-in entry and the power program apart)."""

from types import SimpleNamespace

import pytest

from vesper.capabilities.actions import signin
from vesper.core import binaries, reachable

SLEEP = """
    Power Setting GUID: 5ca83367-6e45-459f-a27b-476b1d01c936  (Lid close action)
      GUID Alias: LIDACTION
      Possible Setting Index: 000
      Possible Setting Friendly Name: Do nothing
    Current AC Power Setting Index: 0x{ac:08x}
    Current DC Power Setting Index: 0x{dc:08x}
"""


class Windows:
    """powercfg, as far as this module asks: it remembers the lid."""

    def __init__(self, ac=1, dc=1, refuses=False, ignores=False):
        self.ac, self.dc, self.refuses, self.ignores = ac, dc, refuses, ignores
        self.calls = []

    def __call__(self, command, **_):
        arguments = command[1:]
        self.calls.append(arguments)
        if self.refuses and arguments[0] != "/qh":
            return SimpleNamespace(returncode=1, stdout="")
        if arguments[0] == "/setacvalueindex" and not self.ignores:
            self.ac = int(arguments[-1])
        return SimpleNamespace(returncode=0, stdout=SLEEP.format(ac=self.ac, dc=self.dc))


@pytest.fixture(autouse=True)
def powercfg_named(monkeypatch, tmp_path):
    program = tmp_path / "powercfg.exe"
    program.write_text("")
    monkeypatch.setitem(binaries.KNOWN_BINARIES, "powercfg", lambda: program)


def test_it_reads_the_lid_windows_reports():
    assert reachable.read_lid(run=Windows(ac=1, dc=2)) == reachable.Lid(1, 2)


def test_an_unreadable_lid_is_none_never_a_guess():
    def nonsense(command, **_):
        return SimpleNamespace(returncode=0, stdout="nothing useful")

    assert reachable.read_lid(run=nonsense) is None


def test_on_changes_only_the_plugged_in_setting():
    windows = Windows(ac=1, dc=1)
    before = reachable.turn_on(run=windows)
    assert before.plugged_in == 1 and reachable.is_on()
    assert (windows.ac, windows.dc) == (0, 1), "on battery the lid must still sleep"
    assert not any(call[0] == "/setdcvalueindex" for call in windows.calls)


def test_off_puts_back_the_exact_setting_it_found():
    windows = Windows(ac=2, dc=1)
    reachable.turn_on(run=windows)
    assert reachable.turn_off(run=windows) == 2
    assert windows.ac == 2 and not reachable.is_on()


def test_on_twice_still_remembers_the_owners_own_setting():
    windows = Windows(ac=3)
    reachable.turn_on(run=windows)
    reachable.turn_on(run=windows)
    assert reachable.turn_off(run=windows) == 3


def test_off_when_it_was_not_on_changes_nothing():
    windows = Windows(ac=1)
    assert reachable.turn_off(run=windows) is None
    assert windows.calls == []


def test_a_setting_windows_did_not_keep_is_said_and_nothing_is_on():
    with pytest.raises(reachable.ReachableError, match="did not keep"):
        reachable.turn_on(run=Windows(ignores=True))
    assert not reachable.is_on()


def test_a_refusal_is_said_and_nothing_is_on():
    with pytest.raises(reachable.ReachableError, match="refused"):
        reachable.turn_on(run=Windows(refuses=True))
    assert not reachable.is_on()


def test_a_broken_record_restores_sleep_never_leaves_the_lid_doing_nothing():
    windows = Windows(ac=1)
    reachable.turn_on(run=windows)
    reachable._write({"on": True, "lid_before": "rubbish"})  # noqa: SLF001
    assert reachable.turn_off(run=windows) == 1 and windows.ac == 1


@pytest.mark.parametrize(
    ("printed", "celsius"),
    [("3182\n", 45.1), ("", None), ("not a number", None), ("9999", None)],
)
def test_the_temperature_reading(printed, celsius):
    def powershell(command, **_):
        return SimpleNamespace(returncode=0, stdout=printed)

    assert reachable.temperature_c(run=powershell) == celsius


# ------------------------------------------------------------------ the guard
class Machine:
    def __init__(self, *, on=True, plugged=True, temperature=45.0):
        self.on, self.plugged, self.temperature = on, plugged, temperature
        self.holds, self.releases, self.sleeps = 0, 0, 0
        self.said = []
        self.now = 0.0

    def guard(self):
        return reachable.StayAwake(
            on=lambda: self.on,
            power=lambda: SimpleNamespace(on_battery=not self.plugged),
            temperature=lambda: self.temperature,
            hold=self._hold, release=self._release, sleep=self._sleep,
            said=lambda title, body: self.said.append(title), clock=lambda: self.now,
        )  # fmt: skip

    def _hold(self):
        self.holds += 1

    def _release(self):
        self.releases += 1

    def _sleep(self):
        self.sleeps += 1


def test_it_holds_only_while_switched_on_and_plugged_in():
    machine = Machine()
    guard = machine.guard()
    assert guard.tick() == "held" and machine.holds == 1
    guard.tick()
    assert machine.holds == 1, "one hold, not one per look"
    machine.plugged = False
    assert guard.tick() == "battery" and machine.releases == 1
    machine.plugged = True
    assert guard.tick() == "held" and machine.holds == 2
    machine.on = False
    assert guard.tick() == "off" and machine.releases == 2


def test_nothing_is_held_while_off():
    machine = Machine(on=False)
    assert machine.guard().tick() == "off" and machine.holds == 0


def test_no_power_reading_is_treated_as_battery():
    machine = Machine()
    guard = reachable.StayAwake(on=lambda: True, power=lambda: None, temperature=lambda: 40.0,
                                hold=machine._hold, release=machine._release)  # noqa: SLF001  # fmt: skip
    assert guard.tick() == "battery" and machine.holds == 0


def test_a_hot_laptop_sleeps_once_and_says_so():
    machine = Machine(temperature=reachable.HOT_C)
    guard = machine.guard()
    for reading in range(reachable.HOT_READINGS):
        machine.now = reading * reachable.READ_TEMPERATURE_EVERY_S
        state = guard.tick()
    assert state == "hot" and machine.sleeps == 1 and machine.said == ["Your laptop ran hot"]
    machine.now += reachable.READ_TEMPERATURE_EVERY_S
    guard.tick()
    assert machine.sleeps == 1, "it never loops, putting a woken laptop back to sleep"


def test_one_hot_reading_is_not_enough():
    machine = Machine(temperature=reachable.HOT_C)
    guard = machine.guard()
    guard.tick()
    machine.temperature = 50.0
    machine.now = reachable.READ_TEMPERATURE_EVERY_S
    assert guard.tick() == "held" and machine.sleeps == 0


def test_it_holds_again_once_cooled():
    machine = Machine(temperature=reachable.HOT_C)
    guard = machine.guard()
    for reading in range(reachable.HOT_READINGS):
        machine.now = reading * reachable.READ_TEMPERATURE_EVERY_S
        guard.tick()
    machine.temperature = reachable.COOLED_C - 1
    machine.now += reachable.READ_TEMPERATURE_EVERY_S
    assert guard.tick() == "held"


def test_a_thermal_zone_that_says_nothing_does_not_stop_it():
    machine = Machine(temperature=None)
    assert machine.guard().tick() == "held" and machine.sleeps == 0


def test_stopping_lets_the_system_go():
    machine = Machine()
    guard = machine.guard().start()
    deadline = 200
    while machine.holds == 0 and deadline:
        import time

        time.sleep(0.01)
        deadline -= 1
    guard.stop()
    assert machine.holds == 1 and machine.releases == 1


# ------------------------------------------------------------------ signing in
def test_sign_in_is_off_until_it_is_switched_on():
    assert signin.registered() is None


def test_it_registers_exactly_one_entry_and_removes_it(monkeypatch, tmp_path):
    (tmp_path / "pythonw.exe").write_text("")
    monkeypatch.setattr(signin.sys, "executable", str(tmp_path / "python.exe"))
    made = signin.register()
    assert made.endswith("-m vesper.cli.main ui --background")
    assert "pythonw.exe" in made and signin.registered() == made
    assert signin.unregister() is True
    assert signin.registered() is None and signin.unregister() is False


def test_no_console_program_means_no_entry(monkeypatch, tmp_path):
    monkeypatch.setattr(signin.sys, "executable", str(tmp_path / "python.exe"))
    with pytest.raises(FileNotFoundError):
        signin.register()
    assert signin.registered() is None


# ------------------------------------------------------------------ the commands
def _run(argv):
    from vesper.cli.main import main

    return main(argv)


def _at_a_terminal(monkeypatch, answer):
    monkeypatch.setattr("sys.stdin", type("S", (), {"isatty": staticmethod(lambda: True)})())
    monkeypatch.setattr("builtins.input", lambda *_: answer)


def test_stay_on_is_refused_with_no_terminal(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", type("S", (), {"isatty": staticmethod(lambda: False)})())
    assert _run(["remote", "stay", "on"]) != 0
    assert not reachable.is_on() and "terminal" in capsys.readouterr().err


def test_stay_on_says_what_changes_and_a_no_changes_nothing(monkeypatch, capsys):
    windows = Windows()
    monkeypatch.setattr(reachable.subprocess, "run", windows)
    _at_a_terminal(monkeypatch, "n")
    assert _run(["remote", "stay", "on"]) == 0
    out = capsys.readouterr().out
    assert "do nothing" in out and "battery" in out and "Nothing changed" in out
    assert windows.ac == 1 and not reachable.is_on()


def test_stay_on_and_off_at_the_terminal(monkeypatch, capsys):
    windows = Windows()
    monkeypatch.setattr(reachable.subprocess, "run", windows)
    _at_a_terminal(monkeypatch, "yes")
    assert _run(["remote", "stay", "on"]) == 0 and windows.ac == 0 and reachable.is_on()
    assert _run(["remote", "stay", "off"]) == 0 and windows.ac == 1 and not reachable.is_on()


def test_startup_is_refused_with_no_terminal(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", type("S", (), {"isatty": staticmethod(lambda: False)})())
    assert _run(["remote", "startup", "on"]) != 0 and signin.registered() is None


def test_startup_on_and_off_at_the_terminal(monkeypatch, tmp_path, capsys):
    (tmp_path / "pythonw.exe").write_text("")
    monkeypatch.setattr(signin.sys, "executable", str(tmp_path / "python.exe"))
    _at_a_terminal(monkeypatch, "yes")
    assert _run(["remote", "startup", "on"]) == 0 and signin.registered() is not None
    assert _run(["remote", "startup", "off"]) == 0 and signin.registered() is None


def test_check_is_read_only_and_names_what_is_missing(monkeypatch, capsys):
    windows = Windows()
    monkeypatch.setattr(reachable.subprocess, "run", windows)
    assert _run(["remote", "stay"]) == 0
    out = capsys.readouterr().out
    assert "vesper remote stay on" in out and "vesper remote on" in out
    assert not any(call[0].startswith("/set") for call in windows.calls)
