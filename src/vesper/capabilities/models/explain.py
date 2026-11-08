"""An explanation for a learner (W16, a step of learn.explain; prompt version learn-1).

The only model in W16, and the technology table's row for it: writing prose that teaches is a
generative task no rule does. What it is given is the question, a level word (beginner,
intermediate, advanced: the goal's setting, not a measurement) and the excerpts of the owner's
chosen materials that may leave this machine (``learn.excerpts``). **Never an answer, a verdict,
a correction or a progress state**: learning history stays out of hosted context.

With excerpts, every sentence must cite one, ``[n]``, and say what that excerpt says
(``core/evidence.supports``, W10's rule); a sentence that does not is dropped and counted, and
nothing left at all is refused for repair. With none, the explanation is generated, may cite
nothing, and ends with ``GENERATED_NOTE``, so it is never taken for the owner's material.
"""

import re
from collections.abc import Mapping
from typing import Any

PROMPT_VERSION = "learn-1"
GENERATED_NOTE = ("Not from your materials: written by a model from the question alone. "
                  "Check what matters against a source you trust.")  # fmt: skip
_CITE = re.compile(r"\[(\d{1,2})\]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'])")

_GROUNDED = """You explain one idea to a learner at the {level} level, using ONLY the numbered \
excerpts given. Write 3 to 6 short sentences in plain words. End every sentence with the number \
of the excerpt it comes from in square brackets, like [2]. Say nothing the excerpts do not say; \
if they do not cover the question, say so in one sentence citing the nearest excerpt. No \
headings, no lists, no preamble."""

_GENERATED = """You explain one idea to a learner at the {level} level. Write 3 to 6 short \
sentences in plain words, with one small example when it helps. Do not cite sources or use \
bracketed numbers. No headings, no lists, no preamble."""


def _excerpts(params: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [e for e in params.get("excerpts") or [] if isinstance(e, Mapping)]


class ExplainConcept:
    max_tokens = 700

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        level = str(params.get("level") or "beginner")
        question = str(params.get("question") or "").strip()
        given = _excerpts(params)
        if params.get("mode") == "materials" and given:
            body = "\n\n".join(f"[{e['n']}] {e['title']}\n{e['text']}" for e in given)
            return [
                {"role": "system", "content": _GROUNDED.format(level=level)},
                {"role": "user", "content": f"Explain: {question}\n\nExcerpts:\n\n{body}"},
            ]
        return [{"role": "system", "content": _GENERATED.format(level=level)},
                {"role": "user", "content": f"Explain: {question}"}]  # fmt: skip

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        from vesper.capabilities.models.markdown import unfence
        from vesper.core.evidence import plain, supports

        answer = " ".join(unfence(text).split())
        if not answer:
            raise ValueError("the explanation is empty")
        given = {int(e["n"]): e for e in _excerpts(params)}
        if params.get("mode") != "materials" or not given:
            if _CITE.search(answer):
                raise ValueError("cite nothing: there are no excerpts to cite")
            return {"answer": f"{answer}\n\n{GENERATED_NOTE}", "sources": [], "dropped": 0,
                    "mode": "generated"}  # fmt: skip
        unknown = sorted({int(n) for n in _CITE.findall(answer)} - set(given))
        if unknown:
            raise ValueError(f"cite only the excerpts given (1 to {max(given)}); "
                             f"not {', '.join(map(str, unknown))}")  # fmt: skip
        kept, dropped, used = [], 0, []
        for sentence in _SENTENCE.split(answer):
            cited = [int(n) for n in _CITE.findall(sentence)]
            claim = plain(_CITE.sub("", sentence)).strip()
            if not claim:
                continue
            held = any(supports(claim, given[n]["text"])[0] for n in cited)
            if cited and held:
                kept.append(sentence.strip())
                used.extend(n for n in cited if n not in used)
            else:
                dropped += 1
        if not kept:
            raise ValueError(
                "no sentence says what its excerpt says: write only what the "
                "excerpts state, and cite the one each sentence comes from"
            )
        body = " ".join(kept)
        if dropped:
            body += (f"\n\n({dropped} sentence{'s' if dropped != 1 else ''} its excerpts did not "
                     "support left out.)")  # fmt: skip
        withheld = int(params.get("withheld") or 0)
        if withheld:
            body += (f"\n\n({withheld} excerpt{'s' if withheld != 1 else ''} of your materials "
                     "stayed on this machine and were not used.)")  # fmt: skip
        sources = [{"n": n, "title": given[n]["title"]} for n in sorted(used)]
        return {"answer": body, "sources": sources, "dropped": dropped, "mode": "materials"}


explain_concept = ExplainConcept()


def egress(**_: object) -> list[tuple[str, str]]:
    """What leaves: the question and the chosen excerpts that may leave, to the ladder's hosts."""
    from vesper.core.model_registry import remote_hosts

    return [("the question and at most 5 excerpts of your learning materials that may leave "
             "(never your answers, marks or progress)", ", ".join(remote_hosts()))]  # fmt: skip
