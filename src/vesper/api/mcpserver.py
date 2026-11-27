"""``vesper mcp serve``: vesper as an MCP server for the owner's other agents (2026-10-17, feature
6 of the engineer features; documents/engineer-features.md section 6).

Claude Code, Claude Desktop or any MCP client the owner points at it (``claude mcp add vesper --
<vesper's python> -m vesper.cli.main mcp serve``) sees a reviewed list of vesper's read-only
tools, ``EXPOSED``: searches of arXiv, Hugging Face and GitHub, a repository's CI, pull requests
and release notes, a public page read through vesper's gate, the key scan of a local repository,
the battery. **Never the owner's own things** (no mail, calendar, reminders, drafts, facts,
corpus, past conversations or traces) **and nothing that changes anything** (no ACTION, nothing
that asks).

**Each call is a request like any other**: ``run_request`` with the capability chosen (a
``Preset``, never re-resolved from words) at the entry point ``mcp``, whose gate can ask nobody:
what would ask is declined, never run. The capability's own egress rules apply, its checks run,
and one trace row records it (``entry_point = mcp``: counted apart from the owner's own requests,
never a past conversation). **What goes back to the calling agent, and from it to its model's
provider, must be NORMAL** as the egress gate reads it; anything above is withheld, and said so.
"""

import json
from typing import Any

# Reviewed one by one: a TOOL that asks nothing, changes nothing of the owner's, and returns what
# is public or the owner's own code's metadata. tests/test_mcp.py holds every one to that.
EXPOSED = (
    "arxiv.search", "hf.search", "hf.model_info", "gh.search_repos", "gh.repo_info",
    "gh.ci_status", "gh.pull_requests", "gh.release_notes", "web.fetch_clean",
    "repo.secrets_scan", "system.power_status",
    # 2026-11-27 (documents/github-expert.md): a repository's pull request, issues, workflows,
    # CI log and GitHub's search, all reads; a private repository's answer is HIGH and withheld.
    # Never the owner's GitHub inbox or alerts, never a change.
    "gh.pr_read", "gh.issue_read", "gh.issues", "gh.search", "gh.workflows", "gh.ci_logs",
)  # fmt: skip
WORDS_ONLY = ("asked",)  # what the person's words fill; an agent names the values themselves
RESULT_CHARS = 50_000
INSTRUCTIONS = (
    "vesper is the owner's personal assistant on this machine. These tools read public sources "
    "(arXiv, Hugging Face, GitHub, web pages) or the metadata of the owner's own repositories; "
    "none changes anything. A result vesper's privacy gate rates above normal is withheld."
)


def tool_name(capability_id: str) -> str:
    return capability_id.replace(".", "_")


def input_schema(spec: Any) -> dict[str, Any]:
    """The capability's parameters as an MCP tool's JSON Schema, without the words-only ones."""
    properties: dict[str, Any] = {}
    for name, prop in (spec.input_schema.get("properties") or {}).items():
        if name in WORDS_ONLY:
            continue
        entry: dict[str, Any] = {"type": prop.get("type", "string")}
        for key in ("enum", "default", "items", "minimum", "maximum"):
            if key in prop:
                entry[key] = prop[key]
        form = prop.get("format")
        if form in ("dir-path", "file-path", "path"):
            entry["description"] = "an absolute path on the owner's machine"
        elif form == "url":
            entry["description"] = "a web address, https://..."
        properties[name] = entry
    required = [n for n in spec.input_schema.get("required") or [] if n not in WORDS_ONLY]
    return {"type": "object", "properties": properties, "required": required}


class Server:
    """Answers one MCP client for the life of ``vesper mcp serve``."""

    def __init__(self, session: Any, *, run: Any = None, version: str = "1") -> None:
        self.session = session
        self.run = run or self._run
        self.version = version
        self.specs = {tool_name(cid): session.registry.by_id[cid] for cid in EXPOSED
                      if cid in session.registry.by_id}  # fmt: skip

    def handle(self, method: str, params: dict[str, Any]) -> Any:
        from vesper.core import mcp

        if method == "initialize":
            return {"protocolVersion": mcp.negotiated(params.get("protocolVersion")),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "vesper", "version": self.version},
                    "instructions": INSTRUCTIONS}  # fmt: skip
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [self._listed(name, spec) for name, spec in self.specs.items()]}
        if method == "tools/call":
            return self._call(params)
        raise LookupError(method)

    def _listed(self, name: str, spec: Any) -> dict[str, Any]:
        return {"name": name, "description": spec.intent.description,
                "inputSchema": input_schema(spec),
                "annotations": {"readOnlyHint": True,
                                "openWorldHint": bool(spec.requires_network)}}  # fmt: skip

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        spec = self.specs.get(name) if isinstance(name, str) else None
        if spec is None:
            raise ValueError(f"no tool {name!r}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be an object")
        allowed = set(input_schema(spec)["properties"])
        unknown = sorted(set(arguments) - allowed)
        if unknown:
            raise ValueError(f"{name} takes no {', '.join(unknown)}")
        values = dict(arguments)
        for words in WORDS_ONLY:
            if words in (spec.input_schema.get("properties") or {}):
                values[words] = "asked through MCP"
        outcome = self.run(spec, values)
        execution = getattr(outcome, "execution", None)
        if str(getattr(outcome, "status", "")) != "executed" or execution is None:
            why = getattr(outcome, "reason", None) or getattr(outcome, "question", None) or str(
                getattr(outcome, "status", "not run"))  # fmt: skip
            return _failed(f"vesper did not run {spec.id}: {why}")
        found = (
            execution.result if isinstance(execution.result, dict) else {"result": execution.result}
        )
        text = json.dumps(found, ensure_ascii=False, indent=1, default=str)
        withheld = _above_normal(text)
        if withheld:
            return _failed(f"withheld: the result holds {withheld}, which vesper does not hand to "
                           "another agent")  # fmt: skip
        if len(text) > RESULT_CHARS:
            text = text[:RESULT_CHARS] + "\n(cut here)"
        return {"content": [{"type": "text", "text": text}], "isError": False}

    def _run(self, spec: Any, values: dict[str, Any]) -> Any:
        from vesper.core.orchestrator import Preset, run_request

        session = self.session
        return run_request(
            f"{spec.id} (asked through MCP)", registry=session.registry,
            embedder=session.embedder, executor=session.executor, writer=session.writer,
            store=session.store, gate=session.gate, journal=getattr(session, "journal", None),
            confirm=None, pre_approved=False, entry_point="mcp",
            preset=Preset(spec, values, "called through MCP by another agent",
                          {"tool": spec.id}),
        )  # fmt: skip


def _above_normal(text: str) -> str:
    """The kinds the egress gate finds above NORMAL in ``text``, or "" when it is NORMAL."""
    from vesper.safety import canaries
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    try:  # S2: a planted canary handed to another agent would leave with it
        canaries.watch(text, path="mcp serve", destination="another agent")
    except canaries.CanarySighted as error:
        return ", ".join(f"canary:{kind}" for kind in error.kinds)
    found = EgressGate(Redactor()).classify(text)
    if exceeds(found.level, Sensitivity.NORMAL):
        return ", ".join(sorted(set(found.kinds))) or "private details"
    return ""


def _failed(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}
