"""``vesper github`` — git and GitHub: what is set up, how to set up the rest, and what to say
(2026-10-17, feature 4 of the engineer features; the upgrade of 2026-11-27,
documents/github-expert.md).

    vesper github                         the tokens stored (by name, never a value), who commits,
                                          and the CI runs watched (no network)
    vesper github setup                   how to make the write token, step by step, and what each
                                          permission is for
    vesper github help                    every git and GitHub request vesper reads, by group
    vesper github alerts [on|off] [--voice on|off]
                                          whether a watched run's end is said

Everything else is asked in words, at a terminal inside the repository, in VS Code, on the page
or by voice: "commit my changes as 'fix typo'", "push my branch", "open a pull request",
"merge pr 12", "why did ci fail". Every change asks first; a push, a merge, a comment, an issue,
a review and a workflow started always ask and are never run by voice, the phone or a trigger.
"""

import argparse
from datetime import datetime
from typing import Any

from vesper.cli.console import tolerant_stdout


def register(subparsers: Any) -> None:
    parser = subparsers.add_parser(
        "github", help="git and GitHub: tokens, setup, what to say, CI alerts",
        description="Say which GitHub tokens are stored, who commits, and the CI runs watched; "
        "show how to set up the write token; list every git and GitHub request vesper reads.",
    )  # fmt: skip
    sub = parser.add_subparsers(dest="github_command", metavar="<action>")
    setup = sub.add_parser("setup", help="how to make the write token, step by step")
    setup.set_defaults(handler=_setup)
    words = sub.add_parser("help", help="every git and GitHub request vesper reads, by group")
    words.set_defaults(handler=_help)
    alerts = sub.add_parser("alerts", help="whether a watched run's end is said")
    alerts.add_argument("switch", nargs="?", choices=("on", "off"), help="turn them on or off")
    alerts.add_argument("--voice", choices=("on", "off"), help="say them aloud, or only show")
    alerts.set_defaults(handler=_alerts)
    parser.set_defaults(handler=_status)


def _tokens() -> tuple[bool, bool]:
    from vesper.capabilities.tools import github

    try:
        vault = (github.vault_factory or github._default_vault)()  # noqa: SLF001 - its seam
        return bool(vault.has(github.VAULT_NAME)), bool(vault.has(github.WRITE_VAULT_NAME))
    except Exception:  # noqa: BLE001 - a vault that cannot be read holds no token we can use
        return False, False


def _status(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.capabilities.actions.gitops import expected_identity
    from vesper.core import gitrun
    from vesper.memory import ciwatch

    reads, writes = _tokens()
    if reads:
        print("Reading: a token is stored (github_token): 5,000 requests an hour, your private "
              "repositories, your review requests, logs and your GitHub inbox.")  # fmt: skip
    else:
        print("Reading: no token. Public repositories, 60 requests an hour. For more, store a "
              "fine-grained, read-only one: vesper secrets set github_token")  # fmt: skip
    if writes:
        print("Changing: the write token is stored (github_write_token). Every change asks "
              "first; pushes, merges, comments and issues always ask.")  # fmt: skip
    else:
        print("Changing: no write token, so nothing on GitHub is changed (commits on this "
              "machine still work). `vesper github setup` shows how to make one.")  # fmt: skip
    name, email = gitrun.identity()
    expected = expected_identity()
    if not name:
        print("Commits: your git config has no user.name: set it with `git config --global "
              f"user.name {expected}`")  # fmt: skip
    elif name != expected:
        print(f"Commits: refused until they match: your git config says {name}, and commits are "
              f"made as {expected} (data/github/settings.json: identity)")  # fmt: skip
    else:
        print(f"Commits: made as {name}" + (f" <{email}>" if email else "") + ". The default "
              "branch changes only through pull requests.")  # fmt: skip
    store = ciwatch.open_if_any(key=ciwatch.store_key())
    watches = []
    if store is not None:
        with store:
            watches = list(reversed(store.all()))
    if not watches:
        print('No CI run is watched. Say "tell me when CI finishes on <owner/name>".')
        return 0
    for watch in watches[:20]:
        when = datetime.fromtimestamp(watch.started_at).strftime("%a %d %b %H:%M")
        state = "watching" if watch.active else (watch.conclusion or "ended")
        print(f"{watch.id:>3}  {watch.said()}  [{state}]  since {when}")
        if watch.url:
            print(f"     {watch.url}")
    return 0


# The read token (2026-11-27: "Checks" had been left out, and a private repository's check runs
# were then refused: the owner's merge failed before it asked)
READ_STEPS = (
    "Open https://github.com/settings/personal-access-tokens/new (a fine-grained token).",
    "Name it vesper-read; Repository access: 'All repositories' (it can only read).",
    "Repository permissions, 'Read-only': Actions, Checks, Commit statuses, Contents, Issues, Pull "
    "requests, and, for security alerts, Dependabot alerts and Secret scanning alerts.",
    "Generate it, copy it, and type `vesper secrets set github_token`, then paste it there.",
)
SETUP_STEPS = (
    "Open https://github.com/settings/personal-access-tokens/new (a fine-grained token).",
    "Name it vesper-write and give it an expiry you are happy with (90 days is a good default).",
    "Resource owner: your account. Repository access: 'Only select repositories', and pick the "
    "ones vesper may change.",
    "Repository permissions, 'Read and write': Contents (push, branches, releases), Pull "
    "requests (open, merge, review), Issues (issues, comments, labels), Actions (re-run, "
    "cancel, start workflows). 'Read-only': Checks (a pull request's checks, shown when you "
    "merge). Leave Metadata at 'Read'.",
    "Only if you want them: Administration (make and fork repositories), and under Account "
    "permissions, Gists and Starring.",
    "Generate it, copy it, and type `vesper secrets set github_write_token`, then paste it there "
    "(never into a chat or a file).",
    "Check: `vesper github` says the write token is stored, and `vesper connectors` lists what "
    "uses it.",
)


def _setup(args: argparse.Namespace) -> int:
    tolerant_stdout()
    reads, writes = _tokens()
    print("vesper uses two GitHub tokens, kept in Windows' Credential Manager, never in a file:")
    print(f"  github_token        read only (optional){'  [stored]' if reads else ''}")
    print(f"  github_write_token  for changes, and only for them{'  [stored]' if writes else ''}")
    print()
    print("Making the read token:")
    for number, step in enumerate(READ_STEPS, 1):
        print(f"  {number}. {step}")
    print()
    print("Making the write token:")
    for number, step in enumerate(SETUP_STEPS, 1):
        print(f"  {number}. {step}")
    print()
    print("vesper never force-pushes, never pushes the default branch (it goes through a pull "
          "request), never deletes a repository, and asks before every change.")  # fmt: skip
    return 0


def _help(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core.gitwords import PHRASES

    print("Say these at a terminal inside the repository, in VS Code, on the page or by voice")
    print('(a repository can also be named: "... on owner/name" or "... in D:\\code\\app"):')
    for group, phrases in PHRASES:
        print()
        print(f"{group}:")
        for phrase in phrases:
            print(f"  {phrase}")
    return 0


def _alerts(args: argparse.Namespace) -> int:
    tolerant_stdout()
    from vesper.core.alarms import read_github_alerts, write_github_alerts

    settings = read_github_alerts()
    if args.switch is not None or args.voice is not None:
        if args.switch is not None:
            settings["enabled"] = args.switch == "on"
        if args.voice is not None:
            settings["voice"] = args.voice == "on"
        write_github_alerts(settings)
    state = "on" if settings["enabled"] else "off"
    voice = "aloud and shown" if settings["voice"] else "shown only"
    print(f"CI alerts are {state} ({voice}). They read GitHub only while a run you asked to "
          "watch is going.")  # fmt: skip
    return 0
