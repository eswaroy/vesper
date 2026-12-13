"""Entry point for the ``vesper`` command.

Uses argparse (standard library) so startup stays fast: every CLI invocation
pays import time, and p95 latency decides whether vesper gets used at all.
Heavy dependencies (keyring, models) are imported only by the commands that need them.
"""

import argparse
import sys

from vesper import __version__
from vesper.cli import adversary as adversary_cli
from vesper.cli import analysis as analysis_cli
from vesper.cli import analyze as analyze_cli
from vesper.cli import anticipate as anticipate_cli
from vesper.cli import ask as ask_cli
from vesper.cli import attention as attention_cli
from vesper.cli import autonomy as autonomy_cli
from vesper.cli import backup as backup_cli
from vesper.cli import briefing as briefing_cli
from vesper.cli import browser as browser_cli
from vesper.cli import build as build_cli
from vesper.cli import cache as cache_cli
from vesper.cli import calendar as calendar_cli
from vesper.cli import calibrate as calibrate_cli
from vesper.cli import canaries as canaries_cli
from vesper.cli import capabilities as capabilities_cli
from vesper.cli import commitments as commitments_cli
from vesper.cli import compare as compare_cli
from vesper.cli import connectors as connectors_cli
from vesper.cli import contacts as contacts_cli
from vesper.cli import conversations as conversations_cli
from vesper.cli import core as core_cli
from vesper.cli import corpus as corpus_cli
from vesper.cli import cost as cost_cli
from vesper.cli import demo as demo_cli
from vesper.cli import drafts as drafts_cli
from vesper.cli import entailment as entailment_cli
from vesper.cli import envelopes as envelopes_cli
from vesper.cli import eval as eval_cli
from vesper.cli import evals as evals_cli
from vesper.cli import experiments as experiments_cli
from vesper.cli import exposure as exposure_cli
from vesper.cli import factory as factory_cli
from vesper.cli import gaps as gaps_cli
from vesper.cli import github as github_cli
from vesper.cli import google as google_cli
from vesper.cli import guard as guard_cli
from vesper.cli import health as health_cli
from vesper.cli import holdout as holdout_cli
from vesper.cli import humanize as humanize_cli
from vesper.cli import importer as import_cli
from vesper.cli import inbox as inbox_cli
from vesper.cli import jobs as jobs_cli
from vesper.cli import kaggle as kaggle_cli
from vesper.cli import knowledge as knowledge_cli
from vesper.cli import learn as learn_cli
from vesper.cli import ledger as ledger_cli
from vesper.cli import lifecycle as lifecycle_cli
from vesper.cli import mcp as mcp_cli
from vesper.cli import memory as memory_cli
from vesper.cli import metrics as metrics_cli
from vesper.cli import models as models_cli
from vesper.cli import modes as modes_cli
from vesper.cli import nightshift as nightshift_cli
from vesper.cli import nodes as nodes_cli
from vesper.cli import ocr as ocr_cli
from vesper.cli import office as office_cli
from vesper.cli import orders as orders_cli
from vesper.cli import plans as plans_cli
from vesper.cli import preferences as preferences_cli
from vesper.cli import projects as projects_cli
from vesper.cli import quality as quality_cli
from vesper.cli import reader as reader_cli
from vesper.cli import recover as recover_cli
from vesper.cli import reminders as reminders_cli
from vesper.cli import remote as remote_cli
from vesper.cli import replay as replay_cli
from vesper.cli import request as request_cli
from vesper.cli import rerank as rerank_cli
from vesper.cli import research as research_cli
from vesper.cli import routines as routines_cli
from vesper.cli import scoreboard as scoreboard_cli
from vesper.cli import secrets as secrets_cli
from vesper.cli import setup as setup_cli
from vesper.cli import shell as shell_cli
from vesper.cli import signalnote as signal_cli
from vesper.cli import sites as sites_cli
from vesper.cli import sources as sources_cli
from vesper.cli import store as store_cli
from vesper.cli import telegram as telegram_cli
from vesper.cli import trace as trace_cli
from vesper.cli import tray as tray_cli
from vesper.cli import triage as triage_cli
from vesper.cli import triggers as triggers_cli
from vesper.cli import truth as truth_cli
from vesper.cli import ui as ui_cli
from vesper.cli import undo as undo_cli
from vesper.cli import usage as usage_cli
from vesper.cli import voice as voice_cli
from vesper.cli import vscode as vscode_cli


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vesper",
        description="Personal capability router over tools, OS actions and models.",
        epilog=(
            'Type a request with no command to do it:  vesper "convert report.pdf to word"\n'
            "It resolves the request, fills the parameters from what you typed, runs the "
            "tool and verifies\nthe result — with no model call. Add --dry-run to see the "
            "plan first, or --out DIR to have\nthe result copied somewhere you choose.\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"vesper {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="<command>")
    setup_cli.register(subparsers)  # fetch and check what vesper needs, first
    demo_cli.register(subparsers)  # the guided tour, offline, no key
    analyze_cli.register(subparsers)
    ask_cli.register(subparsers)
    attention_cli.register(subparsers)
    inbox_cli.register(subparsers)
    learn_cli.register(subparsers)
    knowledge_cli.register(subparsers)
    humanize_cli.register(subparsers)
    build_cli.register(subparsers)
    briefing_cli.register(subparsers)
    cache_cli.register(subparsers)
    calendar_cli.register(subparsers)
    capabilities_cli.register(subparsers)
    compare_cli.register(subparsers)
    exposure_cli.register(subparsers)  # where identifiers live on this machine (S6)
    truth_cli.register(subparsers)  # earlier answers whose cited passages changed (S8)
    adversary_cli.register(subparsers)  # attack variants against vesper's own gate (S3)
    envelopes_cli.register(subparsers)  # private identifiers sealed for a hosted model (S7)
    guard_cli.register(subparsers)  # vesper around another agent's MCP server (S5)
    anticipate_cli.register(subparsers)  # reads run ahead of the request (S11)
    core_cli.register(subparsers)  # the always-on process: alarms, triggers, channels
    orders_cli.register(subparsers)  # standing orders, approved by you
    signal_cli.register(subparsers)  # Signal's Note to Self, and every channel's admission
    telegram_cli.register(subparsers)  # the owner's own Telegram bot
    nodes_cli.register(subparsers)  # places, and what each paired phone may tell vesper
    modes_cli.register(subparsers)  # work and personal: what is offered, which memory
    autonomy_cli.register(subparsers)  # earned autonomy: proposals, typed promotion (S4)
    nightshift_cli.register(subparsers)  # safe work while plugged in and idle (S10)
    ledger_cli.register(subparsers)  # the tamper-evident record and receipts (S1)
    canaries_cli.register(subparsers)  # decoy identifiers watched for on every way out (S2)
    connectors_cli.register(subparsers)  # what each connected account lets vesper do (W02)
    contacts_cli.register(subparsers)
    conversations_cli.register(subparsers)
    corpus_cli.register(subparsers)
    cost_cli.register(subparsers)
    drafts_cli.register(subparsers)
    eval_cli.register(subparsers)
    experiments_cli.register(subparsers)
    gaps_cli.register(subparsers)
    plans_cli.register(subparsers)
    google_cli.register(subparsers)  # the owner's own sign-in (2026-10-09)
    health_cli.register(subparsers)
    holdout_cli.register(subparsers)
    preferences_cli.register(subparsers)
    quality_cli.register(subparsers)
    rerank_cli.register(subparsers)  # the second retrieval stage's models (B2)
    analysis_cli.register(subparsers)  # the safe code interpreter's sealed image (D2)
    entailment_cli.register(subparsers)
    import_cli.register(subparsers)
    kaggle_cli.register(subparsers)  # the runs vesper started on Kaggle (2026-10-16)
    research_cli.register(subparsers)  # the research radar (2026-10-17)
    github_cli.register(subparsers)  # git and GitHub: tokens, setup, phrasings, CI alerts
    vscode_cli.register(subparsers)  # vesper in VS Code: the extension and its channel (2026-11-27)
    mcp_cli.register(subparsers)  # MCP both ways: serve, and the servers vesper calls
    projects_cli.register(subparsers)  # the owner's projects: switch, decisions, standup
    evals_cli.register(subparsers)  # the owner's own LLM apps' evals (vesper eval is vesper's)
    factory_cli.register(subparsers)  # vesper writes its own tools; the owner approves each
    remote_cli.register(subparsers)  # the page from the paired phone, over the owner's tailnet
    sources_cli.register(subparsers)  # the trusted sources facts are looked up in
    sites_cli.register(subparsers)  # the sites vesper opens and searches by name
    browser_cli.register(subparsers)  # the bridge to the owner's browser (the extension's host)
    routines_cli.register(subparsers)  # routines kept from tasks or watched; the owner approves
    jobs_cli.register(subparsers)
    lifecycle_cli.register(subparsers)
    memory_cli.register(subparsers)
    metrics_cli.register(subparsers)
    calibrate_cli.register(subparsers)
    reader_cli.register(subparsers)
    backup_cli.register(subparsers)
    scoreboard_cli.register(subparsers)
    models_cli.register(subparsers)
    ocr_cli.register(subparsers)
    office_cli.register(subparsers)
    recover_cli.register(subparsers)  # what an interrupted vesper left mid-way (W03)
    reminders_cli.register(subparsers)
    commitments_cli.register(subparsers)
    replay_cli.register(subparsers)
    request_cli.register(subparsers)
    secrets_cli.register(subparsers)
    shell_cli.register(subparsers)
    store_cli.register(subparsers)
    trace_cli.register(subparsers)
    tray_cli.register(subparsers)
    triggers_cli.register(subparsers)
    triage_cli.register(subparsers)
    ui_cli.register(subparsers)  # the local web page (2026-10-04, the owner's yes)
    undo_cli.register(subparsers)
    usage_cli.register(subparsers)
    voice_cli.register(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    _printable_output()
    if not argv and shell_cli.interactive():
        # Plain `vesper` at a terminal opens the prompt: say what you want, no command to
        # type. Anywhere else (a pipe, a script) it still prints the help.
        return shell_cli.cmd_shell()
    parser = build_parser()
    if _is_bare_request(parser, argv):
        # `vesper "convert report.pdf to word"`: no subcommand, because the request is
        # the point. Anything argparse knows about still reaches its own command.
        request_parser = request_cli.build_request_parser()
        return request_cli.cmd_request(request_parser.parse_args(argv))
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return 0
    return handler(args)


def _printable_output() -> None:
    """Never crash printing a result that has already run.

    Piped or redirected on Windows, stdout is cp1252: a paper titled with the "ﬁ" ligature
    or a file name in another script raised ``UnicodeEncodeError`` after the work was done
    and traced. The encoding is kept (whatever reads the pipe expects it); a character it
    cannot hold prints as "?". A console is unaffected — Python writes to it in UTF-8.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def _is_bare_request(parser: argparse.ArgumentParser, argv: list[str]) -> bool:
    """True when this is a request rather than a command.

    Anything that is not a known command is one — including ``vesper --dry-run "..."``,
    whose options belong to the request parser, not to this one.
    """
    if not argv or argv[0] in {"-h", "--help", "--version"}:
        return False
    commands = next(
        (action.choices for action in parser._subparsers._group_actions if action.choices),  # noqa: SLF001  argparse exposes subcommands no other way
        {},
    )
    return argv[0] not in commands


if __name__ == "__main__":
    sys.exit(main())
