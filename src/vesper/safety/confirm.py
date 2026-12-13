"""The confirmation gate (plan section 22, stage 12): whether to ask before running.

Invariant 6 — every mutation is reversible or confirmed. The undo journal makes changes
reversible; this gate decides when the person must still say yes, and shows them what
they are saying yes to: the plan, the exact files read, where writes go, whether it can
be undone and how, and the cost.

When it asks:

- **IRREVERSIBLE, always, and never skipped.** The effective level (spec and words,
  whichever is higher) is IRREVERSIBLE, or the spec says ALWAYS_CONFIRM. Nothing can
  pre-approve it — not ``--yes``, not a trigger, not a remembered choice. This is
  enforced here, in code, because a config value that could disable it eventually will.
- **CONFIRM specs and APP_STATE**, every time for now.
- **FILESYSTEM_WRITE only when the write reaches the person's files**: an ACTION, or an
  ``--out`` delivery. A TOOL writes only inside vesper's own run folder
  (``data/runs/<run id>/``), which changes nothing of the person's, so converting a
  file does not ask. The level stays FILESYSTEM_WRITE, which is accurate; the gate
  decides on *where* the write goes.
- **When the request's words ask for more than the capability does** — raised to
  FILESYSTEM_WRITE or above — so the person sees that the capability will not do the
  extra ("your request mentions deleting; doc.convert only converts").

The autonomy dial (promoting a capability to run without asking after enough approvals)
is not built: promotion to AUTO is a decision for the owner, and the answers it would
need are recorded on every trace (``side_effect_detail.gate.answer``) from now on.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vesper.core.enums import SideEffectLevel
from vesper.safety.side_effects import RULES, rank

# How a person can answer, as recorded on the trace. The dial reads these later.
APPROVED = "approved"
REJECTED = "rejected"
PRE_APPROVED = "pre_approved"  # --yes, for what it is allowed to cover
NO_TERMINAL = "no_terminal"  # nobody to ask: declined
NOT_ASKED = "not_asked"  # the gate did not require an answer
NOT_BY_VOICE = "not_by_voice"  # an `always` decision reached from speech: declined (Phase 4)
NOT_FROM_THE_PHONE = "not_from_the_phone"  # an `always` decision typed on the phone (2026-10-18)

SPOKEN_REASON = "it was spoken: vesper says what it heard and asks before anything runs"
# W02: what a model's reading chose is a proposal, never the person's own authority.
MODEL_CHOSE_REASON = (
    "a model's reading chose {capability} from your words, so vesper asks before it sends, "
    "keeps or changes anything"
)
# W02: words after the blank line are what the person pasted (core/provenance.py), not their own
# instruction; when only those words reached the capability, it is the paste's choice.
PASTED_REASON = (
    "the words that chose {capability} were in what you pasted, not in what you typed, so "
    "vesper asks before it sends, keeps or changes anything"
)
# The way back from what a capability does (W02's receipt): recorded by the gate at decision time.
JOURNAL = "journal"  # vesper undo takes it back: files, or another service's changes
APPLICATION = "application"  # inside an application or a Windows setting: undone there, by hand
IRREVERSIBLE = "irreversible"  # sent, posted or told to other people: no way back
VESPER_STORE = "vesper_store"  # kept in vesper's own store: its own command takes it back
RUN_FOLDER = "run_folder"  # an output in vesper's run folder: nothing of the person's changes
NOTHING = "none"  # it changes nothing
# A planned change with one of these operations happens inside an application (ui.click,
# ui.type_text, office.new_document): shown as "acts", never as a write, never as undoable.
# "set" (2026-10-24, system.control): a Windows switch (Bluetooth, the volume, dark mode), not
# a write to the person's files, and not journalled: the gate's line says how to put it back.
IN_APP_OPERATIONS = ("click", "type", "key", "new_document", "set")


# ------------------------------------------------------------------ the surfaces (Phase 4)
@dataclass(frozen=True, slots=True)
class Surface:
    """Where a request's questions are put, and what an answer there may confirm.

    Declared once, here, and read by the gate: a new front door takes one of these and cannot
    forget a rule. An entry point this table does not know gets ``NOBODY`` (fail closed).
    """

    name: str
    can_ask: bool  # is there a person here to ask at all
    may_confirm_always: bool  # may an answer here confirm IRREVERSIBLE / ALWAYS_CONFIRM
    asks_every_dispatch: bool  # must every dispatch be confirmed (a mis-hearing can reroute)
    how: str  # in words, for the trace explorer and the handover
    heard: bool = False  # the words were transcribed from speech, not typed (2026-10-04)


TERMINAL = Surface(
    "terminal", True, True, False, "asked at the keyboard, the full plan printed; y to go ahead"
)
WINDOW = Surface(
    "window", True, True, False, "asked in the prompt window, the full plan shown; Go ahead or No"
)
SPOKEN = Surface(
    "spoken",
    True,
    False,
    True,
    "asked aloud with the heard words read back; a spoken yes never confirms what always asks",
    heard=True,
)
# A request spoken into the local web page (`ui_voice`, the owner's choice, 2026-10-04): the
# heard words and the full plan are shown on the page and answered with a click, so nothing is
# read aloud to be confirmed. SPOKEN's two protections stay: every dispatch asks (a mis-hearing
# can reroute), and a spoken request never runs what always asks (it is sent typed instead).
HEARD = Surface(
    "heard",
    True,
    False,
    True,
    "asked on the page with the heard words and the full plan shown; Go ahead or No. What "
    "always asks is never run from speech: send it typed",
    heard=True,
)
NOBODY = Surface(
    "nobody",
    False,
    False,
    False,
    "nobody to ask: only what --yes may cover runs pre-approved; the rest declines",
)
# The page on the owner's paired phone, through their own tailnet (`ui_remote`, 2026-10-18,
# api/remote.py): the full plan shown and answered with a click, as on the laptop; but a phone is
# easier to lose than the laptop is to reach, so what always asks (IRREVERSIBLE, ALWAYS_CONFIRM:
# a sent mail, a public post, an MCP tool) is never confirmed from it: it waits for the laptop.
PHONE = Surface(
    "phone",
    True,
    False,
    False,
    "asked on the paired phone with the full plan shown; Go ahead or No. What always asks is "
    "never confirmed from the phone: do it on the laptop",
)
# Push-to-talk on the paired phone (`ui_remote_voice`, 2026-10-19, decision 13 of
# documents/ui-frontend-decision.md): both the phone's and heard. Every dispatch is put on the
# phone with the words heard (a mis-hearing can reroute), and what always asks is declined
# without asking, `not_by_voice` (settle checks heard first): never from speech, never the phone.
PHONE_HEARD = Surface(
    "phone_heard",
    True,
    False,
    True,
    "asked on the paired phone with the heard words and the full plan shown; Go ahead or No. "
    "What always asks is never run from speech or confirmed from the phone: do it on the laptop",
    heard=True,
)
# Signal's Note to Self (`signal`, 2026-11-22, core/signalchannel.py): typed on the owner's phone
# and read on the laptop, as the paired phone's page is; the plan is sent as a note and the next
# note answers it. What always asks is never confirmed from it: it waits for the laptop.
SIGNAL = Surface(
    "signal",
    True,
    False,
    False,
    "asked in Signal's Note to Self with the plan in words; reply yes or no. What always asks is "
    "never confirmed from Signal: do it on the laptop",
)
# The owner's private chat with their own Telegram bot (`telegram`, 2026-12-07,
# core/telegramchannel.py, decision TG6): as Signal. A Telegram account can be taken over, so
# nothing that cannot be undone may hang on it.
TELEGRAM = Surface(
    "telegram",
    True,
    False,
    False,
    "asked in your private Telegram chat with the plan in words; reply yes or no. What always "
    "asks is never confirmed from Telegram: do it on the laptop",
)
# A voice note to that bot (`telegram_voice`, core/voicenote.py, decision TG7): as PHONE_HEARD.
# Anyone's voice can be in a note, and a word can be misheard.
TELEGRAM_HEARD = Surface(
    "telegram_heard",
    True,
    False,
    True,
    "asked in your private Telegram chat with the heard words; press a button or type yes or no. "
    "What always asks is never run from a voice note: do it on the laptop",
    heard=True,
)
# The VS Code extension (`vscode`, 2026-11-27, documents/github-expert.md): the owner at their
# editor, the full plan shown in a modal dialog; Go ahead or No. What always asks may be
# confirmed there, as in the tray's window, and the extension asks for a typed "yes" first.
EDITOR = Surface(
    "editor",
    True,
    True,
    False,
    "asked in VS Code with the full plan shown; Go ahead or No, and a typed yes for what "
    "cannot be taken back",
)

# Every entry point there is (core/enums.FIXED_ENTRY_POINTS, plus trigger:<id> and
# import:<source> by prefix). A trigger never asks: the bus decides (a dry run, a proposal
# approved later at the terminal, or AUTO pre-approval). Imports never execute anything.
# `ui` is the local web page typed into: someone is there and sees the full plan, exactly as
# in the tray's prompt window.
SURFACES: dict[str, Surface] = {
    "cli": TERMINAL,
    "shell": TERMINAL,
    "hotkey": WINDOW,
    "ui": WINDOW,
    "voice": SPOKEN,
    "ui_voice": HEARD,
    "ui_remote": PHONE,
    "ui_remote_voice": PHONE_HEARD,
    "signal": SIGNAL,
    "telegram": TELEGRAM,
    "telegram_voice": TELEGRAM_HEARD,
    "vscode": EDITOR,
    "api": NOBODY,
    "mcp": NOBODY,  # another agent through `vesper mcp serve` (2026-10-17): it can answer nothing
    "schedule": NOBODY,
    # vesper measuring itself (eval/quality.py's answers, 2026-11-29): no person, never use
    "eval": NOBODY,
    # `vesper demo` (2026-12-13): the person on the tour answers at the keyboard
    "demo": TERMINAL,
    "trigger:": NOBODY,
    "import:": NOBODY,
}
SURFACES_BY_NAME = {
    s.name: s
    for s in (
        TERMINAL,
        WINDOW,
        SPOKEN,
        HEARD,
        PHONE,
        PHONE_HEARD,
        SIGNAL,
        TELEGRAM,
        TELEGRAM_HEARD,
        EDITOR,
        NOBODY,
    )
}
# Kept for readers of Phase 4's voice deliverable: the entry points whose answers are spoken
# aloud and whose questions are put by voice (`vesper voice`, the tray's listener).
SPOKEN_ENTRY_POINTS = frozenset(e for e, s in SURFACES.items() if s is SPOKEN)
# Every entry point whose words were heard rather than typed (`voice`, `ui_voice`,
# `ui_remote_voice`, `telegram_voice`): speech is loose, so an undispatched request is always read
# by the interpreter (core/orchestrator.py).
HEARD_ENTRY_POINTS = frozenset(e for e, s in SURFACES.items() if s.heard)


def surface_for(entry_point: str, override: str | None = None) -> Surface:
    """The surface a request's questions are put on. ``override`` names one explicitly (the
    terminal approving a trigger's proposal); an unknown entry point gets NOBODY."""
    if override is not None:
        return SURFACES_BY_NAME[override]
    if entry_point in SURFACES:
        return SURFACES[entry_point]
    prefix = entry_point.split(":", 1)[0] + ":"
    return SURFACES.get(prefix, NOBODY) if ":" in entry_point else NOBODY


_PATH_FORMATS = frozenset({"file-path", "dir-path"})


@dataclass(frozen=True, slots=True)
class GateDecision:
    capability: str
    required: bool  # must the person say yes before it runs
    always: bool  # nothing may pre-approve it: IRREVERSIBLE or ALWAYS_CONFIRM
    level: SideEffectLevel  # effective
    declared: SideEffectLevel
    reasons: tuple[str, ...]  # why it asks, in the person's words
    reads: tuple[str, ...]  # exact paths the capability reads
    writes: tuple[str, ...]  # where it writes, exactly as far as it is known before running
    sends: tuple[str, ...]  # what leaves the machine and where (the spec's egress function)
    reversible: bool
    undo: str  # how to take it back, in words
    cost: str  # latency and money, from the spec's measured cost_model
    opens: tuple[str, ...] = ()  # programs and files it will start or open (app.open)
    acts: tuple[str, ...] = ()  # what it presses or types inside an application (ui.*)
    # "model": a model's reading chose the capability; "pasted": the rules matched only words the
    # person pasted (W02)
    chosen_by: str = "rules"
    # The way back, as a code (W02's receipt): JOURNAL, APPLICATION, IRREVERSIBLE, VESPER_STORE,
    # RUN_FOLDER or NOTHING; decided with ``undo`` in one branch.
    reversal: str = "none"
    # A COMPOSITE's ACTION steps, each asked about mid-chain with its exact changes (W04): the
    # plan says the write is asked about, never that it "would run without asking".
    asks_later: tuple[str, ...] = ()
    # D1: a step's parameters fed by what an earlier step read from outside the request, with
    # the capability ids that read it (never the value itself).
    untrusted: tuple[tuple[str, tuple[str, ...]], ...] = ()
    # D2: code it will run (code.run_analysis), where and with what it may touch, and the code
    # itself in full: shown whole, never cut by a list's limit.
    runs: tuple[str, ...] = ()
    code: str = ""

    @property
    def headline(self) -> str:
        return headline(self)

    def as_trace_detail(self, answer: str) -> dict[str, Any]:
        detail = {
            "required": self.required,
            "always": self.always,
            "reasons": list(self.reasons),
            "answer": answer,
            "chosen_by": self.chosen_by,
            "reversal": self.reversal,
            "undo": self.undo,
        }
        if self.untrusted:
            detail["untrusted"] = {name: list(sources) for name, sources in self.untrusted}
        return detail


def headline(gate: Any) -> str:
    """The plan's first line, in the person's words: the terminal's and the page's alike."""
    if gate.reasons:
        return f"{gate.capability} asks first, because:"
    later = tuple(getattr(gate, "asks_later", ()) or ())
    if later:
        return f"{gate.capability} asks before {' and '.join(later)} changes anything."
    return f"{gate.capability} would run without asking."


def decide(
    spec: Any,
    assessment: Any,
    params: dict[str, Any],
    *,
    deliver_to: Any = None,
    changes: Sequence[Any] = (),
    sends: Sequence[tuple[str, str]] = (),
    step_actions: Sequence[str] = (),
    rehearsed: Sequence[tuple[str, Sequence[str]]] = (),
    references: Sequence[str] = (),
    spoken: bool = False,
    battery: Any = None,
    chosen_by_model: bool = False,
    chosen_from_paste: bool = False,
    untrusted: Mapping[str, Sequence[str]] | None = None,
    runs: Sequence[str] = (),
    code: str = "",
) -> GateDecision:
    """The gate's decision for running ``spec`` with ``params``. Pure: touches nothing.

    ``changes`` is an ACTION's plan: the exact changes it will make, which the person
    sees and which are then made exactly (``capabilities.actions``). ``sends`` is what a
    networked capability's egress function says leaves the machine: (what, where).
    ``step_actions`` names a COMPOSITE's ACTION steps: their changes exist only once the
    steps before them have run, so each is shown and asked about again, mid-chain, before it
    changes anything; this upfront plan says so instead of "nothing of yours changes".
    ``rehearsed`` (D4, ``core/rehearsal.py``): for a step of ``step_actions`` whose inputs were
    known before anything ran, what its read-only plan would change now: shown in place of
    "its exact changes are shown later", and the step still plans again and asks before it
    changes anything (what it finds may have changed by then).
    ``references`` are values vesper took from the session ("open it", "do it again"): for
    anything that changes the person's files they are shown and asked about every time.
    ``spoken``: the request came from a spoken entry point. Every spoken dispatch asks, the
    heard words read back, because a mis-heard request can route elsewhere and the
    transcription's confidence does not tell (voice bench, 2026-09-27: 77.6% of spoken golden
    requests routed like the typed ones, and changed routes scored up to 0.87).
    ``battery``: the laptop's power state (``core/power.py``, read by the caller so this stays
    pure), or ``None`` when it is unknown or there is nothing to say (plugged in). Adds one
    clause to the cost line for a capability slow enough to be worth knowing about on battery
    (``power.SLOW_MS``); never changes what runs.
    ``chosen_by_model``: a model's reading chose the capability (stage 7), not the rules
    matching the person's own words. A reading is a proposal: words carrying injected
    instructions (a pasted mail, a copied page) can steer it, so it asks before anything is
    sent, kept in vesper's stores or changed; a pure local read still runs at once (W02).
    ``chosen_from_paste``: the rules chose the capability, but only from the words after the
    blank line, the pasted material (core/provenance.py): asked about exactly as a reading is.
    ``untrusted``: parameters a composite or plan step takes from what an earlier step read from
    outside the request (a page, mail, a document, an MCP answer), with what read it (D1,
    core/flow.py). For anything consequential they are named and asked about (a question, as a
    model's reading is: the owner's typed ``--yes`` covers it): an injection in that content may
    have chosen them, and nothing typed earlier saw them.
    """
    level = assessment.level
    declared = spec.side_effects
    is_action = str(spec.capability_class) == "ACTION"
    reasons: list[str] = []

    # What the words ask for beyond the capability, in the person's words. Only rules
    # above the declared level count: "convert" is what doc.convert does, "delete" is not.
    beyond = [
        _WORDS.get(kind, kind)
        for kind in assessment.signals
        if rank(_RULE_LEVELS.get(kind, SideEffectLevel.NONE)) > rank(declared)
    ]
    raised = assessment.raised and rank(assessment.predicted) >= rank(
        SideEffectLevel.FILESYSTEM_WRITE
    )

    # A change on another service names it ("Google Calendar"), and says how many other people
    # that service will tell (gcal.*, 2026-10-09). Telling people cannot be taken back: the
    # plan, not the spec, knows it, so it raises the level and nothing may pre-approve it.
    services = sorted({s for change in changes if (s := getattr(change, "service", ""))})
    told = sum(int(getattr(change, "notifies", 0) or 0) for change in changes)
    # A change may say its own effect and undo in plainer words ("it sends from your Gmail").
    effects = [e for change in changes if (e := getattr(change, "effect", ""))]
    undos = [u for change in changes if (u := getattr(change, "undo", ""))]

    always = False
    if told:
        level = SideEffectLevel.IRREVERSIBLE
        always = True
        people = "1 other person" if told == 1 else f"{told} other people"
        reasons.append(f"this will notify {people} and cannot be taken back")
    elif level is SideEffectLevel.IRREVERSIBLE:
        always = True  # declared or raised by the words: either way, never pre-approved
        if not raised:
            reasons.append("it cannot be fully undone, so it is always confirmed")
    if str(spec.confirmation) == "ALWAYS_CONFIRM":
        always = True
        reasons.append(f"{spec.id} always asks first")
    elif str(spec.confirmation) == "CONFIRM":
        reasons.append(f"{spec.id} asks first")
    if level is SideEffectLevel.APP_STATE and not raised:
        # Raised there by the words alone, the clause below says so; the capability itself
        # changes no application (a reminder kept on "remind me", 2026-10-09).
        reasons.append("it changes a running application")
    # A step that may publish or send (ui.act: a "Post" press, Enter after typing in a browser)
    # cannot be taken back: the plan knows it, so it raises the level and nothing pre-approves
    # it, as for telling other people (2026-10-16, "never auto-post").
    final = [r for change in changes if (r := getattr(change, "irreversible", ""))]
    if final:
        level = SideEffectLevel.IRREVERSIBLE
        always = True
        reasons.extend(dict.fromkeys(final))
    # A plan may know it must be seen every time without being irreversible (code.delegate: what
    # look like keys in the repository, which the agent may read; 2026-10-16): asked, never
    # pre-approved, and said why.
    must_see = [r for change in changes if (r := getattr(change, "always_ask", ""))]
    if must_see:
        always = True
        reasons.extend(dict.fromkeys(must_see))
    if rank(level) >= rank(SideEffectLevel.FILESYSTEM_WRITE):
        # APP_STATE ranks above a file write, but an action declared APP_STATE (open an app,
        # press or type in one) changes no file: saying so would be false (2026-10-03). It
        # still asks, for "asks first" and "changes a running application" above.
        if is_action and effects:
            reasons.extend(dict.fromkeys(effects))
        elif is_action and services:
            reasons.append(f"it changes your {' and '.join(services)}")
        elif is_action and str(spec.side_effects) != "APP_STATE":
            reasons.append("it changes your files")
        if deliver_to is not None:
            reasons.append(f"it copies the result into {deliver_to}")
    if references and (is_action or deliver_to is not None):
        # A path vesper took from the session is never used unseen: shown, and asked about
        # every time; --yes cannot cover it (plan section 8: never guess a path).
        always = True
        reasons.extend(f"vesper picked this from your session: {ref}" for ref in references)
    if raised:
        mentions = " and ".join(beyond[:3]) or "more than it does"
        always_note = (
            ", which always asks first"
            if assessment.predicted is SideEffectLevel.IRREVERSIBLE
            else ""
        )
        # A tool with an undo note keeps something in vesper's own store (spec.py): "reading"
        # would undersell what it does (a reminder kept on "remind me", 2026-10-09).
        does = "keeps it in vesper's own store" if spec.undo_note else f"does {_describe(declared)}"
        if services:  # it does change something, exactly as shown below: never "will not"
            reasons.append(
                f"your request mentions {mentions}{always_note}; {spec.id} changes your "
                f"{' and '.join(services)} only as shown"
            )
        else:
            reasons.append(
                f"your request mentions {mentions}{always_note}; {spec.id} itself only {does} "
                "and will not do that"
            )

    reads = tuple(
        str(value)
        for name, value in params.items()
        if spec.input_schema.get("properties", {}).get(name, {}).get("format") in _PATH_FORMATS
        and spec.input_schema["properties"][name].get("must_exist")
    )
    # Starting a program is not a write to the person's files, and it has no undo: it is
    # shown on its own line, and the undo text says so instead of promising `vesper undo`.
    opens: list[str] = [c.describe() for c in changes if getattr(c, "operation", "") == "open"]
    # Pressing or typing inside an application is not a write to the person's files either,
    # and vesper cannot take it back: its own line, and no promise of `vesper undo` (2026-10-03).
    acts: list[str] = [
        c.describe() for c in changes if getattr(c, "operation", "") in IN_APP_OPERATIONS
    ]
    writes: list[str] = [
        c.describe()
        for c in changes
        if getattr(c, "operation", "") not in ("open", *IN_APP_OPERATIONS)
    ]
    if step_actions:
        seen = {step: tuple(lines) for step, lines in rehearsed}
        for step in step_actions:
            if seen.get(step):
                writes.extend(f"then {step} would {line}" for line in seen[step])
                writes.append(f"{step} plans again, and is asked again before it changes anything")
            else:
                writes.append(f"then {step} changes your files: its exact changes are shown, "
                              "and asked about, before it runs")  # fmt: skip
    elif rank(declared) >= rank(SideEffectLevel.FILESYSTEM_WRITE) and not is_action:
        writes.append("a new folder of its own under data/runs/ (nothing of yours changes)")
    if deliver_to is not None:
        writes.append(f"copies into {deliver_to} (never overwriting: a taken name gets a number)")

    # The way back, as a code the trace keeps (W02's receipt reads it) and the sentence the person
    # is shown, decided together so they never disagree.
    journalled = (
        (is_action and not opens and not acts) or deliver_to is not None or bool(step_actions)
    )
    if acts and not writes:
        reversal = APPLICATION
        undo = "nothing on disk changes, and vesper cannot take it back: undo it in the app"
    elif opens and not writes:
        reversal = APPLICATION
        undo = "nothing on disk changes; close the program yourself to take it back"
    elif journalled:
        reversal, undo = JOURNAL, "vesper undo puts it back"
    elif spec.requires_network and not spec.reversible:  # telegram.send_file
        reversal, undo = IRREVERSIBLE, "vesper cannot take back what it sends"
    elif rank(declared) >= rank(SideEffectLevel.FILESYSTEM_WRITE):
        reversal = RUN_FOLDER
        undo = "nothing of yours changes; its output stays in vesper's run folder"
    elif spec.undo_note:
        reversal = VESPER_STORE
        undo = spec.undo_note  # it keeps something in vesper's own store (spec.py)
    else:
        reversal, undo = NOTHING, "nothing to undo: it changes nothing"
    if level is SideEffectLevel.IRREVERSIBLE and not assessment.raised:
        reversal, undo = IRREVERSIBLE, "some of it cannot be undone"
    if final:
        reversal = IRREVERSIBLE
        undo = "what it posts or sends cannot be taken back; the rest only in the app itself"
    if told:
        teller = " and ".join(services) or "the service"
        reversal = IRREVERSIBLE
        undo = f"it cannot be taken back: {teller} tells the other people at once"
    if undos:  # each different way back said once (a sync both adds tasks and closes reminders)
        undo = "; ".join(dict.fromkeys(undos))

    if spoken:
        reasons.append(SPOKEN_REASON)
    # What a proposal may not do unasked: send, keep in vesper's stores, or change anything.
    from vesper.core.flow import KEEPS

    consequential = (
        is_action
        or bool(sends)
        or bool(step_actions)
        or deliver_to is not None
        or bool(spec.requires_network)
        or bool(spec.undo_note)
        or spec.id in KEEPS
        or rank(level) >= rank(SideEffectLevel.FILESYSTEM_WRITE)
    )
    if chosen_by_model and consequential:
        reasons.append(MODEL_CHOSE_REASON.format(capability=spec.id))
    elif chosen_from_paste and consequential:
        reasons.append(PASTED_REASON.format(capability=spec.id))
    outside = {name: tuple(sources) for name, sources in (untrusted or {}).items() if sources}
    if outside and consequential:
        from vesper.core.flow import said

        reasons.extend(said(outside))

    return GateDecision(
        capability=spec.id,
        required=bool(reasons),
        always=always,
        level=level,
        declared=declared,
        reasons=tuple(reasons),
        reads=reads,
        writes=tuple(writes),
        opens=tuple(opens),
        acts=tuple(acts),
        sends=tuple(f"{what} to {where}" for what, where in sends),
        # What the capability does, not what the words asked for: it will not do the rest.
        reversible=bool(spec.reversible)
        and declared is not SideEffectLevel.IRREVERSIBLE
        and not told,
        undo=undo,
        cost=_cost(spec, battery),
        chosen_by="model" if chosen_by_model else "pasted" if chosen_from_paste else "rules",
        reversal=reversal,
        asks_later=tuple(step_actions),
        untrusted=tuple(outside.items()) if consequential else (),
        runs=tuple(runs),
        code=code,
    )


def settle(
    decision: GateDecision,
    *,
    pre_approved: bool,
    ask: Any,
    entry_point: str = "cli",
    surface: Surface | None = None,
) -> tuple[bool, str]:
    """(go ahead, answer) — asking the person when the decision requires it.

    ``ask(decision)`` returns True, False, or None when there is nobody to ask.
    ``pre_approved`` (--yes) covers what it may: never an ``always`` decision. The surface
    (``surface_for(entry_point)`` unless given) decides the rest: where nobody can be asked,
    ``ask`` is never called; where an answer may not confirm an ``always`` decision (spoken, or
    the phone), it is declined without asking, ``not_by_voice`` or ``not_from_the_phone``.
    """
    where = surface or surface_for(entry_point)
    if not decision.required:
        return True, NOT_ASKED
    if decision.always and where.can_ask and not where.may_confirm_always:
        return False, NOT_BY_VOICE if where.heard else NOT_FROM_THE_PHONE
    if pre_approved and not decision.always:
        return True, PRE_APPROVED
    if not where.can_ask:
        return False, NO_TERMINAL
    answer = ask(decision) if ask is not None else None
    if answer is None:
        return False, NO_TERMINAL
    return (True, APPROVED) if answer else (False, REJECTED)


_RULE_LEVELS = {rule.kind: rule.level for rule in RULES}
# Rule kinds as a person would say them. A kind missing here is shown as its name.
_WORDS = {
    "delete": "deleting", "remove": "removing", "overwrite": "overwriting",
    "permanent": "permanent deletion", "send": "sending", "publish": "publishing",
    "push": "pushing", "install": "installing", "process": "stopping processes",
    "system": "changing system settings", "execute": "running commands",
    "database": "changing a database", "payment": "paying", "account": "changing an account",
    "revert": "going back to an earlier state", "sync": "syncing",
    "open_app": "opening an application", "close_app": "closing an application",
    "in_app": "working in an application", "system_state": "changing system state",
    "move": "moving or renaming files", "organise": "organising files",
    "create_file": "creating files or folders", "save": "saving",
    "transform_file": "converting or archiving files", "produce_file": "producing a file",
    "edit_file": "editing files", "download": "downloading",
    "version_control": "version control", "url": "a web address", "fetch": "fetching",
    "web": "the web", "find": "searching", "local_file": "your files",
    "machine_state": "this machine's state",
}  # fmt: skip


def _describe(level: SideEffectLevel) -> str:
    return {
        SideEffectLevel.NONE: "nothing to your files",
        SideEffectLevel.FILESYSTEM_READ: "reading",
        SideEffectLevel.NETWORK: "fetching",
        SideEffectLevel.FILESYSTEM_WRITE: "writing new files",
        SideEffectLevel.APP_STATE: "changing an application",
        SideEffectLevel.IRREVERSIBLE: "irreversible work",
    }[level]


def _cost(spec: Any, battery: Any = None) -> str:
    from vesper.core.power import SLOW_MS

    model = spec.cost_model
    p50, p95 = getattr(model, "latency_ms_p50", None), getattr(model, "latency_ms_p95", None)
    money = getattr(model, "money_usd", 0) or 0
    timing = f"about {p50:.0f} ms (p95 {p95:.0f} ms)" if p50 and p95 else "latency not measured"
    where = "on this machine" if getattr(model, "runs_local", True) else "off this machine"
    cost = f"{timing}, {where}, ${money:.2f}"
    note = battery.note() if battery is not None else None
    if note and p95 and p95 >= SLOW_MS:
        cost += f" — you're {note}, this will take a while"
    return cost
