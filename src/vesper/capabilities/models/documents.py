"""``model.compose_document``: the Markdown for a short Word document about a topic.

A step of ``doc.compose`` only (``step_only``), the Word half of the plan's Phase 3 "Office
composites (a model writes the markdown, a tool writes the file)"; ``deck.compose`` is the
slides half. Why a model (plan section 35): composing prose about an open topic is generation;
no rule, tool or head writes it. ``docx.create_from_markdown`` writes the file and checks it.

What leaves the machine: the topic the person typed and fixed instructions (``egress``).

**The model cannot see the person's files or data**, so the prompt forbids inventing figures,
names, dates or results that would have to come from them: where the topic needs such facts
("our sales last quarter"), the document says so with a marked placeholder, ``[to fill in:
...]``, which the check counts and the result reports. A document with made-up numbers
presented as the person's own is the failure this capability must not have.
"""

import re
from collections.abc import Mapping
from typing import Any

from vesper.capabilities.models.markdown import spaced, unfence

PROMPT_VERSION = "document-2"  # 2: placeholders for the reader's facts only
PLACEHOLDER = re.compile(r"\[to fill in:[^\]]*\]", re.IGNORECASE)

_INSTRUCTIONS = """You write a short document for a reader, as Markdown only.

Format, exactly:
# <the document's title>

## <section heading>
<one or more plain paragraphs; a short "- " bullet list where it helps>

Rules:
- 3 to 7 "## " sections, 250 to 900 words in all. No tables, images, links or code blocks.
- Nothing before the "# " title and nothing after the last section: no preamble, no closing
  remark, no code fence around the Markdown.
- Be accurate and plain. If the topic is unclear, choose its most common meaning.
- You cannot see the reader's own files, data or organisation. Never invent figures, names,
  dates or results that would have to come from them: write "[to fill in: what is needed]"
  in their place instead. Use that mark only for the reader's own facts; a public detail you
  are not sure of is left out, never guessed and never marked."""


class ComposeDocument:
    max_tokens = 2500

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        # Stable instructions first and the topic last, for the providers' prompt caches.
        return [
            {"role": "system", "content": _INSTRUCTIONS},
            {"role": "user", "content": f"Topic: {params['topic']}"},
        ]

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        markdown = unfence(text)
        start = markdown.find("# ")
        if start < 0:
            raise ValueError("there is no '# ' title line")
        if markdown[:start].strip():
            raise ValueError("there is text before the '# ' title line")
        markdown = spaced(markdown[start:].strip()) + "\n"
        return {
            "markdown": markdown,
            "placeholders": len(PLACEHOLDER.findall(markdown)),
        }


compose_document = ComposeDocument()


def egress(topic: str, **_: object) -> list[tuple[str, str]]:
    """What leaves the machine, and where: the topic, to the model ladder's hosts."""
    from urllib.parse import urlparse

    from vesper.core.model_registry import ladder

    hosts = sorted({urlparse(config.base_url).hostname or config.name for config in ladder()})
    return [(f"the topic {topic!r} and fixed instructions", ", ".join(hosts))]
