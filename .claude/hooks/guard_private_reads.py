"""PreToolUse hook for Bash (.claude/stack.yaml, guard-private-reads): a shell command that names
one of the owner's private paths, or stages files wholesale, is put to the owner first.

The owner's rules (CLAUDE.md): never read or print data/eval/held-out/, data/reports/, the content
of exported_data/, or the owner's own untracked files; stage explicit paths, never `git add -A`.
The file tools are held by the deny rules in .claude/settings.json; this covers the shell, where
a path can hide in any command. It asks rather than refuses: naming a path is not always reading
it, and the owner decides. Standard library only, run with -I -S (a few tens of milliseconds).
"""

import json
import re
import sys

PRIVATE = (
    r"data[\\/]+eval[\\/]+held-out",
    r"data[\\/]+reports(?:[\\/]|\b)",
    r"exported_data(?:[\\/]|\b)",
    r"capabilities_improvements\.txt",
    r"(?<![\w.-])commands\.txt",
    r"(?<![\w.-])run\.txt",
    r"cap's and their",
    r"(?<![\w.-])wakeupword(?:[\\/]|\b)",
)
# `git add -A|--all|.|*`, and `git commit` with -a (alone or in a cluster such as -am) or --all;
# never --amend, never a message's words. A command ends at ; & or |.
WHOLESALE = (
    r"\bgit\b[^;&|]*?\badd\s+(?:-A\b|--all\b|\.(?=\s|$)|\*)",
    r"\bgit\b[^;&|]*?\bcommit\b[^;&|\"']*?(?<![\w-])(?:-[A-Za-z]*a[A-Za-z]*\b|--all\b)",
)
PATTERN = re.compile("|".join(PRIVATE), re.IGNORECASE)
STAGING = re.compile("|".join(WHOLESALE))


def decision(command: str) -> str | None:
    """Why the command needs the owner's yes, or None."""
    found = PATTERN.search(command)
    if found:
        return (
            f"it names {found.group(0)!r}, one of the owner's private paths (never read or printed)"
        )
    if STAGING.search(command):
        return (
            "it stages files wholesale; stage explicit paths (the owner's untracked files never go)"
        )
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    command = str((event.get("tool_input") or {}).get("command", ""))
    why = decision(command)
    if why:
        output = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": f"guard-private-reads: {why}",
        }
        sys.stdout.write(json.dumps({"hookSpecificOutput": output}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
