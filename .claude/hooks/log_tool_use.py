"""PostToolUse hook for the Skill tool and every MCP tool (.claude/stack.yaml, log-tool-use): one
line per use, the name and the time only, never an input or a result, appended to
data/devtools/tool-usage.jsonl (gitignored, on this machine only). `.claude/stack.py usage` reads
it back, so a skill or server nobody uses can be found and pruned. Standard library only, run
with -I -S; a failure to log never fails the tool.
"""

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
LOG = Path(os.environ.get("STACK_TOOL_LOG") or ROOT / "data" / "devtools" / "tool-usage.jsonl")


def name_of(event: dict) -> str:
    tool = str(event.get("tool_name", ""))
    if tool == "Skill":
        given = event.get("tool_input") or {}
        return str(given.get("skill") or given.get("command") or "Skill")
    return tool


def main() -> int:
    try:
        event = json.load(sys.stdin)
        row = {
            "ts": round(time.time(), 3),
            "name": name_of(event),
            "session": str(event.get("session_id", ""))[:8],
        }
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row) + "\n")
    except (ValueError, OSError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
