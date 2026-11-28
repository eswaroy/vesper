"""B5 of the top-tier plan: does the local model reuse a prompt's stable prefix? Measured here.

``vesper eval --prefix-reuse`` asks this machine's local model (Qwen3.5-2B through vesper's own
``local_llm.LocalModel`` and ``providers.stream_chat``, exactly as the cascade's local rung does,
so every memory limit and the watchdog stay on) the traffic that evicts a prefix: a spoken HIGH
request is first *read* (the interpreter's prompt: its fixed instructions, then a capability list
that differs per request, then the words) and then *answered* (the persona, then the words). One
server slot holds one prompt's state, so each kind evicts the other's.

Qwen3.5-2B is a hybrid model (its GGUF header's ``ssm.*`` keys; ``full_attention_interval`` 4):
its recurrent layers cannot be cut back to an arbitrary prefix, so llama.cpp reuses a prefix
only from a saved *checkpoint*, and keeps earlier prompts' states only in its host-RAM prompt
cache (``--cache-ram``, which vesper ran at 0). Each configuration is run twice over the same
prompts: once with ``cache_prompt`` off (every prompt read from nothing: the reference), once
with it on. At temperature 0 with a fixed seed, the gate (the plan's) is: **the answer's first
word under 1.5 s on a warm prefix, and every answer byte-identical with and without the cache**.

Synthetic, NORMAL questions only; nothing leaves this machine (every request goes to 127.0.0.1).
The printed report and the saved result hold numbers only, never an answer.
"""

import math
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Any

SEED = 20261128
MAX_TOKENS = 48  # enough to compare answers byte for byte, short enough to keep runs quick

QUESTIONS = (
    "what is the difference between a process and a thread",
    "explain what a hash table is in two sentences",
    "why does the sky look blue",
    "what does the word ephemeral mean",
    "how many minutes are there in a week",
    "what is a binary search",
    "name three uses of a spreadsheet",
    "what is the capital of australia",
    "how does a refrigerator keep food cold",
    "what is the boiling point of water in fahrenheit",
    "explain recursion with a short example",
    "what is a prime number",
    "why do leaves change colour in autumn",
    "what does an operating system do",
    "how long does light from the sun take to reach earth",
    "what is the difference between weather and climate",
)

# What a reading's capability list looks like: it changes with every request (the candidates
# differ), so only the interpreter's fixed instructions are a stable prefix.
_LISTING = (
    "doc.convert: convert a document between formats (docx, pdf, odt, rtf, txt)",
    "pdf.extract_text: extract the text of a PDF, page by page",
    "fs.search: search the files in a folder for words or a pattern",
    "reminders.create: keep a reminder, with a time when one is said",
    "web.search: search the web for the words given",
    "arxiv.search: search arXiv for papers on a topic",
    "calendar.agenda: list the day's events from the calendar files",
    "xlsx.read: read a sheet of an Excel workbook",
    "system.power_status: say the battery level and whether it is charging",
    "gh.repo_info: read a GitHub repository's public facts",
)


@dataclass(frozen=True, slots=True)
class Prompt:
    kind: str  # "reading" | "answer"
    question: str
    messages: tuple[dict[str, str], ...]


@dataclass(frozen=True, slots=True)
class Row:
    kind: str
    question: str
    first_word_ms: float | None
    text: str
    cached_tokens: int | None


def scenario() -> list[Prompt]:
    """A reading, then an answer, for each question: the order a spoken request makes."""
    from vesper.core.interpreter import _INSTRUCTIONS
    from vesper.core.persona import PERSONA

    prompts = []
    for number, question in enumerate(QUESTIONS):
        listing = "\n".join(f"- {_LISTING[(number + k) % len(_LISTING)]}" for k in range(6))
        reading = (
            {"role": "system", "content": _INSTRUCTIONS},
            {"role": "user", "content": f"Capabilities:\n{listing}\n\nNo application window is "
                                        f"in front.\n\nRequest:\n{question}"},
        )  # fmt: skip
        answer = ({"role": "system", "content": PERSONA}, {"role": "user", "content": question})
        prompts += [Prompt("reading", question, reading), Prompt("answer", question, answer)]
    return prompts


def run(prompts: Sequence[Prompt], ask: Callable[[Any, dict[str, Any]], Any], *,
        cache: bool) -> list[Row]:  # fmt: skip
    """Ask each prompt once, in order. ``ask(messages, extra)`` returns a ``Completion``."""
    rows = []
    for prompt in prompts:
        extra = {"temperature": 0, "seed": SEED, "max_tokens": MAX_TOKENS, "cache_prompt": cache}
        completion = ask(prompt.messages, extra)
        rows.append(Row(prompt.kind, prompt.question, completion.ttft_ms, completion.text,
                        completion.cached_tokens_in))  # fmt: skip
    return rows


def _p95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def summarise(rows: Sequence[Row]) -> dict[str, dict[str, Any]]:
    """Per kind: how many, the first word's p50 and p95 (ms), the cached tokens' p50."""
    found: dict[str, dict[str, Any]] = {}
    for kind in sorted({r.kind for r in rows}):
        mine = [r for r in rows if r.kind == kind]
        times = [r.first_word_ms for r in mine if r.first_word_ms is not None]
        found[kind] = {
            "n": len(mine),
            "first_word_ms_p50": round(median(times), 1) if times else None,
            "first_word_ms_p95": round(_p95(times), 1) if times else None,
            "cached_tokens_p50": median([r.cached_tokens or 0 for r in mine]),
        }
    return found


_KIND = re.compile(r'"kind"\s*:\s*"(\w+)"')


def identical(cold: Sequence[Row], warm: Sequence[Row]) -> dict[str, Any]:
    """Each prompt's output with the cache against its output without, byte for byte; for each
    pair that differs, whether the decision a reading names (its JSON ``kind``) is the same, and
    how many characters agree before the first difference. Numbers only."""
    differ, same_decision, agree = [], 0, []
    for a, b in zip(cold, warm, strict=True):
        if a.text == b.text:
            continue
        differ.append(f"{a.kind}:{a.question}")
        first, second = _KIND.search(a.text), _KIND.search(b.text)
        if first and second and first.group(1) == second.group(1):
            same_decision += 1
        agree.append(len(os.path.commonprefix([a.text, b.text])))
    return {"compared": len(cold), "identical": len(cold) - len(differ), "differ": differ,
            "same_decision": same_decision, "agree_chars": agree}  # fmt: skip


def measure(limits: Any, *, client: Any, gate: Any) -> dict[str, Any]:
    """One configuration, live: a server started with ``limits``, the reference pass with the
    cache off, then the same prompts with it on. Numbers only come back."""
    from dataclasses import replace

    from vesper.core import local_llm
    from vesper.core.cascade import _one_system_message
    from vesper.core.provider_config import LOCAL
    from vesper.core.providers import stream_chat
    from vesper.safety.secrets import SecretValue

    model = local_llm.LocalModel(limits)
    prompts = scenario()
    try:
        with model.serving(LOCAL.model) as served:
            config = replace(LOCAL, base_url=served.base_url)

            def ask(messages: Any, extra: dict[str, Any]) -> Any:
                return stream_chat(config, _one_system_message(messages),
                                   api_key=SecretValue("local"), gate=gate, client=client,
                                   on_text=lambda piece: None, extra=extra)  # fmt: skip

            ask(prompts[0].messages, {"max_tokens": 1, "temperature": 0})  # loads and warms
            cold = run(prompts, ask, cache=False)
            warm = run(prompts, ask, cache=True)
            gpu = local_llm.read_gpu()
            same = identical(cold, warm)
            served_by = served.choice.label
    finally:
        model.stop("bench over")
    return {
        "served_by": served_by,
        "without_cache": summarise(cold),
        "with_cache": summarise(warm),
        "identical": {k: v for k, v in same.items() if k != "differ"}
        | {"differ_kinds": sorted({d.split(":", 1)[0] for d in same["differ"]})},
        "gpu_used_mib_after": gpu.used_mib if gpu is not None else None,
    }


def gate_met(result: dict[str, Any]) -> dict[str, bool]:
    """The plan's B5 gate for one configuration."""
    warm = result["with_cache"].get("answer", {}).get("first_word_ms_p50")
    same = result["identical"]
    return {
        "first_word_under_1500ms": warm is not None and warm < 1500,
        "byte_identical": same["identical"] == same["compared"],
    }
