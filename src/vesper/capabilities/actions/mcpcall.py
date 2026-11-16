"""``mcp.call``: one call to a tool of an MCP server the owner registered (2026-10-17, feature 6
of the engineer features; documents/engineer-features.md section 6).

"call the search tool on my notion mcp server: product roadmap". **Always asked, every time**:
what a tool does is its server's, outside vesper, and vesper cannot take it back
(IRREVERSIBLE + ALWAYS_CONFIRM: never ``--yes``, a trigger or a spoken yes). The plan starts
nothing: it reads the server's tools as listed when the owner added it (``core/mcp.servers``),
fits the words to the tool's one text parameter (a tool with several is called from the terminal
with its arguments written out: ``vesper mcp call SERVER TOOL --args JSON``), and passes every
argument through the egress gate at NORMAL (the server is a program that may send them on). The
gate shows the server, the tool and the exact arguments. Apply starts the server, calls the tool
once, and stops it; the answer is shown, never sent to a model.
"""

import json
from dataclasses import dataclass, field
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError

ANSWER_CHARS = 20_000


@dataclass(frozen=True, slots=True)
class McpChange:
    """What the gate shows for a call."""

    operation: str
    text: str
    service: str = "an MCP server"
    effect: str = ("what the tool does is the server's, outside vesper; vesper cannot take it "
                   "back")  # fmt: skip
    undo: str = "nothing vesper can undo: the tool's server owns what it did"

    def describe(self) -> str:
        return self.text

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": self.service}


@dataclass(slots=True)
class CallPlan:
    server: str
    tool: str
    arguments: dict[str, Any]
    command: str
    args: list[str]
    changes: list[McpChange] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: which server and tool, and the arguments' names (never values)."""
        return {"mcp": {"server": self.server, "tool": self.tool,
                        "arguments": sorted(self.arguments)}}  # fmt: skip


def _text_parameter(schema: dict[str, Any]) -> str | None:
    """The one parameter words can fill: the only required string, else the only string."""
    properties = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    strings = [
        n for n, p in properties.items() if isinstance(p, dict) and p.get("type") == "string"
    ]
    required = [n for n in schema.get("required") or [] if n in properties]
    if required:
        return required[0] if len(required) == 1 and required[0] in strings else None
    return strings[0] if len(strings) == 1 else None


def _check(arguments: dict[str, Any], server: str) -> None:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    gate = EgressGate(Redactor())
    strings: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            strings.append(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                strings.append(str(key))
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(arguments)
    from vesper.safety import canaries

    try:  # S2: a planted canary in what the server would be given
        canaries.watch("\n".join(strings), path="mcp.call",
                       destination=f"the {server} MCP server")  # fmt: skip
    except canaries.CanarySighted as error:
        raise PlanError(str(error)) from None
    found = gate.classify("\n".join(strings))
    if exceeds(found.level, Sensitivity.NORMAL):
        kinds = ", ".join(sorted(set(found.kinds))) or "private details"
        raise PlanError(f"the arguments hold {kinds}, so vesper does not send them to the "
                        f"{server} MCP server")  # fmt: skip


def plan_call(server: str = "", tool: str = "", text: str = "", arguments: str = "",
              asked: str = "") -> CallPlan:  # fmt: skip
    from vesper.core import mcp

    registered = mcp.servers()
    record = registered.get(server)
    if record is None:
        known = ", ".join(sorted(registered)) or "none yet: vesper mcp add NAME PROGRAM"
        raise PlanError(f"no MCP server named {server!r} is registered (registered: {known})")
    listed = {t.get("name"): t for t in record.get("tools") or [] if isinstance(t, dict)}
    found = listed.get(tool)
    if found is None:
        names = ", ".join(sorted(n for n in listed if n)) or "none"
        raise PlanError(f"the {server} server listed no tool {tool!r} (its tools: {names}; "
                        f"`vesper mcp tools {server} --refresh` lists them again)")  # fmt: skip
    if arguments:
        try:
            values = json.loads(arguments)
        except ValueError:
            raise PlanError("the arguments are not JSON") from None
        if not isinstance(values, dict):
            raise PlanError("the arguments must be a JSON object")
    else:
        parameter = _text_parameter(found.get("inputSchema") or {})
        if parameter is None:
            command = f"vesper mcp call {server} {tool} --args '{{...}}'"
            raise PlanError(f"{tool} takes several arguments: call it from the terminal with them "
                            f"written out: {command}")  # fmt: skip
        if not text.strip():
            raise PlanError(f'say what to send {tool}: "... {server} mcp server: <the words>"')
        values = {parameter: text.strip()}
    _check(values, server)
    shown = json.dumps(values, ensure_ascii=False)
    plan = CallPlan(server, tool, values, str(record.get("command") or ""),
                    [str(a) for a in record.get("args") or []])  # fmt: skip
    plan.changes = [McpChange("call", f"call the {server} MCP server's {tool} tool with "
                                      f"{shown[:400]}")]  # fmt: skip
    return plan


class CallAction:
    """``mcp.call``: calling it plans; ``apply`` starts the server and calls the tool once."""

    def __call__(self, **params: Any) -> CallPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> CallPlan:
        return plan_call(**params)

    def apply(self, plan: CallPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.core import mcp

        change = plan.changes[0].as_dict() if plan.changes else {"operation": "call"}
        try:
            with mcp.StdioClient(plan.command, plan.args) as client:
                answer = client.call(plan.tool, plan.arguments)
        except mcp.McpError as error:
            return {"planned": 1, "worked": [], "skipped": [{**change, "reason": str(error)}],
                    "answer": "", "said": f"The {plan.server} server: {error}."}  # fmt: skip
        text = mcp.text_of(answer, ANSWER_CHARS)
        if answer.get("isError"):
            reason = text[:300] or "the tool said it failed"
            return {"planned": 1, "worked": [], "skipped": [{**change, "reason": reason}],
                    "answer": text, "said": f"The {plan.tool} tool failed: {reason}"}  # fmt: skip
        return {"planned": 1, "worked": [{**change, "server": plan.server, "tool": plan.tool}],
                "skipped": [], "answer": text or "(the tool answered nothing)",
                "said": (text[:300] or f"The {plan.tool} tool answered nothing.")}  # fmt: skip


def mcp_egress(server: str = "", tool: str = "", **_: object) -> list[tuple[str, str]]:
    return [(f"the arguments, to the {server or 'named'} MCP server's {tool or 'named'} tool (a "
             "program on this machine, which may send them on)", "127.0.0.1")]  # fmt: skip


call = CallAction()
