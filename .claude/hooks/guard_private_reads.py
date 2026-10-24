"""PreToolUse hook for the Bash and PowerShell tools (.claude/stack.yaml, guard-private-reads): a
shell command that could read the owner's private files, or stage files wholesale, is refused
with the reason.

The owner's rules (CLAUDE.md): never read or print data/eval/held-out/, data/reports/, the content
of exported_data/, or the owner's own untracked files; stage explicit paths, never `git add -A`.
The file tools (Read, Grep, Glob, Edit) are held by the deny rules in .claude/settings.json; this
covers the shells, refusing:

- a command that names a private path, anywhere in it;
- a heredoc whose body names one, unless the heredoc only writes text: a quoted delimiter (no
  expansion) feeding `git commit/tag -F -`, `cat > file` or `tee`. A heredoc fed to python, bash
  or node is a program and is read like the command (found in review, 2026-10-24);
- staging every file: `git add`/`git stage` with -A (in any option cluster), --all, or a pathspec
  of `.`, `./`, `.\\`, `:/` or `*`; `git commit` with -a or --all (never --amend);
- a read that sweeps the folder without naming anything: a recursive grep or ripgrep over `.` or
  no path, a reader given a top-level wildcard (`cat *.txt`, `Get-Content *`), `findstr /s` over
  one, `Get-ChildItem -Recurse` with no folder piped into a reader. Name a folder (src/, tests/)
  or use the Grep tool, which the deny rules hold.

It refuses rather than asks: in auto mode an "ask" may be settled without the owner (found on
2026-10-20). It reads the command's text, so a command that builds a path at run time
(variables, string joins) is not caught: the deny rules and the owner's review remain the
boundary. Standard library only, run with -I -S.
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
PATTERN = re.compile("|".join(PRIVATE), re.IGNORECASE)
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
SEGMENT = re.compile(r"&&|\|\||[;|\n]")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1")
TEXT_SINK = re.compile(
    r"\bgit\b.*\b(?:commit|tag)\b.*(?:\s-F\s*-(?:\s|$)|--file[= ]-)|^\s*cat\b.*>|\btee\b"
)
WHOLE_TREE = {".", "./", ".\\", ":/", "*", ":/*"}
READERS = {"cat", "type", "head", "tail", "less", "more", "gc", "get-content", "select-string",
           "sls", "findstr", "grep", "egrep", "fgrep"}  # fmt: skip
TOP_GLOB = re.compile(r"(?:\.[\\/])?[^\\/\s]*[*?][^\\/\s]*")
GREP_VALUED = {"-e", "-f", "-m", "-A", "-B", "-C", "-d", "-D", "--regexp", "--file",
               "--max-count", "--after-context", "--before-context", "--context", "--include",
               "--exclude", "--exclude-dir", "--label", "--binary-files"}  # fmt: skip
RG_VALUED = {"-e", "-f", "-g", "-t", "-T", "-m", "-A", "-B", "-C", "-M", "-j", "-d", "-E", "-r",
             "--regexp", "--file", "--glob", "--iglob", "--type", "--type-not", "--type-add",
             "--max-count", "--after-context", "--before-context", "--context", "--max-columns",
             "--threads", "--max-depth", "--sort", "--sortr", "--encoding", "--replace", "--pre",
             "--pre-glob", "--path-separator", "--color", "--colors"}  # fmt: skip
PS_RECURSE = re.compile(
    r"(?i)\b(?:get-childitem|gci|dir|ls)\b(?P<args>[^|;\n]*)\|\s*"
    r"(?:select-string|sls|get-content|gc|cat|type)\b"
)


def without_written_text(command: str) -> str:
    """The command with the bodies of heredocs that only write text taken out; every other line,
    the opening line of each heredoc included, is kept and read."""
    lines = command.split("\n")
    kept: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        kept.append(line)
        i += 1
        start = HEREDOC.search(line)
        if not start:
            continue
        quoted, delimiter = start.group(1), start.group(2)
        segment = SEGMENT.split(line[: start.start()])[-1] + line[start.end() :]
        end = next((j for j in range(i, len(lines)) if lines[j].strip() == delimiter), None)
        if quoted and end is not None and TEXT_SINK.search(segment):
            kept.append(lines[end])
            i = end + 1
    return "\n".join(kept)


def segments(command: str) -> list[list[str]]:
    """Each simple command's words, quoted strings already emptied."""
    return [part.split() for part in SEGMENT.split(command) if part.strip()]


def git_subcommand(words: list[str]) -> tuple[str, list[str]] | None:
    """(subcommand, its arguments) for a git command, past git's own options."""
    if not words or words[0].lower() not in ("git", "git.exe"):
        return None
    rest = words[1:]
    while rest and rest[0].startswith("-"):
        takes_value = rest[0] in ("-c", "-C") and len(rest) > 1
        rest = rest[2:] if takes_value else rest[1:]
    return (rest[0].lower(), rest[1:]) if rest else None


def stages_everything(words: list[str]) -> bool:
    found = git_subcommand(words)
    if found is None:
        return False
    name, args = found
    if name in ("add", "stage"):
        options_end = args.index("--") if "--" in args else len(args)
        for position, arg in enumerate(args):
            if position < options_end and arg.startswith("-") and arg != "-":
                if arg == "--all" or re.fullmatch(r"-[A-Za-z]*A[A-Za-z]*", arg):
                    return True
            elif arg in WHOLE_TREE:
                return True
        return False
    if name == "commit":
        return any(a == "--all" or re.fullmatch(r"-[A-Za-z]*a[A-Za-z]*", a) for a in args)
    return False


def positionals(args: list[str], valued: set[str]) -> tuple[list[str], bool]:
    """(positional words, whether the pattern came from -e/-f) for grep-like arguments."""
    found: list[str] = []
    pattern_given = False
    skip = False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg.startswith("-") and arg != "-":
            name = arg.split("=", 1)[0]
            if name in ("-e", "-f", "--regexp", "--file"):
                pattern_given = True
            if name in valued and "=" not in arg:
                skip = True
            continue
        found.append(arg)
    return found, pattern_given


def sweeps(words: list[str]) -> bool:
    if not words:
        return False
    verb = words[0].lower().rsplit("/", 1)[-1].rsplit("\\", 1)[-1].removesuffix(".exe")
    args = words[1:]
    if verb in READERS:
        option = (lambda a: a[:1] in "-/") if verb == "findstr" else (lambda a: a[:1] == "-")
        if any(TOP_GLOB.fullmatch(a) for a in args if not option(a)):
            return True
    if verb in ("grep", "egrep", "fgrep"):
        recursive = any(a in ("--recursive", "--dereference-recursive")
                        or re.fullmatch(r"-[A-Za-z]*[rR][A-Za-z]*", a) for a in args)  # fmt: skip
        if recursive:
            found, pattern_given = positionals(args, GREP_VALUED)
            paths = found if pattern_given else found[1:]
            return not paths or any(p in WHOLE_TREE for p in paths)
    if verb in ("rg", "ripgrep"):
        found, pattern_given = positionals(args, RG_VALUED)
        paths = found if pattern_given else found[1:]
        return not paths or any(p in WHOLE_TREE for p in paths)
    if verb == "findstr" and any(a.lower() == "/s" for a in args):
        files = [a for a in args if a[:1] != "/"][1:]
        return not files or any(TOP_GLOB.fullmatch(a) for a in files)
    return False


def recurses_into_a_reader(command: str) -> bool:
    for match in PS_RECURSE.finditer(command):
        words = match.group("args").split()
        if not any(w.lower() in ("-recurse", "-r") for w in words):
            continue
        named, skip = [], False
        for word in words:
            if skip:
                skip = False
            elif word.lower() in ("-path", "-literalpath", "-filter", "-include", "-exclude",
                                  "-depth"):  # fmt: skip
                skip = word.lower() not in ("-path", "-literalpath")
            elif not word.startswith("-"):
                named.append(word)
        if not named or any(n in WHOLE_TREE for n in named):
            return True
    return False


def decision(command: str) -> str | None:
    """Why the command is refused, or None."""
    checked = without_written_text(command)
    found = PATTERN.search(checked)
    if found:
        return f"it names {found.group(0)!r}, one of the owner's private paths (never read)"
    plain = QUOTED.sub("''", checked)
    if any(stages_everything(words) for words in segments(plain)):
        return "it stages files wholesale: stage explicit paths (the owner's files never go)"
    if any(sweeps(words) for words in segments(plain)) or recurses_into_a_reader(plain):
        return ("it reads by a wildcard or a recursive search where the owner's private files "
                "are: name a folder (src/, tests/) or use the Grep tool, which the deny rules "
                "hold")  # fmt: skip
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
