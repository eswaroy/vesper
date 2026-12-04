"""The local reader's training set (top-tier C3): what Qwen3.5-2B is taught to read.

The job is one: read a request the rules did not place, as ``core/interpreter`` asks a model to,
choosing among a short list of capabilities (``interpreter.shortlist``) or answer, chat, wish.
The owner's answers (2026-12-04) fix what it may learn from:

- **the golden set's entries**, labelled by their own decision (a dispatch is its capability,
  a model route an answer, a wish a wish);
- **requests written by rule** from the specs' own examples (each example and fixed variants of
  it: "can you ...", "please ...", "hey vesper, ..."), labelled by construction;
- **Groq's gpt-oss-120b as the only teacher**, for what no construction labels: a wish's reply,
  a greeting's chat, and what an anti-example is instead (never the spec it is anti to);
- **never the owner's own requests**, and never the fresh slice (``golden/reader_fresh.yaml``,
  the gate), nor anything the egress gate rates above NORMAL: all of it goes to Kaggle.

The split into train and dev is fixed by the words alone (a salted hash), so a request and its
exact repeat never straddle it. Nothing here calls a model or the network.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SALT = "c3-reader-1"  # frozen: changing it reshuffles train and dev
DEV_SHARE = 0.10
VARIANTS_PER_EXAMPLE = 2
PAYLOAD_MARK = '"__VESPER_READER_PAYLOAD__"'
FRONT = "No application window is in front."
BASE_REPO = "Qwen/Qwen3.5-2B"
BASE_REVISION = "15852e8c16360a2fea060d615a32b45270f8a8fc"  # the Hub's, read 2026-12-04
LLAMA_TAG = "b11371"  # the llama-server vesper runs (core/local_llm.py's tools/llama.cpp)
QUESTION_WORDS = frozenset({"what", "what's", "whats", "how", "when", "where", "which", "who",
                            "why", "is", "are", "am", "do", "does", "did", "can", "could",
                            "would", "will", "should", "any", "have", "has"})  # fmt: skip

Short = Callable[[str], tuple[str, ...]]


def normal(text: str) -> str:
    return " ".join(text.lower().split())


def key(text: str) -> str:
    return hashlib.sha256(normal(text).encode("utf-8")).hexdigest()


def is_dev(text: str) -> bool:
    digest = hashlib.sha256(f"{SALT}\n{normal(text)}".encode()).hexdigest()
    return int(digest[:8], 16) / 0x1_0000_0000 < DEV_SHARE


def _lowered(text: str) -> str:
    first, _, rest = text.partition(" ")
    if first == "I" or first.isupper() or any(ch.isdigit() or ch in "./:" for ch in first):
        return text
    return f"{first[:1].lower()}{first[1:]} {rest}".strip()


def variants(text: str) -> list[str]:
    """Fixed rewordings of a request that keep it the same request (``VARIANTS_PER_EXAMPLE``,
    chosen by the words' own hash, so the same every time)."""
    said = _lowered(text.strip().rstrip(".!?").strip())
    if not said:
        return []
    first = said.split()[0].lower()
    if first in QUESTION_WORDS:
        forms = [f"hey vesper, {said}?", f"quick question: {said}?", f"{said}, please?",
                 f"um, {said}?"]  # fmt: skip
    else:
        forms = [f"can you {said}?", f"please {said}", f"hey vesper, {said}",
                 f"could you {said} for me?", f"I need you to {said}", f"um, {said}"]  # fmt: skip
    start = int(hashlib.sha256(said.encode("utf-8")).hexdigest()[:8], 16) % len(forms)
    return [forms[(start + n) % len(forms)] for n in range(VARIANTS_PER_EXAMPLE)]


@dataclass(frozen=True, slots=True)
class Example:
    request: str
    offered: tuple[str, ...]
    target: Mapping[str, Any]
    source: str  # golden | spec | anti
    origin: str  # the golden id or the spec id, never words
    root: str = ""  # the words a variant was written from: they decide its split

    @property
    def key(self) -> str:
        return key(self.request)

    @property
    def dev(self) -> bool:
        return is_dev(self.root or self.request)


@dataclass(slots=True)
class ReaderSet:
    examples: list[Example] = field(default_factory=list)
    dropped: Counter[str] = field(default_factory=Counter)

    @property
    def train(self) -> list[Example]:
        return [e for e in self.examples if not e.dev]

    @property
    def dev(self) -> list[Example]:
        return [e for e in self.examples if e.dev]

    def counts(self) -> dict[str, Any]:
        """Content-free: how many by source, by kind and by split, and what was left out."""
        return {
            "examples": len(self.examples), "train": len(self.train), "dev": len(self.dev),
            "by_source": dict(Counter(e.source for e in self.examples)),
            "by_kind": dict(Counter(str(e.target["kind"]) for e in self.examples)),
            "dropped": dict(self.dropped),
        }  # fmt: skip


def _capability(identifier: str) -> dict[str, Any]:
    return {"kind": "capability", "capability": identifier}


def _above_normal(text: str) -> bool:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    return exceeds(EgressGate(Redactor()).classify(text).level, Sensitivity.NORMAL)


def _from_teacher(reading: Mapping[str, Any]) -> dict[str, Any] | None:
    kind = reading.get("kind")
    if kind == "capability" and reading.get("capability"):
        return _capability(str(reading["capability"]))
    if kind in ("chat", "wish") and str(reading.get("reply") or "").strip():
        return {"kind": kind, "reply": " ".join(str(reading["reply"]).split())}
    if kind in ("answer", "screen"):
        return {"kind": kind}
    return None


def short_from(registry: Any, embedder: Any, k: int | None = None) -> Short:
    """The short list each request's reading is offered, as on the request path: the resolver's
    own verdict (what it holds back is never offered), then ``interpreter.shortlist``."""
    from vesper.core import interpreter
    from vesper.core.resolver import Resolver

    resolver = Resolver(registry)
    size = k if k is not None else interpreter.SHORTLIST
    found: dict[str, tuple[str, ...]] = {}

    def short(text: str) -> tuple[str, ...]:
        if text not in found:
            vector = embedder.embed([text])[0]
            resolution = resolver.resolve(text, vector)
            listed = interpreter.shortlist(registry, resolution, vector, size)
            found[text] = tuple(spec.id for spec in listed)
        return found[text]

    return short


def _readable_specs(registry: Any) -> list[Any]:
    return [spec for spec in registry.specs if not spec.intent.step_only]


def build(registry: Any, golden: Any, *, short: Short, teacher: Mapping[str, Mapping[str, Any]],
          fresh: Iterable[str] = (), specs: Iterable[Any] | None = None) -> ReaderSet:  # fmt: skip
    """Every example the reader may learn from, golden first; the same words only once."""
    fresh_words = {normal(text) for text in fresh}
    found = ReaderSet()
    seen: set[str] = set()

    def offer(text: str, source: str, origin: str, label: Callable[[], Any],
              root: str = "") -> Any:  # fmt: skip
        """Keep one example; its target, or None when it was left out."""
        if key(text) in seen:
            return None
        if normal(text) in fresh_words:
            found.dropped["in the fresh slice"] += 1
            return None
        if _above_normal(text):
            found.dropped["above NORMAL"] += 1
            return None
        target = label()
        if isinstance(target, str):
            found.dropped[target] += 1
            return None
        offered = short(text)
        if target["kind"] == "capability" and target["capability"] not in offered:
            found.dropped["not on the short list"] += 1
            return None
        seen.add(key(text))
        found.examples.append(Example(text, offered, target, source, origin, root or text))
        return target

    def with_variants(text: str, source: str, origin: str, label: Callable[[], Any]) -> None:
        """The words and their rule-written variants, one label, one split (the words')."""
        target = offer(text, source, origin, label)
        if target is not None:
            for variant in variants(text):
                offer(variant, source, origin, lambda target=target: target, root=text)

    for item in golden.entries:
        if item.context or item.verdict == "clarify":
            found.dropped["not a reading"] += 1
            continue
        reading = teacher.get(key(item.request))
        if item.verdict == "dispatch":
            offer(item.request, "golden", item.id, lambda item=item: _capability(item.capability))
        elif item.route == "wish":

            def wish(reading=reading):
                if reading is None:
                    return "no teacher reading yet"
                taught = _from_teacher(reading)
                return taught if taught and taught["kind"] == "wish" else "teacher disagreed"

            with_variants(item.request, "golden", item.id, wish)
        else:

            def answer(reading=reading):
                taught = _from_teacher(reading) if reading else None
                return taught if taught and taught["kind"] == "chat" else {"kind": "answer"}

            with_variants(item.request, "golden", item.id, answer)

    chosen = list(specs) if specs is not None else _readable_specs(registry)
    for spec in chosen:
        for said in spec.intent.examples:
            with_variants(said, "spec", spec.id, lambda spec=spec: _capability(spec.id))
    for spec in chosen:
        for said in getattr(spec.intent, "anti_examples", ()) or ():
            reading = teacher.get(key(said))

            def instead(reading=reading, spec=spec):
                if reading is None:
                    return "no teacher reading yet"
                taught = _from_teacher(reading)
                if taught is None:
                    return "teacher gave nothing usable"
                if taught.get("capability") == spec.id:
                    return "teacher chose the excluded spec"
                if taught["kind"] == "screen":  # every prompt here says no window is in front
                    return "the screen, with nothing in front"
                return taught

            offer(said, "anti", spec.id, instead)
    return found


def needs_teacher(golden: Any, *, specs: Iterable[Any]) -> list[str]:
    """What only the teacher can label, in the order to ask: golden wishes (their reply), the
    anti-examples (what each is instead), then golden model-route entries (chat or answer).
    The anti-examples go in the order of their hash: the free tier's daily tokens end a pass
    early, and what was read by then is a fair sample, never the alphabetically first specs."""
    wishes = [e.request for e in golden.entries if e.route == "wish" and not e.context
              and e.verdict != "clarify"]  # fmt: skip
    anti = sorted(
        (said for spec in specs for said in (getattr(spec.intent, "anti_examples", ()) or ())),
        key=key,
    )
    chats = [e.request for e in golden.entries if e.route == "model" and not e.context
             and e.verdict == "no_capability"]  # fmt: skip
    ordered: list[str] = []
    seen: set[str] = set()
    for text in [*wishes, *anti, *chats]:
        if key(text) not in seen:
            seen.add(key(text))
            ordered.append(text)
    return ordered


def payload(found: ReaderSet, registry: Any) -> dict[str, Any]:
    """What the Kaggle script needs, compact: the instructions and each listed capability's
    line once, every example as its words, the indices of its short list and its target."""
    from vesper.core import interpreter

    ids = sorted({identifier for e in found.examples for identifier in e.offered})
    position = {identifier: n for n, identifier in enumerate(ids)}

    def row(example: Example) -> dict[str, Any]:
        return {"r": example.request, "o": [position[i] for i in example.offered],
                "t": dict(example.target)}  # fmt: skip

    return {
        "version": 1, "instructions": interpreter._INSTRUCTIONS, "front": FRONT,
        "listing": [interpreter._listing([registry.get(i)]) for i in ids],
        "train": [row(e) for e in found.train], "dev": [row(e) for e in found.dev],
        "base": {"repo": BASE_REPO, "revision": BASE_REVISION, "llama_cpp": LLAMA_TAG},
        "counts": found.counts(),
    }  # fmt: skip


def template_text() -> str:
    return (Path(__file__).with_name("kaggle_reader.py")).read_text(encoding="utf-8")


def script(data: Mapping[str, Any]) -> str:
    """The Kaggle script: the template with the payload in place of its mark (the words as
    written, so the egress gate reads every one before the script leaves)."""
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return template_text().replace(PAYLOAD_MARK, repr(text), 1)
