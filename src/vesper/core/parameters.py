"""Filling a capability's parameters from a typed request, deterministically.

"convert report.pdf to word" has to become ``{"source_path": "C:/…/report.pdf",
"target_format": "docx"}`` before anything can run. Phase 3 gets a schema-constrained
model for this; Phase 1 does not need one, because the parameters the starter tools
take are paths, formats, and the request itself.

Three rules keep it honest:

- **Ask rather than guess.** Every value not found is *reported*, never invented. A
  wrong path is a wrong file read or written, and the asymmetry is total.
- **A named path must exist.** A request mentioning ``report.pdf`` when no such file
  is in the working directory is a missing parameter, not a guess at what was meant.
- **Ambiguity is a miss.** Two plausible target formats in one request means the
  request is asked about, not resolved by preferring the first.

Where a value comes from is declared in the spec (``source:``) or inferred from the
property's ``format`` and ``enum``. The extractor never contains a capability id.
"""

import contextlib
import contextvars
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Everyday words for file formats. Keys are what people type, values what specs use.
FORMAT_WORDS: dict[str, str] = {
    "word": "docx",
    "word document": "docx",
    "docx": "docx",
    "doc": "doc",
    "pdf": "pdf",
    "excel": "xlsx",
    "spreadsheet": "xlsx",
    "xlsx": "xlsx",
    "csv": "csv",
    "powerpoint": "pptx",
    "slides": "pptx",
    "pptx": "pptx",
    "markdown": "md",
    "md": "md",
    "text": "txt",
    "plain text": "txt",
    "txt": "txt",
    "html": "html",
    "web page": "html",
    "odt": "odt",
    "ods": "ods",
    "odp": "odp",
    "rtf": "rtf",
    "open document": "odt",
}
# "convert X to word": what follows these is the destination, and wins over any other
# format word in the sentence (which is usually the source file's own extension).
DESTINATION_WORDS = ("into", "to", "as", "in")
# "convert this to word or pdf" offers two destinations and must be asked about, so a
# conjunction after a destination keeps counting as one.
CONJUNCTIONS = ("or", "and", "or,", "and,", ",")
# Every ambiguity is reported with this prefix, and a default never papers over one: a
# default applies when the request says nothing, not when it says two things.
AMBIGUOUS = "the request names more than one"
# "open this document in word" refers to a file without naming it. A capability that needs
# one must ask, never start something blank: unlike a value the request says nothing about,
# this is a value the request points at, so a default does not stand in for it.
UNSPECIFIED = "the request refers to a file or folder without saying which"
_PATH_LIKE = re.compile(r"""["']([^"']+)["']|(\S*[/\\]\S+|\S+\.[A-Za-z0-9]{1,6})""")
_TRAILING = ".,;:!?)]}"


@dataclass(frozen=True, slots=True)
class Extraction:
    """What could be filled in, and what could not."""

    params: dict[str, Any] = field(default_factory=dict)
    missing: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()  # one sentence per missing value, for the person
    notes: tuple[str, ...] = ()  # how each value was found, for the trace

    @property
    def complete(self) -> bool:
        return not self.missing


# "can you", "please", "hey vesper," opening a request: courtesy, never a value. The rule
# sources read the command after it, so "can you remember that ..." is "remember that ...".
# Measured 2026-10-10 over every spec's own examples: with "can you" in front, 31 of 337 failed
# (memory.remember, ui.type_text, app.forget/allow among them), against 14 as written.
# 2026-10-10 (mail.compose): a reply to what vesper just showed opens with an acknowledgement
# ("yes send it now", "great, make it shorter"). A word that is also a verb or an adjective
# ("perfect the essay", "great ideas for ...") counts only with a comma or a stop after it.
_COURTESY = re.compile(
    r"^\s*(?:(?:(?:hey|hi|ok(?:ay)?|yes|yeah|yep|alright|all\s+right)[,!.]?|(?:great|perfect"
    r"|cool|sure|thanks|thank\s+you|nice|good)[,!.])\s+(?:(?:now|then|and)\s+)?)?"
    r"(?:vesper[,!.]?\s+)?(?:please[,]?\s+)?"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?(?:vesper[,!.]?\s+)?(?:please[,]?\s+)?",
    re.IGNORECASE,
)


# "open chrome and search for X" is "search for X in chrome" (2026-10-24, the task runner):
# opening the browser is not a step of its own (it opens anyway when vesper opens a page), so
# it moves to the end, where every browser reader takes it, or goes when no browser is named.
_OPEN_BROWSER = re.compile(
    r"^\s*(?:open(?:\s+up)?|launch|start|fire\s+up)\s+(?:the\s+|my\s+)?(?:web\s+)?"
    r"(?P<browser>browser|(?:google\s+)?chrome|(?:microsoft\s+)?edge|comet|brave|firefox|opera)"
    r"\s*(?:,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+(?:then\s+)?|\s+then\s+)"
    r"(?=(?:go|open|search|look|find|visit|click|type|play|watch|show|take|navigate|check)\b)",
    re.IGNORECASE,
)


def courteous(text: str) -> str:
    """``text`` without the courtesy that opens it; ``text`` itself when nothing else is left.
    A browser opened first is said at the end instead ("open chrome and X" is "X in chrome")."""
    stripped = _COURTESY.sub("", text, count=1)
    words = stripped if stripped.strip(" ?.!") else text
    found = _OPEN_BROWSER.match(words)
    if found is None:
        return words
    rest = words[found.end() :].rstrip(" .!?")
    name = found["browser"].lower().split()[-1]  # "google chrome" -> "chrome"
    return rest if name == "browser" else f"{rest} in {name}"


def extract(
    spec, text: str, *, cwd: Path | None = None, context: Mapping[str, Any] | None = None
) -> Extraction:
    """Fill ``spec``'s parameters from ``text``. Never raises; reports instead.

    ``context`` holds what the session knows that the words point at without naming: today
    only ``draft_in_focus``, the draft the request just before was about (core/session.py)."""
    text = courteous(text)
    focus = (context or {}).get("draft_in_focus")
    cwd = cwd or Path.cwd()
    schema = spec.input_schema
    properties: dict[str, Any] = dict(schema.get("properties", {}))
    required = set(schema.get("required", []))

    # A git or GitHub request's own words (a commit message, a title, a comment) are never a
    # path, quoted or not (2026-11-27: "commit my changes as 'fix it'" asked which file it was).
    scrubbed = text
    if any((p.get("source") == "github_in_request") for p in properties.values()):
        from vesper.core.gitwords import without_said

        scrubbed = without_said(text)
    if (properties.get("repo") or {}).get("source") in ("repo_id_in_request", "github_in_request"):
        # ... nor is the repository the words name as owner/name ("on pallets/flask"): it is the
        # repo parameter's, never a folder (2026-11-27: every such GitHub request had stopped
        # with "pallets/flask is not in <the working folder>")
        for repo in _repo_ids(scrubbed):
            scrubbed = re.sub(rf"(?<![\w./\\:-]){re.escape(repo)}(?![\w/\\])", " ", scrubbed)
    paths = _paths_in(scrubbed, cwd)
    formats = _formats_in(text, paths.consumed)

    params: dict[str, Any] = {}
    missing: list[str] = []
    problems: list[str] = []
    notes: list[str] = []

    for name, prop in properties.items():
        source = prop.get("source") or _infer_source(prop)
        value, note, problem = _value_for(
            name, prop, source, text, cwd, paths, formats, focus=focus
        )
        if value is not None:
            params[name] = value
            notes.append(note)
            continue
        pointed_at = problem.startswith((AMBIGUOUS, UNSPECIFIED))
        if "default" in prop and name not in required and not pointed_at:
            continue  # the spec already says what to do without it
        if name in required or pointed_at:
            missing.append(name)
            problems.append(problem or f"{name} was not in the request")

    return Extraction(
        params=params,
        missing=tuple(missing),
        problems=tuple(problems),
        notes=tuple(notes),
    )


# ------------------------------------------------------------------ one reading
# G2 (2026-11-28): the resolver asks the same grammar about the same words once per capability
# that needs it (the GitHub grammar about 46 times a request). Within one resolution a grammar's
# reading of the words is kept and reused; outside one, nothing is kept, because some readers
# look at the disk (whether a named path exists) and a later request must read afresh.
_READINGS: contextvars.ContextVar[dict | None] = contextvars.ContextVar("readings", default=None)


def _once(source: str, text: str, read: Any) -> Any:
    memo = _READINGS.get()
    if memo is None:
        return read()
    key = (source, text)
    if key not in memo:
        memo[key] = read()
    return memo[key]


@contextlib.contextmanager
def one_reading() -> Any:
    """For the length of one resolution: each grammar reads the same words once."""
    token = _READINGS.set({})
    try:
        yield
    finally:
        _READINGS.reset(token)


# ------------------------------------------------------------------ one property
_FILE_NAME_TOKEN = re.compile(r"[^\s\"'`]+\.[A-Za-z0-9]{1,5}\b")


def named_in_request(
    spec: Any, name: str, text: str, context: Mapping[str, Any] | None = None
) -> bool:
    """Does ``text`` itself name a value for ``name``? For ``intent.needs``: words only, plus
    the session's ``draft_in_focus`` (``extract``'s context) for "it" after a draft."""
    text = _once("courteous", text, lambda: courteous(text))  # pure: the words alone
    focus = (context or {}).get("draft_in_focus")
    prop = spec.input_schema.get("properties", {}).get(name, {})
    source = prop.get("source") or _infer_source(prop)
    if source == "experiment_in_request":
        from vesper.core.experimentwords import parse

        found = _once(source, text, lambda: parse(text))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "communication_in_request":
        from vesper.core.communicationwords import parse

        found = _once(source, text, lambda: parse(text))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "file_to_phone_in_request":  # telegram.send_file: one file, to the owner
        from vesper.core.sendwords import asked as to_phone

        return _once(source, text, lambda: to_phone(text)) is not None
    if source == "brief_in_request":  # W10: a research brief asked for, by rule
        from vesper.core.briefwords import asked as brief

        return brief(text) is not None
    if source == "humanize_in_request":  # P8: a humanizer request, one capability each
        from vesper.core.humanizewords import parse as humanize

        found = _once(source, text, lambda: humanize(courteous(text)))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "build_in_request":  # P10: a build request, one capability each
        from vesper.core.buildwords import parse as building

        found = _once(source, text, lambda: building(courteous(text)))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "knowledge_in_request":  # P2: a library request, one capability each
        from vesper.core.knowledgewords import parse as knowledge

        found = _once(source, text, lambda: knowledge(courteous(text)))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "github_in_request":  # git and GitHub: one capability each (core/gitwords)
        from vesper.core.gitwords import parse as github

        found = _once(source, text, lambda: github(text))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "learning_in_request":  # W16: a learning request, one capability each
        from vesper.core.learnwords import parse as learning

        found = _once(source, text, lambda: learning(text))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "figures_in_request":  # W09: a calculation, or a file's figures, by rule
        from vesper.core.docwords import parse as figures

        found = _once(source, text, lambda: figures(text))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "commitment_in_request":  # W07: the commitment forms, one capability each
        from vesper.core.commitmentwords import parse as commitment

        found = _once(source, text, lambda: commitment(text))
        return found is not None and found[0] == spec.id and name in found[1]
    if source == "repo_id_in_request":
        return bool(_repo_ids(text))
    if source == "url_in_request":
        return bool(_urls_in(text))
    if source == "paper_in_request":  # notes.compose: an arXiv id or a paper's address
        return bool(_papers_in(text))
    if source == "format_in_request":  # doc.compose: the file format the result must be in
        # A file the request names is its source, not the format asked for: "report.docx"
        # does not ask for a Word document. Words only: no disk, within the resolver's budget.
        names = set(_FILE_NAME_TOKEN.findall(text))
        allowed = {str(choice) for choice in prop.get("enum", [])}
        return any(not allowed or value in allowed for value in _formats_in(text, names).values)
    if source == "ui_target_in_request":  # ui.click: a pressing verb and something after it
        return _UI_VERB.match(_app_split(text)[0]) is not None and not _on_a_web_page(text)
    if source == "typed_text_in_request":  # ui.type_text: a typing verb and the words
        return _TYPE_VERB.match(_app_split(text)[0]) is not None and not _on_a_web_page(text)
    if source == "office_app_in_request":  # office.new_document: an Office app named (two ask)
        return any(pattern.search(text) for pattern, _ in _OFFICE_WORDS)
    if source == "app_name_in_request":  # app.open: a named, installed application
        return bool(_app_name_keys(text))
    if source == "app_object_in_request":  # app.forget, app.allow: the command's whole object
        return _app_object_key(text) is not None
    if source == "fact_in_request":  # memory.remember: "remember that" and something after it
        return FACT.match(text) is not None
    if source == "total_column_in_request":  # xlsx.add_total: a total of a column asked for
        from vesper.core.totalwords import asked

        return asked(text) is not None
    if source == "reminder_in_request":  # reminders.create: "remind me to ...", "add a task: ..."
        from vesper.memory.reminders import asked

        return asked(text) is not None
    if source == "mode_in_request":  # mode.switch (2026-11-22): a mode that exists, by rule
        from vesper.core.modes import switch_asked

        return switch_asked(text) is not None
    if source == "reminder_ref_in_request":  # reminders.complete/.cancel: which reminder
        from vesper.memory.reminders import reference

        return reference(text) is not None
    if source == "trigger_in_request":  # triggers.*: the words say "trigger" and name one or two
        return bool(_trigger_candidates(text))
    if source in _ASKED_READERS:  # the views (models, briefing, wish list, triggers): asked for
        return _ASKED_READERS[source](text) is not None
    if source == "site_in_request":  # browser.open_url: an address or a named site to open
        from vesper.core import browserwords, sites

        if _a_browser_task(text):  # opening the site is only the first of several steps
            return False
        try:
            return browserwords.site(text) is not None
        except sites.Ambiguous:
            return True  # a site is asked for; which one is the question (_browser_value)
    if source in SYSTEM_SOURCES:  # settings.open, app.search, system.control (2026-10-24)
        return _system_value(source, "", text)[0] is not None
    if source == "page_step_in_request":  # browser.act: a step said to be on a web page
        from vesper.core import pagewords

        return pagewords.page_step(text) is not None
    if source == "browser_task_in_request":  # browser.task: several steps in the browser
        from vesper.core import webtaskwords

        return webtaskwords.browser_task(text) is not None
    if source == "routine_in_request":  # routine.run: a routine by its name
        from vesper.core import routinewords

        return routinewords.routine_named(text) is not None
    if source == "result_query_in_request":  # browser.open_result: the first result for words
        from vesper.core import browserwords

        return browserwords.first_result(text) is not None
    if source == "coding_task_in_request":  # code.delegate: work for a named coding agent
        from vesper.core import agentwords

        return agentwords.task(text) is not None
    if source in RESEARCH_VALUES:  # research.follow/.unfollow: papers, research or releases
        return _research_value(source, text) is not None
    if source in MCP_VALUES:  # mcp.call: a registered server's tool, named with "mcp"
        return MCP_VALUES[source](text) is not None
    if source in PROJECT_VALUES:  # project.switch/.log_decision: a project or a decision named
        return _project_value(source, text) is not None
    if source in DATA_VALUES:  # data.convert, hf.dataset_info: a format, a dataset named
        return _data_value(source, text) is not None
    if source == "browser_query_in_request":  # browser.search: a search in the browser
        from vesper.core import browserwords

        return browserwords.search(text) is not None and not _a_browser_task(text)
    if source == "web_query_in_request":  # web.search: only words that ask to search the web
        return web_query(text) is not None
    if source == "reference_in_request":  # reference.lookup: a trusted source asked by name
        from vesper.core.referencewords import asked

        return asked(text) is not None
    if source in CALENDAR_NEEDS:  # gcal.*: only words that ask for a calendar change
        from vesper.core import eventwords

        if source == "event_title_in_request":
            found = eventwords.new_event(text)
            return found is not None and bool(found.title)
        if source == "event_to_move_in_request":
            return eventwords.move_asked(text) is not None
        return eventwords.cancel_ref(text) is not None
    if source in MAIL_NEEDS:  # gmail.*: only words that ask to search, read, draft or send
        return _mail_named(source, text, focus)
    if source == "draft_ref_in_request":  # mail.show_draft/.revise: which kept draft
        from vesper.core import mailwords

        return mailwords.draft_ref(text, focus) is not None
    return True  # not a words-only source: never used to hide a capability


def _value_for(
    name: str, prop: dict, source: str | None, text: str, cwd: Path, paths, formats,
    *, focus: int | None = None,
) -> tuple[Any, str, str]:  # fmt: skip
    if source == "request_text":
        return text, f"{name}: the request itself", ""

    if source == "experiment_in_request":
        from vesper.core.experimentwords import parse

        found = parse(text)
        value = found[1].get(name) if found else None
        return value, (f"{name}: explicitly selected" if value is not None else ""), ""

    if source == "communication_in_request":
        from vesper.core.communicationwords import parse

        found = parse(text)
        value = found[1].get(name) if found else None
        return value, (f"{name}: explicitly selected" if value is not None else ""), ""

    if source == "brief_in_request":  # W10: read by core/briefwords' rules
        from vesper.core.briefwords import asked as brief

        found = brief(courteous(text))
        value = found.params().get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "", 0, False) else ""), ""

    if source == "humanize_in_request":  # P8: read by core/humanizewords' rules
        from vesper.core.humanizewords import parse as humanize

        found = humanize(courteous(text))
        value = found[1].get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "") else ""), ""

    if source == "build_in_request":  # P10: read by core/buildwords' rules
        from vesper.core.buildwords import parse as building

        found = building(courteous(text))
        value = found[1].get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "") else ""), ""

    if source == "knowledge_in_request":  # P2: read by core/knowledgewords' rules
        from vesper.core.knowledgewords import parse as knowledge

        found = knowledge(courteous(text))
        value = found[1].get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "") else ""), ""

    if source == "github_in_request":  # git and GitHub: read by core/gitwords' rules
        from vesper.core.gitwords import parse as github

        found = github(text)
        value = found[1].get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "", [], 0, False) else ""), ""

    if source == "learning_in_request":  # W16: read by core/learnwords' rules
        from vesper.core.learnwords import parse as learning

        # code after "answer:" keeps its lines: courteous() would join them
        found = learning(courteous(text) if "\n" not in text else text.strip())
        value = found[1].get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "", [], 0, False) else ""), ""

    if source == "figures_in_request":  # W09: read by core/docwords' rules
        from vesper.core.docwords import parse as figures

        found = figures(courteous(text))
        value = found[1].get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "", [], 0, False) else ""), ""

    if source == "commitment_in_request":  # W07: read by core/commitmentwords' rules
        from vesper.core.commitmentwords import parse as commitment

        found = commitment(courteous(text))
        value = found[1].get(name) if found else None
        return value, (f"{name}: {value!r}" if value not in (None, "", [], 0, False) else ""), ""

    if source == "working_directory":
        return str(cwd), f"{name}: the current directory ({cwd})", ""

    if source == "path_in_request":
        wants_dir = prop.get("format") == "dir-path"
        candidate = paths.take(directory=wants_dir)
        if candidate is None:
            if paths.rejected:
                rejected = paths.rejected[0]
                return None, "", f"{rejected} is not in {cwd}"
            kind = "folder" if wants_dir else "file"
            return None, "", f"the request names no {kind} for {name}"
        return str(candidate), f"{name}: {candidate}", ""

    if source == "folder_in_request":
        # A folder written out wins; otherwise a known folder named in words ("my
        # downloads"), located by Windows itself, never assumed to be ~/Downloads.
        candidate = paths.take(directory=True)
        if candidate is not None:
            return str(candidate), f"{name}: {candidate}", ""
        from vesper.capabilities.actions import known_folders

        named = known_folders.named_in(text)
        if len(named) > 1:
            return None, "", f"{AMBIGUOUS} folder ({', '.join(named)})"
        if named:
            located = known_folders.location(named[0])
            if located is None:
                return None, "", f"Windows does not say where your {named[0]} folder is"
            return str(located), f"{name}: your {named[0]} folder ({located})", ""
        if paths.rejected:
            return None, "", f"{paths.rejected[0]} is not a folder in {cwd}"
        return None, "", f"the request names no folder for {name}"

    if source == "existing_path_in_request":
        return _existing_path(name, prop, text, paths, cwd)
    if source == "file_to_phone_in_request":
        return _file_to_phone(name, text, cwd)

    if source == "appended_text_in_request":
        return _appended_text(name, text)

    if source == "replace_find_in_request":
        return _replace_part(name, text, 0)

    if source == "replace_with_in_request":
        return _replace_part(name, text, 1)

    if source == "cell_in_request":
        return _cell_reference(name, text, paths)

    if source == "range_in_request":
        return _cell_range(name, text, paths)

    if source == "sheet_in_request":
        return _sheet_name(name, text)

    if source == "total_column_in_request":  # "" when no column is named: the step then
        from vesper.core.totalwords import asked  # needs the sheet's only column of numbers

        found = asked(text)
        if found is None or not found.column:
            return None, "", ""  # the spec's default
        return found.column, f"{name}: {found.column!r}", ""

    if source == "value_in_request":
        return _cell_value(name, text)

    if source == "new_path_in_request":
        return _new_path(prop, text, paths, cwd)

    if source == "content_in_request":
        return _content(name, text)

    if source == "fact_in_request":
        return _fact(name, text)

    if source == "reminder_in_request":
        return _reminder(name, text)

    if source == "due_in_request":
        return _due(name, text)

    if source == "place_in_request":
        return _place(name, text)

    if source == "mode_in_request":  # mode.switch: the mode's name, or "off"
        from vesper.core.modes import switch_asked

        found = switch_asked(text)
        if found is None:
            return None, "", f'say which mode: "switch to work mode" ({name})'
        return found, f"{name}: {found}", ""

    if source == "reminder_ref_in_request":
        return _reminder_ref(name, text)

    if source == "trigger_in_request":
        found = _trigger_candidates(text)
        if len(found) == 1:
            return found[0], f"{name}: {found[0]!r}", ""
        if found:
            return None, "", f"say which trigger: {' or '.join(found)} ({name})"
        return None, "", (f'say which trigger ("the downloads trigger"); "what triggers do I '
                          f'have" lists them ({name})')  # fmt: skip

    if source in _ASKED_READERS:
        found = _ASKED_READERS[source](text)
        return found, (f"{name}: {found!r}" if found else ""), ""

    if source in SYSTEM_SOURCES:
        return _system_value(source, name, text)
    if source in PAGE_SOURCES:
        return _page_value(source, name, text)
    if source == "browser_task_in_request":
        from vesper.core import webtaskwords

        task = webtaskwords.browser_task(text)
        if task is None:
            return None, "", f"the request names no task of several steps in the browser ({name})"
        return task, f"{name}: {task!r}", ""
    if source == "routine_in_request":
        from vesper.core import routinewords

        routine = routinewords.routine_named(text)
        if routine is None:
            return None, "", f'say the routine: "run my <name> routine" ({name})'
        return routine, f"{name}: {routine!r}", ""
    if source in BROWSER_SOURCES:
        return _browser_value(source, name, text)

    if source == "coding_task_in_request":
        from vesper.core import agentwords

        found = agentwords.task(text)
        if found is None:
            return None, "", f"the request names no coding agent and no work for it ({name})"
        return found, f"{name}: {found!r}", ""

    if source in RESEARCH_VALUES:
        found = _research_value(source, text)
        if found is None:
            if source == "newest_in_request":  # most relevant first, as before 1.2.0
                return None, "", ""
            return None, "", RESEARCH_VALUES[source].format(name=name)
        return found, f"{name}: {found!r}", ""

    if source in GITHUB_VALUES:  # optional: nothing said is every branch, the latest release
        found = GITHUB_VALUES[source](text)
        return (found, f"{name}: {found!r}", "") if found else (None, "", "")

    if source in MCP_VALUES:  # mcp.call: the server, the tool and the words, said together
        found = MCP_VALUES[source](text)
        if found is None:
            if source == "mcp_text_in_request":
                return None, "", ""
            return None, "", f"the request names no MCP server's tool ({name})"
        return found, f"{name}: {found!r}", ""

    if source == "search_folder_in_request":  # fs.search 1.1.0: also "in my project"
        found = _value_for(name, prop, "folder_in_request", text, cwd, paths, formats, focus=focus)
        scope = None if found[0] is not None or found[2].startswith(AMBIGUOUS) else (
            _search_scope(text))  # fmt: skip
        return found if scope is None else _project_folder(name, scope)

    if source in DATA_VALUES:  # the toolbox: a format, a dataset, a model's size, a card ...
        found = _data_value(source, text)
        if found is None:
            unsaid = DATA_VALUES[source][1]
            return None, "", unsaid.format(name=name) if unsaid else ""
        return found, f"{name}: {found!r}", ""

    if source == "google_tasks_named_in_request":  # reminders.create 1.5.0: Google Tasks named
        from vesper.core import taskwords

        named = taskwords.names_google_tasks(text)
        return (True, f"{name}: True", "") if named else (None, "", "")

    if source == "triage_items_in_request":  # reminders.from_mail: the numbers said, else all
        from vesper.core import triagewords

        numbered = triagewords.items(text)
        return (numbered, f"{name}: {numbered!r}", "") if numbered else (None, "", "")

    if source in SLOT_VALUES:  # gcal.free_slots/.block_focus: the days, hours and length said
        found, problem = _slot_value(source, text)
        if problem:  # "next friday", "at 3": two readings, so a question, never today instead
            return None, "", f"{AMBIGUOUS} way to read the time ({name}): {problem}"
        return (found, f"{name}: {found!r}", "") if found is not None else (None, "", "")

    if source == "eval_name_in_request":  # evals.results: optional, else the latest run's
        from vesper.core import evalwords

        named = evalwords.eval_name(text)
        return (named, f"{name}: {named!r}", "") if named else (None, "", "")

    if source in PROJECT_VALUES:  # project.*: a project, a decision, a topic, as the words say
        found = _project_value(source, text)
        if found is None:
            unsaid = PROJECT_VALUES[source]
            return None, "", unsaid.format(name=name) if unsaid else ""
        return found, f"{name}: {found!r}", ""

    if source == "accelerator_in_request":
        from vesper.core import kagglewords

        found = kagglewords.accelerator(text)
        return found, f"{name}: {found}", ""

    if source == "kaggle_run_name_in_request":
        from vesper.core import kagglewords

        found = kagglewords.run_name(text)
        return found, (f"{name}: {found!r}" if found else ""), ""

    if source == "post_in_request":
        return _post_text(name, text)

    if source == "ui_target_in_request":
        return _ui_target(name, text)

    if source == "ui_app_in_request":
        app = _ui_app(text)
        return app, (f"{name}: {app!r}" if app else ""), ""

    if source == "typed_text_in_request":
        return _typed_text(name, text)

    if source == "office_app_in_request":
        return _office_app(name, text)

    if source == "app_name_in_request":
        return _app_name(name, text)

    if source == "app_object_in_request":
        return _app_object(name, text)

    if source == "choice_in_request":
        return _choice(name, prop, text)

    if source == "query_in_request":
        query = _query(text)
        if query is None:
            return None, "", f"the request does not say what to search for ({name})"
        return query, f"{name}: {query!r}", ""

    if source == "web_query_in_request":
        query = web_query(text)
        if query is None:
            return None, "", f"the request does not say what to search the web for ({name})"
        return query, f"{name}: {query!r}", ""

    if source in ("reference_in_request", "reference_source_in_request"):
        from vesper.core.referencewords import asked

        found = asked(text)
        if source == "reference_source_in_request":
            which = found.source if found is not None else ""
            return which, f"{name}: {which or 'chosen by the question'}", ""
        if found is None:
            return None, "", f"the request does not say what to look up, or where ({name})"
        return found.query, f"{name}: {found.query!r}", ""

    if source in CALENDAR_SOURCES:
        return _calendar_value(source, name, text)

    if source in MAIL_SOURCES:
        return _mail_value(source, name, text, focus)

    if source == "repo_id_in_request":
        found = _repo_ids(text)
        if len(found) > 1:
            return None, "", f"{AMBIGUOUS} repository or model ({', '.join(found)}); say which"
        if not found:
            return None, "", f"the request names no owner/name ({name})"
        return found[0], f"{name}: {found[0]}", ""

    if source == "topic_in_request":
        topic = _topic(text)
        if topic is None:
            return None, "", f"the request does not say what it should be about ({name})"
        return topic, f"{name}: {topic!r}", ""

    if source == "term_in_request":
        term = _term(text, paths.consumed)
        if term is None:
            return None, "", f"the request does not say what to look for ({name})"
        return term, f"{name}: {term!r}", ""

    if source == "url_in_request":
        urls = _urls_in(text)
        if len(urls) > 1:
            return None, "", f"{AMBIGUOUS} address ({', '.join(urls)})"
        if not urls:
            return None, "", f"the request names no web address for {name}"
        return urls[0], f"{name}: {urls[0]}", ""

    if source == "paper_in_request":
        papers = _papers_in(text)
        if len(papers) > 1:
            return None, "", f"{AMBIGUOUS} paper ({', '.join(papers)})"
        if not papers:
            return None, "", f"the request names no paper for {name} (an arXiv id or address)"
        return papers[0], f"{name}: {papers[0]}", ""

    if source == "format_in_request":
        allowed = [str(choice) for choice in prop.get("enum", [])]
        usable = [value for value in formats.values if not allowed or value in allowed]
        if not usable:
            return None, "", f"the request does not say which format for {name}"
        if len(set(usable)) > 1:
            return None, "", f"{AMBIGUOUS} format ({', '.join(usable)})"
        return usable[0], f"{name}: {usable[0]} (from {formats.word_for(usable[0])})", ""

    return None, "", ""


# --------------------------------------------- an existing file or folder, of either kind
# A file or folder that is already there: written out, or a Windows known folder in words
# ("my downloads"). Nothing named is fine for an optional value; a request that points at
# "this document" or "the spreadsheet" without naming it is a question (UNSPECIFIED).
_POINTS_AT_A_FILE = re.compile(
    r"\b(?:this|that|the|my|a|an)\s+(?:[\w-]+\s+){0,2}"
    r"(?:file|files|document|doc|docx|workbook|spreadsheet|sheet|presentation|deck|slides?|"
    r"folder|directory|pdf|report|notes|note|image|photo|picture|video|song)\b",
    re.IGNORECASE,
)


def _existing_path(
    name: str, prop: dict, text: str, paths: "_Paths", cwd: Path
) -> tuple[Any, str, str]:
    files_only = prop.get("only") == "file"  # a workbook is a file: never offer a folder for it
    for directory in (False,) if files_only else (False, True):
        candidate = paths.take(directory=directory)
        if candidate is not None:
            return str(candidate), f"{name}: {candidate}", ""
    from vesper.capabilities.actions import known_folders

    named = known_folders.named_in(text)
    if len(named) > 1:
        return None, "", f"{AMBIGUOUS} folder ({', '.join(named)})"
    if files_only and named:
        # "budget.xlsx on my desktop": a file name plus a folder the person named, located
        # by Windows. Never the current directory, and only if that file is really there.
        located = known_folders.location(named[0])
        bare = [raw for raw in paths.rejected if not _ABSOLUTE.match(raw) and "/" not in raw]
        bare = [raw for raw in bare if "\\" not in raw]
        hits = [located / raw for raw in bare if located is not None and (located / raw).is_file()]
        if len(hits) == 1:
            return str(hits[0]), f"{name}: {hits[0]}", ""
        if len(hits) > 1:
            return None, "", f"{AMBIGUOUS} file ({', '.join(str(h) for h in hits)})"
        if bare:
            return None, "", f"{bare[0]} is not in your {named[0]} folder"
    if files_only and named:
        return None, "", f"the request names your {named[0]} folder but no file in it"
    if named:
        located = known_folders.location(named[0])
        if located is None:
            return None, "", f"Windows does not say where your {named[0]} folder is"
        return str(located), f"{name}: your {named[0]} folder ({located})", ""
    if paths.rejected:
        return None, "", f"{UNSPECIFIED}: {paths.rejected[0]} is not in {cwd}"
    if _POINTS_AT_A_FILE.search(text):
        return None, "", UNSPECIFIED
    return None, "", ""


_LOOKED_IN = ("Downloads", "Documents", "Desktop")


def _file_to_phone(name: str, text: str, cwd: Path) -> tuple[Any, str, str]:
    """The file "send me report.pdf" names: as written, else in the folder the words name, else
    by its exact name at the top of Downloads, Documents and Desktop (a phone has no folder in
    front). Two that fit are a question."""
    from vesper.capabilities.actions import known_folders
    from vesper.core.sendwords import asked, points

    thing = asked(text)
    if thing is None or points(thing):
        return None, "", UNSPECIFIED
    path = Path(thing).expanduser()
    if not path.is_absolute() and (cwd / path).is_file():
        path = cwd / path
    if path.is_absolute():
        if path.is_file():
            return str(path.resolve()), f"{name}: {path}", ""
        return None, "", f"{path.name} is not at {path.parent}"
    if len(path.parts) > 1:
        return None, "", f"{thing} is not in {cwd}"
    named = known_folders.named_in(text.replace(thing, " "))
    places = {place: known_folders.location(place) for place in named or _LOOKED_IN}
    hits = {
        (found / path).resolve(): place
        for place, found in places.items()
        if found is not None and (found / path).is_file()
    }
    if len(hits) == 1:
        return str(next(iter(hits))), f"{name}: {next(iter(hits))}", ""
    if hits:
        return None, "", f"{AMBIGUOUS} file: {thing} is in {' and in '.join(hits.values())}"
    return None, "", f"{thing} is not in your {', '.join(places)}"


# ------------------------------------------------------- a new file or folder, and its text
# A location that does not exist yet: either written out in full ("C:\\Users\\you\\Notes") or a
# name plus a folder the person named ("a folder called Projects on my desktop"). Never the
# current directory by default and never a guess: a missing piece is a question.
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")
_NAME_MARKER = re.compile(
    r"""\b(?:named|called|titled|name it|name the (?:folder|file))\s+"""
    r"""(?:"([^"]+)"|“([^”]+)”|'([^']+)'|([^\s"“”']+))""",
    re.IGNORECASE,
)
_FOLDER_NAME = re.compile(r"\b(?:folder|directory)\s+([^\s\\/:*?\"<>|]+)", re.IGNORECASE)
_FILE_TOKEN = re.compile(
    r"""(?<![\w\\/.:-])"""  # not the tail of a longer word or a path
    r"""([^\s"'“”\\/:*?<>|]+\.[A-Za-z][A-Za-z0-9]{0,5})"""  # name.ext
    r"""(?![\w\\/])"""
)
_NOT_A_NAME = frozenset({
    "in", "on", "at", "inside", "under", "within", "with", "and", "to", "into", "for",
    "that", "which", "named", "called", "titled", "of", "my", "the", "a", "an", "new", "empty",
})  # fmt: skip
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_TRAILING_PUNCT = ".,;:!?"


def _new_path(prop: dict, text: str, paths: "_Paths", cwd: Path) -> tuple[Any, str, str]:
    """The full path of something to be created, or why it cannot be worked out."""
    wants_dir = prop.get("format") == "dir-path"
    kind = "folder" if wants_dir else "file"
    absolute = [raw for raw in paths.rejected if _ABSOLUTE.match(raw)]
    if len(absolute) > 1:
        return None, "", f"{AMBIGUOUS} location ({', '.join(absolute)})"

    marker = _NAME_MARKER.search(text)
    if absolute and marker is None:
        return _with_extension(absolute[0], prop), f"path: {absolute[0]}", ""
    if not absolute and marker is None and not wants_dir:
        # W03: a full path to a file that exists is still the file the person named, as a name
        # and a folder already are: the plan says it exists (never overwriting it), or recovery
        # knows it as made by an earlier run that stopped. Never a folder: one named may be the
        # parent. Taken exactly as written, so no extension is guessed onto someone's file.
        named = sorted(raw for raw in paths.consumed if _ABSOLUTE.match(raw)
                       and Path(raw).is_file() and Path(raw).resolve() in paths.found)  # fmt: skip
        if len(named) > 1:
            return None, "", f"{AMBIGUOUS} location ({', '.join(named)})"
        if named:
            return named[0], f"path: {named[0]}", ""

    leaf = _new_name(text, marker, wants_dir)
    if isinstance(leaf, tuple):  # (None, problem)
        return None, "", leaf[1]
    if _ABSOLUTE.match(leaf):
        return _with_extension(leaf, prop), f"path: {leaf}", ""
    bad = _BAD_NAME_CHARS.search(leaf)
    if bad or leaf != leaf.strip() or leaf.endswith("."):
        return None, "", f'{leaf!r} cannot be a {kind} name on Windows (no \\ / : * ? " < > |)'

    parent = paths.take(directory=True)
    if parent is None:
        from vesper.capabilities.actions import known_folders

        named = known_folders.named_in(text)
        if len(named) > 1:
            return None, "", f"{AMBIGUOUS} folder ({', '.join(named)})"
        if named:
            parent = known_folders.location(named[0])
            if parent is None:
                return None, "", f"Windows does not say where your {named[0]} folder is"
    if parent is None:
        if absolute:
            return None, "", f"{absolute[0]} does not exist, so {leaf} cannot go in it"
        return None, "", f"the request does not say which folder to put {leaf!r} in"
    return str(parent / _with_extension(leaf, prop)), f"path: {parent / leaf}", ""


def _with_extension(leaf: str, prop: dict) -> str:
    """``leaf`` with the spec's default extension when a file name was given without one."""
    extension = prop.get("default_extension")
    if extension and not Path(leaf).suffix:
        return f"{leaf}.{str(extension).lstrip('.')}"
    return leaf


def _new_name(
    text: str, marker: "re.Match[str] | None", wants_dir: bool
) -> "str | tuple[None, str]":
    """The last component of the new path, or ``(None, problem)``; two are a question."""
    if marker is not None:
        return next(group for group in marker.groups() if group).rstrip(_TRAILING_PUNCT)
    outside_quotes = _QUOTED.sub(" ", text)
    if wants_dir:
        quoted = [(m.group(1) or m.group(2) or "").strip() for m in _QUOTED.finditer(text)]
        quoted = [q for q in quoted if q and not _ABSOLUTE.match(q) and "\\" not in q]
        if len(set(quoted)) > 1:
            return None, f"{AMBIGUOUS} folder name ({', '.join(sorted(set(quoted)))})"
        if quoted:
            return quoted[0]
        words = [
            w.rstrip(_TRAILING_PUNCT)
            for w in _FOLDER_NAME.findall(outside_quotes)
            if w.lower().rstrip(_TRAILING_PUNCT) not in _NOT_A_NAME
        ]
        if len(set(words)) > 1:
            return None, f"{AMBIGUOUS} folder name ({', '.join(sorted(set(words)))})"
        if words:
            return words[0]
        return None, "the request does not say what to call the folder"
    files = [f for f in _FILE_TOKEN.findall(outside_quotes) if not _ABSOLUTE.match(f)]
    if len(set(files)) > 1:
        return None, f"{AMBIGUOUS} file name ({', '.join(sorted(set(files)))})"
    if files:
        return files[0].rstrip(_TRAILING_PUNCT)
    return None, "the request does not say what to call the file"


_CONTENT_MARKER = re.compile(
    r"\b(?:saying|says|that says|that reads|reading|with the text|with the content|"
    r"with the words|containing|that contains)\s*:?\s+(.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _content(name: str, text: str) -> tuple[Any, str, str]:
    """The text to write: a quoted phrase, else what follows "saying", "containing", …

    A quoted phrase that is a path or a file name is the destination, not the text. Two
    different quoted phrases are a question. No text is a question, never an empty file.
    """
    marker = _NAME_MARKER.search(text)
    named = next((g for g in marker.groups() if g), None) if marker else None
    candidates: list[str] = []
    for match in _QUOTED.finditer(text):
        quoted = (match.group(1) or match.group(2) or "").strip()
        is_place = _ABSOLUTE.match(quoted) or "\\" in quoted or "/" in quoted
        is_file = re.fullmatch(r"[^\s]+\.[A-Za-z][A-Za-z0-9]{0,5}", quoted) is not None
        if quoted and quoted != named and not is_place and not is_file and quoted not in candidates:
            candidates.append(quoted)
    if len(candidates) > 1:
        return None, "", f"{AMBIGUOUS} piece of text to write ({name})"
    if candidates:
        return candidates[0], f"{name}: {candidates[0]!r}", ""
    said = _CONTENT_MARKER.search(text)
    if said:
        body = said.group(1).strip().strip("\"'“”")
        if body:
            return body, f"{name}: {body!r}", ""
    return None, "", f"the request does not say what text to write ({name})"


# ------------------------------------------------ a fact to remember (Phase 5, rev 5)
# Only an explicit "remember that ..." or "remember: ...": everything after it, as typed (a final
# full stop dropped). Never a model's reading, never a fact inferred from another request.
FACT = re.compile(
    r"^\s*(?:please\s+|hey\s+)?(?:vesper[,\s]+)?(?:please\s+)?"
    r"(?:(?:remember\s*(?:that\b|:)\s*)|(?=(?:replace|correct)\s+fact\b))(.+?)[\s.!]*$",
    re.IGNORECASE | re.DOTALL,
)


def _fact(name: str, text: str) -> tuple[Any, str, str]:
    found = FACT.match(text)
    body = found.group(1).strip() if found else ""
    if not body:
        return None, "", f'say what to remember after "remember that" ({name})'
    return body, f"{name}: {body!r}", ""


# ------------------------------------------------ reminders (2026-10-09; memory/reminders.py)
def _reminder(name: str, text: str) -> tuple[Any, str, str]:
    from vesper.memory.reminders import asked

    found = asked(text)
    if found is None:
        return None, "", f'say what to be reminded of after "remind me to" ({name})'
    return found.text, f"{name}: {found.text!r}", ""


def _due(name: str, text: str) -> tuple[Any, str, str]:
    """The due time the words state, as an ISO date or date-time; nothing when none is stated
    (the spec's default, ""), never a guess (memory/reminders.read_due's rules)."""
    from vesper.memory.reminders import asked

    found = asked(text)
    if found is None or found.due is None:
        return None, "", f"the request names no due time ({name})"
    return found.due.iso(), f"{name}: {found.due.label()}", ""


def _place(name: str, text: str) -> tuple[Any, str, str]:
    """The place a reminder waits for ("arrive:home"), only as the words state it; nothing when
    none is stated (the spec's default, ""), never a guess (memory/reminders.read_place)."""
    from vesper.memory.reminders import asked, place_label

    found = asked(text)
    if found is None or not found.place:
        return None, "", f"the request names no place ({name})"
    return (f"{found.place_on}:{found.place}",
            f"{name}: {place_label(found.place, found.place_on)}", "")  # fmt: skip


def _trigger_candidates(text: str) -> list[str]:
    """The triggers the words may mean (``triggers/named.py``): one is used, two are a question."""
    from vesper.triggers.named import candidates, trigger_ids

    return candidates(text, trigger_ids())


# models.list (2026-10-10): only words about vesper's own models. Replayed on the owner's real
# history (counts only), a meaning match alone sent 5 imported questions and 2 live requests there
# at 0.80-0.87, questions about which model to choose for a task; none of them was about vesper's
# models, and this rule (with the spec's anti-trigger on recommending words) takes all 7 away.
# "AI model(s)" or "language model(s)" alone is not enough: replayed, two statements about AI models
# in general still reached it through those words; nor is "you" anywhere near "model" (three
# requests about the person's own models were then asked about it). The words must ask which models
# vesper has or uses.
_OWN_MODELS = re.compile(
    r"\b(?:which|what)\s+(?:ai\s+|language\s+|llm\s+)?models?\b[^.?!]{0,30}\b(?:you|vesper)\b"
    r"|\b(?:your|vesper'?s)\s+(?:own\s+)?(?:ai\s+|language\s+)?models?\b"
    r"|\bmodels?\s+(?:that\s+)?(?:you|vesper)\s+(?:can|could|use|uses|have|has|run|runs)\b"
    r"|\b(?:you|vesper)\s+(?:use|uses|run|runs|have|has)\s+(?:which|what)\s+models?\b"
    r"|\b(?:local|hosted)\s+models?\b"
    r"|\bmodels?\s+(?:are\s+|is\s+)?(?:available|set\s+up)\b"
    r"|^\s*(?:please\s+)?(?:list|show)\s+(?:me\s+)?the\s+models\s*[?.!]*\s*$",
    re.IGNORECASE,
)
# briefing.give (2026-10-10): only words that ask what happened while the person was away. On the
# owner's history a one-word question and a three-word request reached it by meaning alone.
_BRIEFING_ASKED = re.compile(
    r"\b(?:brief(?:ing)?|catch\s+me\s+up|what\s+did\s+i\s+miss|what\s+have\s+i\s+missed"
    r"|what(?:'s|\s+has)?\s+happened|any\s+(?:new\s+)?updates?|recap\s+(?:of\s+)?(?:today|the\s+day)"
    r"|while\s+i\s+was\s+(?:away|gone|out)|since\s+i\s+was\s+(?:last\s+)?(?:here|away|gone))\b",
    re.IGNORECASE,
)


# gaps.list (2026-10-10): only words about the wish list or what vesper could not do. Replayed, a
# four-word request the owner made for their reminders scored gaps.list 0.820 to 0.818 by meaning.
_WISHES_ASKED = re.compile(
    r"\bwish\s*-?\s*list\b"
    r"|\b(?:can'?t|cannot|couldn'?t|could\s+(?:you\s+)?not|unable\s+to|(?:were|was)n'?t\s+able\s+to)"
    r"\b[^.?!]{0,30}\b(?:do|handle|manage)\b",
    re.IGNORECASE,
)


def _factory_asked(text: str) -> str | None:
    from vesper.core.factorywords import proposals_asked

    return proposals_asked(text)


def _wishes_asked(text: str) -> str | None:
    found = _WISHES_ASKED.search(text)
    return found.group(0).strip() if found else None


# triggers.list (2026-10-10): only words that say trigger or automation. Replayed, the same request
# for the owner's reminders scored triggers.list 0.768, inside the gap below reminders.list.
_TRIGGER_WORDS = re.compile(r"\b(?:triggers?|automations?|automated)\b", re.IGNORECASE)


def _trigger_words(text: str) -> str | None:
    found = _TRIGGER_WORDS.search(text)
    return found.group(0) if found else None


# reminders.list 1.2.0 (2026-10-16): only words about the owner's reminders, tasks or to-dos.
# "list the steps" (said after a model's answer, meaning its steps) reached it at 0.819 by
# meaning alone and would have shown the reminders instead.
_REMINDER_WORDS = re.compile(
    r"\b(?:remind(?:ers?)?|to-?\s?dos?|todo\s+list|tasks?|chores?|overdue|due)\b", re.IGNORECASE
)


def _reminder_words(text: str) -> str | None:
    found = _REMINDER_WORDS.search(text)
    return found.group(0) if found else None


def _own_models(text: str) -> str | None:
    found = _OWN_MODELS.search(text)
    return found.group(0).strip() if found else None


def _briefing_asked(text: str) -> str | None:
    found = _BRIEFING_ASKED.search(text)
    return found.group(0).strip() if found else None


def _page_asked(text: str) -> str | None:
    from vesper.core import browserwords

    return browserwords.page(text)


def _page_summary_asked(text: str) -> str | None:
    from vesper.core import browserwords

    return browserwords.page_summary(text)


# ------------------------------------------------ coding agents (2026-10-16, core/agentwords.py)
def _agent_result_asked(text: str) -> str | None:
    from vesper.core import agentwords

    return agentwords.result_asked(text)


def _agent_apply_asked(text: str) -> str | None:
    from vesper.core import agentwords

    return agentwords.apply_asked(text)


# ------------------------------------------------ the research radar (2026-10-17)
# A value source -> what is said when the words hold none ({name}: the parameter).
RESEARCH_VALUES = {
    "follow_in_request": "the request does not say which papers or releases to follow ({name})",
    "unfollow_in_request": "the request does not say what to stop following ({name})",
    "newest_in_request": "",
}


def _research_value(source: str, text: str) -> str | None:
    from vesper.core import researchwords

    if source == "follow_in_request":
        return researchwords.follow(text)
    if source == "unfollow_in_request":
        return researchwords.unfollow(text)
    return researchwords.newest(text)


def _research_asked(text: str) -> str | None:
    from vesper.core import researchwords

    return researchwords.digest_asked(text)


def _research_topics_asked(text: str) -> str | None:
    from vesper.core import researchwords

    return researchwords.topics_asked(text)


# ------------------------------------------------ GitHub (2026-10-17, core/ghwords.py)
def _gh(reader: str) -> Any:
    def read(text: str) -> str | None:
        from vesper.core import ghwords

        return getattr(ghwords, reader)(text)

    return read


# Optional values: the branch said, the release's version, which pull requests.
GITHUB_VALUES = {
    "branch_in_request": _gh("branch"),
    "tag_in_request": _gh("tag"),
    "pr_scope_in_request": _gh("pr_scope"),
}


# ------------------------------------------------ MCP (2026-10-17, core/mcpwords.py)
def _mcp_part(part: str) -> Any:
    def read(text: str) -> str | None:
        from vesper.core import mcpwords

        found = mcpwords.call(text)
        return getattr(found, part) if found is not None else None

    return read


MCP_VALUES = {
    "mcp_server_in_request": _mcp_part("server"),
    "mcp_tool_in_request": _mcp_part("tool"),
    "mcp_text_in_request": _mcp_part("text"),
}


# ------------------------------------------------ projects (2026-10-17, core/projectwords.py)
# A value source -> what is said when the words hold none; "" is optional: nothing said is the
# active project, or every decision.
PROJECT_VALUES = {
    "project_name_in_request": "the request does not name the project to work on ({name})",
    "decision_in_request": "the request does not say the decision to log ({name})",
    "decision_project_in_request": "",
    "project_ref_in_request": "",
    "decisions_about_in_request": "",
}


def _project_value(source: str, text: str) -> str | None:
    from vesper.core import projectwords

    if source == "project_name_in_request":
        return projectwords.switch(text)
    if source in ("decision_in_request", "decision_project_in_request"):
        found = projectwords.decision(text)
        if found is None:
            return None
        return found[0] if source == "decision_in_request" else found[1]
    if source == "project_ref_in_request":
        return projectwords.project_ref(text)
    return projectwords.about(text)


def _search_scope(text: str) -> str | None:
    from vesper.core import projectwords

    return projectwords.search_scope(text)


def _project_folder(name: str, scope: str) -> tuple[Any, str, str]:
    """The folder of the project a search is scoped to ("" is the active one), from vesper's own
    store; a question when there is no such project. Only fs.search reads it: never an ACTION."""
    from vesper.memory import projects

    store = projects.open_if_any(key=projects.store_key())
    found = None
    if store is not None:
        with store:
            found = store.find(scope) if scope else store.active()
    if found is None:
        if scope:
            return None, "", f"vesper has no project called {scope} ({name})"
        return None, "", f'no project is active: "switch to the <name> project" first ({name})'
    return found.root, f"{name}: the {found.name} project ({found.root})", ""


# --------------------------------------- datasets and models (2026-10-17, core/datawords.py)
# A value source -> (its reader in core/datawords, what is said when the words hold none; ""
# is optional: the spec's default stands).
DATA_VALUES = {
    "data_format_in_request": ("convert_to", "the request does not say the dataset format to "
                                             "convert to ({name})"),
    "hf_dataset_in_request": ("hf_dataset", "the request names no Hugging Face dataset as "
                                            "owner/name with the word dataset ({name})"),
    "split_ratios_in_request": ("split_ratios", ""),
    "tokenizer_in_request": ("tokenizer", ""),
    "model_size_in_request": ("model_words", "the request does not say the model's size, like "
                                             "8b ({name})"),
    "train_method_in_request": ("method", ""),
    "precision_in_request": ("precision", ""),
    "gpu_in_request": ("gpu", ""),
    "context_tokens_in_request": ("tokens", ""),
    "batch_in_request": ("batch", ""),
}  # fmt: skip


def _data_value(source: str, text: str) -> Any:
    from vesper.core import datawords

    return getattr(datawords, DATA_VALUES[source][0])(text) or None


def _data_asked(reader: str) -> Any:
    def read(text: str) -> str | None:
        from vesper.core import datawords

        return getattr(datawords, reader)(text)

    return read


# --------------------------------- free time and focus time (2026-10-17, core/slotwords.py)
SLOT_VALUES = frozenset({
    "time_window_in_request", "slot_minutes_in_request", "focus_minutes_in_request",
    "free_at_in_request", "focus_start_in_request", "focus_title_in_request",
})  # fmt: skip


def _analysis_asked(text: str) -> str | None:
    from vesper.core.analysiswords import analysis_asked

    return analysis_asked(text)


def _meeting_asked(text: str) -> str | None:
    from vesper.core.meetingwords import prepare_asked

    return text if prepare_asked(text) else None


def _slot_asked(reader: str) -> Any:
    def read(text: str) -> str | None:
        from vesper.core import slotwords

        return getattr(slotwords, reader)(text)

    return read


def _slot_value(source: str, text: str) -> tuple[Any, str]:
    """(the value, or None for the default; a problem that makes vesper ask, or "")."""
    from vesper.core import slotwords
    from vesper.core.eventwords import now
    from vesper.memory.reminders import read_due

    moment = now()
    if source == "time_window_in_request":
        window = slotwords.window(text, moment)
        if window.notes:  # "next friday", "at 3": named, never guessed
            return None, "; ".join(window.notes)
        return window.as_param(), ""
    if source in ("slot_minutes_in_request", "focus_minutes_in_request"):
        return slotwords.minutes(text, 0) or None, ""
    if source == "free_at_in_request":
        found = slotwords.at_time(text, moment)
        return (found.isoformat(timespec="minutes") if found else None), ""
    if source == "focus_start_in_request":
        due = read_due(text, moment).due
        return (due.at.isoformat(timespec="minutes") if due and due.has_time else None), ""
    return slotwords.focus_title(text), ""  # focus_title_in_request


def _triage_asked(reader: str) -> Any:
    def read(text: str) -> str | None:
        from vesper.core import triagewords

        return getattr(triagewords, reader)(text)

    return read


def _tasks_sync_asked(text: str) -> str | None:
    from vesper.core import taskwords

    return taskwords.sync_asked(text)


def _browser_ext(reader: str):
    """The words, when the browser extension's rules read them as asking for it (2026-11-21):
    the handler reads the same words again for what exactly (core/tabwords, core/watchwords,
    core/browsingwords)."""

    def asked(text: str) -> str | None:
        import importlib

        module, function = reader.split(":")
        found = getattr(importlib.import_module(f"vesper.core.{module}"), function)(text)
        return text.strip() if found else None

    return asked


def _evals_asked(text: str) -> str | None:
    from vesper.core import evalwords

    return evalwords.results_asked(text)


def _project_asked(reader: str) -> Any:
    def read(text: str) -> str | None:
        from vesper.core import projectwords

        return getattr(projectwords, reader)(text)

    return read


# ------------------------------------------------ Kaggle (2026-10-16, core/kagglewords.py)
def _kaggle_run_asked(text: str) -> str | None:
    from vesper.core import kagglewords

    return kagglewords.run_asked(text)


def _kaggle_status_asked(text: str) -> str | None:
    from vesper.core import kagglewords

    return kagglewords.status_asked(text)


def _kaggle_quota_asked(text: str) -> str | None:
    from vesper.core import kagglewords

    return kagglewords.quota_asked(text)


# ------------------------------------------------ Windows itself (2026-10-24, core/systemwords.py)
SYSTEM_SOURCES = frozenset({
    "settings_page_in_request", "app_search_in_request", "app_search_query_in_request",
    "app_search_play_in_request", "system_control_in_request", "system_action_in_request",
    "system_level_in_request",
})  # fmt: skip


def _system_value(source: str, name: str, text: str) -> tuple[Any, str, str]:
    from vesper.core import systemwords

    if source == "settings_page_in_request":
        page = systemwords.settings_page(text)
        if page is None:
            return None, "", f"the request names no settings page to open ({name})"
        return page.uri, f"{name}: {page.uri}", ""
    if source.startswith("app_search"):
        found = systemwords.app_search(text)
        if found is None:
            return None, "", f"the request names no app's search ({name})"
        value = {"app_search_in_request": found.app, "app_search_query_in_request": found.query,
                 "app_search_play_in_request": found.play}[source]  # fmt: skip
        return value, f"{name}: {value!r}", ""
    found = systemwords.control(text)
    if found is None:
        return None, "", f"the request names no setting to change, or not what to do ({name})"
    level = found.level if found.level is not None else -1
    value = {"system_control_in_request": found.kind, "system_action_in_request": found.value,
             "system_level_in_request": level}[source]  # fmt: skip
    return value, f"{name}: {value!r}", ""


# ------------------------------------------------ one step on the page (2026-10-24, pagewords)
PAGE_SOURCES = {
    "page_step_in_request": "kind", "page_target_in_request": "target",
    "page_place_in_request": "n", "page_text_in_request": "text",
    "page_submit_in_request": "submit", "page_direction_in_request": "direction",
    "page_site_in_request": "site", "page_browser_in_request": "browser",
    "page_new_tab_in_request": "new_tab",
}  # fmt: skip


def _a_browser_task(text: str) -> bool:
    """The words are several steps in the browser: browser.task's, never cut to the first one
    by browser.open_url or browser.search (core/webtaskwords.py)."""
    from vesper.core import webtaskwords

    return webtaskwords.browser_task(text) is not None


def _on_a_web_page(text: str) -> bool:
    """The words put the step on a web page: browser.act's, never the app in front's
    (ui.click and ui.type_text step aside)."""
    from vesper.core import pagewords

    return pagewords.page_step(text) is not None


def _page_value(source: str, name: str, text: str) -> tuple[Any, str, str]:
    """browser.act's values, all read from one ``PageStep``. An optional one the words do not
    give is left to the spec's default (never a question)."""
    from vesper.core import pagewords

    step = pagewords.page_step(text)
    if step is None:
        return None, "", f"the request names no step on a web page ({name})"
    value = getattr(step, PAGE_SOURCES[source])
    if source == "page_browser_in_request":
        value = value or "default"
    if value in ("", 0, False) and source != "page_step_in_request":
        return None, "", ""
    return value, f"{name}: {value!r}", ""


# ------------------------------------------------ the browser (2026-10-16, core/browserwords.py)
BROWSER_SOURCES = frozenset({
    "site_in_request", "browser_query_in_request", "search_engine_in_request",
    "browser_in_request", "result_query_in_request",
})  # fmt: skip


def _browser_value(source: str, name: str, text: str) -> tuple[Any, str, str]:
    from vesper.core import browserwords, sites

    if source == "site_in_request":
        try:
            address = browserwords.site(text)
        except sites.Ambiguous as two:
            options = " or ".join(f"{p.label} ({p.address})" for p in two.places[:3])
            return None, "", f"{AMBIGUOUS} site called {two.name!r}: {options}; say which address"
        if address is None:
            return None, "", f"the request writes no web address to open ({name})"
        return address, f"{name}: {address}", ""
    if source == "result_query_in_request":
        query = browserwords.first_result(text)
        if query is None:
            return None, "", f"the request does not say what to search for ({name})"
        return query, f"{name}: {query!r}", ""
    if source == "browser_in_request":
        which = browserwords.browser(text)
        return which, f"{name}: {which}", ""
    found = browserwords.search(text)
    if source == "search_engine_in_request":
        engine = found.engine if found is not None else "google"
        return engine, f"{name}: {engine}", ""
    if found is None:
        return None, "", f"the request does not say what to search for in the browser ({name})"
    return found.query, f"{name}: {found.query!r}", ""


# A view's words-only source -> its reader: the span that asks for it, or None.
def _inbox_capture(text: str) -> str | None:
    from vesper.core.inboxwords import capture

    return capture(text)


def _inbox_asked(text: str) -> str | None:
    from vesper.core.inboxwords import asked

    return asked(text)


_ASKED_READERS = {
    "inbox_capture_in_request": _inbox_capture,  # inbox.add: the words to keep (W13)
    "inbox_asked_in_request": _inbox_asked,  # inbox.list: what was kept, never Gmail's inbox
    "own_models_in_request": _own_models,  # models.list: vesper's own models, not a model to pick
    "briefing_in_request": _briefing_asked,  # briefing.give: what happened while away
    "wishes_in_request": _wishes_asked,  # gaps.list: the wish list, not the person's own lists
    "factory_in_request": _factory_asked,  # factory.proposals: what the factory holds
    "trigger_words_in_request": _trigger_words,  # triggers.list: says trigger or automation
    "reminder_words_in_request": _reminder_words,  # reminders.list: says reminder, task or to-do
    "page_in_request": _page_asked,  # browser.read_page: the page open in the browser
    "page_summary_in_request": _page_summary_asked,  # browser.summarize: that page, summarised
    "kaggle_run_in_request": _kaggle_run_asked,  # kaggle.run: start work on Kaggle
    "kaggle_status_in_request": _kaggle_status_asked,  # kaggle.status: how a run is doing
    "kaggle_quota_in_request": _kaggle_quota_asked,  # kaggle.quota: the GPU time left
    "agent_result_in_request": _agent_result_asked,  # code.agent_result: what the agent did
    "agent_apply_in_request": _agent_apply_asked,  # code.apply_agent_changes: take its work
    "research_asked_in_request": _research_asked,  # research.digest: what is new, followed
    "research_topics_in_request": _research_topics_asked,  # research.topics: what is followed
    "ci_in_request": _gh("ci_asked"),  # gh.ci_status: how CI is doing
    "ci_watch_in_request": _gh("ci_watch_asked"),  # gh.ci_watch: told when a run ends
    "prs_in_request": _gh("prs_asked"),  # gh.pull_requests: a listing, never "open a PR"
    "notes_in_request": _gh("notes_asked"),  # gh.release_notes: never notes to be written
    "scan_in_request": _gh("scan_asked"),  # repo.secrets_scan: keys committed in a repository
    # project.decisions: the decisions kept, never "what decisions should I make"
    "project_decisions_in_request": _project_asked("decisions_asked"),
    # project.standup: one asked for, never "what is a standup meeting" or "standup comedy"
    "standup_in_request": _project_asked("standup_asked"),
    # project.current: which project is active, the projects kept; never GitHub's
    "project_current_in_request": _project_asked("current_asked"),
    # evals.results: how the owner's eval run went; never "evaluate 12 times 7"
    "evals_asked_in_request": _evals_asked,
    # data.inspect: a dataset file named and asked about; never "convert" or "split" it
    "dataset_question_in_request": _data_asked("inspect_asked"),
    # data.split: "split" and a dataset file named; never "split the bill"
    "split_in_request": _data_asked("split_asked"),
    # ml.memory_estimate: a size or a card, and fit, run, train or memory words
    "memory_question_in_request": _data_asked("memory_asked"),
    # gcal.free_slots: when the owner is free; never "my free time" or a product's availability
    "free_time_in_request": _slot_asked("free_asked"),
    # meeting.prepare (D3): a meeting on the calendar the words ask to prepare for
    "meeting_in_request": _meeting_asked,
    # data.analyze (D2): an answer computed from a named data file
    "analysis_in_request": _analysis_asked,
    # gcal.block_focus: focus time or deep work, blocked; never "block this number"
    "focus_in_request": _slot_asked("focus_asked"),
    # gmail.triage: sorting the inbox or its action items; never files or a search
    "triage_in_request": _triage_asked("triage_asked"),
    # reminders.from_mail: the last triage's action items as reminders; never "remind me to ..."
    "from_mail_in_request": _triage_asked("from_mail_asked"),
    # tasks.sync_google: the reminders kept in step with Google Tasks; never one task to add
    "tasks_sync_in_request": _tasks_sync_asked,
    # the browser extension at its fullest (2026-11-21): tabs, watched pages, browsing memory
    "tabs_tidy_in_request": _browser_ext("tabwords:tidy_asked"),
    "tabs_save_in_request": _browser_ext("tabwords:save_asked"),
    "tabs_open_in_request": _browser_ext("tabwords:open_asked"),
    "watch_in_request": _browser_ext("watchwords:watch_asked"),
    "unwatch_in_request": _browser_ext("watchwords:stop_asked"),
    "watches_in_request": _browser_ext("watchwords:list_asked"),
    "browsing_recall_in_request": _browser_ext("browsingwords:asked"),
    # standing orders (2026-11-22): a schedule and a request; the orders kept; one stopped
    "order_in_request": _browser_ext("orderwords:propose_asked"),
    "orders_in_request": _browser_ext("orderwords:list_asked"),
    "order_stop_in_request": _browser_ext("orderwords:stop_asked"),
    # modes (2026-11-22): which mode vesper is in
    "mode_question_in_request": _browser_ext("modes:which_asked"),
}


def _reminder_ref(name: str, text: str) -> tuple[Any, str, str]:
    from vesper.memory.reminders import reference

    found = reference(text)
    if found is None:
        return None, "", f'say which reminder: its number ("reminder 3") or its words ({name})'
    return found, f"{name}: {found!r}", ""


# ------------------------------------------------ acting in the app on screen (2026-10-03)
# "click the Blank workbook", "select Insert tab in excel", "press OK": the control's name is
# what follows the verb, without articles, a trailing control word, or "in <app>".
_UI_VERB = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+)?(?:click|tap|press|hit|select|choose|pick)\s+(?:on\s+)?"
    r"(?:the\s+|a\s+|an\s+)?(.+?)\s*[.!]?\s*$",
    re.IGNORECASE | re.DOTALL,
)
# The last "in/into/on <app>" (greedy prefix): "type meet me in the park in word" names Word.
_UI_IN_APP = re.compile(
    r"^(.*\S)\s+(?:in|into|on|inside|within)\s+(?:the\s+)?([a-z][\w .-]{1,30}?)"
    r"(?:\s+(?:app|window|application))?$",
    re.IGNORECASE | re.DOTALL,
)
_UI_KIND = re.compile(
    r"\s+(?:button|tab|link|option|menu|item|icon|checkbox|check box|box|entry)$", re.IGNORECASE
)
# Single quotes count only as quotes, never as apostrophes ("type don't stop, it's fine").
_QUOTED_ANY = re.compile(r'"([^"]+)"|“([^”]+)”|(?:^|(?<=\s))\'([^\']+)\'(?=$|[\s.,!?;:])')


def _app_split(text: str) -> tuple[str, str]:
    """(the words before "in <app>", vesper's key for the app) when the request ends by naming
    an app vesper knows; else (the words, "") and the step acts on the app in front."""
    from vesper.capabilities.actions.desktop import APP_OF_EXE, app_key

    words = text.strip().rstrip(".!").strip()
    found = _UI_IN_APP.match(words)
    if found:
        key = app_key(found.group(2).strip())
        if key in set(APP_OF_EXE.values()):
            return found.group(1).strip(), key
    return words, ""


def _ui_app(text: str) -> str:
    """The app a request names ("in excel"), as vesper's key for it; "" for the app in front."""
    return _app_split(text)[1]


def _ui_target(name: str, text: str) -> tuple[Any, str, str]:
    quoted = [next(g for g in m.groups() if g) for m in _QUOTED_ANY.finditer(text)]
    if len(quoted) == 1:
        return quoted[0].strip(), f"{name}: {quoted[0].strip()!r}", ""
    found = _UI_VERB.match(_app_split(text)[0])
    if not found:
        return None, "", f"the request does not say what to click ({name})"
    target = _UI_KIND.sub("", found.group(1).strip()).strip()
    if not target:
        return None, "", f"the request does not say what to click ({name})"
    return target, f"{name}: {target!r}", ""


# "type hello world", "type 'Dear team' in word", "enter 42 in excel": quoted, or what follows
# the verb up to "in/into <app>".
_TYPE_VERB = re.compile(
    r"^\s*(?:please\s+)?(?:type|enter|key\s+in|dictate)\s*:?\s+(?:out\s+)?(.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _typed_text(name: str, text: str) -> tuple[Any, str, str]:
    quoted = [next(g for g in m.groups() if g) for m in _QUOTED_ANY.finditer(text)]
    if len(quoted) == 1:
        return quoted[0], f"{name}: {quoted[0]!r}", ""
    found = _TYPE_VERB.match(_app_split(text)[0])
    if not found:
        return None, "", f"the request does not say what to type ({name})"
    body = found.group(1).strip()
    return (body, f"{name}: {body!r}", "") if body else (
        None, "", f"the request does not say what to type ({name})")  # fmt: skip


# "a blank workbook" is Excel, "a new document" Word, "a blank presentation" PowerPoint.
_OFFICE_WORDS = (
    (re.compile(r"\b(?:excel|workbook|spreadsheet|sheet)\b", re.IGNORECASE), "excel"),
    (re.compile(r"\b(?:powerpoint|presentation|slide\s*deck|deck|slides)\b", re.IGNORECASE),
     "powerpoint"),
    (re.compile(r"\b(?:word|document|doc)\b", re.IGNORECASE), "word"),
)  # fmt: skip


def _office_app(name: str, text: str) -> tuple[Any, str, str]:
    found = {app for pattern, app in _OFFICE_WORDS if pattern.search(text)}
    if len(found) == 1:
        app = found.pop()
        return app, f"{name}: {app}", ""
    if len(found) > 1:
        return None, "", f"{AMBIGUOUS} Office application ({name}): " + ", ".join(sorted(found))
    return None, "", f"the request does not say Excel, Word or PowerPoint ({name})"


# ------------------------------------------------ an installed application, by name (app.open)
def _app_name_keys(text: str) -> set[str]:
    """Catalog keys named anywhere in ``text``, matched the same way an enum choice is
    (``_choice``): every application vesper can open — the four curated ones and every one
    the live catalog finds — is a candidate phrase (its own label, read as a person would
    say it), the longest span wins where phrases overlap, and more than one distinct
    application left standing is reported by the caller as a question, never guessed."""
    from vesper.capabilities.actions import apps

    phrases: dict[str, str] = {}
    for key, app in apps.APPLICATIONS.items():
        phrases.setdefault(app.label.lower(), key)
    for key, found in apps.installed_applications().items():
        phrases.setdefault(found.label.lower(), key)

    lowered = text.lower()
    spans: list[tuple[int, int, str]] = []
    for phrase, key in phrases.items():
        if not phrase:
            continue
        for match in re.finditer(rf"(?<![\w]){re.escape(phrase)}(?![\w])", lowered):
            spans.append((match.start(), match.end(), key))
    return {
        key
        for start, end, key in spans
        if not any((s <= start and end <= e) and (e - s) > (end - start) for s, e, _ in spans)
    }


# app.forget / app.allow: the application is the command's whole object ("forget about X",
# "add X back"), never a catalog name found anywhere in the sentence. Found in the Phase 5
# review (2026-10-04): this machine's catalog holds ordinary words as application names
# ("Access", "Code", "Docs", "Slides", "Store"), so "forget about the code review" read as
# forgetting an application called Code. Whatever the command's object is must resolve,
# exactly, to one application (``apps.resolve_application_name``), or nothing is offered.
_APP_OBJECT = re.compile(
    r"^\s*(?:vesper,?\s+)?(?:please\s+)?(?:"
    r"forget\s+(?:about\s+)?(?P<forget>.+?)"
    r"|(?:stop\s+forgetting|unforget)\s+(?:about\s+)?(?P<unforget>.+?)"
    r"|add\s+(?P<add>.+?)\s+back"
    r"|(?:let\s+vesper\s+open|allow\s+vesper\s+to\s+open)\s+(?P<allow>.+?)\s+again"
    r"|(?:don'?t|do\s+not)\s+let\s+vesper\s+open\s+(?P<deny>.+?)\s+any\s*more"
    r")\s*[.!]?\s*$",
    re.IGNORECASE,
)
_APP_OBJECT_TRIM = re.compile(r"^(?:the|my)\s+|\s+(?:app|application|program)$", re.IGNORECASE)


def _app_object_key(text: str) -> str | None:
    from vesper.capabilities.actions import apps

    match = _APP_OBJECT.match(text)
    if match is None:
        return None
    phrase = next(value for value in match.groups() if value is not None).strip()
    for _ in range(2):  # "the excel app": a leading article, then a trailing "app"
        phrase = _APP_OBJECT_TRIM.sub("", phrase).strip()
    return apps.resolve_application_name(phrase)


def _app_object(name: str, text: str) -> tuple[Any, str, str]:
    key = _app_object_key(text)
    if key is None:
        return None, "", f"the request does not name one installed application ({name})"
    return key, f"{name}: {key}", ""


# "open camera", "launch the microsoft store", "start whatsapp" (2026-10-25): the whole request
# opens one application installed here, named exactly as Start, App Paths or a shortcut names it.
# The gate of app.open's trigger, so an installed app opens by rule, never by a model's reading
# ("open camera" scored 0.676 by meaning, under the floor). Installed means what browser.open_url
# steps aside for (browserwords._installed): a browser's web app is the site ("open youtube").
# Windows' Settings is settings.open's, with its pages by name.
_APP_OPENED = re.compile(
    r"^\s*(?:open(?:\s+up)?|launch|start(?:\s+up)?|fire\s+up|bring\s+up|pull\s+up)\s+"
    r"(?:the\s+|my\s+)?(?P<name>[^,;:]+?)(?:\s+(?:app|application|program))?"
    r"(?:\s+(?:for\s+me|please|now))?\s*[.!]?\s*$",
    re.IGNORECASE,
)
_LEFT_TO_OTHERS = frozenset({"settings"})


def _app_opened(text: str) -> str | None:
    from vesper.capabilities.actions import apps
    from vesper.core import browserwords

    found = _APP_OPENED.match(text)
    if found is None or not browserwords._installed(found.group("name").strip()):
        return None
    key = apps.resolve_application_name(found.group("name"))
    return None if key is None or key in _LEFT_TO_OTHERS else key


from vesper.core.gitwords import GATES as GITHUB_GATES  # noqa: E402 - beside the other gates

FIGURES_GATES = {  # W09 (core/docwords.py)
    "calc_asked_in_request": "calc.evaluate",
    "analysis_asked_in_request": "xlsx.analyze",
    "reconcile_asked_in_request": "xlsx.reconcile",
    "doc_compare_asked_in_request": "doc.compare",
    "report_check_asked_in_request": "doc.check_report",
}
LEARNING_GATES = {  # W16 (core/learnwords.py)
    "learn_goal_in_request": "learn.goal",
    "learn_practice_in_request": "learn.practice",
    "learn_answer_in_request": "learn.answer",
    "learn_progress_in_request": "learn.progress",
    "learn_history_in_request": "learn.history",
    "learn_correct_in_request": "learn.correct",
    "learn_adjust_in_request": "learn.adjust",
    "learn_plan_in_request": "learn.plan",
    "learn_schedule_in_request": "learn.schedule",
    "learn_explain_in_request": "learn.explain",
    "learn_material_in_request": "learn.add_material",
    "learn_paper_in_request": "learn.add_paper",
    "learn_library_in_request": "learn.add_library",
}
KNOWLEDGE_GATES = {
    "knowledge_add_in_request": "knowledge.add",
    "knowledge_paper_in_request": "knowledge.add_paper",
    "knowledge_status_in_request": "knowledge.status",
    "knowledge_list_in_request": "knowledge.list",
    "knowledge_remove_in_request": "knowledge.remove",
    "knowledge_search_in_request": "knowledge.search",
}
BUILD_GATES = {
    "build_start_in_request": "build.start",
    "build_approve_in_request": "build.approve",
    "build_status_in_request": "build.status",
    "build_show_in_request": "build.show",
    "build_answer_in_request": "build.answer",
    "build_stop_in_request": "build.stop",
    "build_apply_in_request": "build.apply",
}
HUMANIZE_GATES = {
    "humanize_lint_in_request": "humanize.lint",
    "humanize_apply_in_request": "humanize.apply",
}
COMMITMENT_GATES = {
    "commitment_create_in_request": "commitments.create",
    "commitment_update_in_request": "commitments.update",
    "commitment_list_in_request": "commitments.list",
    "commitment_plan_in_request": "commitments.plan",
    "commitment_book_in_request": "commitments.book",
    "commitment_capture_in_request": "commitments.capture",
    "commitment_decide_in_request": "commitments.decide",
    "reminder_snooze_in_request": "reminders.snooze",
}


def found_by(source: str, text: str) -> bool:
    """Whether the reader ``source`` finds what it reads in the words: a trigger's ``when``
    (``capabilities.spec.TRIGGER_GATES``)."""
    from vesper.core.experimentwords import GATES, parse

    if source in GATES:
        found = _once("experiment_gate", text, lambda: parse(courteous(text)))
        return found is not None and found[0] == GATES[source]
    if source == "app_opened_in_request":
        return _app_opened(courteous(text)) is not None
    if source == "mode_in_request":  # mode.switch: a mode that exists, named whole (core/modes)
        from vesper.core.modes import switch_asked

        return switch_asked(courteous(text)) is not None
    if source == "file_to_phone_in_request":
        from vesper.core.sendwords import asked as to_phone

        return to_phone(text) is not None
    if source == "brief_asked_in_request":  # W10: core/briefwords reads a brief
        from vesper.core.briefwords import asked as brief

        return brief(courteous(text)) is not None
    if source in GITHUB_GATES:  # git and GitHub: the grammar names this very capability
        from vesper.core.gitwords import capability as github

        return _once("github_gate", text, lambda: github(text)) == GITHUB_GATES[source]
    if source in FIGURES_GATES:  # W09: the grammar names this very capability
        from vesper.core.docwords import capability as figures

        return (
            _once("figures_gate", text, lambda: figures(courteous(text))) == FIGURES_GATES[source]
        )
    if source == "data_analysis_asked_in_request":  # D2: a computed answer from a data file
        return _analysis_asked(courteous(text)) is not None
    if source in LEARNING_GATES:  # W16: the grammar names this very capability
        from vesper.core.learnwords import capability as learning

        return learning(courteous(text)) == LEARNING_GATES[source]
    if source in BUILD_GATES:  # P10: the grammar names this very capability
        from vesper.core.buildwords import capability as building

        return building(courteous(text)) == BUILD_GATES[source]
    if source in HUMANIZE_GATES:  # P8: the grammar names this very capability
        from vesper.core.humanizewords import capability as humanize

        return humanize(courteous(text)) == HUMANIZE_GATES[source]
    if source in KNOWLEDGE_GATES:  # P2: the grammar names this very capability
        from vesper.core.knowledgewords import capability as knowledge

        return knowledge(courteous(text)) == KNOWLEDGE_GATES[source]
    if source in COMMITMENT_GATES:  # W07: the grammar names this very capability
        from vesper.core.commitmentwords import capability

        return capability(courteous(text)) == COMMITMENT_GATES[source]
    raise ValueError(f"{source} does not gate a trigger")


def _app_name(name: str, text: str) -> tuple[Any, str, str]:
    from vesper.capabilities.actions import apps

    kept = _app_name_keys(text)
    if not kept:
        return None, "", f"the request does not say which {name}"
    if len(kept) > 1:
        labels = sorted(apps.application_label_and_handles(key)[0] for key in kept)
        return None, "", f"{AMBIGUOUS} {name} ({', '.join(labels)})"
    key = kept.pop()
    return key, f"{name}: {key}", ""


# ------------------------------------------------ the words of a public post (Phase 4)
# Exactly the person's own words, never a model's and never a guess: the text after a blank
# line (pasted, as the tray window includes what was copied), else the one quoted phrase (any
# text, links included, unlike a file's content), else what follows the colon in "post to
# bluesky: ...". Two different quoted phrases, or none of these, are a question.
_POST_QUOTED = re.compile(r'"([^"]+)"|“([^”]+)”')
_POST_AFTER_COLON = re.compile(
    r"^[^:\n]{0,80}\b(?:bluesky|bsky|post|skeet)\b[^:\n]{0,40}:\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)


def _post_text(name: str, text: str) -> tuple[Any, str, str]:
    _, blank_line, pasted = text.partition("\n\n")
    if blank_line and pasted.strip():
        body = pasted.strip()
        return body, f"{name}: the text after the blank line ({len(body)} characters)", ""
    quoted = [(m.group(1) or m.group(2) or "").strip() for m in _POST_QUOTED.finditer(text)]
    quoted = list(dict.fromkeys(q for q in quoted if q))
    if len(quoted) > 1:
        return None, "", f"{AMBIGUOUS} piece of text to post ({name})"
    if quoted:
        return quoted[0], f"{name}: {quoted[0]!r}", ""
    after = _POST_AFTER_COLON.match(text.strip())
    if after and after.group(1).strip():
        body = after.group(1).strip()
        return body, f"{name}: {body!r}", ""
    return (
        None,
        "",
        (
            f"the request does not say what to post ({name}): put the words in double quotes, "
            "or after a colon"
        ),
    )


# ------------------------------------------------ text to add to, or replace in, a document
# "add the line "see attached" to letter.docx", "replace "colour" with "color" in report.docx".
# The text is what is quoted, or what sits between the verb and the file; the trailing
# location ("at the end of cover.docx") is never part of it. Two candidates are a question.
_DOC_LOCATION = (
    r"(?:at\s+the\s+(?:end|bottom)\s+of|to\s+the\s+end\s+of|to|onto|in|into)\s+"
    r"(?:the\s+)?(?:word\s+document\s+|document\s+|file\s+)?\S*\.docx\b"
)
_TRAILING_LOCATION = re.compile(rf"\s+{_DOC_LOCATION}.*$", re.IGNORECASE | re.DOTALL)
_APPEND_MARKER = re.compile(
    r"\b(?:saying|says|that\s+says|reading|that\s+reads)\s*:?\s+(.+)$", re.IGNORECASE | re.DOTALL
)
_APPEND_VERB = re.compile(
    r"\b(?:add|append|insert|put)\s+(?:a\s+|the\s+|one\s+)?(?:new\s+)?"
    r"(?:paragraph|line|sentence|note)?\s*:?\s*(.+?)\s+" + _DOC_LOCATION,
    re.IGNORECASE | re.DOTALL,
)
_QUOTE_ALTERNATIVES = r"""(?:"([^"]+)"|“([^”]+)”|'([^']+)'|(\S+))"""
_REPLACE_PAIR = re.compile(
    r"\b(?:replace|change|swap|fix)\s+(?:all\s+|every\s+|each\s+)?(?:occurrences?\s+of\s+)?"
    r"(?:the\s+(?:word|text|phrase|spelling\s+of)\s+|(?:the\s+)?spelling\s+of\s+)?"
    + _QUOTE_ALTERNATIVES
    + r"\s+(?:with|by|to|for)\s+"
    r"""(?:"([^"]+)"|“([^”]+)”|'([^']+)'|(.+?))"""
    r"(?=\s+(?:in|inside|throughout|within)\s+(?:the\s+)?(?:word\s+document\s+|document\s+)?"
    r"\S*\.docx\b|\s*$)",
    re.IGNORECASE | re.DOTALL,
)


def _appended_text(name: str, text: str) -> tuple[Any, str, str]:
    quoted: list[str] = []
    for match in _QUOTED.finditer(text):
        phrase = (match.group(1) or match.group(2) or "").strip()
        is_place = _ABSOLUTE.match(phrase) or "\\" in phrase or "/" in phrase
        is_file = re.fullmatch(r"[^\s]+\.[A-Za-z][A-Za-z0-9]{0,5}", phrase) is not None
        if phrase and not is_place and not is_file and phrase not in quoted:
            quoted.append(phrase)
    if len(quoted) > 1:
        return None, "", f"{AMBIGUOUS} piece of text to add ({name})"
    if quoted:
        return quoted[0], f"{name}: {quoted[0]!r}", ""
    for pattern in (_APPEND_MARKER, _APPEND_VERB):
        match = pattern.search(text)
        if match:
            body = _TRAILING_LOCATION.sub("", match.group(1)).strip().strip("\"'“”").rstrip(".,;")
            if body:
                return body, f"{name}: {body!r}", ""
    return None, "", f"the request does not say what text to add ({name})"


def _replace_pair(text: str) -> tuple[str, str] | None | str:
    """(find, replace) from the request; None when there is none; a sentence when it is unclear."""
    pairs: list[tuple[str, str]] = []
    for match in _REPLACE_PAIR.finditer(text):
        groups = match.groups()
        find = next((g for g in groups[:4] if g), "").strip().rstrip(".,;")
        new = next((g for g in groups[4:] if g), "").strip().strip("\"'“”").rstrip(".,;")
        if any(quote in find or quote in new for quote in '"“”'):
            # "replace "a" with "b" and "c" with "d"": two replacements, or unbalanced quotes
            return f"{AMBIGUOUS} replacement, or the quotation marks do not pair up"
        if find and new and (find, new) not in pairs:
            pairs.append((find, new))
    if len(pairs) > 1:
        return f"{AMBIGUOUS} replacement ({'; '.join(f'{a!r} -> {b!r}' for a, b in pairs)})"
    return pairs[0] if pairs else None


def _replace_part(name: str, text: str, index: int) -> tuple[Any, str, str]:
    pair = _replace_pair(text)
    if isinstance(pair, str):
        return None, "", pair
    if pair is None:
        what = "what to replace" if index == 0 else "what to replace it with"
        return None, "", f"the request does not say {what} ({name})"
    return pair[index], f"{name}: {pair[index]!r}", ""


# ----------------------------------------------------- a cell, a sheet and a value (Excel)
# "set B3 to 45 in budget.xlsx", "put =SUM(B2:B10) in B11 of sales.xlsx on sheet Q1". A cell
# reference must not be confused with a sheet called Q1, with the references inside a
# formula, or with a file name, so those are taken out of the text before cells are looked
# for. Two candidates are a question, never a pick.
_CELL_REF = r"\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,6}"
_CELL_TOKEN = re.compile(rf"(?<![\w.$:])({_CELL_REF})(?![\w(:]|\.[A-Za-z])")
_RANGE_TOKEN = re.compile(rf"(?<![\w.$])({_CELL_REF}:{_CELL_REF})(?![\w(])")
_FORMULA_TOKEN = re.compile(r"=[^\s]+")
_SHEET_NAMED = re.compile(
    r"""\bsheet\s+(?:named\s+|called\s+)?(?:"([^"]+)"|'([^']+)'|([A-Za-z0-9_-]+))""",
    re.IGNORECASE,
)
_SHEET_TAB = re.compile(
    r"""\b(?:in|on|from)\s+(?:the\s+)?(?:"([^"]+)"|'([^']+)'|([A-Za-z0-9_-]+))\s+(?:sheet|tab)\b""",
    re.IGNORECASE,
)
_NOT_A_SHEET = frozenset({
    "the", "this", "that", "my", "a", "an", "first", "same", "next", "new",
    "on", "in", "of", "at", "for", "to", "and", "with", "from", "into", "by", "or",
})  # fmt: skip
_SET_TO = re.compile(
    rf"\b(?:set|change|update|make)\s+(?:the\s+)?(?:cell\s+)?{_CELL_REF}\s+(?:to|as|=)\s+"
    r"(.+?)(?=\s+(?:in|of|on|at|from|into)\s+|\s*$)",
    re.IGNORECASE | re.DOTALL,
)
_PUT_IN = re.compile(
    r"\b(?:put|write|enter|type|add|insert)\s+(.+?)\s+(?:in|into|to|at)\s+(?:the\s+)?"
    rf"(?:cell\s+)?{_CELL_REF}\b",
    re.IGNORECASE | re.DOTALL,
)


def _without_paths(text: str, paths: "_Paths") -> str:
    """``text`` with every path-like token and quoted phrase blanked, so a file name or a
    quoted value is not mistaken for a cell reference."""
    cleaned = text
    for token in sorted(paths.consumed, key=len, reverse=True):
        cleaned = cleaned.replace(token, " ")
    return cleaned


def _sheet_phrases(text: str) -> list[str]:
    found = []
    for pattern in (_SHEET_NAMED, _SHEET_TAB):
        for match in pattern.finditer(text):
            name = next((g for g in match.groups() if g), "").strip()
            if name and name.lower() not in _NOT_A_SHEET:
                found.append(name)
    return list(dict.fromkeys(found))


def _sheet_name(name: str, text: str) -> tuple[Any, str, str]:
    sheets = _sheet_phrases(text)
    if len(sheets) > 1:
        return None, "", f"{AMBIGUOUS} sheet ({', '.join(sheets)})"
    if not sheets:
        return None, "", ""  # the first sheet: what the spec's default says
    return sheets[0], f"{name}: {sheets[0]!r}", ""


def _cell_reference(name: str, text: str, paths: "_Paths") -> tuple[Any, str, str]:
    cleaned = _FORMULA_TOKEN.sub(" ", _without_paths(text, paths))
    for phrase in _sheet_phrases(text):  # "sheet Q1" names a sheet, not the cell Q1
        cleaned = re.sub(rf"\b{re.escape(phrase)}\b", " ", cleaned)
    cells = list(
        dict.fromkeys(m.group(1).replace("$", "").upper() for m in _CELL_TOKEN.finditer(cleaned))
    )
    if len(cells) > 1:
        return None, "", f"{AMBIGUOUS} cell ({', '.join(cells)})"
    if not cells:
        return None, "", f"the request does not say which cell ({name}), such as B3"
    return cells[0], f"{name}: {cells[0]}", ""


def _cell_range(name: str, text: str, paths: "_Paths") -> tuple[Any, str, str]:
    cleaned = _without_paths(text, paths)
    ranges = list(
        dict.fromkeys(m.group(1).replace("$", "").upper() for m in _RANGE_TOKEN.finditer(cleaned))
    )
    if len(ranges) > 1:
        return None, "", f"{AMBIGUOUS} range ({', '.join(ranges)})"
    if not ranges:
        cells = [m.group(1).replace("$", "").upper() for m in _CELL_TOKEN.finditer(cleaned)]
        if len(set(cells)) == 1:
            return cells[0], f"{name}: {cells[0]}", ""
        return None, "", ""  # the first rows of the sheet: what the spec's default says
    return ranges[0], f"{name}: {ranges[0]}", ""


def _cell_value(name: str, text: str) -> tuple[Any, str, str]:
    """What to put in the cell: a quoted phrase, else what follows "to" / precedes "in <cell>"."""
    quoted = []
    for match in _QUOTED.finditer(text):
        phrase = (match.group(1) or match.group(2) or "").strip()
        is_place = _ABSOLUTE.match(phrase) or "\\" in phrase or "/" in phrase
        is_file = re.fullmatch(r"[^\s]+\.[A-Za-z][A-Za-z0-9]{0,5}", phrase) is not None
        if phrase and not is_place and not is_file and phrase not in quoted:
            quoted.append(phrase)
    if len(quoted) > 1:
        return None, "", f"{AMBIGUOUS} value ({', '.join(quoted)})"
    if quoted:
        return quoted[0], f"{name}: {quoted[0]!r}", ""
    values = []
    for pattern in (_SET_TO, _PUT_IN):
        match = pattern.search(text)
        if match:
            value = match.group(1).strip().rstrip(".,;")
            if value:
                values.append(value)
    if len(set(values)) > 1:
        return None, "", f"{AMBIGUOUS} value ({', '.join(dict.fromkeys(values))})"
    if values:
        return values[0], f"{name}: {values[0]!r}", ""
    formulas = list(dict.fromkeys(m.group().rstrip(".,;") for m in _FORMULA_TOKEN.finditer(text)))
    if len(formulas) == 1:
        return formulas[0], f"{name}: {formulas[0]!r}", ""
    if len(formulas) > 1:
        return None, "", f"{AMBIGUOUS} formula ({', '.join(formulas)})"
    return None, "", f"the request does not say what to put in the cell ({name})"


def _choice(name: str, prop: dict, text: str) -> tuple[Any, str, str]:
    """An enum value written as words: ``type_and_date`` is "type and date".

    The longest phrase wins where one contains another, so "by type and date" is one
    choice, not "type" and "date"; ``x_and_y`` also matches "y and x". Two distinct
    choices ("by type or date") are a question, and no choice leaves the default.
    """
    lowered = text.lower()
    spans: list[tuple[int, int, str]] = []
    for value in prop.get("enum", []):
        words = str(value).replace("_", " ")
        phrases = {words}
        if " and " in words:
            first, second = words.split(" and ", 1)
            phrases.add(f"{second} and {first}")
        for phrase in phrases:
            for match in re.finditer(rf"(?<![\w]){re.escape(phrase)}(?![\w])", lowered):
                spans.append((match.start(), match.end(), str(value)))
    kept = {
        value
        for start, end, value in spans
        if not any((s <= start and end <= e) and (e - s) > (end - start) for s, e, _ in spans)
    }
    if not kept:
        return None, "", f"the request does not say which {name}"
    if len(kept) > 1:
        return None, "", f"{AMBIGUOUS} {name} ({', '.join(sorted(kept))})"
    value = kept.pop()
    return value, f"{name}: {value}", ""


_QUOTED = re.compile(r"""["“]([^"”]+)["”]|'([^']+)'""")
_TERM_MARKER = re.compile(
    r"\b(?:mentions?|mentioning|containing|contains?|contain|with the words?|about|named|called"
    r"|titled|for)\s+",
    re.IGNORECASE,
)
# Where a term ends: "... in my downloads", "... in C:\\docs", "... in the atlas project"
# (fs.search 1.1.0), or the end of the request.
_TERM_END = re.compile(
    r"\s+(?:in|inside|under|within|from|across)\s+(?:(?:my|the|this|that|our)\s+)?(?:[\w-]+\s+)"
    r"{0,2}?(?:folder|folders|downloads|desktop|documents|pictures|music|videos|files|directory"
    r"|drive|project)\b"
    r"|\s+(?:in|inside|within|across)\s+project\s+\w"
    r"|\s+(?:in|inside|under|within|from)\s+[A-Za-z]:[\\/]"
    r"|[?.!]*\s*$",
    re.IGNORECASE,
)
_TERM_FILLER = re.compile(
    r"^(?:(?:the|a|an|any|some|word|words|term|phrase|text|string)\s+)+", re.IGNORECASE
)


def _term(text: str, path_tokens: set[str]) -> str | None:
    """What to look for: a quoted phrase, else the words after the last marker word.

    "search my files for the one that mentions the invoice" looks for "invoice": the last
    marker is the most specific. A quoted phrase that is an existing path is the folder,
    not the term. Nothing found is a question, never a guess.
    """
    for match in _QUOTED.finditer(text):
        quoted = (match.group(1) or match.group(2) or "").strip()
        if quoted and quoted not in path_tokens:
            return quoted
    markers = list(_TERM_MARKER.finditer(text))
    if not markers:
        return None
    rest = text[markers[-1].end() :]
    end = _TERM_END.search(rest)
    term = _TERM_FILLER.sub("", rest[: end.start()] if end else rest).strip(" \"'")
    return term or None


# What a composed document is about (deck.compose): a quoted phrase, else the words after
# "about", "covering", "regarding", "explaining" or "introducing" (the last one wins, it is the
# most specific), else after "on". Where to save it and politeness are not part of the topic.
_TOPIC_MARKER = re.compile(
    r"\b(?:about|covering|regarding|explaining|introducing)\s+", re.IGNORECASE
)
_TOPIC_ON = re.compile(r"\bon\s+(?!my\b|the\s+desktop\b|desktop\b)", re.IGNORECASE)
_TOPIC_TAIL = re.compile(
    r"\s+(?:(?:and\s+)?(?:save|put|store)\b.*|(?:in|on|to)\s+(?:my\s+|the\s+)?"
    r"(?:desktop|documents|downloads)\b.*|for\s+(?:me|my|a|an|the)\b.*|please\b.*"
    # The format asked for is not the topic: "... about X as a word document".
    r"|(?:as|into|in)\s+(?:a\s+|an\s+)?(?:ms\s+|microsoft\s+)?(?:word|docx|powerpoint|pptx)"
    r"(?:\s+(?:document|doc|file|format|presentation|deck))?(?:\s+(?:and|then)\b.*)?[.!?]*)$",
    re.IGNORECASE | re.DOTALL,
)


def _topic(text: str) -> str | None:
    """What the thing asked for is about. Nothing found is a question, never a guess."""
    for match in _QUOTED.finditer(text):
        quoted = (match.group(1) or match.group(2) or "").strip()
        if quoted:
            return quoted
    markers = list(_TOPIC_MARKER.finditer(text)) or list(_TOPIC_ON.finditer(text))[:1]
    if not markers:
        return None
    rest = _TOPIC_TAIL.sub("", text[markers[-1].end() :]).strip(" .,;:!?\"'")
    return rest or None


# What to search for (arxiv.search, hf.search, gh.search_repos): a quoted phrase, else the
# words after the last "for / about / on / named / called / matching / related to". Where to
# search ("on github", "in hugging face") and what kind of thing ("repos", "papers") at the
# end are not part of the query.
_QUERY_MARKER = re.compile(
    r"\b(?:for|about|on|named|called|titled|entitled|matching|regarding|covering|related\s+to)\s+",
    re.IGNORECASE,
)
_PLATFORM = r"(?:arxiv|github|git\s*hub|hugging\s*face|huggingface|the\s+hub|hf)"
_QUERY_TAIL = re.compile(
    rf"\s+(?:(?:on|in|from|at|using)\s+(?:the\s+)?{_PLATFORM}(?:\s+hub)?\b.*"
    r"|(?:please|for\s+me)\b.*)$|[?.!]+\s*$",
    re.IGNORECASE | re.DOTALL,
)
# "the newest papers on X" (2026-10-17): how recent is arxiv.search's order (newest_in_request),
# never the query; "new" only before the kind of thing, so "new york" stays a query.
_QUERY_FILLER = re.compile(
    rf"^(?:(?:the|a|an|some|any|good|popular|best|top|latest|newest|recent|most\s+recent"
    rf"|{_PLATFORM})\s+|new\s+(?=(?:papers?|preprints?|research|work|articles?|models?|repos?"
    r"|repositories|datasets?|libraries)\b))+",
    re.IGNORECASE,
)


def _query(text: str) -> str | None:
    """What to search for. Nothing found is a question, never a guess."""
    for match in _QUOTED.finditer(text):
        quoted = (match.group(1) or match.group(2) or "").strip()
        if quoted:
            return quoted
    markers = [
        m for m in _QUERY_MARKER.finditer(text)
        if not re.match(rf"{_PLATFORM}\b", text[m.end():], re.IGNORECASE)
    ]  # fmt: skip
    if not markers:
        return None
    rest = _QUERY_TAIL.sub("", text[markers[0].end() :]).strip(" .,;:!?\"'")
    rest = _QUERY_KIND.sub("", _QUERY_FILLER.sub("", rest)).strip()
    return rest or None


# "papers about X", "repos on X", "models for X": the kind of thing is not the query; nor is
# "called" (2026-10-25, the owner's "search on arxiv for paper called attention is all you need").
_QUERY_KIND = re.compile(
    r"^(?:(?:papers?|preprints?|articles?|repos?|repositories|projects?|models?|datasets?"
    r"|libraries|library|code)\s+(?:about|on|for|related\s+to|matching|covering|regarding"
    r"|called|named|titled|entitled)\s+)",
    re.IGNORECASE,
)


# ------------------------------------------------ web.search (2026-10-09)
# Only words that ask for a search of the web, by rule: "search the web for X", "do a web search
# for X", "google X", "look up X online". The words leave the machine, so a question that does not
# say "the web" is never one of these (it goes to a model, or the wish list), and "google" naming
# one of Google's products ("google drive is not syncing") is not a search.
_ASKING = r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
_GOOGLE_PRODUCT = (
    r"(?:drive|docs?|sheets?|slides?|calendar|maps?|photos?|chrome|mail|gmail|meet|play|cloud"
    r"|accounts?|assistant|home|pixel|keep|forms?|classroom|colab|analytics|ads|fit|translate"
    r"|search\s+console|workspace|pay|news|scholar|lens|earth|one|voice|tv|sites|books|trends"
    r"|fonts|domains|authenticator|wallet|nest|fi|takeout|password|passwords)\b"
)
_WEB_QUERY = re.compile(
    _ASKING + r"(?:"
    r"(?:search|look|check)\s+(?:on\s+)?(?:the\s+)?(?:web|internet|online)\s+"
    r"(?:for|about|on)\s+(?P<a>.+)"
    r"|(?:do\s+|run\s+)?(?:an?\s+)?(?:web|internet|online)\s+search\s*(?:for|about|on|:)?\s*(?P<b>.+)"
    r"|google\s+(?:search\s+)?(?:for\s+)?(?!" + _GOOGLE_PRODUCT + r")(?P<c>.+)"
    r"|(?:look\s+up|search\s+for|search|find)\s+(?P<d>.+?)\s+(?:online|on\s+the\s+(?:web|internet)"
    r"|on\s+google|with\s+google|using\s+google)"
    r")\s*[?.!]*\s*$",
    re.IGNORECASE | re.DOTALL,
)
# What is the owner's own never goes to a search engine: their files, mail, calendar, notes and
# what they asked vesper before (documents/capability-expansion.md, "web.search").
_OWN_THINGS = re.compile(
    r"\b(?:my|our)\s+(?:own\s+)?(?:files?|documents?|docs|folders?|downloads|desktop|notes|"
    r"computer|pc|laptop|drive|disk|emails?|e-mails?|mail|inbox|calendar|messages|chats?|"
    r"history|reminders|tasks|photos|pictures)\b"
    r"|\bwhat\s+(?:did|have)\s+i\s+(?:ask|say|tell|write)|\byou\s+told\s+me\b",
    re.IGNORECASE,
)


# ------------------------------------------------ gcal.* (2026-10-09; core/eventwords.py)
# Words-only sources a calendar change needs; the others fill its parameters.
CALENDAR_NEEDS = frozenset({
    "event_title_in_request", "event_to_move_in_request", "event_to_cancel_in_request",
})  # fmt: skip
CALENDAR_SOURCES = CALENDAR_NEEDS | {
    "event_start_in_request", "event_minutes_in_request", "attendees_in_request",
    "new_time_in_request",
}  # fmt: skip
_WHEN = 'say when: a day, and a time with am or pm (such as "on friday at 10am")'


def _calendar_value(source: str, name: str, text: str) -> tuple[Any, str, str]:
    from vesper.core import eventwords

    if source in ("event_to_move_in_request", "new_time_in_request"):
        move = eventwords.move_asked(text)
        if move is None:
            return None, "", f"the request names no event to move ({name})"
        if source == "new_time_in_request":
            return move.to, f"{name}: {move.to!r}", ""
        return move.event, f"{name}: {move.event!r}", ""
    if source == "event_to_cancel_in_request":
        found = eventwords.cancel_ref(text)
        if found is None:
            return None, "", f"the request names no event to cancel ({name})"
        return found, f"{name}: {found!r}", ""
    event = eventwords.new_event(text)
    if event is None:
        return None, "", f"the request names no event to make ({name})"
    if source == "event_title_in_request":
        if not event.title:
            return None, "", f"say what the event is ({name})"
        return event.title, f"{name}: {event.title!r}", ""
    if source == "event_start_in_request":
        if event.start is None:
            return None, "", "; ".join(event.notes) or _WHEN
        return event.start.iso(), f"{name}: {event.start.label()}", ""
    if source == "event_minutes_in_request":
        if event.minutes is None:
            return None, "", f"no length was said ({name})"  # the default: an hour
        return event.minutes, f"{name}: {event.minutes} minutes", ""
    if not event.attendees:  # attendees_in_request
        return None, "", f"nobody else is named ({name})"
    return list(event.attendees), f"{name}: {', '.join(event.attendees)}", ""


# ------------------------------------------------ gmail.* (2026-10-09; core/mailwords.py)
# A draft's words are never a send's, and a send's never a draft's: each capability has its own
# sources, so "draft an email ..." can never reach gmail.send.
MAIL_NEEDS = frozenset({
    "mail_query_in_request", "mail_read_in_request", "draft_to_in_request", "send_to_in_request",
    "email_brief_in_request",  # mail.compose: an email asked for, with no words to send in it
})  # fmt: skip
MAIL_SOURCES = MAIL_NEEDS | {
    "draft_subject_in_request", "draft_body_in_request", "send_draft_in_request",
    "send_subject_in_request", "send_body_in_request",
    # 2026-10-10 (mail.compose, mail.revise, mail.show_draft): who an email vesper writes is
    # for, and which kept draft the words (or the session's focus) mean.
    "compose_to_in_request", "draft_ref_in_request",
}  # fmt: skip
_SAYS = 'say what it says: after "saying", a colon, or in quotes'


def _mail_named(source: str, text: str, focus: int | None = None) -> bool:
    """A draft or a send is offered only with the words to send, or a kept draft to send:
    "write an email to bob asking for leave" gives no words, so a model writes it
    (mail.compose, 2026-10-10) rather than a draft or a send asking for them."""
    from vesper.core import mailwords

    if source == "mail_query_in_request":
        return mailwords.search_asked(text) is not None
    if source == "mail_read_in_request":
        return mailwords.read_asked(text) is not None
    if source == "email_brief_in_request":
        return mailwords.asks_for_written_email(text)
    compose = mailwords.compose_asked(text, allow_contacts=True)
    if source == "draft_to_in_request":
        return compose is not None and not compose.send and bool(compose.body)
    if mailwords.send_draft_asked(text, focus) is not None:
        return True
    return compose is not None and compose.send and bool(compose.body)


def _mail_value(
    source: str, name: str, text: str, focus: int | None = None
) -> tuple[Any, str, str]:
    from vesper.core import mailwords

    if source in ("mail_query_in_request", "mail_read_in_request"):
        asked = (mailwords.search_asked if source == "mail_query_in_request"
                 else mailwords.read_asked)(text)  # fmt: skip
        if asked is None:
            return None, "", f"the request does not ask for your mail ({name})"
        return asked.query, f"{name}: {asked.query or '(everything, newest first)'}", ""
    if source == "send_draft_in_request":
        which = mailwords.send_draft_asked(text, focus)
        if which is None:
            return None, "", f"no draft is named ({name})"
        return which, f"{name}: {which or 'the newest kept'}", ""
    if source == "draft_ref_in_request":
        which = mailwords.draft_ref(text, focus)
        if which is None:
            return None, "", f"which draft? say its number, like draft 2 ({name})"
        return which, f"{name}: {which or 'the newest kept'}", ""
    if source == "email_brief_in_request":  # the whole request is the brief
        return text, f"{name}: the request itself", ""
    if source == "compose_to_in_request":
        composed = mailwords.compose_asked(text, allow_contacts=True)
        people = list(composed.to if composed else mailwords.recipients(text))
        # A descriptive writing brief can intentionally precede choosing recipients (the
        # existing "write an email to the team ..." flow). A proper name or explicit alias
        # is resolved first; a role-only brief stays unaddressed and can never be sent as-is.
        if people and all(re.match(r"contact:(?:the|my|our)\s+", p, re.IGNORECASE) for p in people):
            people = []
        if not people:
            return None, "", f"nobody was named ({name}); say who later: send it to ..."
        return people, f"{name}: {', '.join(people)}", ""
    compose = mailwords.compose_asked(text, allow_contacts=True)
    wanted_send = source.startswith("send_")
    if compose is None or compose.send != wanted_send:
        return None, "", f"the request names no message ({name})"
    part = source.split("_")[1]  # to | subject | body
    if part == "to":
        return list(compose.to), f"{name}: {', '.join(compose.to)}", ""
    if part == "subject":
        if not compose.subject:
            return None, "", f"no subject was said ({name})"
        return compose.subject, f"{name}: {compose.subject!r}", ""
    if not compose.body:
        return None, "", _SAYS
    return compose.body, f"{name}: {len(compose.body)} characters", ""


def web_query(text: str) -> str | None:
    """The words to search the web for, or None when the request does not ask for that."""
    from vesper.core.browserwords import BROWSER_CUE

    found = _WEB_QUERY.match(text)
    if found is None or _OWN_THINGS.search(text) or BROWSER_CUE.search(text):
        return None
    words = next(group for group in found.groups() if group is not None)
    words = re.sub(r"\s+(?:please|for\s+me)\s*$", "", words.strip(), flags=re.IGNORECASE)
    words = words.strip(" .,;:!?\"'“”‘’").strip()
    return words or None


# An owner/name (a GitHub repository, a Hugging Face model): written out, or read from a
# github.com or huggingface.co address — with a scheme ("https://github.com/...") or
# without one, since that is how people actually type it ("clone github.com/owner/name").
# The domain itself is still required, so this never matches a bare file path
# ("docs/readme.md") the way the generic owner/name token below deliberately can elsewhere.
# The domain must stand on its own (Phase 5 review, 2026-10-04): "gist.github.com/user/<id>"
# or "docs.github.com/en/..." is not a repository, and neither is a site page whose first
# segment is reserved ("huggingface.co/datasets/owner/name", "github.com/orgs/x/...").
_REPO_URL = re.compile(
    r"(?:https?://)?(?<![\w.-])(?:www\.)?(?:github\.com|huggingface\.co)/"
    r"(?!(?:datasets|spaces|docs|blog|models|organizations|orgs|settings|topics|features|"
    r"marketplace|sponsors|collections|explore|login|join|notifications|pricing)/)"
    r"([\w.-]+)/([\w.-]+)",
    re.IGNORECASE,
)
_REPO_TOKEN = re.compile(
    r"(?<![\w./\\:-])([A-Za-z0-9][\w.-]{0,38})/([A-Za-z0-9][\w.-]{0,99})(?![\w/\\])"
)
_FILE_ENDING = re.compile(
    r"\.(?:md|txt|py|js|ts|json|ya?ml|toml|pdf|docx?|xlsx?|pptx?|csv|html?|png|jpe?g|zip)$",
    re.IGNORECASE,
)


def _repo_ids(text: str) -> list[str]:
    found: list[str] = []
    for match in _REPO_URL.finditer(text):
        name = match.group(2).removesuffix(".git")
        found.append(f"{match.group(1)}/{name}")
    without_urls = _REPO_URL.sub(" ", _URL.sub(" ", text))
    for match in _REPO_TOKEN.finditer(without_urls):
        owner, name = match.group(1), match.group(2).rstrip(".")
        if _FILE_ENDING.search(name) or owner.lower() in {"and", "or", "either"}:
            continue
        found.append(f"{owner}/{name}")
    return list(dict.fromkeys(found))


# A web address written out: with a scheme, or starting "www.". Closing punctuation and
# brackets are the sentence's, not the address's.
_URL = re.compile(r"""\b(?:https?://|www\.)[^\s<>"'“”]+""", re.IGNORECASE)
_URL_TRAILING = ".,;:!?)]}>'\""


def _urls_in(text: str) -> list[str]:
    """Every distinct web address in ``text``, in order; "www." gains ``https://``."""
    found: list[str] = []
    for match in _URL.finditer(text):
        url = match.group()
        while url and url[-1] in _URL_TRAILING:
            if url[-1] == ")" and url.count("(") >= url.count(")"):
                break  # ".../Python_(language)" keeps its own bracket
            url = url[:-1]
        if url.lower().startswith("www."):
            url = f"https://{url}"
        if url not in found:
            found.append(url)
    return found


# A paper named by identifier: arXiv ("1706.03762", "arXiv:1706.03762v5", "hep-th/9901001")
# or a DOI. Addresses are read first, so an id inside an arXiv address is not counted twice.
# A sentence's full stop after the id is not part of it ("notes from arXiv 1706.03762.", as
# speech-to-text writes it; audit 2026-10-10): only a "." followed by more of a word is.
_ARXIV_ID = re.compile(
    r"(?<![\w./])(?:arxiv:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)"
    r"(?!\w|\.\w|/)",
    re.IGNORECASE,
)
_ARXIV_ADDRESS = re.compile(r"arxiv\.org/(?:abs|pdf|html)/([^\s?#]+?)(?:\.pdf)?/?$", re.IGNORECASE)
# "arxiv.org/abs/2106.09685" written without https:// (notes.compose's own example; audit
# 2026-10-10: it named no paper, so notes.compose was held back and paper.fetch ran instead).
_ARXIV_BARE = re.compile(
    r"(?<![\w./])(?:www\.)?arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?(?!\w)",
    re.IGNORECASE,
)
_DOI_ID = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>]+")


def _papers_in(text: str) -> list[str]:
    """Every distinct paper ``text`` names: arXiv ids and addresses, DOIs, other addresses.

    Deliberately not a guess at a title: "the attention paper" names nothing, and a
    question is better than the wrong paper.
    """
    found: list[str] = []
    seen: set[str] = set()

    def add(shown: str, key: str) -> None:
        if key not in seen:
            seen.add(key)
            found.append(shown)

    for url in _urls_in(text):
        arxiv = _ARXIV_ADDRESS.search(url)
        add(url, _arxiv_key(arxiv.group(1)) if arxiv else url)
    rest = _URL.sub(" ", text)
    for match in _ARXIV_BARE.finditer(rest):
        add(f"https://arxiv.org/abs/{match.group(1)}", _arxiv_key(match.group(1)))
    rest = _ARXIV_BARE.sub(" ", rest)
    for match in _ARXIV_ID.finditer(rest):
        add(f"arXiv:{match.group(1)}", _arxiv_key(match.group(1)))
    for match in _DOI_ID.finditer(rest):
        doi = match.group().rstrip(_URL_TRAILING)
        add(doi, doi.lower())
    return found


def _arxiv_key(identifier: str) -> str:
    """One paper whatever its version: 1706.03762 and 1706.03762v5 are the same request."""
    return "arxiv:" + re.sub(r"v\d+$", "", identifier.lower())


def _infer_source(prop: dict) -> str | None:
    """No ``source`` in the spec: derive one from the shape of the property."""
    if prop.get("format") in {"file-path", "dir-path"}:
        return "path_in_request"
    if prop.get("format") == "url":
        return "url_in_request"
    if prop.get("enum"):
        return "format_in_request"
    return None


# ------------------------------------------------------------------ paths
@dataclass(slots=True)
class _Paths:
    """Paths named in the request, handed out in the order they were written."""

    found: list[Path]
    rejected: list[str]  # named, but not on disk: reported, never silently dropped
    consumed: set[str]  # the raw text of every path-like token, for format matching

    def take(self, *, directory: bool) -> Path | None:
        for position, candidate in enumerate(self.found):
            if candidate.is_dir() == directory:
                return self.found.pop(position)
        return None


def _paths_in(text: str, cwd: Path) -> _Paths:
    found: list[Path] = []
    rejected: list[str] = []
    consumed: set[str] = set()
    for match in _PATH_LIKE.finditer(text):
        raw = (match.group(1) or match.group(2) or "").rstrip(_TRAILING)
        if not raw or raw in consumed:
            continue
        consumed.add(raw)
        candidate = Path(raw)
        resolved = candidate if candidate.is_absolute() else (cwd / candidate)
        if resolved.exists():
            found.append(resolved.resolve())
        else:
            rejected.append(raw)
    return _Paths(found=found, rejected=rejected, consumed=consumed)


# ------------------------------------------------------------------ formats
@dataclass(slots=True)
class _Formats:
    values: list[str]
    words: dict[str, str]

    def word_for(self, value: str) -> str:
        return self.words.get(value, value)


def _formats_in(text: str, path_tokens: set[str]) -> _Formats:
    """Format words in the request, ignoring the extensions of paths it names.

    "convert report.pdf to word" mentions pdf only as the *source*, so counting it
    would make the request look ambiguous and send a clear ask back as a question.
    """
    cleaned = text
    for token in path_tokens:
        cleaned = cleaned.replace(token, " ")
    lowered = f" {cleaned.lower()} "

    destination: list[tuple[int, str, str]] = []
    conjoined: list[tuple[int, str, str]] = []
    anywhere: list[tuple[int, str, str]] = []
    for word, value in FORMAT_WORDS.items():
        for match in re.finditer(rf"(?<![\w.]){re.escape(word)}(?![\w])", lowered):
            before = lowered[: match.start()].rstrip()
            preceded_by = before.rsplit(" ", 1)[-1] if before else ""
            if preceded_by in DESTINATION_WORDS:
                destination.append((match.start(), value, word))
            elif preceded_by in CONJUNCTIONS:
                conjoined.append((match.start(), value, word))
            else:
                anywhere.append((match.start(), value, word))

    if destination:
        first = min(position for position, _, _ in destination)
        chosen = destination + [item for item in conjoined if item[0] > first]
    else:
        chosen = anywhere + conjoined
    chosen.sort()
    # Longest match wins at the same position: "word document" over "word".
    values: list[str] = []
    words: dict[str, str] = {}
    seen_positions: set[int] = set()
    for position, value, word in chosen:
        if position in seen_positions:
            continue
        seen_positions.add(position)
        values.append(value)
        words.setdefault(value, word)
    return _Formats(values=values, words=words)
