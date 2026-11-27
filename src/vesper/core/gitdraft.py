"""Drafting a commit message, and a pull request's title and description (2026-11-27,
documents/github-expert.md).

The owner's own words always win: a message or a title they said is used as said. Only when they
said none does vesper draft one, **at plan time**, so the gate shows it before anything is made:

- **by a model** when one may read the change: a private repository's (or one whose privacy
  GitHub cannot tell) only by the local model (the owner's answer to question 5); a public one's
  by the ladder, whose egress gate still refuses a hosted rung anything above NORMAL. The model
  is given the files' counts and the redacted patch (capped), and the check refuses a draft that
  is not a short summary line (prompts ``commit-1``, ``pr-1``; repairable once);
- **by rule** otherwise ("Update readme.md and src/app.py"), and the gate says so.

A pull request's description lists the commits it carries (their subjects, as written) after the
model's summary, so nothing in it is unchecked by the owner: they see it at the gate.
"""

import re
from dataclasses import replace
from typing import Any

COMMIT_PROMPT = "commit-1"
PR_PROMPT = "pr-1"
PATCH_CHARS = 6_000
SUMMARY_CHARS = 72
MAX_TOKENS = 300


def rule_message(files: list[str]) -> str:
    """A plain message from the file names alone."""
    names = [f.rsplit("/", 1)[-1] for f in files]
    if not names:
        return "Update files"
    if len(names) == 1:
        return f"Update {names[0]}"
    if len(names) == 2:
        return f"Update {names[0]} and {names[1]}"
    return f"Update {names[0]}, {names[1]} and {len(names) - 2} more files"


def slug(text: str, *, prefix: str = "") -> str:
    """A branch name from words: "Fix the parser crash!" -> "fix-the-parser-crash"."""
    words = re.findall(r"[a-z0-9]+", text.lower())[:6]
    name = "-".join(words)[:40].strip("-") or "changes"
    return f"{prefix}{name}"


def _ladder(models: Any, private: bool) -> Any:
    from vesper.core.enums import Tier

    if models is None:
        return None
    rungs = list(models.ladder)
    if private:
        rungs = [p for p in rungs if getattr(p, "tier", None) is Tier.LOCAL]
    if not rungs:
        return None
    return replace(models, ladder=rungs)


def _summary_check(text: str) -> Any:
    from vesper.core.cascade import Check

    cleaned = text.strip().strip("`").strip()
    cleaned = re.sub(r"^(?:commit\s+message|message|title)\s*:\s*", "", cleaned, flags=re.I)
    first = cleaned.splitlines()[0].strip() if cleaned else ""
    if not first:
        return Check(False, "the answer was empty: write one summary line", repairable=True)
    if len(first) > SUMMARY_CHARS:
        return Check(False, f"the first line is {len(first)} characters: keep it under "
                     f"{SUMMARY_CHARS}", repairable=True)  # fmt: skip
    if first.startswith(("#", "-", "*")):
        return Check(False, "start with the summary line, not a heading or a bullet",
                     repairable=True)  # fmt: skip
    return Check(True, "a summary line", value=cleaned)


def _ask(models: Any, private: bool, system: str, user: str, calls: list[Any]) -> str | None:
    runtime = _ladder(models, private)
    if runtime is None:
        return None
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        call = runtime.complete(messages, _summary_check, max_tokens=MAX_TOKENS)
    except Exception:  # noqa: BLE001 - a model that cannot be asked: the rule's message instead
        return None
    calls.append(call)
    done = call.result
    return str(done.value) if done is not None and done.succeeded else None


def _change_text(files: list[dict[str, Any]], patch: str) -> str:
    stats = "\n".join(f"{f['path']}: +{f.get('added', 0)} -{f.get('removed', 0)}" for f in files)
    cut = patch[:PATCH_CHARS] + ("\n... (cut)" if len(patch) > PATCH_CHARS else "")
    return f"Files changed:\n{stats}\n\nThe change (a unified diff):\n{cut}"


def commit_message(files: list[dict[str, Any]], patch: str, *, models: Any, private: bool,
                   calls: list[Any]) -> tuple[str, str]:  # fmt: skip
    """A drafted message and who drafted it ("model" or "rule")."""
    system = (
        "You write git commit messages. Write one summary line in the imperative mood, under "
        f'{SUMMARY_CHARS} characters ("Fix crash when the input is empty"), then optionally a '
        "blank line and at most three short lines saying why. Describe only what the diff shows; "
        "never invent an issue number, a person or a reason. Output only the message."
    )
    drafted = _ask(models, private, system, _change_text(files, patch), calls)
    if drafted:
        return drafted.strip(), "model"
    return rule_message([f["path"] for f in files]), "rule"


def pr_text(branch: str, subjects: list[str], files: list[dict[str, Any]], patch: str, *,
            models: Any, private: bool, calls: list[Any]) -> tuple[str, str, str]:  # fmt: skip
    """A drafted title, a description, and who drafted the title ("model", "commit", "rule")."""
    listed = "\n".join(f"- {s}" for s in subjects[:20])
    commits = f"Commits:\n{listed}" if listed else ""
    system = (
        "You write GitHub pull request titles and descriptions. First line: a title under "
        f"{SUMMARY_CHARS} characters in the imperative mood. Then a blank line and a short "
        "description of what the change does and why, in at most five plain sentences or bullet "
        "lines. Describe only what the commits and the diff show; never invent an issue number, "
        "a test result, a person or a reason. Output only the title and the description."
    )
    user = f"Branch: {branch}\n{commits}\n\n" + _change_text(files, patch)
    drafted = _ask(models, private, system, user, calls)
    if drafted:
        title, _, rest = drafted.strip().partition("\n")
        body = rest.strip()
        if commits:
            body = (body + "\n\n" if body else "") + commits
        return title.strip(), body, "model"
    if len(subjects) == 1:
        return subjects[0][: SUMMARY_CHARS * 2], commits, "commit"
    title = branch.replace("-", " ").replace("_", " ").replace("/", ": ").strip().capitalize()
    return title or "Changes", commits, "rule"
