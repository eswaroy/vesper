"""``vesper telegram`` (cli/telegram.py): every step that lets someone in is typed by the owner."""

import argparse
from types import SimpleNamespace

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.cli import telegram as cli
from vesper.core import telegramchannel


class Bot:
    def __init__(self, webhook=""):
        self.webhook, self.calls = webhook, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def call(self, method, body):
        self.calls.append(method)
        if method == "setMyCommands":
            self.menu = [command["command"] for command in body["commands"]]
        return {"getMe": {"id": 5, "is_bot": True, "username": "my_vesper_bot",
                          "can_join_groups": True},
                "getWebhookInfo": {"url": self.webhook}}.get(method, True)  # fmt: skip


@pytest.fixture
def bot(monkeypatch):
    found = Bot()
    monkeypatch.setattr(cli, "open_bot", lambda: found)
    return found


def at_a_terminal(monkeypatch, yes=True):
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda prompt="": "y" if yes else "")


def run(*words):
    parser = argparse.ArgumentParser()
    cli.register(parser.add_subparsers())
    args = parser.parse_args(["telegram", *words])
    return args.handler(args)


def test_setup_gives_the_bot_its_command_menu(bot, capsys):
    from vesper.core import chatcommands

    run("setup")
    assert bot.menu == list(chatcommands.COMMANDS)


def test_setup_checks_the_token_names_the_bot_and_removes_a_webhook(bot, capsys):
    bot.webhook = "https://old.example.com"
    assert run("setup") == 0
    said = capsys.readouterr().out
    assert "@my_vesper_bot" in said and "/setjoingroups" in said and "vesper telegram bind" in said
    assert "deleteWebhook" in bot.calls
    assert telegramchannel.settings()["bot"] == "my_vesper_bot" and not telegramchannel.is_on()


def test_without_a_token_setup_says_how_to_get_one(monkeypatch, capsys):
    def missing():
        raise PreconditionError("vesper has no Telegram bot token: `vesper secrets set x`")

    monkeypatch.setattr(cli, "open_bot", missing)
    assert run("setup") == cli.EXIT_FAILED
    assert "@BotFather" in capsys.readouterr().out


def test_binding_and_switching_on_are_typed_at_a_terminal(bot, monkeypatch):
    telegramchannel.save(owner_id=7)
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    monkeypatch.setattr(telegramchannel, "bind", lambda *a, **k: pytest.fail("bound"))
    assert run("bind") == cli.EXIT_FAILED and run("on") == cli.EXIT_FAILED
    assert not telegramchannel.is_on()


def test_binding_is_refused_while_the_channel_is_on(bot, monkeypatch):
    at_a_terminal(monkeypatch)
    telegramchannel.save(owner_id=7, on=True)
    monkeypatch.setattr(telegramchannel, "bind", lambda *a, **k: pytest.fail("bound"))
    assert run("bind") == cli.EXIT_FAILED


def test_bind_shows_the_code_and_says_the_next_step(bot, monkeypatch, capsys):
    at_a_terminal(monkeypatch)
    monkeypatch.setattr(telegramchannel, "bind", lambda api, show: show("ABCD2345") or True)
    assert run("bind") == 0
    said = capsys.readouterr().out
    assert "ABCD 2345" in said and "vesper telegram on" in said


def test_on_needs_a_binding_and_a_yes_and_marks_when(monkeypatch, capsys):
    at_a_terminal(monkeypatch)
    assert run("on") == cli.EXIT_FAILED
    telegramchannel.save(owner_id=7)
    at_a_terminal(monkeypatch, yes=False)
    assert run("on") == 0 and not telegramchannel.is_on()
    at_a_terminal(monkeypatch)
    assert run("on") == 0 and telegramchannel.is_on()
    assert telegramchannel.settings()["since"] > 0
    assert run("off") == 0 and not telegramchannel.is_on()


def test_a_family_is_kept_off_and_put_back(capsys):
    assert run("share", "calendar", "off") == 0
    assert telegramchannel.settings()["share_off"] == ["calendar"]
    assert run("share", "calendar", "off") == 0
    assert telegramchannel.settings()["share_off"] == ["calendar"]
    assert run("share", "calendar", "on") == 0 and telegramchannel.settings()["share_off"] == []
    assert run("share") == 0 and "mail" in capsys.readouterr().out


def test_unbind_forgets_who_and_switches_off():
    telegramchannel.save(owner_id=7, on=True)
    assert run("unbind") == 0
    assert "owner_id" not in telegramchannel.settings() and not telegramchannel.is_on()


def test_status_never_prints_an_id(capsys):
    assert run() == 0 and "vesper telegram setup" in capsys.readouterr().out
    telegramchannel.save(owner_id=987654321, on=True, bot="my_vesper_bot")
    assert run("status") == 0
    said = capsys.readouterr().out
    assert "@my_vesper_bot" in said and "987654321" not in said and "vesper core start" in said


def test_the_core_runs_it_as_a_service():
    from vesper.cli import core

    assert "telegram" in [name for name, _ in core.SERVICES]


def test_voice_replies_are_off_until_typed(capsys):
    assert run("voice-replies") == 0 and "text only" in capsys.readouterr().out
    assert run("voice-replies", "on") == 0 and telegramchannel.settings()["voice_replies"] is True
    assert run("voice-replies", "off") == 0 and not telegramchannel.settings()["voice_replies"]
