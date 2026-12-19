"""Understanding a request the rules could not place (2026-10-03, the owner's request).

The resolver matches a request against each capability's examples by meaning, and dispatches
only above measured thresholds. That is fast and never guesses, but natural speech misses it:
"find a research paper about attention is all you need" scored 0.777 against ``arxiv.search``
(it needs 0.80) and was asked about; "find a repository about tra-algorithm" scored 0.719 and
went to the wish list; "can you see the screen" and "okay" were "instructions nothing does".
On 2026-10-03, 9 of the owner's 15 spoken requests ended on the wish list.

So when the resolver does not dispatch, **a model reads the request** and decides one of:

- ``capability``: one of vesper's capabilities does it (the id must be one offered for this
  request: never a step-only capability, never one the resolver held back by mood, needs or an
  anti-trigger rule); argument values are kept only when they are the request's own words
  (``extractor.grounded``) and never a path, folder or address. The rest is the ordinary path:
  rules fill the parameters, the gate asks, the verifier checks.
- ``screen``: it is about the application in front (do something in it, or what it shows):
  ``core/screen.py`` reads that window's controls and plans.
- ``answer``: a question or a request for text a model answers (the router's model route).
- ``chat``: small talk, thanks, a question about vesper: the model's one-sentence reply.
- ``wish``: an instruction nothing here does: the model's one sentence saying so.

This is stage 7 of the plan's lifecycle (disambiguation, "25 ms - 2 s, small model, **not**
always-run"): it runs only after the deterministic stages failed to dispatch, never on a dry
run, and only for NORMAL words (the egress gate checks again inside every call). One call,
verified (one repair, one rung up: ``ModelRuntime``), traced beneath the request as
``interpreter@<version>`` with its cost.

**"What can you do" is answered by a rule, not a guess (2026-10-03, the owner's request).**
Asking it that directly used to reach ``chat`` and get a model's free-text guess ("I can help
with documents, files, and more!") — true in spirit, not grounded in what is actually
registered, and a model call where a rule is enough (invariant 3). ``_CAPABILITY_QUESTION``
catches that one family of request before the model is ever asked and answers from
``registry.specs`` itself (``capability_summary``): never wrong, never a model call, costs
nothing. It does not try to catch every way of asking — "can you open excel" is still an
ordinary instruction, not this.
"""

import json
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from vesper.core.enums import Tier

PROMPT_VERSION = "interpret-4"  # the request path's reading, with the context frame (talk U2)
FRAMELESS_VERSION = "interpret-3"  # without a frame: the trained local reader's prompt (C3)
MAX_TOKENS = 300
KINDS = ("capability", "screen", "answer", "chat", "wish")
DISPATCHING = frozenset({"capability", "screen"})  # the kinds that make something run
SCREEN_PICK = "ui.act (the app on screen)"  # a "screen" reading, named like a capability
LOCAL = Tier.LOCAL
# Pressing and typing in the app in front is the screen route's, which sees the real controls.
NOT_OFFERED = frozenset({"ui.click", "ui.type_text", "ui.act"})
MAX_REPLY = 400

_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)

_INSTRUCTIONS = """You decide what vesper, a personal assistant on the user's Windows computer,
does with one request. Requests are often spoken, so a word may be slightly mis-heard: read for
what the person means.

Reply with exactly one JSON object and nothing else, one of:
{"kind": "capability", "capability": "<id>", "arguments": {"<name>": "<value>"}}
    One of the capabilities listed below does what is asked. Use only a listed id. Arguments:
    only values written in the request, copied word for word; leave out anything not said.
{"kind": "screen"}
    The request is about the application window the person is working in: doing something
    inside it (click, select, choose, press, open a menu or tab, type into it, scroll, switch,
    pick an option, start a blank document from its start screen), or asking what is on the
    screen or whether vesper can see it.
{"kind": "answer"}
    A question, or a request for text (explain, write, draft, summarise, translate, compare,
    advise), that a language model can answer by itself.
{"kind": "chat", "reply": "<one short friendly sentence>"}
    Greetings, thanks, acknowledgements ("okay", "great", "got it"), or a question about
    vesper itself that is not about the screen.
{"kind": "wish", "reply": "<one short sentence>"}
    An instruction that none of the capabilities can carry out and that is not about the
    screen: say plainly that vesper cannot do it yet.

Prefer a capability whenever one does the actual work (searching arXiv, GitHub or Hugging
Face, converting or creating files, opening apps...), even when the request is phrased as a
question ("can you find papers about X?" is arxiv.search).

A capability does exactly what its description says and composes nothing new: one that
writes "the text you give" writes the person's own words, never a report, essay, email or
code it would have to compose. When the request asks for new text to be composed and no
listed capability says it composes that kind of document, it is "answer" (a model writes the
text), even if the request also asks to save it.

Choose a capability only when it does what was asked, never a different action in its place
(a search when a download, a clone or a deletion was asked). When nothing listed does it,
perhaps because the request leaves out something it needs (an exact owner/name, a file), use
"wish" and say in the reply what is missing or what vesper cannot do.

Every "reply" is in vesper's own voice: direct, brief, no stock openers like "I'd be happy
to" or "As an AI"."""


_ARGUMENTS_FRAMELESS = (
    "    only values written in the request, copied word for word; leave out anything not said."
)
_ARGUMENTS_FRAMED = (
    "    only values written in the request, copied word for word, or what the context below\n"
    "    gives for them: a reference it names ($last.results[2], $last.file) or a name it lists.\n"
    "    Leave out anything else; never make a value up."
)
if _ARGUMENTS_FRAMELESS not in _INSTRUCTIONS:  # the framed prompt is derived from this one
    raise RuntimeError("interpret-4 is built from interpret-3's arguments sentence")
_FRAMED_INSTRUCTIONS = (
    _INSTRUCTIONS.replace(_ARGUMENTS_FRAMELESS, _ARGUMENTS_FRAMED)
    + """

A capability marked "needs" can do it only with that value, from the request or the context.
When neither gives it, use "wish" and say in the reply what is missing."""
)


@dataclass(frozen=True, slots=True)
class Interpretation:
    kind: str  # one of KINDS, or "none" when no model could be asked or nothing usable came
    capability: str | None = None
    arguments: Mapping[str, Any] = field(default_factory=dict)
    reply: str = ""
    call: Any = None  # core.model_runtime.ModelCall
    duration_ms: float = 0.0
    notes: tuple[str, ...] = ()
    # What a local model's reading would have run, withheld (DISPATCHING below): kept so the
    # local readers can be measured against the golden set (eval/understanding.py), never run.
    withheld: str | None = None
    # Where each argument came from when the context frame gave it (talk U2): "results[2]",
    # "file", "app" or "site"; an argument read from the words has no entry.
    sources: Mapping[str, str] = field(default_factory=dict)
    prompt: str = FRAMELESS_VERSION

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``decision_detail.interpreter``: names and ids only, never the words."""
        return {
            "kind": self.kind,
            "capability": self.capability,
            "arguments": sorted(self.arguments),
            "prompt": self.prompt,
            "notes": list(self.notes),
            "withheld": self.withheld,
            "sources": dict(self.sources),
        }


def offered(registry: Any, resolution: Any, specs: Iterable[Any] | None = None) -> list[Any]:
    """The capabilities the model may choose for this request: what the resolver itself would
    have offered (available, not held back by mood, needs or a rule), never a step-only one."""
    held = (
        set(resolution.held_back_by_mood)
        | set(resolution.held_back_by_needs)
        | set(resolution.held_back_by_rule)
    )
    pool = specs if specs is not None else registry.specs
    return [
        spec
        for spec in pool
        if not spec.intent.step_only and spec.id not in held and spec.id not in NOT_OFFERED
    ]


# "what can you do", "what do you know how to do", "list your capabilities", and close
# variants. Deliberately narrow: an ordinary instruction ("can you open excel") never matches.
_CAPABILITY_QUESTION = re.compile(
    r"^(?:so\s+|okay\s+)?(?:tell|show)?\s*(?:me\s+)?"
    r"(?:what\s+(?:can\s+you\s+do|you\s+can\s+do|do\s+you\s+know\s+how\s+to\s+do|"
    r"you\s+know\s+how\s+to\s+do|can\s+you\s+help(?:\s+me)?\s+with|"
    r"you\s+can\s+help(?:\s+me)?\s+with)\b"
    r"|what\s+are\s+you\s+capable\s+of\b"
    r"|what\s+are\s+your\s+capabilities\b"
    r"|list\s+(?:your|the)\s+capabilities\b"
    r"|what\s+tasks\s+can\s+you\s+do\b)"
    # The whole request, anchored (Phase 5 review, 2026-10-04): "what can you do with
    # report.pdf" is a request about that file, not this question. Only a short courtesy
    # may follow ("for me", "here", "vesper").
    r"(?:,?\s+(?:for\s+me|here|now|today|exactly|vesper))?\s*$",
    re.IGNORECASE,
)
_PUNCTUATION = re.compile(r"[?.!]+\s*$")
# id prefix -> a plain-words category, in the order shown. A capability matching none is
# still counted in the total, just not named in the sentence.
_CATEGORIES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("doc.", "docx.", "pdf.", "text.", "code.", "env.", "repo."), "documents, text and code"),
    (("xlsx.",), "spreadsheets: totals, averages and changes between versions, checked"),
    # W09 (2026-11-05): exact arithmetic by rule, never a model's number
    (("calc.",), "exact arithmetic, unit conversions and rounding"),
    (("pptx.", "deck."), "presentations"),
    (("fs.",), "files and folders"),
    (("app.", "office.", "ui."), "opening and working inside apps"),
    (("arxiv.", "paper.", "notes."), "research papers"),
    # 2026-10-17 (engineer features): 15 offerable capabilities were in no category again
    # (the browser, Kaggle, the radar, MCP, the key scan, the emails I write); tested now.
    (
        ("research.",),
        "following new papers and releases, and source-backed research briefs "
        "with a next experiment",
    ),
    (("project.",), "your projects: their decisions, standups and write-ups"),
    (("gh.", "git.", "hf.", "web."), "Git, GitHub, Hugging Face and the web"),
    # 2026-10-24: the trusted sources (core/sources.py), looked up by name or answering facts
    (("reference.",), "looking facts up in trusted sources (Wikipedia, NIST, PubChem and more)"),
    (("browser.",), "your web browser (opening a page asks first; summaries stay here)"),
    (
        ("kaggle.", "experiments."),
        "training runs, reproducible experiments and bounded "
        "comparisons (starting compute asks first)",
    ),  # fmt: skip
    (("mcp.",), "the MCP servers you register (a call always asks first)"),
    (("evals.",), "how your own LLM apps' evals went (run them with vesper evals)"),
    (
        ("data.",),
        "your dataset files: inspect, split and convert them, and answer a question "
        "from one with code run in a sealed sandbox",
    ),
    (("ml.",), "whether a model fits a GPU, to run or to fine-tune"),
    (("corpus.",), "answering from your own files"),
    (("calendar.",), "reading your calendar"),
    # 2026-10-11 (3.3c): 23 of 66 offerable capabilities were in no category, so the sentence
    # never named them.
    (("gcal.",), "your Google Calendar"),
    (("meeting.",), "preparing for a meeting on your calendar"),
    (("gmail.", "mail."), "your Gmail and the emails I draft (a send always asks first)"),
    # T5 (2026-12-08): a file of the laptop's sent to the owner's own Telegram chat
    (("telegram.",), "sending a file to your own Telegram chat (always asks first)"),
    (("contacts.",), "your local address book and optional read-only Google Contacts lookup"),
    (("reminders.", "tasks."), "reminders (kept in step with Google Tasks when you ask)"),
    # W07 (2026-11-03): commitments, their repeats and prerequisites, and realistic plans
    (
        ("commitments.",),
        "commitments with deadlines, prerequisites and repeats, and plans in your free time "
        "(booking a block asks first)",
    ),
    (("memory.",), "remembering what you tell me to"),
    # 2026-11-22 (the OpenClaw-inspired features): questions asked for you on a schedule, and
    # the modes that decide what is offered
    (("orders.",), "standing orders: a question I ask for you on a schedule (approved typed)"),
    (("mode.",), "work and personal modes: what I offer and which memory I use"),
    # W13 (2026-11-08): what the phone hands in, kept until Run
    (("inbox.",), "ideas kept for later, from here or your phone (nothing runs until you say)"),
    # W16 (2026-11-08): learning goals, practice checked exactly, progress from answers
    (
        ("learn.",),
        "learning: goals, practice in math, Python, ML ideas and Telugu, checked exactly, and "
        "progress from your answers",
    ),
    # P2 (2026-11-08): books and papers the owner added
    (("knowledge.",), "a library of books and papers you add, searchable"),
    (("humanize.",), "editing your writing for voice, with its facts locked"),
    (("build.",), "building software through approved plan, design, code and validation stages"),
    (("image.",), "questions about a picture"),
    # 2026-11-15: a question about a document file, answered from its own passages
    (("file.",), "questions about a document you name, answered from what it says"),
    (
        ("system.",),
        "the laptop's battery and its switches (Bluetooth, Wi-Fi, volume, brightness, "
        "dark mode, play and pause)",
    ),
    (("settings.",), "opening Windows settings pages"),
    (("routine.",), "your routines: a browser task done again, once you approve it"),
    (("triggers.",), "your triggers (only your typed yes lets one run by itself)"),
    (("social.",), "posting online (always with your say-so first)"),
    # tools the capability factory wrote and the owner approved (2026-10-18), each its own name
    (("made.",), "tools I wrote for you, once you approved them"),
)
# What vesper can say about itself, each the capability that answers it and how to ask, in the
# order named (3.3c). Only those in the registry are named, so the sentence cannot promise one
# that is not there.
_VIEWS: tuple[tuple[str, str, str], ...] = (
    ("gaps.list", "your wish list", "what's on my wish list"),
    ("jobs.list", "the background jobs", "what jobs are running"),
    ("triggers.list", "your triggers", "what triggers do I have"),
    ("models.list", "the models I can answer with", "which models can you use"),
    ("briefing.give", "a briefing since you were last here", "give me my briefing"),
    ("factory.proposals", "the tools I could write for you", "what tools could you write for me"),
)


@dataclass(frozen=True, slots=True)
class SelfState:
    """Counts read when "what can you do" is asked (``state_now``): never a request's words.
    A count that could not be read is None, and its clause is left out."""

    wishes: int | None = None  # requests vesper could not act on (the wish list's material)
    jobs_active: int | None = None  # queued or running
    triggers: int | None = None
    triggers_enabled: int | None = None
    triggers_paused: bool = False  # the kill switch
    models: int | None = None
    models_available: int | None = None

    def clauses(self) -> list[str]:
        said = []
        if self.wishes is not None:
            said.append(f"{self.wishes} request{'' if self.wishes == 1 else 's'} on your wish "
                        "list" if self.wishes else "nothing on your wish list")  # fmt: skip
        if self.jobs_active is not None:
            said.append(f"{self.jobs_active} job{'' if self.jobs_active == 1 else 's'} running "
                        "or waiting" if self.jobs_active else "no jobs running")  # fmt: skip
        if self.triggers is not None:
            enabled = "" if self.triggers_enabled is None else f", {self.triggers_enabled} enabled"
            paused = ", all paused" if self.triggers_paused else ""
            said.append(f"{self.triggers} triggers{enabled}{paused}")
        if self.models is not None and self.models_available is not None:
            said.append(f"{self.models_available} of {self.models} models available")
        return said


def asks_what_it_can_do(text: str) -> bool:
    return bool(_CAPABILITY_QUESTION.match(_PUNCTUATION.sub("", text.strip())))


# What a request is, by rule, recorded beside its reading (the talk plan's U0, 2026-12-18): a
# label and a word count, never a word, so ``vesper metrics`` can count the instructions the
# reader answered with a sentence. The mood reader alone calls "okay" and "hello" instructions.
FORMS = ("acknowledgement", "greeting", "question", "text", "instruction")
_GREETING = re.compile(
    r"^\s*(?:hi|hello|hey|hiya|good (?:morning|afternoon|evening|night))"
    r"(?:[\s,.!]+(?:there|vesper))?[\s,.!?]*$",
    re.IGNORECASE,
)


def request_form(text: str) -> tuple[str, int]:
    """(form, words): one of ``FORMS``, and how many words the request has."""
    from vesper.core.conversation import acknowledgement
    from vesper.safety.side_effects import Mood, clauses

    words = len(text.split())
    if acknowledgement(text):
        return "acknowledgement", words
    if _GREETING.match(text):
        return "greeting", words
    moods = [mood for _, mood in clauses(text)]
    if Mood.INSTRUCTION in moods:
        return "instruction", words
    if moods and all(mood is Mood.QUESTION for mood in moods):
        return "question", words
    return "text", words


def capability_summary(registry: Any, state: SelfState | None = None) -> str:
    """A short, grounded answer to "what can you do" — read from the registry itself, never
    guessed. The full, exact list is `vesper capabilities list`; this is an orientation.

    With ``state`` (3.3c, 2026-10-11) it also says what vesper can tell about itself, the views
    in words that are registered, and the counts read just now; it never quotes a request."""
    offerable = [spec for spec in registry.specs if spec.resolvable and not spec.intent.step_only]
    # In the table's order, as its comment says (2026-10-11: they had come out in spec order).
    named = [label for prefixes, label in _CATEGORIES
             if any(spec.id.startswith(prefixes) for spec in offerable)]  # fmt: skip
    if not named:
        where = "nothing yet"
    elif len(named) == 1:
        where = named[0]
    else:
        where = ", ".join(named[:-1]) + " and " + named[-1]
    count = len(offerable)
    summary = (
        f"I can work with {where} directly, verified after each one runs ({count} things in "
        "all). Ask me for something specific and I will tell you plainly if I cannot do it; "
        "vesper capabilities list shows the exact names."
    )
    if state is None:
        return summary
    ids = {spec.id for spec in offerable}
    views = [(what, ask) for spec_id, what, ask in _VIEWS if spec_id in ids]
    if views:
        named_views = ", ".join(what for what, _ in views[:-1]) + (
            f" and {views[-1][0]}" if len(views) > 1 else views[-1][0])  # fmt: skip
        summary += f' I can also tell you about {named_views}: ask "{views[0][1]}", for one.'
    clauses = state.clauses()
    if clauses:
        summary += " Right now: " + "; ".join(clauses) + "."
    return summary


def state_now(*, store: Any = None, jobs: Any = None, secrets_present: Any = None,
              offline: bool = False) -> SelfState:  # fmt: skip
    """The counts for ``capability_summary``, read now from vesper's own stores (3.3c): the
    trace store (a count of unmet requests, never their words), the job queue, the trigger
    store and its specs, and the models' list (keys by name only, no network). Each that cannot
    be read is left as None, never guessed: a store not given is not opened."""
    wishes = jobs_active = None
    triggers = triggers_enabled = models = models_available = None
    paused = False
    if store is not None:
        try:
            wishes = store.unmet_count()
        except Exception:  # noqa: BLE001 - unreadable: the clause is left out, said by omission
            wishes = None
    if jobs is not None:
        try:
            jobs_active = len(jobs.recent(limit=1000, active_only=True))
        except Exception:  # noqa: BLE001 - as above
            jobs_active = None
    try:
        # The specs read once per process (the trigger actions' own cache), and each trigger's
        # state only, as the listing decides it: measured, the whole listing (runs too) and a
        # fresh read of the specs cost ~155 ms of this answer's ~160.
        from vesper.capabilities.actions.triggers import _trigger_specs
        from vesper.triggers.store import TriggerStore

        specs, problems = _trigger_specs()
        if not problems:
            trigger_store = TriggerStore()
            triggers = len(specs)
            for spec in specs:
                if spec.planned:
                    continue
                held = trigger_store.state(spec.id).enabled
                triggers_enabled = (triggers_enabled or 0) + bool(
                    spec.enabled if held is None else held)  # fmt: skip
            triggers_enabled = triggers_enabled or 0
            paused = bool(trigger_store.paused())
    except Exception:  # noqa: BLE001 - as above
        triggers = triggers_enabled = None
    if secrets_present is not None:  # None is "unknown": no availability is claimed
        try:
            from vesper.core.model_registry import selectable

            present = frozenset(secrets_present)
            choices = selectable(has_secret=present.__contains__, offline=bool(offline))
            models = len(choices)
            models_available = sum(1 for choice in choices if choice["available"])
        except Exception:  # noqa: BLE001 - as above
            models = models_available = None
    return SelfState(wishes, jobs_active, triggers, triggers_enabled, paused, models,
                     models_available)  # fmt: skip


# A download the rules could not place: say what is missing, never deny the capability.
# Measured failure, the owner's voice session (2026-10-04): "download attention is all you need
# paper" got "I cannot download papers yet" from a model, although paper.download exists; the
# request had no arXiv number and no folder, so the capability was not offered to the model.
_DOWNLOAD_ASK = re.compile(
    r"^\s*(?:please\s+|can\s+you\s+|could\s+you\s+)?(?:download|save|get|grab|fetch|pull|clone)\b",
    re.IGNORECASE,
)
_PAPER_WORDS = re.compile(r"\b(?:paper|papers|arxiv)\b", re.IGNORECASE)
_REPO_WORDS = re.compile(r"\b(?:repo|repos|repository|repositories|github)\b", re.IGNORECASE)
# "save this spreadsheet as a pdf" is a conversion, not a download: never this rule's reply.
_CONVERSION = re.compile(
    r"\b(?:convert|as\s+(?:a\s+)?(?:pdf|word|docx|excel|xlsx|powerpoint|pptx))\b", re.IGNORECASE
)


def download_reply(text: str) -> str | None:
    if not _DOWNLOAD_ASK.match(text) or _CONVERSION.search(text):
        return None
    if _PAPER_WORDS.search(text):
        return (
            "I can download a paper's PDF and save it in a folder you name. I need the paper's "
            "arXiv number, like 1706.03762, or the address of its PDF, and the folder, for "
            "example: save it to my downloads. I cannot find a paper from its title alone yet."
        )
    if _REPO_WORDS.search(text):
        return (
            "I can clone a GitHub repository into a folder you name. I need its owner and name, "
            "like pallets slash flask, and the folder, for example: into my documents."
        )
    return (
        "I can save a paper or clone a GitHub repository into a folder you name. Tell me which "
        "one: its arXiv number, or its owner and name, and the folder."
    )


# A reminder the rules could not place: say what is missing, never deny it (download_reply's
# rule). Found in the manual check (2026-10-09): "cancel the reminder" names no reminder, so
# reminders.cancel was not offered, and a model answered "I cannot manage reminders yet".
_REMINDER_CHANGE = re.compile(
    r"^\s*(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
    r"(?:mark|tick|check|complete|finish|cancel|delete|remove|drop|scrap|clear|close)\b"
    r"(?=.*\b(?:reminders?|tasks?|to-?dos?|todos?)\b)",
    re.IGNORECASE | re.DOTALL,
)
_REMIND_BARE = re.compile(
    r"^\s*(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
    r"(?:remind\s+me|(?:set|add|create|make)\s+(?:me\s+)?(?:a\s+)?(?:new\s+)?"
    r"(?:reminder|task|to-?do|todo))(?:\s+(?:to|about|for|that))?\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_NOT_A_REMINDER = re.compile(r"\b(?:calendar|e-?mails?|mail|inbox|events?|meetings?)\b",
                             re.IGNORECASE)  # fmt: skip
# Asked for a reminder the rules could not read (found live 2026-10-10: "set a reminder at 7am
# today that ..." reached a model, which answered "I cannot set reminders yet"). Reaching the
# interpreter at all means reminders.create was not offered: say how to put it, never deny it.
_REMIND_CREATE = re.compile(
    r"^\s*(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
    r"(?:remind\s+me\b(?!\s+(?:of\s+)?(?:what|how|who|whom|when|where|why|which|whether|if)\b)"
    r"|(?:set|add|create|make|put)\s+(?:me\s+)?(?:a\s+|an\s+)?(?:new\s+)?"
    r"(?:\S+\s+){0,2}?reminders?\b)",
    re.IGNORECASE,
)
_REPEATING = re.compile(r"\b(?:every|each|daily|weekly|monthly|hourly|recurring|repeating)\b",
                        re.IGNORECASE)  # fmt: skip


def reminder_reply(text: str) -> str | None:
    if _NOT_A_REMINDER.search(text):
        return None
    if _REMIND_BARE.match(text):
        return (
            "What should I remind you of? Say it with the time, like: remind me to call the "
            "bank at 4pm. I keep it on your list; I do not sound an alert at that time."
        )
    if _REMINDER_CHANGE.match(text):
        return (
            "I can mark a reminder done or cancel it, one at a time. Tell me which one by its "
            "number, like cancel reminder 2, or by its words, like mark the dentist reminder "
            "done. Ask what are my reminders to see their numbers."
        )
    if _REMIND_CREATE.match(text):
        if _REPEATING.search(text):
            # W07: repeats are kept now, as a repeating commitment with a reminder each time
            return (
                "I keep repeating reminders when the repeat and its time are clear. Say it like: "
                "remind me every day at 7am to take my pills, or remind me every monday at 9am "
                "to water the plants."
            )
        return (
            "I couldn't read that as a reminder. Say what and when, like: remind me to call "
            "the plumber at 7pm, or set a reminder in 10 minutes to check the oven. I keep it "
            "on your list; I do not sound an alert at that time."
        )
    return None


def factory_reply(text: str) -> str | None:
    """Asked to give itself a new capability, vesper says how the factory works, by rule
    (2026-10-18): a tool is written only from the wish list, never from one request, and only the
    owner's typed approval adds it. A request for code itself stays a model's answer."""
    from vesper.core import factorywords

    if not factorywords.teach_asked(text):
        return None
    return (
        "I write a new tool only from what you've asked for in three separate conversations, and "
        "nothing is added until you approve it. At the terminal, vesper factory gaps shows the "
        "groups on your wish list; vesper factory propose N writes a tool for one, which runs "
        "only in the Docker sandbox until you read it and type vesper factory approve. Whatever "
        "you ask for that I can't do goes on the wish list by itself."
    )


def evals_reply(text: str) -> str | None:
    """Running an eval set is typed (``vesper evals run``): many calls to a model, each case
    shown as it goes. Asked in words, the command is said, never a denial (2026-10-17)."""
    from vesper.core import evalwords

    if not evalwords.run_asked(text):
        return None
    return (
        "Run it at the terminal, where each case shows as it goes: vesper evals run <file>, "
        "with --model groq to choose the model and --record to keep a line beside the file. "
        "Each case is one call to the model, paced for the free tiers. Ask me how the last run "
        "went any time."
    )


def _listing(specs: Iterable[Any]) -> str:
    from vesper.core.extractor import model_extractable

    lines = []
    for spec in specs:
        properties = spec.input_schema.get("properties", {})
        readable = [name for name, prop in properties.items() if model_extractable(prop)]
        args = f" (arguments: {', '.join(readable)})" if readable else ""
        lines.append(f"- {spec.id}: {spec.intent.description}{args}")
    return "\n".join(lines)


SHORTLIST = 12  # capabilities a local reader is shown (top-tier C3): its prompt fits training


def shortlist(registry: Any, resolution: Any, vector: Any, k: int = SHORTLIST) -> list[Any]:
    """The ``k`` offered capabilities nearest the request, best first (top-tier C3).

    A local reader is shown these, not all of ``offered``: the whole list is over 2,000 tokens,
    more than a 2B model reads well or a free T4 trains on. The same short list is built for
    its training examples (``training/reader.py``), so it is read as it was learnt."""
    pool = offered(registry, resolution)
    return [match.spec for match in registry.match(vector, limit=k, among=pool)]


def framed_offer(registry: Any, resolution: Any) -> tuple[list[Any], frozenset[str]]:
    """What a framed reading is offered, and which of it is held back only for a missing value:
    everything interpret-3 offers, plus what the resolver held back for a missing name alone
    (never for mood or an anti-trigger rule).

    Not the nearest few (2026-12-19, measured live on open entries of the natural slice): the 30
    nearest saved tokens, but with interpret-4's words they read "go into the second point a bit
    more" as the screen route three times in three (the whole list, or interpret-3's words with
    the 30: an answer, three in three), and the whole list kept every reading the frame gained
    (six entries, twelve readings, the same). The whole list is what interpret-3 sends today."""
    blocked = set(resolution.held_back_by_mood) | set(resolution.held_back_by_rule)
    needs_only = frozenset(set(resolution.held_back_by_needs) - blocked)
    pool = offered(registry, resolution) + [
        spec
        for spec in registry.specs
        if spec.id in needs_only and not spec.intent.step_only and spec.id not in NOT_OFFERED
    ]
    return pool, needs_only & {spec.id for spec in pool}


def _framed_listing(specs: Iterable[Any], needs_only: frozenset[str], frame: Any) -> str:
    from vesper.core import missing
    from vesper.core.context import _on_disk, _takes_address
    from vesper.core.extractor import model_extractable

    lines = []
    for spec in specs:
        properties = spec.input_schema.get("properties", {})
        readable = [
            name
            for name, prop in properties.items()
            if model_extractable(prop)
            or name in spec.intent.needs
            or (frame.sites and _takes_address(prop))
            or (frame.last_file and _on_disk(prop))
        ]
        args = f" (arguments: {', '.join(readable)})" if readable else ""
        need = f" (needs {missing.what_is_missing(spec)})" if spec.id in needs_only else ""
        lines.append(f"- {spec.id}: {spec.intent.description}{args}{need}")
    return "\n".join(lines)


def framed_messages(text: str, specs: Iterable[Any], frame: Any, needs_only: frozenset[str],
                    app: str = "") -> list[dict[str, str]]:  # fmt: skip
    """interpret-4's messages: the capabilities offered, the application in front, the context
    frame (labelled as data, never an instruction) and the words."""
    front = f"Application in front: {app}." if app else "No application window is in front."
    parts = [f"Capabilities:\n{_framed_listing(specs, needs_only, frame)}", front]
    context = frame.text()
    if context:
        parts.append(context)
    parts.append(f"Request:\n{text}")
    return [
        {"role": "system", "content": _FRAMED_INSTRUCTIONS},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def messages_for(text: str, specs: Iterable[Any], app: str = "") -> list[dict[str, str]]:
    """The messages a reading is asked with: the instructions, the capabilities listed, the
    application in front and the words. Kaggle's training script rebuilds exactly these
    (``training/kaggle_reader.messages``, held to this by a test)."""
    front = f"Application in front: {app}." if app else "No application window is in front."
    return [
        {"role": "system", "content": _INSTRUCTIONS},
        {"role": "user", "content": f"Capabilities:\n{_listing(specs)}\n\n{front}\n\n"
                                    f"Request:\n{text}"},
    ]  # fmt: skip


def reading_schema(choices: Mapping[str, Any]) -> dict[str, Any]:
    """The readings ``parse`` accepts, as a JSON schema (top-tier B4): the local rung's grammar.

    A capability may only be one offered here (with none offered, that kind is not in the
    schema at all); chat and wish need a reply; nothing else is allowed. Arguments stay an open
    object: ``parse`` drops what is not the spec's or not grounded in the words."""
    branches: list[dict[str, Any]] = []
    if choices:
        branches.append({
            "type": "object",
            "properties": {"kind": {"const": "capability"}, "capability": {"enum": list(choices)},
                           "arguments": {"type": "object"}},
            "required": ["kind", "capability"], "additionalProperties": False,
        })  # fmt: skip
    branches.append({"type": "object", "properties": {"kind": {"enum": ["screen", "answer"]}},
                     "required": ["kind"], "additionalProperties": False})  # fmt: skip
    branches.append({
        "type": "object",
        "properties": {"kind": {"enum": ["chat", "wish"]},
                       "reply": {"type": "string", "minLength": 1}},
        "required": ["kind", "reply"], "additionalProperties": False,
    })  # fmt: skip
    return {"anyOf": branches}


def parse(answer: str, request: str, choices: Mapping[str, Any], *, frame: Any = None,
          cwd: Path | None = None) -> tuple[Interpretation | None, str]:  # fmt: skip
    """The model's answer as an Interpretation, or (None, why) to ask it again. With a context
    ``frame``, a value it gave (a reference, a listed name) is resolved here by rule first."""
    from vesper.core.context import REFERENCE
    from vesper.core.extractor import grounded, model_extractable

    body = answer.strip()
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1).strip()
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None, "reply with one JSON object only"
    if not isinstance(data, dict) or data.get("kind") not in KINDS:
        return None, f"the JSON object needs a kind, one of {', '.join(KINDS)}"
    kind = data["kind"]
    if kind == "capability":
        chosen = data.get("capability")
        if chosen not in choices:
            return None, f"{chosen!r} is not one of the listed capability ids"
        spec = choices[chosen]
        properties = spec.input_schema.get("properties", {})
        raw = data.get("arguments") or {}
        if not isinstance(raw, dict):
            return None, "arguments must be a JSON object"
        kept: dict[str, Any] = {}
        notes: list[str] = []
        sources: dict[str, str] = {}
        for name, value in raw.items():
            prop = properties.get(name)
            if prop is None or value in (None, ""):
                continue
            if frame is not None:
                found = frame.resolve(value, spec, name, cwd=cwd or Path.cwd())
                if found is not None:
                    kept[name], source = found
                    reference = REFERENCE.match(str(value))
                    if source == "results" and reference is not None:
                        source = f"results[{reference.group(1)}]"
                    sources[name] = source
                    continue
                if isinstance(value, str) and REFERENCE.match(value):
                    notes.append(f"{name} dropped: the context holds no {value.strip()}")
                    continue
            if not model_extractable(prop):
                continue  # paths, folders and addresses stay the rules' (or a question)
            why = grounded(value, prop, request)
            if why is None:
                kept[name] = value
            else:
                notes.append(f"{name} dropped: {why}")
        return Interpretation(kind, chosen, kept, notes=tuple(notes), sources=sources), ""
    if kind in ("chat", "wish"):
        reply = " ".join(str(data.get("reply") or "").split())
        if not reply:
            return None, f'a "{kind}" needs a one-sentence "reply"'
        return Interpretation(kind, reply=reply[:MAX_REPLY]), ""
    return Interpretation(kind), ""


def interpret(
    text: str, resolution: Any, registry: Any, runtime: Any, *, app: str = "",
    specs: Iterable[Any] | None = None, adapter: str | None = None, frame: Any = None,
    cwd: Path | None = None,
) -> Interpretation:  # fmt: skip
    """Ask a model what to do with ``text``. Never raises for bad output: ``kind`` "none".

    ``adapter`` (top-tier C3) asks the local rung to read with that pinned LoRA adapter (the
    trained reader, which reads from ``shortlist``'s short list, given as ``specs``).
    ``frame`` (talk U2, ``core/context.py``): read with the context frame (interpret-4), and
    offered what was held back for a missing value too; without one, exactly as before
    (interpret-3)."""
    found = _interpret(text, resolution, registry, runtime, app=app, specs=specs, adapter=adapter,
                       frame=frame, cwd=cwd)  # fmt: skip
    return replace(found, prompt=PROMPT_VERSION if frame is not None else FRAMELESS_VERSION)


def _interpret(
    text: str, resolution: Any, registry: Any, runtime: Any, *, app: str, specs: Any,
    adapter: str | None, frame: Any, cwd: Path | None,
) -> Interpretation:  # fmt: skip
    from vesper.core.cascade import Check

    started = time.perf_counter()
    if asks_what_it_can_do(text):
        reply = capability_summary(registry)
        return Interpretation("chat", reply=reply, duration_ms=(time.perf_counter() - started)
                              * 1000, notes=("rule: what_can_you_do",))  # fmt: skip
    # With a frame, a download the rules could not place is the reader's: it is offered the
    # held-back download capabilities with what each needs, and a pick without its value gets
    # missing.reply by rule. The template answered every request opening with "get" or "save"
    # ("get notepad up for me", "save the second one to my downloads": talk step 3).
    asked = download_reply(text) if frame is None else None
    if asked is not None:
        return Interpretation("chat", reply=asked, duration_ms=(time.perf_counter() - started)
                              * 1000, notes=("rule: download_ask",))  # fmt: skip
    asked = reminder_reply(text)
    if asked is not None:
        return Interpretation("chat", reply=asked, duration_ms=(time.perf_counter() - started)
                              * 1000, notes=("rule: reminder_ask",))  # fmt: skip
    asked = evals_reply(text)
    if asked is not None:
        return Interpretation("chat", reply=asked, duration_ms=(time.perf_counter() - started)
                              * 1000, notes=("rule: evals_run",))  # fmt: skip
    needs_only: frozenset[str] = frozenset()
    if frame is None:
        choices = {spec.id: spec for spec in offered(registry, resolution, specs)}
        messages = messages_for(text, choices.values(), app=app)
    else:
        framed, needs_only = framed_offer(registry, resolution)
        frame = frame.beside(framed)  # what it is shown is what its values are resolved from
        choices = {spec.id: spec for spec in framed}
        messages = framed_messages(text, framed, frame, needs_only, app=app)

    def check(answer: str) -> Check:
        parsed, why = parse(answer, text, choices, frame=frame, cwd=cwd)
        if parsed is None:
            return Check(False, why, repairable=True)
        return Check(True, parsed.kind, value=parsed)

    try:
        call = runtime.complete(
            messages,
            check,
            max_tokens=MAX_TOKENS,
            schema=reading_schema(choices),
            schema_name="reading",
            **({"adapter": adapter} if adapter is not None else {}),
        )
    except Exception as error:  # noqa: BLE001 - no model, no network: the rules' verdict stands
        return Interpretation("none", notes=(f"{type(error).__name__}: {error}",),
                              duration_ms=(time.perf_counter() - started) * 1000)  # fmt: skip
    result = call.result
    elapsed = (time.perf_counter() - started) * 1000
    if result is None or not result.succeeded or result.value is None:
        why = call.refused or (result.error if result is not None else "no model answered")
        return Interpretation("none", call=call, duration_ms=elapsed, notes=(str(why),))
    parsed: Interpretation = result.value
    if parsed.kind == "capability" and parsed.capability in needs_only:
        # Held back for a missing value (talk U2): it runs only when the reading supplied that
        # value, from the context or read by the parameter's own rule; else vesper says what it
        # needs, by rule (never a model's guess and never a dispatch without it).
        unmet = _needs_unmet(choices[parsed.capability], parsed)
        if unmet:
            from vesper.core import missing

            spec = choices[parsed.capability]
            return Interpretation("chat", reply=missing.reply(spec, registry), call=call,
                                  duration_ms=elapsed,
                                  notes=(*parsed.notes, f"rule: missing {spec.id} (the reading "
                                         f"gave no {', '.join(unmet)})"))  # fmt: skip
    if parsed.kind in ("wish", "chat"):
        # Never a model's denial of something vesper has (core/missing.py; found live
        # 2026-10-10: "I cannot send emails yet", with gmail.send held back for no address).
        from vesper.core import missing

        held = missing.denial_replaced(parsed.reply, text, resolution)
        if held is not None:
            return Interpretation("chat", reply=missing.reply(held, registry), call=call,
                                  duration_ms=elapsed,
                                  notes=(f"rule: missing {held.id} (a model's denial "
                                         "replaced)",))  # fmt: skip
    if parsed.kind in DISPATCHING and result.config is not None and result.config.tier is LOCAL:
        # Measured 2026-10-03 on the golden set: the local 2B model as the interpreter made 13
        # wrong dispatches in 74 readings (Gemini: 0; "post to mastodon" chose Bluesky). Its
        # reading may answer, chat or decline; it never dispatches: the rules' verdict stands.
        withheld = parsed.capability if parsed.kind == "capability" else SCREEN_PICK
        return Interpretation("none", call=call, duration_ms=elapsed,
                              notes=(f"a local model chose {parsed.kind}: not trusted to "
                                     "dispatch",), withheld=withheld)  # fmt: skip
    return Interpretation(parsed.kind, parsed.capability, parsed.arguments, parsed.reply, call,
                          elapsed, parsed.notes, sources=parsed.sources)  # fmt: skip


def _needs_unmet(spec: Any, parsed: Interpretation) -> list[str]:
    """The ``intent.needs`` the reading did not supply: a value the frame gave counts (its own
    rule read it there); a value from the words must be one the parameter's rule reads."""
    from vesper.core.parameters import named_in_request

    return [
        name
        for name in spec.intent.needs
        if name not in parsed.arguments
        or (name not in parsed.sources
            and not named_in_request(spec, name, str(parsed.arguments[name])))
    ]  # fmt: skip
