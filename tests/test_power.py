"""Reading the laptop's power state, and what it adds to the confirmation gate's cost line."""

from vesper.core.power import LOW_PCT, PowerStatus, read


def test_plugged_in_has_nothing_to_say():
    assert PowerStatus(on_battery=False, percent=40).note() is None
    assert PowerStatus(on_battery=False, percent=None).note() is None


def test_on_battery_says_so():
    assert PowerStatus(on_battery=True, percent=80).note() == "on battery"


def test_low_battery_names_the_percentage():
    assert PowerStatus(on_battery=True, percent=LOW_PCT).note() == f"on battery, {LOW_PCT}%"
    assert PowerStatus(on_battery=True, percent=LOW_PCT + 1).note() == "on battery"


def test_unknown_percentage_on_battery_still_says_so():
    assert PowerStatus(on_battery=True, percent=None).note() == "on battery"


def test_read_returns_a_status_or_none_and_never_raises():
    status = read()
    assert status is None or isinstance(status, PowerStatus)
    if status is not None and status.percent is not None:
        assert 0 <= status.percent <= 100
