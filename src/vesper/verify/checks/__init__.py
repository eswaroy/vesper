"""The deterministic check library.

Importing this package registers every check. ``vesper.verify`` imports it, so the
registry is populated before any spec is validated against it.

**A check lands when a capability needs it**, not in anticipation. Checks that
need a library the project has not installed yet (``docx_opens``,
``page_count_matches_source``) arrive in the same commit as the capability that
lists them.
"""

from vesper.verify.checks import (
    actions,
    authoring,
    awareness,
    calendar,
    code,
    codeagent,
    corpus,
    documents,
    downloads,
    environment,
    extraction,
    files,
    gcal,
    github,
    gmail,
    kaggle,
    lookup,
    memory,
    paper,
    power,
    presentations,
    projects,
    reminders,
    research,
    schema,
    search,
    spreadsheets,
    text,
    triggers,
    web,
    wordfiles,
)

__all__ = [
    "actions",
    "authoring",
    "awareness",
    "calendar",
    "code",
    "codeagent",
    "corpus",
    "documents",
    "downloads",
    "environment",
    "extraction",
    "files",
    "gcal",
    "github",
    "gmail",
    "kaggle",
    "lookup",
    "memory",
    "paper",
    "power",
    "presentations",
    "projects",
    "reminders",
    "research",
    "schema",
    "search",
    "spreadsheets",
    "text",
    "triggers",
    "web",
    "wordfiles",
]
