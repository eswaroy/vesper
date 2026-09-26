"""``model.compose_slides``: the markdown for a short slide deck about a topic.

The one thing ``pptx.create_from_markdown`` cannot do is write the content; this does only
that, and only as a step of ``deck.compose`` (it is ``step_only``: no request reaches it on its
own). Why a model (plan section 35): composing prose about an open topic is generation, and no
rule, tool or discriminative head produces it. Hosted small first (the ladder's rung 1), one
repair, one rung up (``cascade.run_verified``).

What leaves the machine: the topic the person typed, nothing else (``egress``). The request's
sensitivity is checked against NORMAL before anything is sent, as for every model call.

The output is checked by ``slide_outline_is_usable`` before a slide is written: it must read,
through pandoc's own parser, as a titled deck of 3 to 12 slides that mentions the topic.
"""

import re
from collections.abc import Mapping
from typing import Any

PROMPT_VERSION = "slides-1"

_INSTRUCTIONS = """You write the content of a short slide deck, as Markdown only.

Format, exactly:
# <the deck's title>

## <slide heading>
- <point>
- <point>

Rules:
- 5 to 8 slides, each a "## " heading followed by 3 to 5 bullet points starting with "- ".
- Each point is one short line of plain text. No sub-bullets, tables, images, links,
  code blocks, speaker notes or emoji.
- Nothing before the "# " title and nothing after the last point: no preamble, no closing
  remark, no code fence around the Markdown.
- Be accurate and plain. If the topic is unclear, choose its most common meaning."""

_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n```\s*$", re.DOTALL)
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "the",
        "of",
        "on",
        "in",
        "for",
        "to",
        "about",
        "with",
        "my",
        "your",
        "our",
        "its",
        "how",
        "what",
        "why",
        "is",
        "are",
        "be",
        "introduction",
        "intro",
        "basics",
        "overview",
    ]
)


class ComposeSlides:
    max_tokens = 1500

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        # Stable instructions first and the topic last: the providers' prompt caches key on
        # the prefix (core/governor.py).
        return [
            {"role": "system", "content": _INSTRUCTIONS},
            {"role": "user", "content": f"Topic: {params['topic']}"},
        ]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        markdown = text.strip()
        fenced = _FENCE.match(markdown)
        if fenced:
            markdown = fenced.group(1).strip()  # a fence around the whole answer, and only that
        start = markdown.find("# ")
        if start < 0:
            raise ValueError("there is no '# ' title line")
        if markdown[:start].strip():
            raise ValueError("there is text before the '# ' title line")
        return {"markdown": markdown[start:].strip() + "\n"}


compose_slides = ComposeSlides()


def egress(topic: str, **_: object) -> list[tuple[str, str]]:
    """What leaves the machine, and where: the topic, to the model ladder's hosts."""
    from urllib.parse import urlparse

    from vesper.core.model_registry import ladder

    hosts = sorted({urlparse(config.base_url).hostname or config.name for config in ladder()})
    return [(f"the topic {topic!r} and fixed instructions", ", ".join(hosts))]


def topic_words(topic: str) -> set[str]:
    return {word for word in _WORD.findall(topic.lower()) if word not in _STOP and len(word) > 2}
