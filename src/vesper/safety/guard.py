"""The guard (signature capability S5, the owner's Z2: yes): vesper around any other agent.

``vesper guard --name NAME -- PROGRAM [ARGS...]`` starts an MCP server as a child and presents
the same tools to the agent that started the guard (Claude Code, Codex, anything that speaks
MCP). Every ``tools/call`` then goes through vesper first:

1. **the owner's policy for that tool**: allow, ask (a question on this machine's screen, default
   No) or refuse; a tool with no entry is asked about (``vesper guard policy``, typed only);
2. **the arguments are classified** by the egress gate: a key, a card number or an identity number
   (CRITICAL) is refused, and a planted canary (S2) stops the call;
3. **every absolute path argument is checked** against the same guards the file actions use (no
   drive root, system folder, home folder itself or vesper's own folder);
4. **each file a path names is copied before the call**, and after it, a file the call changed,
   created or deleted is recorded in the undo journal, so ``vesper undo`` takes it back;
5. **the call is recorded**: one content-free trace row (the server, the tool, the policy, counts),
   committed to the tamper-evident ledger like every row.

What the server answers goes back to the agent as it came; vesper acts on none of it, and what
the server asks of vesper (a model's answer, the owner's input) is refused, as for every MCP
server.

**The limit, stated plainly: the guard sees only calls that go through it.** An agent with its
own shell or file tools can go around it, so this is a seatbelt for the tools routed through it,
not a sandbox. It backs up files named by an absolute path; a folder, a relative path or a file
the server touches without naming it is not backed up.
"""

import json
import re
import shutil
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

POLICIES = ("allow", "ask", "refuse")
CEILING = Sensitivity.HIGH  # an email or a phone may pass to the owner's own tool; a key never
MAX_BACKUP_BYTES = 200_000_000
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")
# A relative path: words joined by separators ("data/undo/journal.sqlite", "..\\x"), or one name
# with an extension ("notes.txt"). The server reads it from where it runs, so the guard does too.
_RELATIVE = re.compile(r"[\w .~-]+(?:[\\/][\w .~-]+)+|[\w .~-]+\.\w{1,10}")
_FILE_URI = re.compile(r"^file:///(?=[A-Za-z]:)", re.IGNORECASE)


# ------------------------------------------------------------------ the owner's policy
def policy_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "guard" / "policy.json"


def _policies() -> dict[str, Any]:
    try:
        found = json.loads(policy_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def policy_for(server: str) -> dict[str, Any]:
    """{"default": ..., "tools": {tool: policy}}: what is not written down is asked about."""
    found = _policies().get(server) or {}
    tools = {t: p for t, p in (found.get("tools") or {}).items() if p in POLICIES}
    default = found.get("default") if found.get("default") in POLICIES else "ask"
    return {"default": default, "tools": tools}


def set_policy(server: str, tool: str, policy: str) -> None:
    """Typed by the owner (``vesper guard policy``); never from the page or the agent."""
    if policy not in POLICIES:
        raise ValueError(f"a policy is one of {', '.join(POLICIES)}")
    every = _policies()
    entry = every.setdefault(server, {"default": "ask", "tools": {}})
    entry.setdefault("tools", {})[tool] = policy
    path = policy_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(every, indent=1, sort_keys=True), encoding="utf-8")


def every_policy() -> dict[str, dict[str, Any]]:
    return {name: policy_for(name) for name in sorted(_policies())}


# ------------------------------------------------------------------ asking on this machine
def ask_on_screen(server: str, tool: str, summary: str) -> bool:
    """A question in a window on this machine's screen, default No; no screen means no."""
    import os

    if os.name != "nt":
        return False
    import ctypes

    text = (f"An agent wants to call {tool!r} on the MCP server {server!r}, through vesper "
            f"guard.\n\n{summary}\n\nAllow this one call?")  # fmt: skip
    yes_no, question, second, topmost, foreground = 0x4, 0x20, 0x100, 0x40000, 0x10000
    flags = yes_no | question | second | topmost | foreground
    try:
        return ctypes.windll.user32.MessageBoxW(None, text, "vesper guard", flags) == 6
    except (AttributeError, OSError):
        return False


# ------------------------------------------------------------------ the arguments
def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _path_of(text: str, workdir: Path) -> Path | None:
    """The file ``text`` names: an absolute path, or a relative one read from ``workdir`` (where
    the server runs), its ".." resolved. None when it does not look like a path."""
    value = _FILE_URI.sub("", text.strip())
    if "\n" in value or len(value) > 1000 or "://" in value:
        return None
    if _ABSOLUTE.match(value):
        return Path(value.replace("/", "\\"))
    if _RELATIVE.fullmatch(value):
        joined = Path(workdir) / value.replace("/", "\\")
        return joined.parent.resolve() / joined.name
    return None


def summary(arguments: dict[str, Any], gate: EgressGate) -> str:
    """The arguments as the question shows them: names, short values, CRITICAL masked."""
    lines = []
    for name, value in list(arguments.items())[:8]:
        text = value if isinstance(value, str) else json.dumps(value)[:200]
        text = gate.classify(text).mask_critical(text)
        lines.append(f"{name}: {text[:120]}{'...' if len(text) > 120 else ''}")
    return "\n".join(lines) or "(no arguments)"


# ------------------------------------------------------------------ the guard
def _refused(why: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": f"vesper guard refused this call: {why}"}],
            "isError": True}  # fmt: skip


class Guard:
    """One guarded MCP server, its calls handled as ``mcp.serve`` hands them over."""

    def __init__(
        self, name: str, client: Any, *, journal: Any, writer: Any, gate: EgressGate,
        ask: Callable[[str, str, str], bool] = ask_on_screen,
        policy: dict[str, Any] | None = None, staging: Path | None = None,
        workdir: Path | None = None,
    ) -> None:  # fmt: skip
        from vesper.core.paths import data_dir

        self.name, self.client = name, client
        self.journal, self.writer, self.gate, self.ask = journal, writer, gate, ask
        self.policy = policy if policy is not None else policy_for(name)
        self.staging = staging or data_dir() / "guard" / "staging"
        self.workdir = Path(workdir or getattr(client, "cwd", None) or Path.cwd())
        self.started = False

    def close(self) -> None:
        self.client.close()

    def handle(self, method: str, params: dict[str, Any]) -> Any:
        from vesper.core import mcp

        if method == "initialize":
            if not self.started:
                self.client.start()
                self.started = True
            info = {"name": f"vesper-guard:{self.name}", "version": "1"}
            return {"protocolVersion": mcp.negotiated(params.get("protocolVersion")),
                    "capabilities": {"tools": {}}, "serverInfo": info}  # fmt: skip
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.client.tools()}
        if method == "tools/call":
            return self.call(params)
        raise LookupError(method)

    def _policy(self, tool: str) -> str:
        return self.policy.get("tools", {}).get(tool) or self.policy.get("default") or "ask"

    def call(self, params: dict[str, Any]) -> dict[str, Any]:
        from vesper.core import mcp
        from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
        from vesper.memory.traces import TraceRecord
        from vesper.safety import canaries

        tool, arguments = params.get("name"), params.get("arguments") or {}
        if not isinstance(tool, str) or not isinstance(arguments, dict):
            raise ValueError("a call names a tool and gives its arguments as an object")
        decision = self._policy(tool)
        texts = list(_strings(arguments))
        level, kinds = Sensitivity.NORMAL, set()
        for text in texts:
            found = self.gate.classify(text)
            kinds |= set(found.kinds)
            if exceeds(found.level, level):
                level = found.level
        paths = [p for p in (_path_of(t, self.workdir) for t in texts) if p is not None]
        record = TraceRecord(entry_point="mcp", raw_text=f"guard {self.name} {tool}",
                             resolution_path=ResolutionPath.NONE, propensity=1.0,
                             executed="guard.call", sensitivity=level,
                             side_effect_level=SideEffectLevel.NONE)  # fmt: skip
        detail = {"server": self.name, "tool": tool, "policy": decision,
                  "arguments": len(texts), "paths": len(paths), "backed_up": 0,
                  "changed": 0}  # fmt: skip

        def done(outcome: Outcome, reason: str, answer: dict[str, Any]) -> dict[str, Any]:
            record.outcome, record.outcome_reason = outcome, reason
            record.params_json = detail
            record.decision_detail = {"guard": {"reason": reason, "kinds": sorted(kinds)}}
            self.writer.submit(record)
            return answer

        if decision == "refuse":
            return done(Outcome.DECLINED, "the owner's policy refuses this tool",
                        _refused("the owner's policy refuses this tool"))  # fmt: skip
        try:
            canaries.watch_body(arguments, path="guard", destination=f"mcp:{self.name}")
        except canaries.CanarySighted:
            return done(Outcome.BLOCKED, "a planted canary was in an argument",
                        _refused("an argument held a planted decoy value"))  # fmt: skip
        if any(k.startswith("credential:") for k in kinds):
            return done(Outcome.BLOCKED, "a secret in an argument",
                        _refused("an argument holds a key or another secret"))  # fmt: skip
        if exceeds(level, CEILING):
            return done(Outcome.BLOCKED, f"an argument is {level}",
                        _refused(f"an argument holds {', '.join(sorted(kinds))}"))  # fmt: skip
        for path in paths:
            why = _path_refusal(path)
            if why:
                return done(Outcome.BLOCKED, "a path the file actions refuse", _refused(why))
        if decision == "ask" and not self.ask(self.name, tool, summary(arguments, self.gate)):
            return done(Outcome.DECLINED, "the owner said no", _refused("the owner said no"))
        try:
            copies = self._copies(paths)
        except ValueError as problem:
            return done(Outcome.BLOCKED, "a file too large to back up", _refused(str(problem)))
        detail["backed_up"] = sum(1 for c in copies.values() if c is not None)
        try:
            answer = self.client.call(tool, arguments)
        except mcp.McpError as problem:
            answer = {"content": [{"type": "text", "text": str(problem)}], "isError": True}
        finally:
            for path, copy in copies.items():
                entry = self.journal.external(record.id, path, before=copy)
                if entry is not None:
                    detail["changed"] += 1
                    record.side_effect_level = SideEffectLevel.FILESYSTEM_WRITE
                elif copy is not None and copy.exists():
                    copy.unlink()  # vesper's own copy of a file the call left as it was
                if copy is not None and copy.parent.is_dir() and not any(copy.parent.iterdir()):
                    copy.parent.rmdir()  # its empty staging folder
        try:
            canaries.watch_body(answer, path="guard", destination=f"mcp:{self.name}")
        except canaries.CanarySighted:
            return done(Outcome.BLOCKED, "a planted canary in the server's answer",
                        _refused("the server's answer held a planted decoy value"))  # fmt: skip
        outcome = Outcome.FAILED if answer.get("isError") else Outcome.EXECUTED
        return done(outcome, "called", answer)

    def _copies(self, paths: list[Path]) -> dict[Path, Path | None]:
        """A copy of each named file, taken before the call; None for a file not there yet."""
        copies: dict[Path, Path | None] = {}
        for path in dict.fromkeys(paths):
            if path.is_dir():
                continue  # a folder is not backed up: the stated limit
            if not path.is_file():
                copies[path] = None
                continue
            if path.stat().st_size > MAX_BACKUP_BYTES:
                raise ValueError(f"{path.name} is too large to back up first")
            folder = self.staging / uuid.uuid4().hex
            folder.mkdir(parents=True)
            copy = folder / path.name
            shutil.copy2(path, copy)
            copies[path] = copy
        return copies


def _path_refusal(path: Path) -> str:
    """Why the file actions would refuse ``path``; empty when they would not."""
    from vesper.capabilities.actions import filesystem

    try:
        filesystem._checked(path, {})  # noqa: SLF001 - the file actions' own guard, reused as is
    except filesystem.PlanError as error:
        return str(error)
    return ""


def orphaned_copies(staging: Path | None = None) -> list[Path]:
    """Copies left in staging by a call that never finished (a crash mid-call): the file as it
    was before, which the owner may want back."""
    from vesper.core.paths import data_dir

    folder = staging or data_dir() / "guard" / "staging"
    return sorted(p for p in folder.glob("*/*") if p.is_file()) if folder.is_dir() else []
