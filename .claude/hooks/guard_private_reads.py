"""PreToolUse hook for Bash (.claude/stack.yaml, guard-private-reads): a shell command that names
one of the owner's private paths, or stages files wholesale, is refused with the reason.

The owner's rules (CLAUDE.md): never read or print data/eval/held-out/, data/reports/, the content
of exported_data/, or the owner's own untracked files; stage explicit paths, never `git add -A`.
The file tools are held by the deny rules in .claude/settings.json; this covers the shell, where
a path can hide in any command. It refuses rather than asks: in auto mode an "ask" may be settled
without the owner (found on 2026-10-20: a command it asked about ran), and a refusal with its
reason is one Claude can work around honestly (the Grep tool for a search, explicit paths for
git). A heredoc's body is text being written, never a command, so it is not read; quoted words
are not a staging command either. Standard library only, run with -I -S.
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
# never --amend. A command ends at ; & or |.
WHOLESALE = (
    r"\bgit\b[^;&|]*?\badd\s+(?:-A\b|--all\b|\.(?=\s|$)|\*)",
    r"\bgit\b[^;&|]*?\bcommit\b[^;&|]*?(?<![\w-])(?:-[A-Za-z]*a[A-Za-z]*\b|--all\b)",
)
PATTERN = re.compile("|".join(PRIVATE), re.IGNORECASE)
STAGING = re.compile("|".join(WHOLESALE))
# <<EOF, <<'EOF', <<"EOF", <<-EOF ... the terminator alone on its line.
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?^\s*\2\s*$", re.DOTALL | re.MULTILINE)
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")


def decision(command: str) -> str | None:
    """Why the command is refused, or None."""
    command = HEREDOC.sub("<<heredoc", command)
    found = PATTERN.search(command)
    if found:
        return f"it names {found.group(0)!r}, one of the owner's private paths (never read)"
    if STAGING.search(QUOTED.sub("''", command)):
        return "it stages files wholesale: stage explicit paths (the owner's files never go)"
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
            "permissionDecision": "deny",
            "permissionDecisionReason": f"guard-private-reads: {why}",
        }
        sys.stdout.write(json.dumps({"hookSpecificOutput": output}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
