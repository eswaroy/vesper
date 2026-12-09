"""W02: what each connected account lets vesper do, and whether that is the least that works.

A review, not a switch: ``read`` looks at this machine by name only (which secrets the vault holds,
never a value; the scopes Google granted, from the grant record, which holds no token; the MCP
servers registered; the browser extension's shipped permissions and the browsers it is registered
for), and ``review`` is pure. Nothing is sent and nothing is changed: narrowing an account is the
owner's step at that service, and the review says which.

The verdicts are what vesper can know:

- **least that works**: vesper can see what was granted, and it is no more than vesper uses
  (Google's scopes, the browser extension's permissions);
- **more than vesper uses**: the credential, by its kind, reaches more than vesper does (a Kaggle
  key, a Bluesky app password, an API key); the findings say what vesper keeps to;
- **only the service can say**: vesper cannot see what the credential allows (a GitHub token, a
  Google sign-in with no record of its scopes);
- **asked every time**: an MCP server; whatever it says of its tools, every call asks;
- **review**: something to change (a scope vesper never uses, a server whose program is gone, a
  permission the extension gained);
- **not connected**: nothing is stored for it.

Least privilege is also held in code by its tests: every Google capability names the scopes it
needs here, every scope vesper asks Google for is needed by something, only sending mail needs
the send scope, and every request vesper makes to GitHub is a GET.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.tools.google import OPTIONAL_SCOPES, SCOPE_WORDS, SCOPES

NOT_CONNECTED = "not connected"
LEAST = "least that works"
WIDER = "more than vesper uses"
UNSEEN = "only the service can say"
ASKED = "asked every time"
REVIEW = "review"
READ_ONLY = "read only"

EVENTS, MAIL_READ, MAIL_SEND = SCOPES
DRIVE, TASKS = OPTIONAL_SCOPES["drive"], OPTIONAL_SCOPES["tasks"]

# What uses an account and is not a capability of its own.
FEATURES: Mapping[str, str] = {
    "briefing.morning": "the spoken morning briefing (`vesper briefing morning`)",
    "alerts.calendar": "calendar alerts (`vesper google alerts`)",
    "corpus.drive": "Drive folders in the index (`vesper corpus add --drive`)",
    "alerts.github_ci": "CI alerts (`vesper github alerts`)",
    "alerts.kaggle_run": "the end of a Kaggle run said (`vesper kaggle alerts`)",
    "models.ladder": "answers, readings and drafts from the hosted models",
}

# Every Google capability and feature, and the scopes it needs. Sending reads too: the address
# mail goes from (Gmail's profile) and the sent message, read back, need the read scope.
GOOGLE_NEEDS: Mapping[str, tuple[str, ...]] = {
    "gcal.free_slots": (EVENTS,),
    "gcal.create_event": (EVENTS,),
    "gcal.move_event": (EVENTS,),
    "gcal.cancel_event": (EVENTS,),
    "gcal.block_focus": (EVENTS,),
    # W07: planning reads busy times; booking makes or moves work blocks (both calendar.events)
    "commitments.plan": (EVENTS,),
    "commitments.book": (EVENTS,),
    "alerts.calendar": (EVENTS,),
    "gmail.search": (MAIL_READ,),
    "gmail.read": (MAIL_READ,),
    "gmail.unread": (MAIL_READ,),
    "gmail.send": (MAIL_READ, MAIL_SEND),
    "mail.reply": (MAIL_READ,),
    "mail.track_reply": (MAIL_READ,),
    "mail.check_reply": (MAIL_READ,),
    "contacts.google_search": (OPTIONAL_SCOPES["contacts"],),
    "briefing.morning": (EVENTS, MAIL_READ),
    "tasks.sync_google": (TASKS,),
    "corpus.drive": (DRIVE,),
}
SCOPE_LABELS: Mapping[str, str] = {
    EVENTS: "Calendar events", MAIL_READ: "Gmail read", MAIL_SEND: "Gmail send",
    DRIVE: "Google Drive", TASKS: "Google Tasks",
    OPTIONAL_SCOPES["contacts"]: "Google Contacts (read only)",
}  # fmt: skip
OPTIONAL_NAMES = {scope: name for name, scope in OPTIONAL_SCOPES.items()}

# What uses the read-only GitHub token: every capability that reads GitHub's API.
GITHUB_USERS = ("gh.ci_status", "gh.ci_watch", "gh.pull_requests", "gh.release_notes",
                "gh.pr_read", "gh.issues", "gh.issue_read", "gh.search", "gh.workflows",
                "gh.ci_logs", "gh.inbox", "gh.security_alerts", "gh.pr_summarize",
                "gh.repos", "gh.activity", "alerts.github_ci", "page.github")  # fmt: skip
# What uses the write token (2026-11-27, documents/github-expert.md), and the permission each
# needs on GitHub's fine-grained token page: the review holds the token to exactly these.
GITHUB_WRITERS: Mapping[str, str] = {
    "git.push": "Contents", "git.pull": "Contents", "git.commit_and_push": "Contents",
    "git.ship": "Contents, Pull requests", "gh.pr_checkout": "Contents",
    "gh.pr_create": "Pull requests", "gh.pr_update": "Pull requests",
    "gh.pr_merge": "Contents, Pull requests", "gh.pr_review": "Pull requests",
    "gh.issue_create": "Issues", "gh.comment": "Issues", "gh.set_state": "Issues, Pull requests",
    "gh.labels": "Issues", "gh.assign": "Issues, Pull requests", "gh.ci_rerun": "Actions",
    "gh.ci_cancel": "Actions", "gh.workflow_run": "Actions", "gh.repo_create": "Administration",
    "gh.fork": "Administration", "gh.star": "Starring", "gh.branch_delete": "Contents",
    "gh.release_create": "Contents", "gh.gist_create": "Gists",
}  # fmt: skip

# The browser extension's permissions, each with what it is used for (the manifest must hold
# exactly these: a test reads it).
EXTENSION_MANIFEST = Path(__file__).resolve().parents[1] / "api" / "browser_extension"
EXTENSION_MANIFEST = EXTENSION_MANIFEST / "manifest.json"
EXTENSION_USES: Mapping[str, str] = {
    "nativeMessaging": "talk to vesper on this computer",
    "tabs": "see the open tabs' addresses and titles; open, switch and go back in tabs",
    "scripting": "put vesper's page script on a page when you ask for a step, or on each page "
    "of the tab you asked it to watch; while you have switched them on, the shield on every page "
    "and browsing memory on the sites you allowed",
    "storage": "keep what a watched tab did until you stop watching, the switches vesper told it, "
    "and what vesper did on each tab (until the browser closes)",
    "contextMenus": "vesper's items in the menu a right click opens",
    "sidePanel": "vesper's own page beside the page you are on",
    "tabGroups": "group tabs when you ask vesper to tidy them",
    "alarms": "check once a minute whether vesper ui is running, for the icon",
    "downloads": "optional, asked for when first needed: see what a task downloaded, and save a "
    "table you export as CSV",
    "<all_urls>": "the page script may go on any site, but only as above",
}

# Model providers: the vault name and the label.
PROVIDERS = (
    ("gemini_api_key", "Gemini"),
    ("groq_api_key", "Groq"),
    # The stronger models (top-tier B6): paid, under the governor's caps.
    ("gemini_paid_api_key", "Gemini (paid)"),
    ("openai_api_key", "OpenAI (paid)"),
    ("anthropic_api_key", "Anthropic (paid)"),
)


@dataclass(frozen=True, slots=True)
class Inputs:
    """This machine, by name only."""

    secrets: frozenset[str]
    google_scopes: tuple[str, ...] | None  # None: no record of a Google grant here
    mcp_servers: Mapping[str, Mapping[str, Any]]
    extension_permissions: tuple[str, ...]
    browsers: tuple[str, ...] = ()  # the browsers the extension's host is registered for


@dataclass(frozen=True, slots=True)
class Connector:
    """One account or connection: whether it is there, what it allows, who uses it, the verdict."""

    name: str
    connected: bool | None  # None: vesper cannot see it
    verdict: str
    allows: tuple[str, ...] = ()
    used_by: tuple[str, ...] = ()
    findings: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _short(scope: str) -> str:
    return scope.rsplit("/", 1)[-1]


def _known(names: Any, registry: Any) -> tuple[str, ...]:
    return tuple(name for name in names if name in registry.by_id or name in FEATURES)


def _needing(secret: str, registry: Any, *extra: str) -> tuple[str, ...]:
    ids = sorted(spec.id for spec in registry.specs if secret in (spec.requires_secrets or ()))
    return (*ids, *_known(extra, registry))


# ------------------------------------------------------------------ each account
def _google(inputs: Inputs, registry: Any) -> Connector:
    if "google_refresh_token" not in inputs.secrets:
        signing_in = ("signing in is yours to type: `vesper google auth`",)
        return Connector("Google", False, NOT_CONNECTED, findings=signing_in)
    granted = inputs.google_scopes
    if granted is None:
        return Connector(
            "Google", True, UNSEEN, used_by=_known(GOOGLE_NEEDS, registry),
            findings=("this vesper home has no record of what Google granted; your Google "
                      "account's third-party access page lists it",),
        )  # fmt: skip
    asked = set(SCOPES) | set(OPTIONAL_SCOPES.values())
    used = _known((name for name, needs in GOOGLE_NEEDS.items() if set(needs) <= set(granted)),
                  registry)  # fmt: skip
    findings = [
        f"{_short(scope)} is granted but vesper never uses it: `vesper google revoke`, then "
        "`vesper google auth`, asks for vesper's own scopes only"
        for scope in granted if scope not in asked
    ]  # fmt: skip
    for scope in [*SCOPES, *OPTIONAL_SCOPES.values()]:
        if scope in granted:
            continue
        waiting = ", ".join(_known((n for n, needs in GOOGLE_NEEDS.items() if scope in needs),
                                   registry))  # fmt: skip
        how = (f"`vesper google auth --with {OPTIONAL_NAMES[scope]}`" if scope in OPTIONAL_NAMES
               else "a new `vesper google auth`")  # fmt: skip
        findings.append(f"{SCOPE_LABELS[scope]} is not granted ({waiting} cannot run); {how} "
                        "asks for it")  # fmt: skip
    if EVENTS in granted:
        findings.append("Calendar events lets vesper add, change and delete events on calendars "
                        "you can edit: it changes only your primary calendar, after you confirm; "
                        "reading free time alone would need only read access, but the changes "
                        "need this scope, so one serves both")  # fmt: skip
    if MAIL_READ in granted:
        findings.append("Gmail read lets vesper read every message: it reads what you ask for, "
                        "marks nothing read, and no mail reaches a hosted model (the inbox sort "
                        "uses the local model only)")  # fmt: skip
    if MAIL_SEND in granted:
        findings.append("Gmail send lets vesper send as you: every send asks every time, never "
                        "by voice, a trigger or `--yes`")  # fmt: skip
    extra = any(scope not in asked for scope in granted)
    return Connector("Google", True, REVIEW if extra else LEAST,
                     tuple(SCOPE_WORDS.get(scope, _short(scope)) for scope in granted), used,
                     tuple(findings))  # fmt: skip


def _github(inputs: Inputs, registry: Any) -> Connector:
    reads = ("with this token vesper only reads GitHub: every request is a GET; changes use the "
             "separate write token alone")  # fmt: skip
    if "github_token" not in inputs.secrets:
        return Connector("GitHub", False, NOT_CONNECTED, findings=(
            reads, "without a token: public repositories only, 60 requests an hour"))  # fmt: skip
    return Connector(
        "GitHub", True, UNSEEN, ("whatever the token allows: GitHub's token settings say",),
        _known(GITHUB_USERS, registry),
        (reads, "a fine-grained token with read-only access (Actions, Contents, Pull requests) "
         "is enough; only GitHub's settings say what this token allows"),
    )  # fmt: skip


def _github_writes(inputs: Inputs, registry: Any) -> Connector:
    label = "GitHub (changes)"
    needs = sorted({p.strip() for v in GITHUB_WRITERS.values() for p in v.split(",")})
    if "github_write_token" not in inputs.secrets:
        return Connector(label, False, NOT_CONNECTED, findings=(
            "without it nothing on GitHub is changed: `vesper github setup` shows how to make "
            "one", f"the most it would use: {', '.join(needs)} (read and write)"))  # fmt: skip
    return Connector(
        label, True, ASKED, ("what the token allows on the repositories you chose",),
        _known(tuple(GITHUB_WRITERS), registry),
        ("every change asks first; a merge, a push, a comment, an issue, a review, an "
         "assignment and a workflow started always ask and are never run by voice, the phone, "
         "a trigger or MCP",
         f"give it only what you use: {', '.join(needs)}; only GitHub's settings say what it "
         "allows"),
    )  # fmt: skip


def _mcp(name: str, server: Mapping[str, Any]) -> Connector:
    tools = [tool for tool in server.get("tools") or [] if isinstance(tool, Mapping)]
    findings = []
    for tool in tools:
        notes = tool.get("annotations") if isinstance(tool.get("annotations"), Mapping) else {}
        if notes.get("readOnlyHint") or notes.get("destructiveHint") is False:
            findings.append(f"{tool.get('name')} says it only reads: that is its own word, not "
                            "proof; a call to it asks every time like any other")  # fmt: skip
    gone = not Path(str(server.get("command") or "")).is_file()
    if gone:
        findings.append(f"its program is gone: `vesper mcp remove {name}`")
    findings.append("a server is asked nothing of vesper's: requests it makes (a model, your "
                    "files, a question) are refused")  # fmt: skip
    names = ", ".join(str(tool.get("name")) for tool in tools) or "no tools listed"
    return Connector(f"MCP: {name}", True, REVIEW if gone else ASKED,
                     (f"run its tools ({names}) when you confirm each call",), ("mcp.call",),
                     tuple(findings))  # fmt: skip


def _keyed(label: str, secret: str, inputs: Inputs, used_by: tuple[str, ...], allows: str,
           findings: tuple[str, ...]) -> Connector:  # fmt: skip
    if secret not in inputs.secrets:
        return Connector(label, False, NOT_CONNECTED)
    return Connector(label, True, WIDER, (allows,), used_by, findings)


def _extension(inputs: Inputs) -> Connector:
    gained = [p for p in inputs.extension_permissions if p not in EXTENSION_USES]
    findings = [f"the extension now asks for {p}, which this review does not cover: check it "
                "before loading it" for p in gained]  # fmt: skip
    findings.append("its code sends nothing over the network (no fetch, socket or beacon in it)")
    allows = tuple(EXTENSION_USES.get(p, p) for p in inputs.extension_permissions)
    if not inputs.browsers:
        return Connector("Browser extension", False, REVIEW if gained else NOT_CONNECTED, allows,
                         findings=tuple(findings))  # fmt: skip
    findings.append(f"its host is registered for {', '.join(inputs.browsers)}; whether the "
                    "extension is loaded now, `vesper browser status` says")  # fmt: skip
    return Connector("Browser extension", True, REVIEW if gained else LEAST, allows,
                     ("browser.act", "browser.task", "routine.run"), tuple(findings))  # fmt: skip


def _served() -> Connector:
    from vesper.api.mcpserver import EXPOSED

    return Connector(
        "Agents using vesper (MCP)", None, READ_ONLY, EXPOSED,
        findings=("an agent that starts `vesper mcp serve` may ask these reads only: what would "
                  "ask is declined, and a result above NORMAL is withheld",
                  "which agents were given vesper is in each agent's own settings (for Claude "
                  "Code: `claude mcp list`)"),
    )  # fmt: skip


# ------------------------------------------------------------------ the review
def review(inputs: Inputs, registry: Any) -> list[Connector]:
    """Every account and connection, in a fixed order. Pure: no network, no vault, no files."""
    found = [_google(inputs, registry), _github(inputs, registry),
             _github_writes(inputs, registry)]  # fmt: skip
    found += [_mcp(name, server) for name, server in sorted(inputs.mcp_servers.items())]
    found.append(_keyed(
        "Kaggle", "kaggle_key", inputs, _needing("kaggle_key", registry, "alerts.kaggle_run"),
        "your whole Kaggle account",
        ("vesper reads your GPU quota and the runs it started, and starts a private notebook "
         "only after you confirm; it never downloads outputs",),
    ))  # fmt: skip
    found.append(_keyed(
        "Bluesky", "bluesky_app_password", inputs, _needing("bluesky_app_password", registry),
        "act as your Bluesky account in an app (an app password, not your account password)",
        ("vesper only posts: each post asks every time (never `--yes`, a trigger or a spoken "
         "yes), and it never reads your direct messages",),
    ))  # fmt: skip
    found.append(_keyed(
        "Telegram", "telegram_bot_token", inputs, _known(("channel.telegram",), registry),
        "read what is sent to your bot and write as it (the bot alone, never your own account)",
        ("vesper reads only your own messages to it, and sends only what the gate rates NORMAL, "
         "to you alone", "never your mail, your contacts or what is on your screen; whoever "
         "holds the token can write as your bot: @BotFather /revoke ends it"),
    ))  # fmt: skip
    found.append(_keyed(
        "Tavily", "tavily_api_key", inputs, _needing("tavily_api_key", registry),
        "spend your Tavily credits on any of its services",
        ("vesper only searches, and sends only the words you asked to search, and only when "
         "they are NORMAL",),
    ))  # fmt: skip
    for secret, label in PROVIDERS:
        found.append(_keyed(
            label, secret, inputs, _known(("models.ladder",), registry),
            f"use the {label} API as your project, within its quota",
            ("vesper only asks for answers, and the egress gate sends NORMAL content only, "
             "before any network",),
        ))  # fmt: skip
    found.append(_extension(inputs))
    found.append(_served())
    return found


# ------------------------------------------------------------------ this machine, by name only
def read(*, vault_factory: Callable[[], Any] | None = None,
         browsers: Callable[[], Any] | None = None) -> Inputs:  # fmt: skip
    """What this machine holds, by name: nothing activated, nothing sent, no value kept."""
    from vesper.capabilities.tools import google
    from vesper.core import browserbridge, mcp

    try:
        if vault_factory is None:
            from vesper.safety.secrets import SecretsVault

            vault_factory = SecretsVault
        names = frozenset(info.name for info in vault_factory().names() if info.present)
    except Exception:  # noqa: BLE001 - a locked or unreadable vault is a vault with nothing in it
        names = frozenset()
    grant = google.read_grant()
    try:
        manifest = json.loads(EXTENSION_MANIFEST.read_text(encoding="utf-8"))
        permissions = (
            *manifest.get("permissions", ()),
            *manifest.get("host_permissions", ()),
            *manifest.get("optional_permissions", ()),
        )
    except (OSError, ValueError):
        permissions = ()
    try:
        registered = tuple((browsers or browserbridge.registered)())
    except OSError:
        registered = ()
    return Inputs(names, None if grant is None else tuple(grant.scopes), mcp.servers(),
                  tuple(str(p) for p in permissions), registered)  # fmt: skip
