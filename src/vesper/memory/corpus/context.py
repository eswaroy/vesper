"""Context assembly: excerpts from the owner's files, added to a question (plan section 18).

**Additive only.** The person's words go to the model exactly as typed; what is added is what
no model can know: numbered excerpts from their own files, each with its citation (file, heading,
page). Nothing rewrites the question, and no model shortens anything: when the excerpts exceed
the budget, the lowest-ranked are left out **whole** (extractive by construction: an excerpt is
either the file's own text or absent, never a paraphrase).

**What may leave is a column read, never an inference** (privacy-egress section 4). An excerpt
whose chunk is ``local_only`` (a folder the owner marked) or whose ``sensitivity`` is not NORMAL
(the egress gate's verdict when it was indexed) is **never** put in a prompt for a model off this
machine; it is counted in ``withheld`` and the answer says so. For the local model every excerpt
may be used. The egress gate still checks every outgoing prompt inside ``stream_chat``: this is
the first line, not the only one.

The prompt is versioned (``PROMPT_VERSION``): a change to it is a measured change.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

PROMPT_VERSION = "ground-1"
BUDGET_CHARS = 6_000  # ~1,500 tokens of excerpts: fits Groq's free 8,000/min and the local 4k
NOT_FOUND = "I couldn't find that in your files."

INSTRUCTIONS = f"""You answer the person's question from excerpts of their own files.

Rules:
- Use only what the excerpts say. Cite every claim with the excerpt's number in square
  brackets, like [1] or [2][3], right after the sentence it supports.
- If the excerpts do not answer the question, reply with exactly: {NOT_FOUND}
  You may add one sentence saying what the excerpts do cover.
- Never invent a decision, a number, a date or a file. Quote short phrases exactly when the
  wording matters.
- Be brief: a few sentences, plain text, no headings."""


@dataclass(frozen=True, slots=True)
class Assembled:
    """The messages to send, and exactly which chunks went into them."""

    messages: tuple[dict[str, str], ...]
    used: tuple[Any, ...]  # retrieve.Hit, in excerpt order ([1] is used[0])
    withheld: tuple[Any, ...] = ()  # local-only or above NORMAL: not sent off this machine
    over_budget: tuple[Any, ...] = ()  # left out whole to fit the budget
    off_machine: bool = True
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_trace_detail(self) -> dict[str, Any]:
        """Chunk ids and counts for the trace row; never the excerpts' text."""
        return {
            "prompt": PROMPT_VERSION,
            "used": [hit.chunk_id for hit in self.used],
            "withheld": len(self.withheld),
            "over_budget": len(self.over_budget),
            "off_machine": self.off_machine,
            "chars": sum(len(m["content"]) for m in self.messages),
        }


def may_leave(hit: Any) -> bool:
    """Whether a chunk may be put in a prompt for a model off this machine: two columns."""
    return not hit.local_only and hit.sensitivity == "NORMAL"


def assemble(
    question: str,
    hits: Sequence[Any],
    *,
    off_machine: bool,
    budget_chars: int = BUDGET_CHARS,
    system_preamble: str | None = None,
    instructions: str = INSTRUCTIONS,
    excerpts_label: str = "Excerpts from my files",
) -> Assembled:
    """The question with its excerpts added. ``off_machine``: the model that will read it runs
    somewhere else (a hosted rung), so only chunks that ``may_leave`` are used. ``instructions``
    and ``excerpts_label`` differ for past conversations (``core/past.py``); the files' own
    prompt is unchanged by them."""
    used: list[Any] = []
    withheld: list[Any] = []
    over: list[Any] = []
    blocks: list[str] = []
    size = 0
    for hit in hits:
        if off_machine and not may_leave(hit):
            withheld.append(hit)
            continue
        block = f"[{len(used) + 1}] {hit.citation()}\n{hit.text}"
        if used and size + len(block) > budget_chars:
            over.append(hit)
            continue
        used.append(hit)
        blocks.append(block)
        size += len(block) + 2
    notes = []
    if withheld:
        notes.append(
            f"{len(withheld)} excerpt(s) were kept on this machine (local-only or personal) "
            "and not shown to the model"
        )
    system = instructions if system_preamble is None else f"{system_preamble}\n\n{instructions}"
    excerpts = "\n\n".join(blocks) if blocks else "(no excerpts)"
    messages = (
        {"role": "system", "content": system},  # stable first: the governor's caching order
        {"role": "user", "content": f"{excerpts_label}:\n\n{excerpts}"},
        {"role": "user", "content": question},  # the person's words, exactly as typed
    )
    return Assembled(messages, tuple(used), tuple(withheld), tuple(over), off_machine, tuple(notes))


def citation_problems(answer: str, used: int, not_found: str = NOT_FOUND) -> list[str]:
    """Why an answer does not cite its excerpts properly; empty when it does (deterministic).

    Every ``[n]`` must name an excerpt that was given; an answer must cite at least one, unless
    it is the not-found sentence. Whether the cited excerpt *supports* the claim is the
    groundedness model's question (MiniCheck, a later measurement), not this check's.
    """
    import re

    cited = [int(n) for n in re.findall(r"\[(\d{1,3})\]", answer)]
    problems = [
        f"[{n}] is not one of the {used} excerpt(s) given" for n in cited if not 1 <= n <= used
    ]
    if not cited and not_found.lower().rstrip(".") not in answer.lower():
        problems.append(
            f'the answer cites no excerpt: cite each claim as [n], or reply exactly "{not_found}"'
        )
    return list(dict.fromkeys(problems))
