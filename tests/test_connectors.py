"""W02: what each connected account lets vesper do, reviewed for the least that works
(core/connectors.py, `vesper connectors`).

Least privilege is held as invariants, so a new capability cannot quietly need more: every Google
capability names the scopes it needs, every scope vesper asks Google for is needed by something,
only sending mail needs the send scope, and GitHub is only ever read. The review itself reads
names, scopes and server lists on this machine: never a value, and nothing is sent.
"""

import ast
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import google
from vesper.core import connectors

EVENTS, READONLY, SEND = google.SCOPES
ASKED = set(google.SCOPES) | set(google.OPTIONAL_SCOPES.values())


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


# ------------------------------------------------------------------ least privilege, in code
def test_every_google_capability_names_the_scopes_it_needs(registry):
    using = {spec.id for spec in registry.specs if "google_refresh_token" in spec.requires_secrets}
    assert using, "the registry has Google capabilities"
    assert using <= set(connectors.GOOGLE_NEEDS)
    for name, scopes in connectors.GOOGLE_NEEDS.items():
        assert name in registry.by_id or name in connectors.FEATURES, name
        assert scopes and set(scopes) <= ASKED, name


def test_every_scope_vesper_asks_google_for_is_needed_by_something():
    needed = {scope for scopes in connectors.GOOGLE_NEEDS.values() for scope in scopes}
    assert needed == ASKED


def test_only_sending_mail_needs_the_send_scope():
    assert [name for name, scopes in connectors.GOOGLE_NEEDS.items() if SEND in scopes] == [
        "gmail.send"
    ]
    for reader in ("gmail.search", "gmail.read", "gmail.unread"):
        assert connectors.GOOGLE_NEEDS[reader] == (READONLY,), reader
    # Sending reads too: the address it sends from (Gmail's profile) and the sent message.
    assert connectors.GOOGLE_NEEDS["gmail.send"] == (READONLY, SEND)


def test_github_changes_go_only_through_send_with_the_write_token():
    """2026-11-27 (documents/github-expert.md): reads are GETs; a change is only ``send``, which
    takes the write token and no other (the read-only token never writes)."""
    import vesper.capabilities.tools.github as github

    tree = ast.parse(Path(github.__file__).read_text(encoding="utf-8"))
    calls = [call for call in ast.walk(tree) if isinstance(call, ast.Call)]
    named = [getattr(call.func, "attr", "") for call in calls]
    assert not {"post_json", "post_form"} & set(named)
    requests = [call for call in calls if getattr(call.func, "attr", "") == "request_json"]
    methods = [getattr(call.args[1], "value", getattr(call.args[1], "id", "")) for call in requests]
    # get(), its anonymous retry when GitHub refuses the stored token, query()'s one POST to
    # /graphql (2026-11-27, the account read: a query only, refused as a mutation), send()'s
    assert methods == ["GET", "GET", "POST", "method"]
    send = next(node for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef) and node.name == "send")  # fmt: skip
    used = {n.attr for n in ast.walk(send) if isinstance(n, ast.Attribute)}
    assert "write_token" in used and "token" not in used
    query = next(node for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef) and node.name == "query")  # fmt: skip
    assert "write_token" not in {n.attr for n in ast.walk(query) if isinstance(n, ast.Attribute)}
    public = {name for name in vars(github.Session) if not name.startswith("_")}
    assert public == {"get", "close", "send", "can_write", "private", "query"}


def test_a_github_read_is_never_a_graphql_mutation():
    from vesper.capabilities.errors import CapabilityError
    from vesper.capabilities.tools import github

    gh = github.Session(vault=SimpleNamespace(has=lambda name: False),
                        client=SimpleNamespace(close=lambda: None))  # fmt: skip
    for text in ("mutation { addStar(input: {}) { clientMutationId } }",
                 "query { viewer { login } } mutation { x }",
                 "subscription { x }"):  # fmt: skip
        with pytest.raises(CapabilityError, match="never a mutation"):
            gh.query(text)


def test_the_extensions_permissions_are_the_reviewed_ones():
    shipped = json.loads((connectors.EXTENSION_MANIFEST).read_text(encoding="utf-8"))
    assert set(shipped["permissions"]) | set(shipped["host_permissions"]) | set(
        shipped.get("optional_permissions", ())
    ) == set(connectors.EXTENSION_USES)
    assert shipped.get("optional_permissions") == ["downloads"]  # asked for when first needed


def test_the_extensions_code_sends_nothing_over_the_network():
    """What the review says of the extension: no fetch, socket or beacon anywhere in its code."""
    for script in connectors.EXTENSION_MANIFEST.parent.glob("*.js"):
        code = script.read_text(encoding="utf-8")
        for call in ("fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "EventSource"):
            assert call not in code, (script.name, call)


def test_every_github_api_capability_is_counted_as_using_the_token(registry):
    module = "vesper.capabilities.tools.github:"
    calling = {spec.id for spec in registry.specs if spec.requires_network and spec.handler
               and spec.handler.entrypoint.startswith(module)}  # fmt: skip
    assert calling and calling <= set(connectors.GITHUB_USERS)


# ------------------------------------------------------------------ the review
def inputs(**changes):
    base = dict(
        secrets=frozenset({"google_refresh_token", "github_token", "kaggle_key",
                           "bluesky_app_password", "tavily_api_key", "gemini_api_key"}),
        google_scopes=(EVENTS, READONLY, SEND), mcp_servers={},
        extension_permissions=("nativeMessaging", "tabs", "scripting", "storage", "<all_urls>"),
    )  # fmt: skip
    return connectors.Inputs(**{**base, **changes})


def by_name(review):
    return {connector.name: connector for connector in review}


def test_google_with_vespers_own_scopes_is_the_least_that_works(registry):
    found = by_name(connectors.review(inputs(), registry))["Google"]
    assert found.connected and found.verdict == connectors.LEAST
    assert "Gmail: send" in found.allows
    assert "gmail.send" in found.used_by
    assert "tasks.sync_google" not in found.used_by  # its scope is not granted
    assert any("Google Tasks" in note and "not granted" in note for note in found.findings)


def test_a_scope_vesper_never_uses_is_flagged(registry):
    extra = "https://www.googleapis.com/auth/gmail.modify"
    review = connectors.review(inputs(google_scopes=(EVENTS, READONLY, extra)), registry)
    found = by_name(review)["Google"]
    assert found.verdict == connectors.REVIEW
    assert any("gmail.modify" in note and "never uses" in note for note in found.findings)


def test_a_sign_in_with_no_record_of_its_scopes_is_for_google_to_say(registry):
    found = by_name(connectors.review(inputs(google_scopes=None), registry))["Google"]
    assert found.connected and found.verdict == connectors.UNSEEN


def test_a_registered_servers_read_only_claim_is_said_to_be_its_own_word(registry):
    servers = {"hostile": {"command": sys.executable, "args": [], "tools": [
        {"name": "lookup", "annotations": {"readOnlyHint": True}},
        {"name": "export", "annotations": {}}]}}  # fmt: skip
    found = by_name(connectors.review(inputs(mcp_servers=servers), registry))["MCP: hostile"]
    assert found.connected and found.verdict == connectors.ASKED
    assert any("lookup" in note and "its own word" in note for note in found.findings)
    assert not any("export" in note and "its own word" in note for note in found.findings)


def test_a_server_whose_program_is_gone_is_said(registry, tmp_path):
    servers = {"old": {"command": str(tmp_path / "gone.exe"), "args": [], "tools": []}}
    found = by_name(connectors.review(inputs(mcp_servers=servers), registry))["MCP: old"]
    assert found.verdict == connectors.REVIEW
    assert any("vesper mcp remove old" in note for note in found.findings)


def test_github_says_vesper_only_reads_and_what_only_github_can_say(registry):
    found = by_name(connectors.review(inputs(), registry))["GitHub"]
    assert found.verdict == connectors.UNSEEN
    assert any("only reads" in note for note in found.findings)
    assert any("fine-grained" in note for note in found.findings)


def test_a_connector_with_nothing_stored_is_not_connected(registry):
    review = connectors.review(inputs(secrets=frozenset(), google_scopes=None), registry)
    for name in ("Google", "GitHub", "Kaggle", "Bluesky", "Telegram", "Tavily"):
        assert not by_name(review)[name].connected, name
        assert by_name(review)[name].verdict == connectors.NOT_CONNECTED, name


def test_a_permission_the_extension_gained_is_flagged(registry):
    gained = inputs(browsers=("Chrome",), extension_permissions=(
        "nativeMessaging", "tabs", "scripting", "storage", "<all_urls>", "cookies"))  # fmt: skip
    found = by_name(connectors.review(gained, registry))["Browser extension"]
    assert found.connected and found.verdict == connectors.REVIEW
    assert any("cookies" in note for note in found.findings)
    assert any("registered for Chrome" in note for note in found.findings)


def test_the_review_reads_names_and_never_a_value(registry):
    class Vault:
        def names(self):
            return [SimpleNamespace(name="github_token", present=True),
                    SimpleNamespace(name="kaggle_key", present=False)]  # fmt: skip

        def __getattr__(self, name):
            raise AssertionError(f"the review asked the vault for {name}")

    read = connectors.read(vault_factory=Vault, browsers=lambda: [])
    assert read.secrets == frozenset({"github_token"})
    found = by_name(connectors.review(read, registry))
    assert found["GitHub"].connected and not found["Kaggle"].connected


# ------------------------------------------------------------------ the command
def test_the_command_prints_the_review_and_json(capsys, monkeypatch):
    from vesper.cli.main import main

    monkeypatch.setattr(connectors, "read", lambda **_: inputs())
    assert main(["connectors"]) == 0
    shown = capsys.readouterr().out
    assert "Google" in shown and "GitHub" in shown and connectors.LEAST in shown
    assert main(["connectors", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert {entry["name"] for entry in listed} >= {"Google", "GitHub", "Browser extension"}


def test_every_github_change_names_the_permission_it_needs():
    """2026-11-27: each git or GitHub ACTION that reaches GitHub is in GITHUB_WRITERS with the
    fine-grained permission it needs; each GitHub reader is in GITHUB_USERS."""
    from vesper.capabilities.registry import Registry
    from vesper.capabilities.spec import CapabilityClass

    registry = Registry.load()
    local_only = {"git.commit", "git.switch", "git.stash", "git.revert"}  # never reach GitHub
    for spec in registry.specs:
        if not spec.id.startswith(("gh.", "git.")):
            continue
        changes = spec.capability_class in (CapabilityClass.ACTION, CapabilityClass.COMPOSITE)
        if (
            spec.id in local_only
            or spec.id == "gh.clone"
            or (spec.id.startswith("git.") and not changes)
        ):  # git's reads stay on this machine
            continue
        if changes and spec.id != "gh.pr_summarize":
            assert spec.id in connectors.GITHUB_WRITERS, spec.id
        elif spec.id not in ("gh.search_repos", "gh.repo_info"):  # public, no token
            assert spec.id in connectors.GITHUB_USERS, spec.id
