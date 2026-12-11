"""What vesper can do on this machine today, computed from the running system (P1).

No written list of what works: an ``Ability`` is derived from the registry, the health marks, the
vault's names, Google's grant record, the programs in ``core/binaries``, and each switch's own
settings, so the answer cannot go stale. Five states, said differently:

- **ready**: it can do this now;
- **needs setup**: once the owner runs the command given;
- **off**: built, off until the owner types the command;
- **degraded**: set aside, with why;
- **not built**: goes on the wish list.

**Never a value**: secrets by name only, and a model gets only ``compact`` (names and states). No
model is called here. ``answer`` is pure over a ``Machine``; ``read_machine`` is the only thing
that looks at this computer.
"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vesper.core.selfwords import Question

READY, NEEDS_SETUP, OFF, DEGRADED, NOT_BUILT = (
    "ready",
    "needs_setup",
    "off",
    "degraded",
    "not_built",
)
# A subject is matched to a capability's meaning only at or above these (cosine, bge-small).
CAN_FLOOR = 0.78
HOW_FLOOR = 0.82
CLOSE = 0.03  # two matches this close are both named
MODEL_KEYS = ("gemini_api_key", "groq_api_key")
GOOGLE_SIGN_IN = "vesper google auth"
# MODEL capabilities whose handler never offers a hosted rung (a test keeps this in step).
LOCAL_ONLY_MODELS = frozenset({"model.triage_mail", "model.summarize_page"})

SWITCHES = (
    "calendar_alerts", "morning_briefing", "commitment_alerts", "github_alerts", "kaggle_alerts",
    "telugu", "interrupt", "owner_voice", "phone", "phone_voice", "lid_closed", "sign_in_start",
    "ocr", "reminder_alerts",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Machine:
    """This computer, by name only."""

    secrets: frozenset[str]
    google_scopes: frozenset[str]  # events, mail_read, mail_send, drive, tasks, contacts
    programs: frozenset[str]
    docker_running: bool
    browser_extension: bool
    local_model: bool
    switches: frozenset[str]
    degraded: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Ability:
    id: str
    what: str
    state: str
    command: str = ""
    why: str = ""

    @property
    def usable(self) -> bool:
        return self.state == READY


@dataclass(frozen=True, slots=True)
class Answer:
    kind: str
    text: str
    state: str | None = None
    abilities: tuple[str, ...] = ()
    command: str = ""
    why: str = ""
    commands: tuple[str, ...] = ()
    not_built: tuple[str, ...] = ()


# ------------------------------------------------------------------ what does not exist
_NOT_BUILT: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern, re.IGNORECASE))
    for name, pattern in (
        (
            "smart home control",
            r"\b(?:smart\s+(?:lights?|plugs?|home|tv)|air\s+condition\w*|"
            r"thermostat|home\s+assistant)\b",
        ),
        (
            "transcribing meetings",
            r"\b(?:transcrib\w*\s+(?:my\s+)?meetings?|meeting\s+notes\s+"
            r"automatically)\b",
        ),
        ("weather", r"\b(?:the\s+)?weather\b"),
        ("filing taxes", r"\b(?:file|filing)\s+(?:my\s+)?tax\w*\b"),
        (
            "editing photos or videos",
            r"\bedit\w*\s+(?:my\s+)?(?:photos?|pictures?|images?|videos?)\b",
        ),
        (
            "making images",
            r"\b(?:generate|create|draw|make)\s+(?:an?\s+)?(?:image|picture|photo)\b",
        ),
        ("phone calls", r"\b(?:make|place)\s+(?:an?\s+)?(?:phone\s+)?calls?\b"),
        ("messaging apps", r"\b(?:whatsapp|telegram|signal|instagram)\b"),
        ("payments", r"\bpay\s+(?:my\s+)?\w*\s*bills?\b|\bpayments?\b"),
        ("trading", r"\btrad\w+\s+(?:stocks?|shares?|crypto)\b"),
        ("your bank accounts", r"\bbank\s+(?:spending|account|balance|statement)\w*\b"),
        ("powering the machine off", r"\bshut\s*down\s+(?:my\s+)?(?:laptop|computer|pc)\b"),
        ("creating user accounts", r"\bnew\s+user\s+accounts?\b"),
        (
            "posting anywhere but Bluesky",
            r"\bpost\w*\s+(?:on|to)\s+(?:twitter|x\b|linkedin|facebook)",
        ),
        ("printing", r"\bprint\s+(?:a|my|the|this)?\s*(?:document|file|page)"),
        ("installing software", r"\binstall\s+(?:software|programs?|apps?)\b"),
        ("running shell commands", r"\b(?:run|execute)\s+(?:shell\s+)?commands?\b"),
        ("merging pull requests", r"\bmerge\s+(?:my\s+)?(?:pull\s+requests?|prs?)\b"),
        ("acting by looking at the screen", r"\bcontrol\s+the\s+mouse\b"),
        ("ordering food", r"\border\s+(?:some\s+)?food\b"),
        ("booking travel", r"\bbook\s+(?:a\s+)?(?:flight|hotel|train|cab)s?\b"),
    )
)


# ------------------------------------------------------------------ what is not a capability
@dataclass(frozen=True, slots=True)
class Feature:
    id: str
    what: str
    words: re.Pattern[str]
    switch: str | None = None
    on: str = ""  # how to turn it on
    needs: Callable[[Machine], tuple[str, str] | None] | None = None  # (command, why) when missing
    off_command: str = ""


def _answering(m: Machine) -> tuple[str, str] | None:
    if m.local_model or set(MODEL_KEYS) & m.secrets:
        return None
    return "vesper secrets set gemini_api_key", "a model key (or the local model)"


def _local(m: Machine) -> tuple[str, str] | None:
    if m.local_model:
        return None
    return "the local model in models/qwen3.5-gguf-local", "the local model's files"


def _google(m: Machine) -> tuple[str, str] | None:
    return None if "google_refresh_token" in m.secrets else (GOOGLE_SIGN_IN, "your Google sign-in")


def _drive(m: Machine) -> tuple[str, str] | None:
    return None if "drive" in m.google_scopes else (
        "vesper google auth --with drive", "the Google Drive permission")  # fmt: skip


def _docker(m: Machine) -> tuple[str, str] | None:
    if m.docker_running:
        return None
    return "Start Docker Desktop (then vesper factory setup once)", "the Docker sandbox"


def _have(words: str) -> re.Pattern[str]:
    return re.compile(words, re.IGNORECASE)


FEATURES: tuple[Feature, ...] = (
    Feature("model.answer", "answer questions, explain things and write text",
            _have(r"\b(?:explain\s+things|answer\s+questions|write\s+(?:poems?|essays?|stories)|"
                  r"translat\w+|gemini\s+key|give\s+you\s+my\s+\w+\s+key)\b"), needs=_answering),
    Feature("model.local", "answer on this machine with the local model",
            _have(r"\b(?:without\s+the\s+internet|offline|local\s+model)\b"), needs=_local),
    Feature("undo", "undo what I changed", _have(r"\bundo\b"), on="vesper undo"),
    Feature("trace", "show what I did and why",
            _have(r"\b(?:what\s+you\s+did\s+and\s+why|see\s+why)\b"), on="vesper trace"),
    Feature("forget", "delete what I stored",
            _have(r"\bdelete\s+something\s+you\s+stored\b"), on="vesper forget"),
    Feature("corpus", "answer from your own files",
            _have(r"\bsearch\s+my\s+documents\b"), on="vesper corpus add"),
    Feature("corpus.drive", "index a Google Drive folder", _have(r"\bgoogle\s+drive\b"),
            needs=_drive),
    Feature("calendar.agenda", "read calendar files",
            _have(r"\bcalendar\s+files?\b"), on="vesper calendar add"),
    Feature("google", "use your Google account",
            _have(r"\b(?:connect\s+my\s+google|google\s+account)\b"), needs=_google),
    Feature("factory", "write new tools for myself",
            _have(r"\b(?:write\s+new\s+tools|new\s+tools\s+for\s+yourself)\b"), needs=_docker),
    Feature("learn.answer", "check code exercises in the sandbox",
            _have(r"\bsandbox\w*\s+practice|code\s+exercises?\b"), needs=_docker),
    Feature("ui", "use the page", _have(r"\buse\s+the\s+page\b"), on="vesper ui"),
    Feature("phone", "reach you from your phone", _have(r"\bphone\b"), "phone", "vesper remote on"),
    Feature("phone.lid_closed", "stay reachable with the lid closed", _have(r"\blid\b"),
            "lid_closed", "vesper remote stay on"),
    Feature("alerts.calendar", "say a calendar event before it starts",
            _have(r"\bcalendar\s+alerts?\b|\bcalendar\s+event\s+is\s+close\b"),
            "calendar_alerts", "vesper google alerts on", off_command="vesper google alerts off"),
    Feature("briefing.morning", "give a spoken morning briefing", _have(r"\bmorning\s+briefing\b"),
            "morning_briefing", "vesper briefing morning on"),
    Feature("alerts.reminders", "say reminders when they fall due",
            _have(r"\breminders?\s+when\s+they\s+are\s+due\b"), "reminder_alerts",
            "vesper reminders alerts on"),
    Feature("alerts.commitments", "say when a commitment is at risk",
            _have(r"\bcommitments?\s+are\s+at\s+risk\b"), "commitment_alerts",
            "vesper commitments alerts on"),
    Feature("alerts.github_ci", "say when a CI run finishes", _have(r"\bci\s+run\s+finishes\b"),
            "github_alerts", "vesper github alerts on"),
    Feature("alerts.kaggle_run", "say when a Kaggle run ends", _have(r"\bkaggle\s+run\s+ends\b"),
            "kaggle_alerts", "vesper kaggle alerts on"),
    Feature("voice.telugu", "understand Telugu", _have(r"\btelugu\b"), "telugu",
            "vesper voice language on te"),
    Feature("voice.interrupt", "let you interrupt me while I talk", _have(r"\binterrupt\b"),
            "interrupt", "vesper voice interrupt on"),
    Feature("voice.enroll", "learn your voice", _have(r"\benroll\b"), "owner_voice",
            "vesper voice enroll"),
    Feature("ocr", "read text from a window with no controls",
            _have(r"\bread\s+text\s+from\b|\bocr\b"), "ocr", "vesper ocr enable windows"),
)  # fmt: skip
_BY_ID = {feature.id: feature for feature in FEATURES}

# Words the vector cannot place reliably: the ability they mean, by capability id.
_ALIASES: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), ids)
    for pattern, ids in (
        (r"\bbrowser\s+extension\b|\bbrowser\s+tabs?\b", ("browser.act",)),
        (r"\bmulti\s+step\s+task\b", ("browser.task",)),
        (
            r"\bweb\s+search\b|\bsearch\s+the\s+web\b|\blook\s+things\s+up\s+online\b",
            ("web.search",),
        ),
        (r"\bconnect\s+kaggle\b|\bkaggle\b", ("kaggle.run",)),
        (r"\bbluesky\b", ("social.post_bluesky",)),
        (r"\bgoogle\s+tasks\b", ("tasks.sync_google",)),
        (r"\bgoogle\s+contacts\b", ("contacts.google_search",)),
        (r"\bclaude\s+code\b", ("code.delegate",)),
        (r"\b(?:read|see|check)\s+(?:my\s+)?calendar\b", ("gcal.free_slots", "calendar.agenda")),
        (r"\b(?:read|see|check)\s+(?:my\s+)?e-?mails?\b", ("gmail.read", "gmail.search")),
        (r"\bsend\s+an?\s+e-?mail\b", ("gmail.send",)),
        (r"\bsort\s+my\s+inbox\b", ("gmail.triage",)),
        (r"\b(?:add|create)\b.*\bcalendar\b", ("gcal.create_event",)),
        (r"\bmove\b.*\bcalendar\b", ("gcal.move_event",)),
        (r"\bset\s+(?:a\s+)?reminders?\b", ("reminders.create",)),
        (r"\bremember\s+things\b", ("memory.remember",)),
    )
)
_ALWAYS_NEEDS = {
    "browser.act": "extension",
    "browser.task": "extension",
    "routine.run": "extension",
}
_PROGRAMS = {"code.delegate": ("claude_code", "Claude Code")}


def _program_needed(spec: Any) -> tuple[str, str] | None:
    """A program the spec's preconditions name, as (the program, how to say it)."""
    if spec.id in _PROGRAMS:
        return _PROGRAMS[spec.id]
    for condition in spec.preconditions:
        if isinstance(condition, Mapping):
            if condition.get("service_available") == "office":
                return "soffice", "LibreOffice"
            if "binary_available" in condition:
                return str(condition["binary_available"]), str(condition["binary_available"])
    return None


_SHORT_SCOPES = {"calendar.events": "events", "gmail.readonly": "mail_read",
                 "gmail.send": "mail_send", "drive.readonly": "drive", "tasks": "tasks",
                 "contacts.readonly": "contacts"}  # fmt: skip


def _scope_name(scope: str) -> str:
    return _SHORT_SCOPES.get(scope.rsplit("/", 1)[-1], scope)


def _spec_state(
    spec: Any, machine: Machine, registry: Any, seen: frozenset[str] = frozenset()
) -> Ability:
    from vesper.core import connectors
    from vesper.safety.secrets import how_to_add

    what = spec.intent.description.rstrip(".")
    if spec.id in machine.degraded:
        return Ability(spec.id, what, DEGRADED, why=machine.degraded[spec.id])
    missing = [name for name in spec.requires_secrets if name not in machine.secrets]
    if missing:
        command = how_to_add(missing[0]).replace("add it with ", "").strip("`")
        if any(name.startswith("google_") for name in missing):
            command = GOOGLE_SIGN_IN
        return Ability(spec.id, what, NEEDS_SETUP, command, f"needs {missing[0]}")
    needed = connectors.GOOGLE_NEEDS.get(spec.id, ())
    lacking = [scope for scope in needed if _scope_name(scope) not in machine.google_scopes]
    if lacking:
        name = connectors.OPTIONAL_NAMES.get(lacking[0])
        command = f"{GOOGLE_SIGN_IN} --with {name}" if name else GOOGLE_SIGN_IN
        return Ability(spec.id, what, NEEDS_SETUP, command, "needs a Google permission")
    if _ALWAYS_NEEDS.get(spec.id) == "extension" and not machine.browser_extension:
        return Ability(
            spec.id, what, NEEDS_SETUP, "vesper browser setup", "needs the browser extension"
        )
    program = _program_needed(spec)
    if program is not None and program[0] not in machine.programs:
        return Ability(spec.id, what, NEEDS_SETUP, program[1], f"needs {program[1]}")
    class_name = str(spec.capability_class)
    if class_name == "MODEL" and spec.id in LOCAL_ONLY_MODELS and not machine.local_model:
        return Ability(spec.id, what, NEEDS_SETUP, "the local model", "needs the local model")
    if (
        class_name == "MODEL"
        and not machine.local_model
        and not (set(MODEL_KEYS) & machine.secrets)
    ):
        return Ability(
            spec.id, what, NEEDS_SETUP, "vesper secrets set gemini_api_key", "needs a model key"
        )
    if class_name == "COMPOSITE" and spec.id not in seen:
        for step in spec.steps or ():
            inner = registry.by_id.get(step.capability)
            if inner is None:
                continue
            found = _spec_state(inner, machine, registry, seen | {spec.id})
            if found.state != READY:
                return Ability(spec.id, what, found.state, found.command, found.why)
    return Ability(spec.id, what, READY)


def state_of(capability_id: str, machine: Machine, registry: Any) -> Ability:
    return _spec_state(registry.by_id[capability_id], machine, registry)


def feature_state(feature_id: str, machine: Machine) -> Ability:
    feature = _BY_ID[feature_id]
    if feature.needs is not None:
        missing = feature.needs(machine)
        if missing is not None:
            return Ability(feature.id, feature.what, NEEDS_SETUP, missing[0], missing[1])
        return Ability(feature.id, feature.what, READY, feature.on)
    if feature.switch is not None and feature.switch not in machine.switches:
        return Ability(feature.id, feature.what, OFF, feature.on, "off until you say")
    return Ability(feature.id, feature.what, READY, feature.off_command or feature.on)


def _reply(what: Ability, *others: Ability) -> str:
    names = ", ".join(other.what for other in others)
    also = f" (also: {names})" if names else ""
    if what.state == READY:
        how = f" Use `{what.command}`." if what.command.startswith("vesper ") else ""
        return f"Yes: I can {what.what[0].lower() + what.what[1:]}{also}.{how}"
    if what.state == NEEDS_SETUP:
        lower = what.what[0].lower() + what.what[1:]
        return f"Not yet: {lower} {what.why}. To set it up: {what.command}."
    if what.state == OFF:
        return f"It's built and off until you say so. Turn it on with `{what.command}`."
    return f"That's set aside right now: {what.why}."


def answer(question: Question, machine: Machine, registry: Any, embedder: Any) -> Answer | None:
    if question.kind == "off":
        return off(machine)
    if question.kind == "needs":
        return needs(machine, registry)
    if question.kind == "cannot":
        return cannot()
    if question.kind == "new":
        return new_since(_last_seen(), registry)
    subject = question.subject
    for name, pattern in _NOT_BUILT:
        if pattern.search(subject):
            return Answer(question.kind, f"No, I can't do that ({name} isn't built). It goes on "
                                         "the wish list.", NOT_BUILT)  # fmt: skip
    for feature in FEATURES:
        if feature.words.search(subject):
            found = feature_state(feature.id, machine)
            return Answer(
                question.kind, _reply(found), found.state, (found.id,), found.command, found.why
            )
    matches = _matched(subject, question, machine, registry, embedder)
    if not matches:
        return None
    return Answer(question.kind, _reply(matches[0], *matches[1:]), matches[0].state,
                  tuple(m.id for m in matches), matches[0].command, matches[0].why)  # fmt: skip


def _matched(
    subject: str, question: Question, machine: Machine, registry: Any, embedder: Any
) -> list[Ability]:
    for pattern, ids in _ALIASES:
        if pattern.search(subject):
            return [state_of(i, machine, registry) for i in ids if i in registry.by_id]
    vector = embedder.embed([subject])[0]
    floor = CAN_FLOOR if question.kind == "can" else HOW_FLOOR
    offered = [spec for spec in registry.specs if spec.resolvable and not spec.intent.step_only]
    ranked = registry.match(vector, limit=4, among=offered)
    if not ranked or ranked[0].score < floor:
        return None
    return [_spec_state(m.spec, machine, registry) for m in ranked
            if m.score >= floor and ranked[0].score - m.score <= CLOSE]  # fmt: skip


def off(machine: Machine) -> Answer:
    rows = [feature_state(f.id, machine) for f in FEATURES if f.switch is not None]
    down = tuple(row for row in rows if row.state == OFF)
    if not down:
        return Answer("off", "Everything that can be switched on is on.")
    listing = "; ".join(f"{row.what} (`{row.command}`)" for row in down)
    return Answer("off", "Off until you say so: " + listing + ".",
                  abilities=tuple(row.id for row in down))  # fmt: skip


def needs(machine: Machine, registry: Any) -> Answer:
    commands: dict[str, None] = {}
    for spec in registry.specs:
        if spec.resolvable and not spec.intent.step_only:
            found = _spec_state(spec, machine, registry)
            if found.state == NEEDS_SETUP:
                commands.setdefault(found.command)
    for feature in FEATURES:
        found = feature_state(feature.id, machine)
        if found.state == NEEDS_SETUP:
            commands.setdefault(found.command)
    for capability, why in machine.degraded.items():
        commands.setdefault(f"{capability}: {why}")
    if not commands:
        return Answer("needs", "Nothing right now: everything is set up.")
    return Answer("needs", "To do everything I can: " + "; ".join(f"`{c}`" for c in commands) + ".",
                  commands=tuple(commands))  # fmt: skip


def cannot() -> Answer:
    names = tuple(name for name, _ in _NOT_BUILT)
    text = "Not built: " + ", ".join(names) + ". Ask and it goes on the wish list."
    return Answer("cannot", text,
                  not_built=names)  # fmt: skip


def last_seen_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "selfmodel" / "last_seen.json"


def _last_seen() -> frozenset[str]:
    try:
        return frozenset(json.loads(last_seen_path().read_text(encoding="utf-8")).get("seen", ()))
    except (OSError, ValueError, AttributeError):
        return frozenset()


def note_seen(registry: Any) -> None:
    """Records what exists now, so "what's new" can compare later. Written after it is answered."""
    target = last_seen_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps({"seen": sorted(s.id for s in registry.specs)}), encoding="utf-8")
    staged.replace(target)


def new_since(seen: frozenset[str], registry: Any) -> Answer:
    fresh = tuple(sorted(spec.id for spec in registry.specs if spec.resolvable
                         and not spec.intent.step_only and spec.id not in seen))  # fmt: skip
    if not fresh:
        return Answer("new", "Nothing new since you last asked.")
    return Answer(
        "new", "New since you last asked: " + ", ".join(fresh[:20]) + ".", abilities=fresh
    )


def setup_clause(machine: Machine, registry: Any) -> str:
    """For "what can you do": how much waits on the owner, by count, and how to ask for the list."""
    waiting = len(needs(machine, registry).commands)
    down = len(off(machine).abilities)
    if not waiting and not down:
        return ""
    return (
        f' {waiting} things need setting up (ask "what do you need from me") and {down} are off'
        ' until you say (ask "what is switched off").'
    )


def compact(machine: Machine, registry: Any) -> list[dict[str, str]]:
    """What a model may be told: each capability's name and state, never a value or a command."""
    rows = [{"id": s.id, "state": _spec_state(s, machine, registry).state}
            for s in registry.specs if s.resolvable and not s.intent.step_only]  # fmt: skip
    return rows + [{"id": f.id, "state": feature_state(f.id, machine).state} for f in FEATURES]


def commands_named(registry: Any) -> Sequence[str]:
    """Every setup or switch command the self-model can say (a test runs each through the CLI)."""
    found = {f.on for f in FEATURES if f.on} | {f.off_command for f in FEATURES if f.off_command}
    found |= {"vesper browser setup", GOOGLE_SIGN_IN, "vesper google auth --with drive",
              "vesper google auth --with tasks", "vesper google auth --with contacts",
              "vesper secrets set gemini_api_key"}  # fmt: skip
    return sorted(found)


def command_exists(command: str) -> bool:
    """A real ``vesper`` command, as far as its subcommands go? Arguments are not checked."""
    if not command.startswith("vesper "):
        return True
    from vesper.cli.main import build_parser

    parser = build_parser()
    for word in command.split()[1:]:
        if word.startswith("-"):
            break
        choices = next(
            (
                action.choices
                for action in parser._actions
                if action.choices and action.nargs == "A..."
            ),
            None,
        )
        if choices is None:
            return True  # a positional argument: the command itself was found
        if word not in choices:
            return False
        parser = choices[word]
    return True


# ------------------------------------------------------------------ this computer
def _read_switches() -> frozenset[str]:
    from vesper.api import remote
    from vesper.core import alarms, languages, ocr, reachable
    from vesper.core.voice import load_settings

    voice = load_settings()
    found = {
        "reminder_alerts": alarms.read_settings().get("enabled"),
        "calendar_alerts": alarms.read_calendar_alerts().get("enabled"),
        "morning_briefing": alarms.read_morning().get("enabled"),
        "kaggle_alerts": alarms.read_kaggle_alerts().get("enabled"),
        "github_alerts": alarms.read_github_alerts().get("enabled"),
        "commitment_alerts": alarms.read_commitment_alerts().get("enabled"),
        "telugu": "te" in languages.selected(),
        "interrupt": voice.get("interrupt") is True,
        "owner_voice": voice.get("owner_check") is True,
        "phone": remote.described().get("on"),
        "phone_voice": remote.voice_on(),
        "lid_closed": reachable.is_on(),
        "ocr": ocr.enabled() is not None,
    }
    return frozenset(name for name, on in found.items() if on)


def _docker_running() -> bool:
    try:
        return Path("//./pipe/docker_engine").exists()
    except OSError:
        return False


def _local_model_present() -> bool:
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary
    from vesper.core.local_llm import QWEN, VARIANTS
    from vesper.core.paths import home

    try:
        resolve_binary("llama_server")
    except BinaryUnavailableError:
        return False
    folder = home() / "models" / QWEN.folder
    return any((folder / variant.file).is_file() for variant in VARIANTS)


def read_machine(*, vault_factory: Callable[[], Any] | None = None) -> Machine:
    """What this computer holds now, by name only: nothing activated, nothing sent."""
    from vesper.capabilities import health
    from vesper.capabilities.tools import google
    from vesper.core import connectors
    from vesper.core.binaries import KNOWN_BINARIES, BinaryUnavailableError, resolve_binary

    inputs = connectors.read(vault_factory=vault_factory, browsers=lambda: ())
    programs = set()
    for name in KNOWN_BINARIES:
        try:
            resolve_binary(name)
        except BinaryUnavailableError:
            continue
        programs.add(name)
    grant = google.read_grant()
    scopes = frozenset() if grant is None else frozenset(_scope_name(s) for s in grant.scopes)
    state = health.HealthState.open()
    degraded = {mark: str(state.marks[mark].reason) for mark in state.marks}
    try:
        from vesper.core import browserbridge

        registered = bool(browserbridge.registered())
    except OSError:
        registered = False
    return Machine(inputs.secrets, scopes, frozenset(programs), _docker_running(), registered,
                   _local_model_present(), _read_switches(), degraded)  # fmt: skip


# ------------------------------------------------------------------ what a model is told
# Each family's capability id prefixes and the plain words a model is given (2026-12-06,
# documents/abilities-line.md). A model answering as vesper denied abilities vesper has (26 of
# 273 live answers in 60 days held a denial): it had never been told what vesper's tools do.
FAMILIES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("gmail.", "mail.", "contacts."),
     "read, search, draft and send the person's Gmail, finding people in their contacts"),
    (("gcal.", "calendar."), "read and change their Google Calendar and find free time"),
    (("reminders.", "commitments.", "tasks.", "briefing."),
     "keep reminders and commitments, say them when due, sync Google Tasks, give a briefing"),
    (("meeting.",), "prepare a brief before a meeting"),
    (("gh.", "git.", "repo.", "env."),
     "work with GitHub pull requests, issues and CI, and git; check a repository for leaked "
     "keys; diagnose an error message"),
    (("arxiv.", "paper.", "notes."), "search arXiv and download or teach a paper"),
    (("hf.",), "search and download Hugging Face models"),
    (("web.", "browser.", "reference.", "routine."),
     "search the web, read pages, and take steps in their browser, never buying, paying or "
     "posting"),
    (("social.",), "post to their Bluesky, always asking first"),
    (("app.", "settings.", "system.", "ui.", "office."),
     "open apps, click and type in the app in front, open Windows settings, and set Wi-Fi, "
     "Bluetooth, volume and brightness"),
    (("fs.", "doc.", "docx.", "xlsx.", "pptx.", "deck.", "pdf.", "file.", "text.", "calc.",
      "image.", "humanize."),
     "organise files; make or edit Word, Excel, PowerPoint and PDF files; compare texts; "
     "calculate exactly; answer questions about a file or an image; edit writing for clarity"),
    (("data.", "ml."), "inspect, analyse and convert datasets and estimate GPU memory"),
    (("kaggle.", "experiments."), "run and follow training runs on their Kaggle"),
    (("code.",), "hand coding work to a coding agent"),
    (("project.",), "keep project decisions and give a standup"),
    (("memory.", "corpus.", "knowledge."), "remember what they ask, answer from their files and "
                                           "keep a paper library"),
    (("learn.",), "give practice in math, Python, ML and Telugu"),
    (("orders.",), "run standing checks on a schedule"),
    (("telegram.",), "send files to their phone"),
    (("research.",), "follow research topics and give a digest"),
)  # fmt: skip

# What the line leaves out on purpose: vesper's own machinery and views, reached by its own
# commands; a person asking about them is answered by the self-knowledge rules, not a model.
UNSAID: dict[str, str] = {
    "build": "the build loop: the owner's, typed stage by stage",
    "evals": "the owner's own eval sets, run at a terminal",
    "factory": "vesper writing its own tools: approval is typed only",
    "gaps": "the wish list, a view of vesper's own",
    "inbox": "the phone's capture inbox, a view of vesper's own",
    "jobs": "vesper's job queue, a view of its own",
    "mcp": "other agents' tools: registered and called only at the terminal",
    "mode": "vesper's own modes",
    "models": "vesper's own model list",
    "triggers": "vesper's own triggers: switched on only by the owner, typed",
}


ABILITIES_OPENING = "vesper's own tools, not you,"  # how a test or reader knows the line


def abilities_line(registry: Any) -> str:
    """One system line: what vesper's own tools can do here, in plain words, only for families
    whose capabilities are in ``registry``. Empty when none. Never a value or a command."""
    ids = tuple(getattr(registry, "by_id", {}))
    said = [words for prefixes, words in FAMILIES
            if any(i.startswith(prefixes) for i in ids)]  # fmt: skip
    if not said:
        return ""
    return (
        ABILITIES_OPENING
        + " can do these on this computer when asked in words, and nothing else: "
        + "; ".join(said)
        + ". Asked whether vesper can do one of these, or asked to do it, never say it cannot: "
        "say vesper can and give the words to type (e.g. send an email to ... saying ...). For "
        "anything not listed (calls, other apps' messages, payments, shopping, home devices), "
        "say vesper cannot do it yet. You answer in words only: never say any of it has been "
        "done."
    )
