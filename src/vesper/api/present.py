"""An outcome as data the page renders: the terminal's report, decision for decision (2026-10-04).

``cli/request._report`` decides what a person is told about each way a request can end, and
``_print_displayed`` renders each output field by the ``display`` its spec declares. This module
makes the same decisions as data, so the page says what the terminal says: the same headline
for every status, the gate's plan row for row (``gate_view``), and every output field under its
declared ``display``, which the page renders with **one component per display value, never one
per capability** (invariant 4: nothing here branches on a capability's id or class). Hidden
fields stay hidden; a file is a path. The tests hold each headline to the terminal's own words.

Nothing here runs anything or reads a store: it reads the outcome ``run_request`` returned.
"""

import re
from pathlib import Path
from typing import Any

# The terminal's own helpers, imported rather than copied so the two can never drift apart.
from vesper.cli.request import (
    WISH_NOTE,
    _changes_folder,
    _common_folder,
    _folder_of,
    _headline,
    _purpose,
    _relative_to,
    _routed_to_a_model,
)
from vesper.safety.confirm import headline as gate_headline

CANDIDATES = 3  # the person picks from the top three, as at the terminal


def jsonable(value: Any) -> Any:
    """Plain JSON values: paths and other objects as their text."""
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [jsonable(item) for item in value]
    if value is None or isinstance(value, bool | int | float | str):
        return value
    return str(value)


# ------------------------------------------------------------------ the gate
def gate_view(gate: Any) -> dict[str, Any]:
    """The gate's plan, exactly as ``print_gate`` prints it (no limit, as a dry run shows it)."""
    base = _common_folder(gate)
    rows: list[list[str]] = []
    if base is not None:
        rows.append(["in", base])
    for label, items in (
        ("reads", gate.reads),
        ("opens", gate.opens),
        ("acts", getattr(gate, "acts", ())),
        ("writes", gate.writes),
        ("sends", gate.sends),
    ):
        if base is not None and label == "reads":
            continue  # the folder itself, already shown
        rows.extend([label, _relative_to(item, base)] for item in items)
    rows.extend(["runs", line] for line in getattr(gate, "runs", ()) or ())
    if getattr(gate, "code", ""):
        rows.append(["code", gate.code])  # the page draws it as code, whole
    rows.append(["undo", gate.undo])
    rows.append(["cost", gate.cost])
    return {
        "capability": gate.capability,
        "headline": gate_headline(gate),
        "title": approval(gate)[0],
        "yes": approval(gate)[1],
        "no": approval(gate)[2],
        "summary": approval_rows(gate),
        "reasons": list(gate.reasons),
        "rows": rows,
        "required": bool(gate.required),
        "always": bool(gate.always),
        "reversible": bool(gate.reversible),
        "level": str(gate.level),
    }


KINDS = {".docx": "Word", ".xlsx": "Excel", ".pptx": "PowerPoint", ".pdf": "PDF",
         ".md": "Markdown", ".txt": "text", ".csv": "CSV", ".json": "JSON", ".py": "Python",
         ".html": "web page", ".png": "image", ".jpg": "image"}  # fmt: skip
_CREATE = re.compile(r"^create file (?P<path>.+?) \(\d+ bytes\)$")
_SENDING = {  # capabilities whose sending is the whole point: their own question and words
    "gmail.send": ("Send the email?", "Send it", "Don't send"),
    "social.post_bluesky": ("Post it publicly on Bluesky?", "Post it", "Don't post"),
    "mcp.call": ("Call the tool on the other server?", "Call it", "Don't call"),
}


def approval(gate: Any) -> tuple[str, str, str]:
    """The approval card's question and its two answers (2026-11-15, the mockups' approval
    card: "Save one new Word file?", "Save the file", "Don't save"), from the gate's own lists
    and never softer than them: a yes only ever does what the rows below it say."""
    writes, acts, opens, sends = (tuple(getattr(gate, name, ()) or ()) for name in
                                  ("writes", "acts", "opens", "sends"))  # fmt: skip
    if gate.capability in _SENDING:
        return _SENDING[gate.capability]
    if writes and gate.capability.startswith(("gh.", "git.")):
        # a change on GitHub or to a repository, said as itself (2026-11-27: starring a
        # repository had asked "Make this change to your files?")
        where = "on GitHub" if gate.capability.startswith("gh.") else "in your repository"
        if len(writes) == 1 and len(writes[0]) <= 60:
            return (f"{writes[0][:1].upper()}{writes[0][1:]} {where}?", "Make the change",
                    "Don't change it")  # fmt: skip
        noun = "this change" if len(writes) == 1 else f"these {len(writes)} changes"
        return f"Make {noun} {where}?", "Make the change", "Don't change it"
    if writes:
        n = len(writes)
        created = [found for item in writes if (found := _CREATE.match(item))]
        if len(created) == n:
            kind = KINDS.get(Path(created[0]["path"]).suffix.lower(), "")
            same = all(Path(c["path"]).suffix.lower() == Path(created[0]["path"]).suffix.lower()
                       for c in created)  # fmt: skip
            noun = f"{kind} file" if kind and same else "file"
            if n == 1:
                return f"Save one new {noun}?", "Save the file", "Don't save"
            return f"Save {n} new {noun}s?", "Save the files", "Don't save"
        if all(item.startswith("make folder ") for item in writes):
            return (("Make one new folder?", "Make it", "Don't make it") if n == 1
                    else (f"Make {n} new folders?", "Make them", "Don't make them"))  # fmt: skip
        if all(item.startswith("send to the Recycle Bin ") for item in writes):
            return (f"Send {'this' if n == 1 else f'these {n}'} to the Recycle Bin?",
                    "Send to the Recycle Bin", "Keep them")  # fmt: skip
        if all(item.startswith(("move ", "rename ")) for item in writes):
            word = "Rename" if all(item.startswith("rename ") for item in writes) else "Move"
            return (f"{word} {'one file' if n == 1 else f'{n} files'}?", f"{word} "
                    f"{'it' if n == 1 else 'them'}", f"Don't {word.lower()}")  # fmt: skip
        if n == 1 and writes[0].startswith("change "):
            name = Path(writes[0][len("change ") :].split(": ", 1)[0]).name
            return f"Change {name}?", "Change it", "Don't change it"
        if n == 1:
            return "Make this change to your files?", "Make the change", "Don't change it"
        return f"Make these {n} changes to your files?", "Make the changes", "Don't change them"
    if acts:
        return (f"Do {'this' if len(acts) == 1 else f'these {len(acts)} steps'} in the app in "
                "front?", "Do it", "Don't")  # fmt: skip
    if opens:
        what = opens[0] if len(opens) == 1 else f"these {len(opens)}"
        return f"Open {what}?", "Open it", "Don't open"
    if getattr(gate, "code", ""):
        return "Run this code in the sealed sandbox?", "Run it", "Don't run it"
    if sends:
        reads = tuple(getattr(gate, "reads", ()) or ())
        if gate.capability == "file.ask" and reads:
            return (f"Send passages of {Path(reads[0]).name} to a model?", "Send them",
                    "Don't send")  # fmt: skip
        return "Send this off this machine?", "Send it", "Don't send"
    return f"Run {gate.capability}?", "Run it", "Don't run it"


def approval_title(gate: Any) -> str:
    return approval(gate)[0]


def approval_rows(gate: Any) -> list[list[str]]:
    """The card's first rows: what runs, what it writes, sends, opens or does, and the way
    back. Everything else (why it asks, reads, the cost) is under "Show every detail"."""
    rows = [["Operation", gate.capability]]
    for item in getattr(gate, "writes", ()) or ():
        made = _CREATE.match(item)
        rows.append(["Writes", f"{made['path']} (new; never over a file)" if made else item])
    for label, name in (("Does", "acts"), ("Opens", "opens"), ("Sends", "sends"),
                        ("Runs", "runs")):  # fmt: skip
        rows.extend([label, item] for item in (getattr(gate, name, ()) or ()))
    if not any(getattr(gate, name, ()) for name in ("writes", "acts", "opens", "sends")):
        rows.append(["Changes", "nothing outside vesper's own folders"])
    elif not getattr(gate, "sends", ()):
        rows.append(["Sends", "Nothing leaves this laptop"])
    rows.append(["Undo", gate.undo])
    return rows


# ------------------------------------------------------------------ an outcome
def present(outcome: Any, *, heard: str | None = None) -> dict[str, Any]:
    """What the page shows for ``outcome``. ``heard``: the words, when the request was spoken
    into the page (a declined "always" request offers to put them in the text box)."""
    view = _present(outcome, heard=heard)
    _with_canvas(outcome, view)
    found = evidence(outcome, view)
    if found:
        view["evidence"] = found
    return view


def _with_canvas(outcome: Any, view: dict[str, Any]) -> None:
    """A model's answer that ended with a picture (core/canvas.py): the picture, checked, drawn
    by the page beside the words it already streamed; one that did not check out, a note."""
    from vesper.core import canvas

    answer = getattr(outcome, "answer", None)
    completion = getattr(getattr(answer, "cascade", None), "completion", None)
    text = getattr(completion, "text", None)
    if getattr(outcome, "status", None) != "answered" or not isinstance(text, str):
        return
    if canvas.FENCE not in text:
        return
    _, shape, why = canvas.extract(text)
    if shape is not None:
        view["canvas"] = shape
    elif why:
        view["canvas_note"] = why


def evidence(outcome: Any, view: dict[str, Any]) -> dict[str, Any]:
    """The page's Evidence level (2026-11-15, documents/ui-next-level-plan.md section 8): what the
    outcome already holds, never recomputed and never a model's account of itself. The named
    checks the verifier ran and how each ended; the request's goal verdict; and the passages an
    answer rests on, numbered as it cites them. Empty when the outcome holds none of these."""
    found: dict[str, Any] = {}
    execution = getattr(outcome, "execution", None)
    verification = getattr(execution, "verification", None)
    if verification is not None and getattr(verification, "runs", ()):
        found["checks"] = [
            {"name": run.name, "outcome": str(run.outcome), "reason": run.reason}
            for run in verification.runs
        ]
    goal = getattr(outcome, "goal", None)
    if goal is not None:
        found["goal"] = {"status": str(goal.status), "summary": goal.summary()}
    sources = [
        field["value"] for field in view.get("fields", ()) if field.get("display") == "sources"
    ]
    if sources and sources[0]:
        found["sources"] = list(sources[0])
        found["passages"] = True  # each may be read again in full (api/views.evidence)
    rows = coverage(outcome)
    if rows:
        found["rows"] = rows
    document = _asked_document(outcome)
    if document is not None:
        found["document"] = document
    return found


def _asked_document(outcome: Any) -> dict[str, Any] | None:
    """The file a file.ask answer is about, for the answer's own actions (ask a follow-up, add
    it to the library). A file handed to the page is kept in vesper's own folder, which the
    library never reads: said, so the page offers the library only for a file on the disk."""
    spec = getattr(getattr(outcome, "resolution", None), "capability", None)
    params = getattr(getattr(outcome, "extraction", None), "params", None) or {}
    if getattr(spec, "id", None) != "file.ask" or not params.get("document"):
        return None
    from vesper.memory import uploads

    path = Path(str(params["document"]))
    kept = uploads.default_dir()
    return {"name": path.name, "path": str(path),
            "uploaded": kept == path.parent.parent or kept in path.parents}  # fmt: skip


GROUNDED_CHECKED = "Every citation names a passage it was given; names and numbers in each sentence"
GROUNDED_NOT_CHECKED = "Whether each passage means what its sentence says: read it to judge"


def _read_words(path: Path, chosen: Any) -> str:
    """What of the file was read, by page for a PDF (the board: "all 12 pages read")."""
    passages = f"all {chosen.total} passage{'s' if chosen.total != 1 else ''}"
    if path.suffix.lower() != ".pdf":
        return f"{chosen.name}: {passages}, on this machine"
    try:
        import pymupdf

        with pymupdf.open(path) as document:
            pages = document.page_count
            empty = sum(1 for page in document if not page.get_text("text").strip())
    except Exception:  # noqa: BLE001 - the pages cannot be counted: the passages are said
        return f"{chosen.name}: {passages}, on this machine"
    if not empty:
        return f"{chosen.name}: all {pages} page{'s' if pages != 1 else ''}, on this machine"
    return (f"{chosen.name}: {pages - empty} of {pages} pages; {empty} without text "
            "(scans) could not be read")  # fmt: skip


def _sent_words(passages: int, executed: str | None, private: bool) -> str:
    """Where the passages went, from the call's own record of the model that answered."""
    count = f"{passages} passage{'s' if passages != 1 else ''}"
    if not executed:
        return "nothing: no model was called"
    provider = executed.split("/", 1)[0]
    if provider == "local" or private:
        return f"{count} to the model on this machine; nothing left it"
    return f"{count} to {PROVIDER_WORDS.get(provider, provider)}"


PROVIDER_WORDS = {"gemini": "Gemini", "groq": "Groq", "anthropic": "Claude", "openai": "OpenAI"}


def _executed_of(found: Any) -> str | None:
    config = getattr(getattr(getattr(found, "call", None), "result", None), "config", None)
    return getattr(config, "executed_id", None)


def coverage(outcome: Any) -> list[list[str]]:
    """What an answer drew on, as the plan's Evidence level states it: what was read, what the
    model was given, what was checked and what was not. Only for answers vesper can say it of:
    a question about a file (file.ask) and an answer from the owner's files. Read from the same
    selection the answer was made from (fileask.chosen's cache), never a model's account."""
    resolution = getattr(outcome, "resolution", None)
    spec = getattr(resolution, "capability", None)
    params = getattr(getattr(outcome, "extraction", None), "params", None) or {}
    if getattr(spec, "id", None) == "file.ask" and params.get("document"):
        from vesper.capabilities.models import fileask

        try:
            chosen = fileask.chosen(str(params["document"]), fileask.asked(params))
        except Exception:  # noqa: BLE001 - the file changed or went: no coverage to state
            return []
        given = sum(len(p.text) for p in chosen.passages)
        whole = len(chosen.passages) == chosen.total
        executed = (getattr(getattr(outcome, "execution", None), "model", None) or {}).get(
            "executed"
        )
        return [
            ["Read", _read_words(Path(str(params["document"])), chosen)],
            ["Given to the model", ("the whole file" if whole else f"the {len(chosen.passages)} "
                                   "passages nearest your question") + f" ({given:,} characters)"
                                   + (", to the model on this machine only" if chosen.private
                                      else "")],
            ["Checked", GROUNDED_CHECKED],
            ["Not checked", GROUNDED_NOT_CHECKED],
            ["Sent", _sent_words(len(chosen.passages), executed, chosen.private)],
        ]  # fmt: skip
    found = getattr(outcome, "grounded", None)
    if found is not None and getattr(found, "status", "") == "answered":
        assembled = found.assembled
        used = len(assembled.used) if assembled else 0
        withheld = len(assembled.withheld) if assembled else 0
        return [
            ["Read", f"your files' index: {used} excerpt{'s' if used != 1 else ''} near the "
                     "question"],
            ["Given to the model", f"{used} excerpt{'s' if used != 1 else ''}"
                                   + (f"; {withheld} withheld from hosted models (private)"
                                      if withheld else "")
                                   + (", on this machine" if found.local else "")],
            ["Checked", "Every [n] names an excerpt it was given"],
            ["Not checked", GROUNDED_NOT_CHECKED],
            ["Sent", _sent_words(used, _executed_of(found), found.local)],
        ]  # fmt: skip
    return []


def _present(outcome: Any, *, heard: str | None = None) -> dict[str, Any]:
    view: dict[str, Any] = {
        "status": outcome.status,
        "trace": outcome.trace_id,
        "short": outcome.trace_id[:8],
    }
    resolution = outcome.resolution
    reply = getattr(outcome, "reply", None)
    if reply and outcome.status in ("answered", "no_capability"):
        route = getattr(outcome, "route", None)
        by = "read by a rule" if route and "a rule" in route.reason else "read by a model"
        return view | {"kind": "reply", "text": reply, "footer": by}
    if _routed_to_a_model(outcome):
        return view | _model(outcome)
    if outcome.status == "no_capability":
        return view | {
            "kind": "unmet", "headline": "Nothing here does that.", "detail": resolution.reason,
            "candidates": _candidates(resolution), "note": WISH_NOTE,
        }  # fmt: skip
    if outcome.status == "unavailable":
        return view | {
            "kind": "unmet", "headline": "That capability cannot run right now.",
            "detail": resolution.reason, "note": WISH_NOTE,
        }  # fmt: skip
    if outcome.status == "ambiguous":
        return view | {
            "kind": "ambiguous",
            "headline": "That could mean more than one thing, so I have not picked:",
            "candidates": _candidates(resolution),
            "detail": "Say which one, or phrase the request the way that capability describes it.",
        }
    spec = resolution.capability
    if outcome.status == "queued":
        return view | {
            "kind": "queued", "job": outcome.job.id, "capability": spec.id,
            "headline": f"{spec.id} takes a while: queued as job {outcome.job.id[:8]}.",
            "detail": "It runs in the background; Jobs shows its progress, and you are told "
            "when it is done.",
        }  # fmt: skip
    found = getattr(outcome, "recovered", None)
    if found is not None:  # W03: an earlier run of it was interrupted; read back before this one
        kind = "nothing" if outcome.status == "recovered" else "question"
        return view | {"kind": kind, "headline": found.said}
    if spec is None and outcome.question:  # "do it again" with nothing that can be repeated
        return view | {"kind": "question", "headline": f"Nothing was run: {outcome.question}."}
    if outcome.status == "needs_input" and outcome.question:
        return view | {
            "kind": "question", "headline": f"{spec.id} is ready, but {outcome.question}.",
            "detail": "Nothing was run.",
        }  # fmt: skip
    if outcome.status == "cancelled":  # stopped between its steps, as the person asked (W04)
        return view | {"kind": "cancelled", "headline": f"Stopped as you asked: {outcome.reason}"}
    if outcome.status == "blocked":
        sends = list(outcome.gate.sends) if outcome.gate is not None else []
        return view | {
            "kind": "blocked",
            "headline": f"{spec.id} was not run, and nothing left this machine.",
            "detail": outcome.reason, "sends": sends,
        }  # fmt: skip
    if outcome.status == "dry_run":
        return view | {
            "kind": "dry_run", "headline": f"Would run {spec.id} ({_purpose(spec)})",
            "using": _notes(outcome.extraction), "gate": gate_view(outcome.gate),
            "detail": "It would ask you before running." if outcome.gate.required else None,
        }  # fmt: skip
    if outcome.status == "declined":
        declined = view | {
            "kind": "declined", "headline": "Nothing was run.", "detail": outcome.reason,
        }  # fmt: skip
        if heard and outcome.gate is not None and outcome.gate.always:
            declined["retype"] = heard  # one click puts the words in the box, to send typed
        return declined
    if outcome.status == "needs_input":
        return view | {
            "kind": "question", "headline": f"{spec.id} is the right tool, but I need more:",
            "problems": list(outcome.extraction.problems), "using": _notes(outcome.extraction),
        }  # fmt: skip
    if outcome.status == "nothing_to_do":
        return view | {
            "kind": "nothing", "headline": f"Nothing to change: {spec.id} found nothing to do.",
        }  # fmt: skip
    execution = outcome.execution
    if outcome.status == "failed" and execution is None:
        return view | {"kind": "failed", "headline": f"{spec.id} cannot run: {outcome.reason}"}
    if outcome.status == "failed" and not execution.succeeded:
        return view | {"kind": "failed", "headline": f"{spec.id} did not work: {execution.reason}"}
    done = view | {"kind": "done", **_success(outcome, spec)}
    if outcome.status == "failed":  # it ran, but the copy to the person's folder did not
        done["headline"] = f"{spec.id} worked, but the result could not be copied where you asked."
        done["kind"] = "failed"
    else:
        done["footer"] = f"{spec.id} | {execution.duration_ms:.0f} ms | verified"
        goal = getattr(outcome, "goal", None)
        if goal is not None and not goal.accepts_completion:  # W01: what was not achieved
            from vesper.core.goals import footer_note

            done["detail"] = goal.summary()
            done["footer"] += footer_note(goal.status)
    return done


def _model(outcome: Any) -> dict[str, Any]:
    """A request the router sent to a model (``_report_model``): the answer streamed already."""
    from vesper.cli.ask import PRIVACY_NOTE

    short = outcome.trace_id[:8]
    answer = outcome.answer
    found = getattr(outcome, "grounded", None)
    if outcome.status == "answered" and found is not None:  # from the owner's files
        where = "on this machine" if found.local else found.call.result.config.executed_id
        # Which files, as the terminal lists them (core/grounded.render): numbered as the answer
        # cites them. Until 2026-11-15 the page said only how many.
        used = found.assembled.used if found.assembled else ()
        cited = [f"[{number}] {hit.citation()}" for number, hit in enumerate(used, start=1)
                 if hit in found.sources]  # fmt: skip
        view: dict[str, Any] = {"kind": "answer", "footer": f"from {len(found.sources)} "
                                f"excerpt(s) of your files, answered by {where}"}  # fmt: skip
        if cited:
            view["fields"] = [{"name": "sources", "display": "sources",
                               "label": "From your files:", "value": cited}]  # fmt: skip
        return view
    if outcome.status == "answered" and answer is None:  # served from the answer cache
        return {"kind": "answer", "footer": "an earlier answer, from the cache: rate it bad if it "
                "no longer holds; ask again with Fresh to ask a model"}  # fmt: skip
    if outcome.status == "dry_run":
        from vesper.core.model_registry import ladder

        order = " -> ".join(c.executed_id for c in ladder())
        return {"kind": "dry_run", "headline": f"No tool does this, so a model would answer it "
                f"({order}). Nothing was sent."}  # fmt: skip
    cascade = answer.cascade
    if outcome.status == "answered" and cascade and cascade.completion:
        return {"kind": "answer", "text": cascade.completion.text,
                "footer": _footer(cascade, short) + " | no tool does this, so a model "
                "answered"}  # fmt: skip
    if outcome.status == "blocked":
        return {"kind": "blocked", "headline": f"Not sent to any model: {outcome.reason}",
                "detail": PRIVACY_NOTE}  # fmt: skip
    if outcome.status == "cancelled":
        return {"kind": "cancelled", "headline": "Cancelled."}
    error = outcome.reason or (cascade.error if cascade else "no provider answered")
    return {"kind": "failed", "headline": f"No model answered. {error}"}


def asked(outcome: Any) -> dict[str, Any]:
    """``:ask``'s outcome (``orchestrator.ask``), in ``cli/ask.run_ask``'s words."""
    from vesper.cli.ask import PRIVACY_NOTE

    short = outcome.trace_id[:8]
    view: dict[str, Any] = {"status": outcome.status, "trace": outcome.trace_id, "short": short}
    cascade = outcome.cascade
    if outcome.status == "answered" and cascade and cascade.completion:
        footer = _footer(cascade, short) + " | asked a model directly"
        return view | {"kind": "answer", "text": cascade.completion.text, "footer": footer}
    if outcome.status == "blocked":
        kinds = ", ".join(outcome.sensitivity.kinds)
        return view | {
            "kind": "blocked",
            "headline": f"Not sent. This request contains {kinds} ({outcome.sensitivity.level}).",
            "detail": f"{PRIVACY_NOTE}\nRemove those details and ask again.",
        }
    if outcome.status == "cancelled":
        return view | {"kind": "cancelled", "headline": "Cancelled."}
    error = cascade.error if cascade else ""
    return view | {"kind": "failed", "headline": f"No provider answered. {error}".strip()}


def _footer(cascade: Any, short: str) -> str:
    """The terminal's one-line summary of a model's answer, without its trace id: the page shows
    the trace beside it already."""
    from vesper.cli.ask import _summary

    return _summary(cascade, short)[3:].replace(f" | trace {short}", "")


def _success(outcome: Any, spec: Any) -> dict[str, Any]:
    """``_print_success`` as data: the files, every shown field by its display, the copies."""
    execution = outcome.execution
    result = execution.result or {}
    properties = spec.output_schema.get("properties", {})
    files = [
        str(result[name]) for name, prop in properties.items()
        if prop.get("type") == "file" and isinstance(result.get(name), str)
    ]  # fmt: skip
    shown = set(files)
    fields: list[dict[str, Any]] = []
    for name, value in result.items():
        if name in shown or (isinstance(value, str) and value in shown):
            continue
        display = properties.get(name, {}).get("display")
        if display == "hidden" or (display and not value):
            continue
        fields.append({"name": name, "display": display, **_field(display, value)})
    view: dict[str, Any] = {
        "headline": _headline(outcome, spec),
        "references": [b.describe() for b in getattr(outcome, "references", ())],
        "files": files,
        "fields": fields,
    }
    if outcome.deliveries:
        view["copies"] = {
            "folder": str(outcome.deliveries[0].destination.parent),
            "names": [
                {"name": d.destination.name, "renamed": d.destination.name != d.source.name}
                for d in outcome.deliveries
            ],
            "undo": "vesper undo takes the copies back.",
        }
    return view


def _field(display: str | None, value: Any) -> dict[str, Any]:
    """The value, plus what the terminal works out for its display (folders, descriptions)."""
    if display == "changes":
        from vesper.capabilities.actions.filesystem import Change

        changes = [
            Change(
                item["operation"],
                Path(item["target"]),
                Path(item["source"]) if item.get("source") else None,
                size=item.get("bytes"),
                note=item.get("note"),
            )  # fmt: skip
            for item in value
        ]
        base = _changes_folder(changes)
        return {"base": base, "value": [_relative_to(c.describe(), base) for c in changes]}
    if display == "files":
        base = _folder_of([Path(str(item)) for item in value])
        return {"base": base, "value": [_relative_to(str(item), base) for item in value]}
    if display == "lines":
        base = _folder_of([Path(str(item.get("path"))) for item in value])
        return {
            "base": base,
            "value": [
                {
                    "where": f"{_relative_to(str(item.get('path')), base)}:{item.get('line')}",
                    "text": str(item.get("text", "")).strip(),
                }  # fmt: skip
                for item in value
            ],
        }
    if display == "grid":
        return {"value": [["" if cell is None else str(cell) for cell in row] for row in value]}
    if display == "canvas":  # a capability's picture, checked as a model's is (core/canvas.py)
        from vesper.core.canvas import CanvasError, validate

        try:
            return {"value": validate(value)}
        except CanvasError as error:
            return {"value": None, "note": f"the picture was not drawn: {error}"}
    return {"value": jsonable(value)}


def _candidates(resolution: Any) -> list[dict[str, Any]]:
    return [
        {"id": m.spec.id, "score": round(float(m.score), 2), "description": _purpose(m.spec)}
        for m in list(resolution.candidates or ())[:CANDIDATES]
    ]


def _notes(extraction: Any) -> list[str]:
    return list(getattr(extraction, "notes", None) or ())
