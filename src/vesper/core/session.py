"""Cross-task session state and the reference ladder (plan sections 8 and 19).

Without this, "open it" after a conversion, or "do that again with notes.md", fails and the
person retypes paths. The ladder (orchestration skill section 2):

| Level | Handles | Method here |
|---|---|---|
| 1 | "it", "that", "this file", "the result" | rules over the session's recent artifacts |
| 2 | "again", "do the same for X" | the last request's capability and parameters, X substituted |
| 3 | "the report", "my slides" | the recent artifacts' names and types (corpus: Phase 5) |
| 4 | ambiguous, or nothing matches | **one question; never a guessed path** |

**The session is read from the trace store**, not kept in a second store: a request's rows
already say what it read (``params_json``), what it made (``output_text``, the result) and
where a copy went (``workspace.deliver`` child rows). So a one-shot command and the prompt share
one session (the trace session: same entry point, gaps under 30 minutes), and ``vesper forget``
of a request takes it out of the session too. Only live, executed, top-level requests count.

**Never a guess.** A reference binds only when exactly one existing path fits; two or more are
a question listing them; a path that has gone is not offered. A value vesper picked from the
session is always shown, and for an ACTION the confirmation gate asks every time (``--yes``
cannot cover it): the person sees the exact path before anything of theirs changes. Every
binding is recorded in ``decision_detail.references`` (parameter, level, where it came from;
the value itself is in ``params_json``), so ``vesper trace --explain`` shows it.

Rules only, no model (invariant 5): the cue check is a regular expression run on every
request (well under 0.1 ms); the store is read only when a cue is present and a path is
missing.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

MAX_REQUESTS = 10  # the last ten executed requests of the session
MAX_ARTIFACTS = 20  # plan section 8: recent_artifacts, last 20
_PATH_FORMATS = frozenset({"file-path", "dir-path"})
_EXISTING_SOURCES = frozenset({"path_in_request", "existing_path_in_request", "folder_in_request",
                               "file_to_phone_in_request"})  # fmt: skip
# Where an artifact came from, in the order a pronoun prefers them: the copy the person has,
# then what vesper made, then what it read.
_KIND_ORDER = ("copy", "output", "input")

# Level 1: a pronoun or a phrase that points at something just made or used.
_POINTER = re.compile(
    r"\b(?:it|this|that|them|these|those|the same(?: file| one)?|the (?:result|output|"
    r"last one|last file|new one|new file|file you (?:just )?(?:made|created|wrote|converted)))\b",
    re.IGNORECASE,
)
# Level 3: "the report", "my slides", "that word document": up to two words and a noun.
_NOUN_PHRASE = re.compile(
    r"\b(?:the|my|that|this|those|these)\s+(?=((?:[\w-]+\s+){0,2}[\w-]+))", re.IGNORECASE
)
# What a type word means, by extension (a folder word means a directory).
TYPE_WORDS: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "word": (".docx", ".doc"),
    "docx": (".docx",),
    "document": (".docx", ".doc", ".odt", ".pdf", ".md", ".txt", ".rtf"),
    "doc": (".docx", ".doc"),
    "spreadsheet": (".xlsx", ".xls", ".csv", ".ods"),
    "workbook": (".xlsx", ".xls", ".ods"),
    "sheet": (".xlsx", ".xls", ".csv", ".ods"),
    "excel": (".xlsx", ".xls"),
    "csv": (".csv",),
    "presentation": (".pptx", ".ppt", ".odp"),
    "deck": (".pptx", ".ppt", ".odp"),
    "slides": (".pptx", ".ppt", ".odp"),
    "powerpoint": (".pptx", ".ppt"),
    "markdown": (".md",),
    "notes": (".md", ".txt", ".docx"),
    "image": (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"),
    "picture": (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"),
    "photo": (".png", ".jpg", ".jpeg", ".heic", ".webp"),
    "screenshot": (".png", ".jpg", ".jpeg"),
}
_FOLDER_WORDS = frozenset({"folder", "directory"})
_FILE_WORDS = frozenset({"file", "one", "result", "output", "same", "last", "new"})
_STOP = frozenset({
    "the", "my", "that", "this", "those", "these", "a", "an", "and", "or", "to", "into",
    "in", "on", "as", "of", "for", "with", "from", "it", "file", "files", "same", "one",
    "again", "please", "then", "also", "too", "new", "last", "result", "output", "text",
})  # fmt: skip

# Level 2: the whole request asks to repeat. Anchored, so "convert it again as pdf" (a new
# request that happens to say "again") goes through ordinary resolution instead.
_REPEAT = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:do|run|repeat)\s+(?:it|that|this|the same(?:\s+thing)?)(?:\s+again)?"
    r"|again|same again|do the same(?:\s+thing)?|repeat(?:\s+(?:that|it|the last(?:\s+one)?))?"
    r"|same"
    r")"
    r"(?:\s+(?:for|with|on|to)\s+(?P<target>.+?))?"
    r"(?:\s+too|\s+as well|\s+please)?\s*[.!]?\s*$",
    re.IGNORECASE,
)


# ------------------------------------------------------------------ state
@dataclass(frozen=True, slots=True)
class Artifact:
    path: str
    kind: str  # copy | output | input
    trace_id: str
    capability: str


@dataclass(frozen=True, slots=True)
class PastRequest:
    trace_id: str
    capability: str
    params: dict[str, Any]
    ts: float
    artifacts: tuple[Artifact, ...]
    outcome: str = "executed"  # or dry_run: decided and shown, not run ("do it" runs it)
    draft: int | None = None  # the kept email draft it wrote, showed or changed (2026-10-10)

    def visible(self) -> tuple[Artifact, ...]:
        """What the person has from this request: a copy stands in for the output it copies."""
        copies = tuple(a for a in self.artifacts if a.kind == "copy")
        outputs = tuple(a for a in self.artifacts if a.kind == "output")
        inputs = tuple(a for a in self.artifacts if a.kind == "input")
        return copies + inputs if copies else outputs + inputs


@dataclass(frozen=True, slots=True)
class SessionState:
    session_id: str
    requests: tuple[PastRequest, ...]  # newest first

    @property
    def recent_artifacts(self) -> tuple[Artifact, ...]:
        """Newest first, one entry per path, at most 20 (plan section 8)."""
        seen: set[str] = set()
        found: list[Artifact] = []
        for past in self.requests:
            for artifact in sorted(past.visible(), key=lambda a: _KIND_ORDER.index(a.kind)):
                if artifact.path not in seen:
                    seen.add(artifact.path)
                    found.append(artifact)
        return tuple(found[:MAX_ARTIFACTS])

    @property
    def recent_capabilities(self) -> tuple[str, ...]:
        return tuple(past.capability for past in self.requests)


def load_session(store: Any, session_id: str | None, registry: Any) -> SessionState:
    """The session's recent executed requests and their artifacts, from the trace store."""
    if not session_id:
        return SessionState("", ())
    rows = store.session_requests(session_id, MAX_REQUESTS)
    copies = store.delivered_copies([row["id"] for row in rows])
    requests = []
    for row in rows:
        spec = registry.by_id.get(row["matched_capability"])
        params = row.get("params_json") or {}
        artifacts: list[Artifact] = []
        capability = row["matched_capability"]
        for destination, name in copies.get(row["id"], ()):
            artifacts.append(Artifact(str(Path(destination) / name), "copy", row["id"], capability))
        draft = None
        if spec is not None and row.get("outcome") == "executed":
            result = _result(row.get("output_text"))
            for key in ("draft_id", "draft_number"):  # mail.* and gmail.draft
                if isinstance(result.get(key), int) and not isinstance(result.get(key), bool):
                    draft = result[key]
                    break
            for name, prop in spec.output_schema.get("properties", {}).items():
                value = result.get(name)
                if isinstance(value, str) and _is_path_property(prop, output=True):
                    artifacts.append(Artifact(value, "output", row["id"], capability))
        if spec is not None:  # what it read: a dry run's inputs are real paths too
            for name, prop in spec.input_schema.get("properties", {}).items():
                value = params.get(name)
                if isinstance(value, str) and _is_path_property(prop, output=False):
                    artifacts.append(Artifact(value, "input", row["id"], capability))
        requests.append(
            PastRequest(
                row["id"], row["matched_capability"], params, row["ts"], tuple(artifacts),
                row.get("outcome") or "executed", draft,
            )
        )  # fmt: skip
    return SessionState(session_id, tuple(requests))


def draft_in_focus(state: SessionState) -> tuple[int, str] | None:
    """The draft "it" means: the one the newest request of this conversation wrote, showed or
    changed, and that request's trace id; None when the newest request was about anything else.
    Only the newest: "make it shorter" after a file conversion is never about an email."""
    if not state.requests:
        return None
    newest = state.requests[0]
    if newest.outcome != "executed" or newest.draft is None:
        return None
    return newest.draft, newest.trace_id


# ------------------------------------------------------------------ levels 1 and 3
@dataclass(frozen=True, slots=True)
class Binding:
    """A parameter filled from the session: shown to the person, recorded in the trace."""

    parameter: str
    value: str
    level: int  # 1 pointer, 2 repeat, 3 name or type
    rung: str  # where it came from, e.g. "recent_artifacts[1]" or "the last request"
    from_trace: str
    kind: str  # copy | output | input | repeat | draft | result | file (the reader's frame)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``decision_detail.references``: never the path (it is in ``params_json``)."""
        return {
            "parameter": self.parameter,
            "level": self.level,
            "rung": self.rung,
            "from_trace": self.from_trace,
            "kind": self.kind,
        }

    def describe(self) -> str:
        if self.parameter == "*":
            return f"the last request again: {self.value} (request {self.from_trace[:8]})"
        what = {
            "copy": "the copy you have",
            "output": "the file vesper made",
            "input": "the file vesper used",
            "repeat": "the same value as last time",
            "draft": "the draft the last request was about",
            "result": "an item of your last results",
            "file": "the last file vesper read or made",
        }[self.kind]
        return f"{self.parameter} = {self.value} ({what}, from request {self.from_trace[:8]})"


def refers(text: str) -> bool:
    """True when the request points at something without naming it (level 1 or 3 cue)."""
    return bool(_POINTER.search(text) or _nouns(text))


def resolve_references(
    spec: Any, extraction: Any, text: str, state: SessionState
) -> tuple[Any, tuple[Binding, ...]]:
    """Fill missing existing-path parameters from the session, or say exactly why not.

    Returns the extraction (values added, or the missing value's problem replaced by the one
    question to ask) and the bindings made. Only parameters the rules found no path for are
    considered; a path the person named that is not on disk is never replaced by a guess.
    """
    properties = spec.input_schema.get("properties", {})
    params = dict(extraction.params)
    missing, problems, notes = [], [], list(extraction.notes)
    bindings: list[Binding] = []
    used: set[str] = set(str(value) for value in params.values() if isinstance(value, str))
    for name, problem in zip(extraction.missing, extraction.problems, strict=False):
        prop = properties.get(name, {})
        if not _references_allowed(prop, problem):
            missing.append(name)
            problems.append(problem)
            continue
        found = _bind(name, prop, text, state, used)
        if isinstance(found, Binding):
            params[name] = found.value
            used.add(found.value)
            bindings.append(found)
            notes.append(f"{name}: {found.value} (from the session, {found.rung})")
        else:
            missing.append(name)
            problems.append(found or problem)
    return (
        replace(
            extraction,
            params=params,
            missing=tuple(missing),
            problems=tuple(problems),
            notes=tuple(notes),
        ),
        tuple(bindings),
    )


def _bind(
    name: str, prop: dict, text: str, state: SessionState, used: set[str]
) -> Binding | str | None:
    """One binding, one question, or None (no cue, nothing in the session)."""
    wants_dir = prop.get("format") == "dir-path" or prop.get("source") == "folder_in_request"
    files_only = prop.get("only") == "file"
    nouns = _nouns(text)
    if nouns:
        # Level 3: every artifact of the session that the words describe.
        candidates = [
            (index, artifact)
            for index, artifact in enumerate(state.recent_artifacts, start=1)
            if artifact.path not in used
            and _fits(artifact.path, wants_dir, files_only)
            and _described(artifact.path, nouns)
        ]
        if len(candidates) == 1:
            _, artifact = candidates[0]
            return Binding(name, artifact.path, 3, _rung(state, artifact.path),
                           artifact.trace_id, artifact.kind)  # fmt: skip
        if candidates:
            return _which(name, [artifact.path for _, artifact in candidates])
        if not _POINTER.search(text):
            return None
    if not _POINTER.search(text):
        return None
    # Level 1: the newest request with anything that fits, what it made before what it read.
    for past in state.requests:
        fitting: dict[str, list[Artifact]] = {kind: [] for kind in _KIND_ORDER}
        for artifact in past.visible():
            if artifact.path not in used and _fits(artifact.path, wants_dir, files_only):
                fitting[artifact.kind].append(artifact)
        for kind in _KIND_ORDER:
            group = list({artifact.path: artifact for artifact in fitting[kind]}.values())
            if len(group) == 1:
                artifact = group[0]
                return Binding(name, artifact.path, 1, _rung(state, artifact.path),
                               artifact.trace_id, artifact.kind)  # fmt: skip
            if len(group) > 1:
                return _which(name, [artifact.path for artifact in group])
    return (
        "nothing in this session fits: "
        + ("name the folder" if wants_dir else "name the file")
        + f" for {name}"
    )


def _rung(state: SessionState, path: str) -> str:
    """Where in the session a path sits, as the explorer shows it: recent_artifacts[1] first."""
    for position, artifact in enumerate(state.recent_artifacts, start=1):
        if artifact.path == path:
            return f"recent_artifacts[{position}]"
    return "the session"


def _which(name: str, paths: Sequence[str]) -> str:
    shown = ", ".join(paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")
    return f"the request could mean more than one file for {name} ({shown}): say which"


def _references_allowed(prop: dict, problem: str) -> bool:
    """Only an existing file or folder the request pointed at without naming one."""
    from vesper.core.parameters import UNSPECIFIED, _infer_source

    source = prop.get("source") or _infer_source(prop)
    if source not in _EXISTING_SOURCES:
        return False
    return problem.startswith(("the request names no", UNSPECIFIED)) and ":" not in problem


def _fits(path: str, wants_dir: bool, files_only: bool) -> bool:
    candidate = Path(path)
    if wants_dir:
        return candidate.is_dir()
    if files_only:
        return candidate.is_file()
    return candidate.exists()


def _nouns(text: str) -> tuple[tuple[str, ...], ...]:
    """Each "the/my/that ..." phrase's describing words, read up to the first word that
    describes nothing ("the pdf to word" is the pdf; "the budget report" is both words)."""
    phrases: list[tuple[str, ...]] = []
    for match in _NOUN_PHRASE.finditer(text):
        words: list[str] = []
        for word in match.group(1).lower().split():
            if word in _STOP or len(word) < 2:
                break
            words.append(word)
        if words:
            phrases.append(tuple(words))
    return tuple(phrases)


def _described(path: str, phrases: Sequence[tuple[str, ...]]) -> bool:
    """One phrase describes the file fully: each word its type or a word of its name."""
    candidate = Path(path)
    stem_words = set(re.split("[^a-z0-9]+", candidate.stem.lower())) - {""}
    suffix = candidate.suffix.lower()

    def fits(word: str) -> bool:
        if word in _FOLDER_WORDS:
            return candidate.is_dir()
        if word in TYPE_WORDS:
            return suffix in TYPE_WORDS[word]
        return word in stem_words or word.rstrip("s") in stem_words

    return any(all(fits(word) for word in phrase) for phrase in phrases)


def _is_path_property(prop: dict, *, output: bool) -> bool:
    if prop.get("format") in _PATH_FORMATS:
        return True
    return output and prop.get("type") == "file"


def _result(output_text: Any) -> dict[str, Any]:
    if not isinstance(output_text, str):
        return {}
    try:
        value = json.loads(output_text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


# ------------------------------------------------------------------ level 2
@dataclass(frozen=True, slots=True)
class Repeat:
    """The last request again, perhaps with a different file: a dispatch without resolving."""

    spec: Any
    params: dict[str, Any]
    from_trace: str
    bindings: tuple[Binding, ...]
    # The repeated request's own parameters, before a file was substituted: what the goal's
    # checks compare with ("do the same for X" sums the column it summed before; W01).
    earlier: dict[str, Any] = field(default_factory=dict)


def asks_to_repeat(text: str) -> bool:
    return bool(_REPEAT.match(text))


def repeat_request(text: str, state: SessionState, registry: Any, cwd: Path) -> Repeat | str:
    """The request to repeat, or the one question to ask instead."""
    match = _REPEAT.match(text)
    target = (match.group("target") or "").strip() if match else ""
    last = next(iter(state.requests), None)
    if last is None:
        return "there is nothing in this session to do again: say what you want done"
    spec = registry.by_id.get(last.capability)
    if spec is None or str(spec.status) != "ACTIVE" or spec.intent.step_only:
        return f"{last.capability} cannot run now, so the last request cannot be repeated"
    if any(_masked(value) for value in last.params.values()):
        return "the last request held something vesper does not keep: type it again in full"
    params = dict(last.params)
    bindings: list[Binding] = []
    if target:
        from vesper.core.parameters import _paths_in

        named = _paths_in(target, cwd)
        if named.rejected and not named.found:
            return f"{named.rejected[0]} is not in {cwd}"
        if len(named.found) != 1:
            return "say which one file or folder to do it with"
        new = named.found[0]
        slots = [
            name
            for name, prop in spec.input_schema.get("properties", {}).items()
            if _is_path_property(prop, output=False)
            and (prop.get("source") or "path_in_request") in _EXISTING_SOURCES
            and (prop.get("format") == "dir-path") == new.is_dir()
        ]
        if len(slots) != 1:
            return f"{spec.id} takes more than one file, so say the whole request again"
        params[slots[0]] = str(new)
        bindings.append(Binding(slots[0], str(new), 2, "the last request, with the file you named",
                                last.trace_id, "repeat"))  # fmt: skip
    for name, prop in spec.input_schema.get("properties", {}).items():
        value = params.get(name)
        if prop.get("must_exist") and isinstance(value, str) and not Path(value).exists():
            return f"{value} is no longer there, so the last request cannot be repeated as it was"
    if not bindings:
        bindings.append(Binding("*", last.capability, 2, "the last request", last.trace_id,
                                "repeat"))  # fmt: skip
    return Repeat(spec, params, last.trace_id, tuple(bindings), dict(last.params))


def _masked(value: Any) -> bool:
    return isinstance(value, str) and ("[REDACTED" in value or "[PII:" in value)
