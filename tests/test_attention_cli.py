from contextlib import nullcontext

from test_attention import Writer


def test_owner_controls_round_trip_without_enabling_sources(monkeypatch, capsys):
    from vesper.cli import attention
    from vesper.cli.main import main
    from vesper.memory.attention import AttentionStore
    from vesper.triggers.store import TriggerStore

    writer = Writer()
    monkeypatch.setattr(attention, "open_writer", lambda: nullcontext(writer))
    assert main(["attention", "quiet", "22:00", "08:00", "--zone", "UTC"]) == 0
    assert main(["attention", "urgent", "training.nan", "on"]) == 0
    assert main(["attention", "channels", "page"]) == 0
    with AttentionStore() as store:
        policy = store.policy()
    assert policy["quiet_start"] == "22:00" and policy["quiet_end"] == "08:00"
    assert policy["urgent"] == ["training.nan"] and policy["channels"] == ["page"]
    assert TriggerStore().state("attention.meetings").enabled is None
    assert writer.rows and all(r.entry_point == "cli" for r in writer.rows)
    assert main(["attention", "status"]) == 0
    assert "UTC" in capsys.readouterr().out


def test_untraced_owner_change_and_invalid_policy_change_nothing(monkeypatch):
    from vesper.cli import attention
    from vesper.cli.main import main
    from vesper.memory.attention import AttentionStore

    monkeypatch.setattr(attention, "open_writer", lambda: nullcontext(Writer(False)))
    assert main(["attention", "pause"]) == 1
    with AttentionStore() as store:
        assert not store.policy()["paused"]
    monkeypatch.setattr(attention, "open_writer", lambda: nullcontext(Writer()))
    assert main(["attention", "quiet", "25:00", "08:00"]) == 1
    with AttentionStore() as store:
        assert store.policy()["quiet_start"] == ""
