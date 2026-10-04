"""system.power_status: the laptop's power state, answered by a rule. No real battery is read:
the OS read is replaced by a fake reading, as the confirmation gate's own tests are."""

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools.power import describe, power_status
from vesper.core.power import PowerStatus
from vesper.core.resolver import Resolver, Verdict
from vesper.verify.checks.power import power_status_matches_os


@pytest.mark.parametrize(
    ("status", "say"),
    [
        (PowerStatus(True, 73), "running on battery, with 73% charge left"),
        (PowerStatus(True, None), "running on battery, and Windows does not report a charge level"),
        (PowerStatus(False, 88), "plugged in, and the battery is at 88%"),
        (PowerStatus(False, None), "plugged in, and Windows reports no battery"),
    ],
)
def test_each_state_is_said_plainly(status, say):
    answer = describe(status)
    assert say in answer["say"]
    assert answer["on_battery"] is status.on_battery
    assert answer["plugged_in"] is (not status.on_battery)
    assert answer["percent"] == status.percent


def test_power_status_reads_the_given_state():
    answer = power_status(read=lambda: PowerStatus(True, 41))
    assert answer["percent"] == 41 and "41%" in answer["say"]


def test_a_state_windows_does_not_report_is_refused_not_guessed():
    with pytest.raises(PreconditionError, match="did not report"):
        power_status(read=lambda: None)


def test_the_check_agrees_with_the_os_reading(monkeypatch):
    from vesper.core import power

    monkeypatch.setattr(power, "read", lambda: PowerStatus(True, 60))
    good = power_status_matches_os({"on_battery": True, "percent": 60}, {}, None)
    assert good.passed
    wrong = power_status_matches_os({"on_battery": False, "percent": 60}, {}, None)
    assert not wrong.passed
    far = power_status_matches_os({"on_battery": True, "percent": 20}, {}, None)
    assert not far.passed and "20%" in far.reason


@pytest.mark.parametrize(
    "text",
    [
        "what is my battery percentage in this laptop",
        "what's my battery level",
        "how much battery do I have left",
        "am I on battery right now",
        "is my laptop plugged in",
    ],
)
def test_battery_questions_dispatch_to_the_power_status(text):
    registry = Registry.load()
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.verdict is Verdict.DISPATCH
    assert resolution.capability.id == "system.power_status"


@pytest.mark.parametrize(
    "text",
    [
        "how do I improve my battery life",
        "fix my laptop battery",
        "turn on battery saver",
    ],
)
def test_battery_advice_is_never_a_status_read(text):
    registry = Registry.load()
    resolution = Resolver(registry).resolve(text, None)
    assert resolution.capability is None or resolution.capability.id != "system.power_status"
