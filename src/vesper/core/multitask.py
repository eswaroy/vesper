"""Several tasks in one sentence: split them, put them in order (2026-10-03, the owner's request).

"open excel and select a blank workbook" is two tasks; the resolver alone matched the whole
sentence to one capability and the second task was lost. This module turns one request into
an ordered list of requests, each then handled exactly as if it had been said on its own.

**Rules first** (well under a millisecond): split where a connector ("and", "then", "and then",
"after that", "also", ";", a sentence break) is followed by an *action verb*, so "convert a.pdf
and b.pdf to word" stays one task while "open excel and select a blank workbook" becomes two.
Ordering words are rules too: "first X" moves X to the front; "before A, B" and "B before A" run
B first; "after A, B" and "B after A" run A first.

**A model only when the rules cannot settle the order** (ordering words they did not resolve,
such as "once", "when you're done", "until"): a hosted model is asked for the ordered steps,
and its answer is accepted only if every step is made of the request's own words (the
extractor's grounding rule: a model may reorder and cut, never add a task). Otherwise the
rules' split stands. Never for sensitive words (the egress gate decides), never on the
always-run path: splitting runs on the task's own worker thread.
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

# Verbs a spoken or typed task starts with. A connector before one of these starts a new task.
VERBS = frozenset((
    "open", "close", "start", "launch", "run", "quit", "exit", "select", "choose", "pick",
    "click", "tap", "press", "hit", "type", "enter", "write", "dictate", "create", "make",
    "convert", "search", "find", "look", "show", "tell", "explain", "download", "clone",
    "rename", "move", "copy", "organise", "organize", "sort", "extract", "summarise",
    "summarize", "save", "read", "post", "publish", "share", "play", "pause", "stop", "set",
    "change", "replace", "add", "append", "delete", "remove", "go", "navigate", "scroll",
    "translate", "check", "fetch", "get", "give", "list", "compare", "diff", "merge", "send",
    "email", "call", "take", "put", "fill", "insert", "format", "print", "minimize", "minimise",
    "maximize", "maximise", "switch", "focus", "install", "update", "upload", "generate",
    "draft", "remind", "schedule", "turn",
))  # fmt: skip
_FILLERS = ("please", "also", "then", "and", "now", "next", "after", "that", "can", "you",
            "could", "would", "kindly", "just", "first", "finally", "lastly", "but")  # fmt: skip
# Each alternative carries its own spacing; the one that matches is the split point.
_CONNECTOR = re.compile(
    r"(?:,\s*and\s+then\s+|\s+and\s+then\s+|,\s*then\s+|\s+then\s+|,?\s+after\s+that,?\s+"
    r"|,?\s+afterwards,?\s+|,?\s+and\s+also\s+|,?\s+also\s+|,?\s+but\s+(?=first\b)|;\s*"
    r"|,?\s+and\s+|\.\s+|,\s*)",
    re.IGNORECASE,
)
# A clause that starts with one of these keeps its comma: "before you open excel, download x".
_LEADING_ORDER = re.compile(r"^\s*(?:before|after|once|when)\b", re.IGNORECASE)
_CUES = re.compile(r"\b(?:first|before|after|once|when\s+(?:you(?:'re| are)\s+)?done|until|"
                   r"as\s+soon\s+as|later)\b", re.IGNORECASE)  # fmt: skip
MAX_STEPS = 8


@dataclass(frozen=True, slots=True)
class Split:
    steps: tuple[str, ...]
    method: str  # "single" | "rules" | "model"
    note: str = ""


def _first_word(text: str) -> str:
    words = re.findall(r"[a-z']+", text.lower())
    for word in words:
        if word not in _FILLERS:
            return word
    return ""


def _clean(step: str) -> str:
    step = step.strip().strip(",;. ")
    step = re.sub(r"^(?:and\s+then|and|then|also|after\s+that|afterwards|next|finally|lastly)\s+",
                  "", step, flags=re.IGNORECASE)  # fmt: skip
    return step.strip()


def split_rules(text: str, verbs: frozenset[str] = VERBS) -> list[str]:
    """The request's tasks in the order said, split only before an action verb (``verbs``:
    the planner's wider set, core/planner.py; a spoken request keeps ``VERBS``)."""
    text = " ".join(text.split())
    if not text:
        return []
    pieces: list[str] = []
    start = 0
    for match in _CONNECTOR.finditer(text):
        after = text[match.end() :]
        current = text[start : match.start()]
        if match.group(0).strip() == "," and _LEADING_ORDER.match(current):
            continue  # "before you open excel, download x": one ordered clause, kept whole
        if _first_word(after) in verbs and current.strip():
            pieces.append(current)
            start = match.end()
    pieces.append(text[start:])
    steps = [_clean(p) for p in pieces]
    return [s for s in steps if s]


_FIRST = re.compile(r"^(?:but\s+)?first(?:\s+of\s+all)?,?\s+", re.IGNORECASE)
_BEFORE_LEAD = re.compile(r"^before\s+(?:you\s+)?(.+?),\s*(.+)$", re.IGNORECASE)
_AFTER_LEAD = re.compile(r"^after\s+(?:you\s+)?(.+?),\s*(.+)$", re.IGNORECASE)
_X_BEFORE_Y = re.compile(r"^(.+?)\s+before\s+(?:you\s+)?(.+)$", re.IGNORECASE)
_X_AFTER_Y = re.compile(r"^(.+?)\s+after\s+(?:you\s+)?(.+)$", re.IGNORECASE)


def _verbish(text: str) -> bool:
    """Starts with an action verb, or its -ing form ("creating a folder")."""
    return _first_word(_base(text.strip())) in VERBS


def _base(text: str) -> str:
    """ "opening excel" -> "open excel" (the -ing form ordering words take)."""
    words = text.strip().split(" ", 1)
    head = words[0]
    if head.lower().endswith("ing"):
        stem = head[:-3]
        for candidate in (stem, stem + "e", stem[:-1] if len(stem) > 2 and stem[-1] == stem[-2]
                          else stem):  # fmt: skip
            if candidate.lower() in VERBS:
                head = candidate
                break
    return " ".join([head, *words[1:]]).strip()


def order_rules(steps: list[str]) -> tuple[list[str], bool]:
    """Apply "first", "before" and "after" inside the split steps; True when every ordering
    word found was resolved."""
    ordered: list[str] = []
    resolved = True
    firsts: list[str] = []
    for step in steps:
        if _FIRST.match(step):
            firsts.append(_FIRST.sub("", step))
            continue
        lead = _BEFORE_LEAD.match(step) or _AFTER_LEAD.match(step)
        if lead and _verbish(lead.group(1)) and _verbish(lead.group(2)):
            a, b = _base(lead.group(1)), lead.group(2)
            ordered += [b, a] if step.lower().startswith("before") else [a, b]
            continue
        inner = _X_BEFORE_Y.match(step) or _X_AFTER_Y.match(step)
        if inner and _verbish(inner.group(1)) and _verbish(inner.group(2)):
            a, b = inner.group(1), _base(inner.group(2))
            ordered += [a, b] if " before " in step.lower() else [b, a]
            continue
        if _CUES.search(step):
            resolved = False
        ordered.append(step)
    return [*firsts, *ordered], resolved


def split(text: str, model: Callable[[str], list[str] | None] | None = None) -> Split:
    """The tasks in a request, in the order to run them.

    ``model(text)`` returns ordered steps or None (no model, refused, or ungrounded); it is
    asked only when the rules found ordering words they could not resolve.

    A task of several steps in the browser stays whole (2026-10-24, browser.task): split, "search
    for a usb c hub" would lose the "amazon" it belongs to; the task loop takes its steps."""
    from vesper.core import webtaskwords

    if webtaskwords.browser_task(text) is not None:
        return Split((" ".join(text.split()),), "single")
    steps = split_rules(text)
    if not steps:
        return Split((), "single")
    ordered, resolved = order_rules(steps)
    if len(ordered) == 1 and resolved:
        return Split((ordered[0],), "single")
    if not resolved and model is not None:
        answer = model(text)
        if answer:
            return Split(tuple(answer[:MAX_STEPS]), "model")
    note = "" if resolved else "ordering words were kept in the order said"
    return Split(tuple(ordered[:MAX_STEPS]), "rules", note)


# ------------------------------------------------------------------ the model's part
PROMPT_VERSION = "split-1"
_INSTRUCTIONS = """You split one request into the separate tasks it asks for, in the order
they must be done. Reply with a JSON list of strings and nothing else. Each string is one task,
written with the request's own words (you may drop joining words such as "and", "then",
"before", "after", "once", "first"; never add words, tasks or details). If it is one task,
reply with a list of one."""
_WORD = re.compile(r"[a-z0-9']+")
_JOINING = frozenset({"and", "then", "before", "after", "once", "first", "when", "done", "you",
                      "re", "are", "finished", "until", "as", "soon", "later", "that",
                      "afterwards", "also", "next", "finally"})  # fmt: skip


def grounded_steps(answer: str, request: str) -> list[str] | None:
    """The model's steps, only if they are a list of the request's own words; else None."""
    body = answer.strip()
    fenced = re.match(r"^```(?:json)?\s*\n(.*?)\n```$", body, re.DOTALL)
    if fenced:
        body = fenced.group(1)
    try:
        steps = json.loads(body)
    except json.JSONDecodeError:
        return None
    if not isinstance(steps, list) or not steps or len(steps) > MAX_STEPS:
        return None
    said = set(_WORD.findall(request.lower()))
    cleaned = []
    for step in steps:
        if not isinstance(step, str) or not step.strip():
            return None
        words = [w for w in _WORD.findall(step.lower()) if w not in _JOINING]
        if not words or any(w not in said and _base(w) not in said for w in words):
            return None  # a word the person did not say: a task the model made up
        cleaned.append(step.strip())
    return cleaned


def model_splitter(
    runtime: object, on_call: Callable[[object, float], None] | None = None
) -> Callable[[str], list[str] | None]:
    """A ``model`` for ``split`` from a ``core.model_runtime.ModelRuntime``: verified, one
    repair, one rung up; anything ungrounded is None, and the rules' split stands.

    ``on_call(call, duration_ms)`` receives every ``ModelCall`` made, so the caller can trace
    it (``orchestrator.model_call_records``): no model call goes unrecorded."""
    import time

    from vesper.core.cascade import Check

    def ask(text: str) -> list[str] | None:
        def check(answer: str) -> Check:
            steps = grounded_steps(answer, text)
            if steps is None:
                return Check(False, "reply with a JSON list of tasks in the request's own words",
                             repairable=True)  # fmt: skip
            return Check(True, "grounded", value=steps)

        messages = [{"role": "system", "content": _INSTRUCTIONS},
                    {"role": "user", "content": text}]  # fmt: skip
        started = time.perf_counter()
        try:
            call = runtime.complete(messages, check, max_tokens=300)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - no model, no network, a refusal: the rules stand
            return None
        if on_call is not None:
            on_call(call, (time.perf_counter() - started) * 1000)
        result = call.result
        return result.value if result is not None and result.succeeded else None

    return ask
