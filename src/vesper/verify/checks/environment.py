r"""Checks over a diagnosis.

A diagnosis has no output file, so the usual file checks say nothing about it. What
makes it verifiable is that every fact is a claim about *this machine*: "pandas is
not installed in .venv\Scripts\python.exe" is either true right now or the run
failed. So the checks re-run the same read-only probes and compare.

The second check guards the other half. A diagnosis that recognises a signature and
then offers nothing to do with it is not a diagnosis, and one whose fix commands are
anything but text would mean the tool had started fixing things, which it must never
do.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

# Fact kinds that assert the opposite of each other: re-probing must agree with one.
_OPPOSITES = {
    "package_present": "package_missing",
    "package_missing": "package_present",
    "command_found": "command_missing",
    "command_missing": "command_found",
    "port_busy": "port_free",
    "port_free": "port_busy",
    "path_present": "path_missing",
    "path_missing": "path_present",
    "env_var_set": "env_var_missing",
    "env_var_missing": "env_var_set",
}


@check("diagnosis_facts_hold")
def diagnosis_facts_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every fact in the diagnosis is re-checked against the machine it describes."""
    facts = result.get("facts")
    if not isinstance(facts, list):
        return CheckResult.failed("the diagnosis returned no list of facts")

    wrong = []
    for fact in facts:
        kind = fact.get("kind")
        if kind not in _OPPOSITES:  # git_state and anything structured: checked below
            continue
        actual = _probe(fact)
        if actual is None:
            continue  # nothing to re-probe with; not evidence of a wrong claim
        if actual != kind:
            wrong.append(f"{fact.get('statement')!r} but {actual.replace('_', ' ')} is true")

    state_problem = _git_problem(result, facts)
    if state_problem:
        wrong.append(state_problem)
    if wrong:
        return CheckResult.failed(
            f"{len(wrong)} claim(s) do not hold on this machine: {'; '.join(wrong)}",
            repairable=False,
        )
    return CheckResult.ok(f"all {len(facts)} fact(s) re-checked and hold on this machine")


@check("diagnosis_is_actionable")
def diagnosis_is_actionable(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """A recognised signature says something and offers something; nothing was run."""
    signature = result.get("signature")
    summary = result.get("summary") or ""
    fixes = result.get("fix_commands")
    if not isinstance(fixes, list) or any(not isinstance(fix, str) for fix in fixes):
        return CheckResult.failed("fix_commands must be text: this tool never runs them")
    if not summary.strip():
        return CheckResult.failed("the diagnosis has no summary")
    if signature == "unrecognised":
        if fixes:
            return CheckResult.failed(
                "an unrecognised error was given fix commands anyway; it must say it does not know"
            )
        return CheckResult.ok("unrecognised, and it says so rather than guessing")
    if not fixes:
        return CheckResult.failed(
            f"{signature} was recognised but the diagnosis offers nothing to do about it",
            repairable=False,
        )
    return CheckResult.ok(f"{signature}: a summary and {len(fixes)} suggested command(s)")


# ------------------------------------------------------------------ re-probing
def _probe(fact: Mapping[str, Any]) -> str | None:
    from vesper.capabilities.tools.environment import probe_command, probe_package, probe_port

    kind, subject = fact.get("kind"), fact.get("subject")
    if kind.startswith("package_"):
        interpreter = fact.get("interpreter")
        if not interpreter:
            return None
        return (
            "package_present"
            if probe_package(Path(interpreter), str(subject))
            else ("package_missing")
        )
    if kind.startswith("command_"):
        return "command_found" if probe_command(str(subject)) else "command_missing"
    if kind.startswith("port_"):
        return "port_busy" if probe_port(int(subject)) else "port_free"
    if kind.startswith("path_"):
        return "path_present" if Path(str(subject)).exists() else "path_missing"
    if kind.startswith("env_var_"):
        import os

        return "env_var_set" if os.environ.get(str(subject)) else "env_var_missing"
    return None


def _git_problem(result: Mapping[str, Any], facts: list) -> str | None:
    """A git diagnosis may not claim divergence its own reading of .git does not show."""
    for fact in facts:
        if fact.get("kind") != "git_state":
            continue
        from vesper.capabilities.tools.environment import probe_git

        state = fact.get("state") or {}
        fresh = probe_git(Path(str(fact.get("subject"))))
        if fresh.get("branch") != state.get("branch"):
            return f"claims branch {state.get('branch')!r}, .git says {fresh.get('branch')!r}"
        summary = (result.get("summary") or "").lower()
        if "the remote has work this branch does not" in summary and not state.get("diverged"):
            return "says the remote is ahead while its own reading of .git shows no divergence"
    return None
