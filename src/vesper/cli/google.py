"""``vesper google`` — vesper's sign-in to your own Google account (2026-10-09).

    vesper google auth            sign in: your browser opens Google's consent screen
    vesper google auth --with drive|tasks [--without NAME]
                                  also ask for an optional permission (yours to give, 2026-10-17)
    vesper google status          what is stored (by name) and what Google granted; no network
    vesper google status --check  also ask Google whether the sign-in still works
    vesper google revoke          end the sign-in at Google and forget it here (asks first)
    vesper google alerts [on|off] [--before MIN] [--voice on|off]
                                  say each event a few minutes before it starts (2026-10-16)

``auth`` runs only when you type it at a terminal: never from the web page, a trigger, the tray
or voice. It asks Google for exactly three permissions (calendar events; reading Gmail; sending
Gmail), plus any optional one you name with ``--with`` (reading the Drive folders you add to the
index; Google Tasks for your reminders), which later sign-ins keep until ``--without``, and keeps
only the refresh token, in Windows Credential Manager. Your OAuth client is in Testing, so Google
ends the sign-in after 7 days; vesper then says so and you run ``auth`` again.

Why and how: documents/google-integration-decision.md.
"""

import argparse
import sys
import time
from datetime import datetime
from typing import Any

from vesper.cli.console import tolerant_stdout

EXIT_REFUSED = 1
EXIT_NEEDS_INPUT = 2
_WHAT: dict[str, str] = {}  # filled from google.SCOPE_WORDS on first use


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "google",
        help="vesper's sign-in to your Google account: auth, status, revoke",
        description="Sign vesper in to your Google account (calendar events, reading and "
        "sending Gmail), see what is stored, or end the sign-in.",
    )
    sub = parser.add_subparsers(dest="google_command", metavar="<action>")
    auth = sub.add_parser("auth", help="sign in (opens your browser; only at a terminal)")
    auth.add_argument(
        "--with", dest="add", action="append", default=[], choices=("drive", "tasks", "contacts"),
        help="also ask for this permission (yours to give): drive = read the Drive folders you "
        "add to the index; tasks = keep your reminders in a Google Tasks list; "
        "contacts = read saved names and email addresses",
    )  # fmt: skip
    auth.add_argument(
        "--without", dest="drop", action="append", default=[],
        choices=("drive", "tasks", "contacts"),
        help="stop asking for a permission given before",
    )  # fmt: skip
    auth.set_defaults(handler=_auth)
    state = sub.add_parser("status", help="what is stored and granted (no network)")
    state.add_argument("--check", action="store_true", help="also ask Google if it still works")
    state.set_defaults(handler=_status)
    revoke = sub.add_parser("revoke", help="end the sign-in at Google and forget it (asks first)")
    revoke.add_argument("--yes", action="store_true", help="do not ask first")
    revoke.set_defaults(handler=_revoke)
    alerts = sub.add_parser("alerts", help="say each calendar event a few minutes before it")
    alerts.add_argument("switch", nargs="?", choices=("on", "off"), help="turn alerts on or off")
    alerts.add_argument(
        "--before",
        type=_minutes,
        metavar="MIN",
        help="how many minutes before an event starts (1-120; 10 at first)",
    )
    alerts.add_argument("--voice", choices=("on", "off"), help="say them aloud, or only show")
    alerts.set_defaults(handler=_alerts)
    parser.set_defaults(handler=_status)


def _interactive() -> bool:
    try:
        return bool(sys.stdin.isatty()) and bool(sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def _vault() -> Any:
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


def _open_browser(address: str) -> None:
    import webbrowser

    webbrowser.open(address)


def _when(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %d %b %Y, %H:%M")


# ------------------------------------------------------------------ auth
def _auth(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.tools import google

    _WHAT.update(google.SCOPE_WORDS)
    if not _interactive():
        print("vesper google auth signs in to your Google account, so it runs only when you "
              "type it at a terminal. Nothing was done.")  # fmt: skip
        return EXIT_REFUSED
    before = google.read_grant()
    kept = before.extras if before is not None else ()
    extras = tuple(n for n in dict.fromkeys((*kept, *args.add)) if n not in set(args.drop))
    print("vesper asks Google for exactly these permissions:")
    for scope in google.SCOPES + tuple(google.OPTIONAL_SCOPES[n] for n in extras):
        print(f"  - {_WHAT[scope]}")
    for name in extras:
        print(f"    (the {google.OPTIONAL_API[name]} must be switched on in your Google Cloud "
              "project)")  # fmt: skip
    print("Your browser opens Google's consent screen. Google may first say the app is not "
          "verified:\nthat is your own client; choose Continue. Only the refresh token is kept, "
          "in Windows\nCredential Manager. Waiting up to 5 minutes for the browser.")  # fmt: skip
    started = time.perf_counter()
    try:
        grant = google.sign_in(
            _vault(), open_browser=_open_browser,
            show=lambda address: print(f"\nIf the browser did not open, paste this into it:\n"
                                       f"{address}\n", flush=True),
            extras=extras,
        )  # fmt: skip
    except google.SignInFailed as error:
        print(f"\nNot signed in: {error}")
        _trace("vesper google auth", started, error=str(error))
        return EXIT_REFUSED
    except KeyboardInterrupt:
        print("\nStopped; nothing was stored.")
        return EXIT_NEEDS_INPUT
    asked = len(google.SCOPES) + len(extras)
    print(f"\nSigned in. Google granted {len(grant.scopes)} of {asked}:")
    for scope in grant.scopes:
        print(f"  - {_WHAT[scope]}")
    for scope in grant.missing:
        print(f"  not granted: {_WHAT[scope]} (what needs it says so; run auth again to add it)")
    for name in extras:
        if name not in grant.extras:
            print(f"  not granted: {_WHAT[google.OPTIONAL_SCOPES[name]]}")
    ends = grant.signed_in_at + google.TESTING_DAYS * 86_400
    print(f"While your client is in Testing, Google ends this sign-in around {_when(ends)}.")
    _trace("vesper google auth", started, granted=len(grant.scopes))
    return 0


def _trace(text: str, started: float, *, error: str | None = None, granted: int = 0) -> None:
    """One content-free row (invariant 1): what was done and how it ended; never a token."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord, TraceWriter

    record = TraceRecord(
        entry_point="cli",
        raw_text=text,
        resolution_path=ResolutionPath.NONE,  # a command, not a resolved request
        propensity=1.0,
        executed="google.auth",
        side_effect_level=SideEffectLevel.NETWORK,
        params_json={"granted_scopes": granted},
        outcome=Outcome.FAILED if error else Outcome.EXECUTED,
        error=error,
        latency_ms_total=round((time.perf_counter() - started) * 1000),
        decision_detail={"route_reason": "the owner's command: sign in to Google"},
    )
    try:
        from vesper.cli.store import store_key
        from vesper.memory.traces import default_db_path

        key = store_key(default_db_path())  # the store's own key when it is encrypted
        with TraceWriter(redactor=_vault().redactor(), key=key) as writer:
            writer.submit(record)
    except Exception as failure:  # noqa: BLE001 - the sign-in stands; say the trace did not
        print(f"(the sign-in was not traced: {type(failure).__name__})", file=sys.stderr)


# ------------------------------------------------------------------ status
def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.tools import google

    _WHAT.update(google.SCOPE_WORDS)
    vault = _vault()
    found = google.status(vault)
    yes = {True: "stored", False: "missing"}
    print(f"  OAuth client id      {yes[found['client_id']]}  (google_client_id)")
    print(f"  OAuth client secret  {yes[found['client_secret']]}  (google_client_secret)")
    if not found["signed_in"]:
        print("  signed in            no: run `vesper google auth` at a terminal")
        return 0
    print("  signed in            yes  (google_refresh_token, kept in Credential Manager)")
    if found["signed_in_at"]:
        ends = found["signed_in_at"] + google.TESTING_DAYS * 86_400
        print(f"  since                {_when(found['signed_in_at'])}; while the client is in "
              f"Testing, Google ends it around {_when(ends)}")  # fmt: skip
    if not found["recorded"]:
        print("  granted              not recorded in this vesper home (--check asks Google "
              "whether the sign-in works;\n                       `vesper google auth` records "
              "what it grants)")  # fmt: skip
    for scope in found["scopes"]:
        print(f"  granted              {_WHAT.get(scope, scope)}")
    for scope in found["missing"] if found["recorded"] else []:
        print(f"  not granted          {_WHAT.get(scope, scope)}")
    for name in google.OPTIONAL_SCOPES:
        if found["recorded"] and name not in found["extras"]:
            print(f"  not asked for        {_WHAT[google.OPTIONAL_SCOPES[name]]} (yours to give: "
                  f"`vesper google auth --with {name}`)")  # fmt: skip
    if getattr(args, "check", False):
        try:
            with google.Session(vault) as session:
                session.token()
        except google.NotSignedIn as error:
            print(f"\n{error}")
            return EXIT_REFUSED
        except Exception as error:  # noqa: BLE001 - reported, never a traceback
            print(f"\nCould not check with Google: {error}")
            return EXIT_REFUSED
        print("\nGoogle accepted the sign-in just now.")
    return 0


# ------------------------------------------------------------------ revoke
def _revoke(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.tools import google

    vault = _vault()
    if not vault.has(google.REFRESH_TOKEN):
        print("vesper is not signed in to Google; nothing to revoke.")
        return 0
    if not args.yes:
        if not _interactive():
            print("Nothing was done: there is no terminal to ask in (--yes to go ahead).")
            return EXIT_NEEDS_INPUT
        answer = input("End vesper's sign-in to Google, there and here? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            print("Kept.")
            return 0
    confirmed = google.revoke(vault)
    if confirmed:
        print("Signed out: Google revoked vesper's access, and the sign-in is gone from here.")
        return 0
    print("The sign-in is gone from here, but Google did not confirm the revocation. To be sure, "
          "remove vesper at myaccount.google.com/permissions.")  # fmt: skip
    return EXIT_REFUSED


# ------------------------------------------------------------------ calendar alerts
def _minutes(value: str) -> int:
    from vesper.core.alarms import CALENDAR_BEFORE_RANGE

    low, high = CALENDAR_BEFORE_RANGE
    try:
        minutes = int(value)
    except ValueError:
        minutes = 0
    if not low <= minutes <= high:
        raise argparse.ArgumentTypeError(f"a whole number of minutes from {low} to {high}")
    return minutes


def _alerts(args: argparse.Namespace) -> int:
    """``vesper google alerts``: say how they stand; switch them; set the lead or the voice."""
    tolerant_stdout()
    from vesper.capabilities.tools import google
    from vesper.core import alarms

    settings = alarms.read_calendar_alerts()
    if args.switch is not None or args.before is not None or args.voice is not None:
        if args.switch is not None:
            settings["enabled"] = args.switch == "on"
        elif args.before is not None:
            settings["enabled"] = True  # setting a lead means wanting the alerts
        if args.before is not None:
            settings["before"] = args.before
        if args.voice is not None:
            settings["voice"] = args.voice == "on"
        alarms.write_calendar_alerts(settings)
    if not settings["enabled"]:
        print("Calendar alerts are off. `vesper google alerts on` says each timed event on your "
              f"Google Calendar {settings['before']} minutes before it starts (--before MIN to "
              "change), while vesper ui, vesper tray or vesper voice is open.")  # fmt: skip
        return 0
    how = ("said aloud and shown as a notification" if settings["voice"]
           else "shown as a notification")  # fmt: skip
    print(f"Calendar alerts are on: each timed event on your Google Calendar is {how} "
          f"{settings['before']} minutes before it starts, while vesper ui, vesper tray or "
          "vesper voice is open (a running one notices within seconds). A private event's title "
          "is never said or shown. vesper reads the next three hours of your calendar every "
          "5 minutes while they are on; `vesper google alerts off` stops that.")  # fmt: skip
    if google.read_grant() is None:
        print("Google is not signed in yet: run `vesper google auth` at a terminal.")
    return 0
