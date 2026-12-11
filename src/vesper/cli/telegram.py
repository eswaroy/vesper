"""``vesper telegram``: vesper in the owner's private chat with their own Telegram bot
(2026-12-07; core/telegramchannel.py, documents/telegram-channel-plan.md).

    vesper telegram              is it bound, on; what it read and turned away this week
    vesper telegram setup        check the bot's token, and what to do next
    vesper telegram bind         show a code to send to the bot from your phone (typed only)
    vesper telegram on           answer you there while vesper core runs (typed only)
    vesper telegram off          stop (within a second; a message being sent may still arrive)
    vesper telegram share [calendar|reminders|projects on|off]    what may be sent there
    vesper telegram unbind       forget who you are there

It answers only you. Telegram's servers can read what is sent, so your mail, your contacts, what
is on your screen and anything private are never sent: the reply says the answer is on the laptop.
"""

import argparse
import sys
import time
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_FAILED = 1
SETUP = """\
  1. In Telegram, open @BotFather and send /newbot: a name, then a username ending in "bot".
  2. Send @BotFather /setjoingroups, choose the bot, then Disable.
  3. vesper secrets set telegram_bot_token   (the token @BotFather gave you; typed hidden)
  4. vesper telegram setup
Also turn on two-step verification in Telegram: whoever holds your account can ask vesper things.
"""


def open_bot() -> Any:
    from vesper.capabilities.tools.telegram import Session

    return Session()


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "telegram", help="vesper in your own Telegram bot (off until you switch it on)",
        description="Write to your own Telegram bot; vesper answers only you.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="telegram_command")
    parser.set_defaults(handler=_status)
    for name, text, handler in (
        ("status", "is it bound, on", _status),
        ("setup", "check the bot's token, and what to do next", _setup),
        ("bind", "show a code to send to the bot from your phone", _bind),
        ("on", "answer you there while vesper core runs", _on),
        ("off", "stop answering there", _off),
        ("unbind", "forget who you are there", _unbind),
    ):  # fmt: skip
        sub.add_parser(name, help=text).set_defaults(handler=handler)
    voice = sub.add_parser("voice-replies", help="answer a voice note in voice too (off)")
    voice.add_argument("switch", nargs="?", choices=["on", "off"])
    voice.set_defaults(handler=_voice)
    from vesper.core.telegramchannel import SHAREABLE

    share = sub.add_parser("share", help="what may be sent to Telegram")
    share.add_argument("family", nargs="?", choices=list(SHAREABLE))
    share.add_argument("switch", nargs="?", choices=["on", "off"])
    share.set_defaults(handler=_share)


def _failed(words: str) -> int:
    print(f"error: {words}", file=sys.stderr)
    return EXIT_FAILED


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import channels, gateway, telegramchannel

    found = telegramchannel.settings()
    if "owner_id" not in found:
        print("Telegram is not bound to you: vesper telegram setup says what to do.")
        return 0
    bot = f"@{found['bot']}" if found.get("bot") else "your bot"
    on = telegramchannel.is_on()
    print(f"Telegram is bound to you through {bot} and {'on' if on else 'off'}.")
    if not on:
        print("vesper telegram on answers you there while vesper core runs.")
    elif (info := gateway.running()) is None:
        print("It answers while vesper core runs, which is not running: vesper core start.")
    else:
        live = _live(gateway, info)
        if live:
            print(f"Since vesper core started: {live['read']} read, {live['answered']} answered, "
                  f"{live['withheld']} kept on the laptop.")  # fmt: skip
            if live.get("problem"):
                print(f"Now: {live['problem']}.")
        else:
            print("This vesper core does not run it yet: vesper core stop, vesper core start.")
    turned = channels.counts(7).get("telegram", {})
    if turned:
        print("Turned away this week: " + ", ".join(
            f"{n} {channels.REASONS[r]}" for r, n in sorted(turned.items())))  # fmt: skip
    return 0


def _live(gateway: Any, info: Any) -> dict[str, Any] | None:
    try:
        return (gateway.ask(info, "/status").get("service_state") or {}).get("telegram")
    except Exception:  # noqa: BLE001 - a core that does not answer is said by `vesper core`
        return None


def _setup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.core import chatcommands, telegramchannel

    try:
        with open_bot() as bot:
            me = bot.call("getMe", {})
            if bot.call("getWebhookInfo", {}).get("url"):  # vesper only asks; nothing calls in
                bot.call("deleteWebhook", {"drop_pending_updates": True})
                print("A webhook set by another program was removed.")
            bot.call("setMyCommands", {"commands": [
                {"command": name, "description": what}
                for name, what in chatcommands.COMMANDS.items()
            ]})  # fmt: skip
    except (CapabilityError, PreconditionError) as error:
        print(SETUP, end="")
        return _failed(str(error))
    telegramchannel.save(bot=str(me.get("username") or ""))
    print(f"The token works: your bot is @{me.get('username')}.")
    if me.get("can_join_groups"):
        print("It can still be added to groups: send @BotFather /setjoingroups, then Disable.")
    if "owner_id" not in telegramchannel.settings():
        print("Next: vesper telegram bind.")
    elif not telegramchannel.is_on():
        print("Next: vesper telegram on.")
    return 0


def _bind(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.core import telegramchannel

    if not sys.stdin.isatty():
        return _failed("binding is done at a terminal, by you")
    if telegramchannel.is_on():
        return _failed("it is on and bound: vesper telegram off first")

    def show(code: str) -> None:
        print(f"Send this to your bot from your phone, within two minutes:\n\n    {code[:4]} "
              f"{code[4:]}\n\nWhoever sends it is who vesper answers. Waiting...")  # fmt: skip

    try:
        with open_bot() as bot:
            bound = telegramchannel.bind(bot, show)
    except (CapabilityError, PreconditionError) as error:
        return _failed(str(error))
    if not bound:
        print("Not bound: the code did not arrive in time, or five wrong ones did.")
        return EXIT_FAILED
    print("Bound to you. Nothing is read until vesper telegram on.")
    return 0


def _on(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import gateway, telegramchannel

    if not sys.stdin.isatty():
        return _failed("Telegram is switched on at a terminal, by you")
    if "owner_id" not in telegramchannel.settings():
        return _failed("not bound to you: vesper telegram setup, then vesper telegram bind")
    print("vesper will run what you write to your bot as requests while vesper core runs, and "
          "reply there. Telegram's servers can read both. Your mail, your contacts, what is on "
          "your screen and anything private are never sent. What always asks (sending mail, "
          "posting) is never confirmed from Telegram.")  # fmt: skip
    if input("Switch it on? [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing changed.")
        return 0
    telegramchannel.save(on=True, since=time.time())
    running = gateway.running() is not None
    print("On." if running else "On. vesper core is not running: vesper core start.")
    return 0


def _off(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import telegramchannel

    telegramchannel.save(on=False)
    print("Off: nothing more is read or sent.")
    return 0


def _unbind(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import telegramchannel

    telegramchannel.save(on=False, owner_id=None)
    print("Unbound and off. The bot's token is still stored: vesper secrets rm "
          "telegram_bot_token removes it, and @BotFather /revoke ends it.")  # fmt: skip
    return 0


def _voice(args: argparse.Namespace) -> int:
    from vesper.core import telegramchannel

    if args.switch:
        telegramchannel.save(voice_replies=args.switch == "on")
    if telegramchannel.settings().get("voice_replies") is True:
        print(
            "A voice note is answered in text and then in voice: made on the laptop by the voice "
            "you chose (vesper voice speaker), a minute at most, never a private one."
        )
    else:
        print("Answers are text only. vesper telegram voice-replies on also says them.")
    return 0


def _share(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core import telegramchannel

    off = set(telegramchannel.settings().get("share_off") or ())
    if args.family and args.switch:
        off = off - {args.family} if args.switch == "on" else off | {args.family}
        telegramchannel.save(share_off=sorted(off))
    for name in telegramchannel.SHAREABLE:
        print(f"{name}: {'kept on the laptop' if name in off else 'sent when nothing private'}")
    print("Never sent: your mail, your contacts, what is on your screen, your own files' words.")
    return 0
