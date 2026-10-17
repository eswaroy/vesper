"""The words for a call to an MCP server's tool, by rule (2026-10-17, feature 6 of
documents/engineer-features.md).

Two forms, each naming the server, the tool and the word "mcp", then the words for the tool:

- "call the search tool on my notion mcp server: product roadmap"
- "use my notion mcp server's search tool for product roadmap"

"call mom on whatsapp", "what is an mcp server" and "set up an mcp server" are none of these. A tool
whose arguments are not one text is called from the terminal (``vesper mcp call``).
"""

import re
from dataclasses import dataclass

_NAME = r"[A-Za-z0-9][\w.-]{0,63}"
_FORMS = (
    re.compile(
        rf"^\s*(?:call|run|use|invoke)\s+(?:the\s+)?(?P<tool>{_NAME})(?:\s+tool)?\s+"
        rf"(?:on|of|from|in|at)\s+(?:my\s+|the\s+)?(?P<server>{_NAME})\s+mcp(?:\s+server)?"
        r"\s*(?::|,|\s+with|\s+for|\s+to)\s*(?P<text>\S.*?)\s*$",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:use|ask)\s+(?:my\s+|the\s+)?(?P<server>{_NAME})\s+mcp(?:\s+server)?"
        rf"(?:'s)?\s+(?P<tool>{_NAME})(?:\s+tool)?\s*(?::|,|\s+with|\s+for|\s+to)\s*"
        r"(?P<text>\S.*?)\s*$",
        re.IGNORECASE,
    ),  # fmt: skip
)


@dataclass(frozen=True, slots=True)
class Call:
    server: str
    tool: str
    text: str


def call(text: str) -> Call | None:
    """The server, tool and words a request names, or None."""
    for form in _FORMS:
        found = form.match(text)
        if found is not None:
            return Call(found.group("server").lower(), found.group("tool"),
                        found.group("text").strip())  # fmt: skip
    return None
