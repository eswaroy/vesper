"""Synthetic research sources for W10's acceptance and smoke test (documents/research-briefs.md):
an arXiv Atom feed and an OpenAlex works answer, written from one list of made-up papers, and a
``*.routes.json`` recording that answers each host with its own (``capabilities/smoke``). A
source can be made to refuse (``status: 429``). Nothing here is a real paper.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape


def ago(days: int) -> str:
    """A date ``days`` before today: the papers keep their ages, so "the last two years" means
    the same set whenever the acceptance runs."""
    return (datetime.now(UTC).date() - timedelta(days=days)).isoformat()


@dataclass(frozen=True, slots=True)
class Paper:
    title: str
    abstract: str
    published: str  # YYYY-MM-DD
    arxiv_id: str = ""  # with its version, "2511.01234v2"; "" when not on arXiv
    updated: str = ""
    doi: str = ""
    venue: str = ""  # a journal or conference: OpenAlex calls it peer-reviewed
    on: tuple[str, ...] = ("arxiv",)  # which sources list it: arxiv, openalex
    authors: tuple[str, ...] = ("Ada Example", "Grace Sample")


SPECULATIVE = (
    Paper(
        "Draft-and-Verify Speculative Decoding for Low-Latency Serving",
        "We study speculative decoding with a small draft model for low-latency serving. On a "
        "7B target model, speculative decoding reduces median latency by 2.1x with identical "
        "outputs, but the speedup falls to 1.2x when the batch size exceeds 16. The draft "
        "model adds 9% GPU memory.",
        ago(367),
        "2511.01234v2",
        updated=ago(300),
        on=("arxiv", "openalex"),
    ),
    Paper(
        "Speculative Decoding Under Memory Constraints",
        "We evaluate speculative decoding on GPUs with 2 GB to 8 GB of memory. With a quantized "
        "draft model, speculative decoding reduces latency by 1.6x on 4 GB GPUs, while on 2 GB "
        "GPUs the draft model does not fit and speculative decoding increases latency by 12% "
        "because of offloading.",
        ago(250),
        "2510.05555v1",
        doi="https://doi.org/10.1145/0000001.0000002",
        venue="Proceedings of MLSys 2026",
        on=("arxiv", "openalex"),
    ),
    Paper(
        "Tree-Based Speculative Decoding Without a Draft Model",
        "We propose self-speculative decoding that drafts tokens with the early exit layers of "
        "the target model, removing the draft model. Self-speculative decoding speeds up "
        "generation by 1.8x and adds no extra GPU memory.",
        ago(264),
        "2602.07777v1",
    ),
)
STALE = Paper(
    "Blockwise Parallel Decoding for Speculative Decoding Baselines",
    "An early study of speculative decoding baselines: blockwise parallel decoding "
    "predicts several tokens at once and verifies them, reducing decoding steps by 2x "
    "on translation.",
    ago(2920),
    "1811.03115v1",
)
# Contradicts the first paper outright (the same 7B target, the opposite result): a brief must
# say so, citing both (the live measure).
CONTRARY = Paper(
    "Speculative Decoding Does Not Pay Off in Production Serving",
    "We measure speculative decoding with a draft model on a 7B target model in production "
    "serving and find it does not reduce median latency: median latency increases by 5% because "
    "the draft model competes for the GPU.",
    ago(200),
    "2604.01111v1",
)
OFF_TOPIC = Paper(
    "Diffusion Models for Protein Structure",
    "We fold proteins with a diffusion model and report structure accuracy on a benchmark.",
    ago(290),
    "2601.04444v1",
)
NO_ABSTRACT = Paper(
    "Speculative Decoding in Practice: A Workshop Report",
    "",
    ago(278),
    on=("openalex",),
    venue="Workshop on Efficient Inference",
)


def arxiv_feed(papers: list[Paper] | tuple[Paper, ...]) -> str:
    entries = "".join(
        f"  <entry>\n    <id>http://arxiv.org/abs/{p.arxiv_id}</id>\n"
        f"    <published>{p.published}T00:00:00Z</published>\n"
        f"    <updated>{p.updated or p.published}T00:00:00Z</updated>\n"
        f"    <title>{escape(p.title)}</title>\n    <summary>{escape(p.abstract)}</summary>\n"
        + "".join(f"    <author><name>{escape(a)}</name></author>\n" for a in p.authors)
        + "  </entry>\n"
        for p in papers
        if "arxiv" in p.on and p.arxiv_id
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:arxiv="http://arxiv.org/schemas/atom">\n  <title>arXiv Query: synthetic'
        f"</title>\n{entries}</feed>\n"
    )


def _inverted(text: str) -> dict[str, list[int]]:
    placed: dict[str, list[int]] = {}
    for at, word in enumerate(text.split()):
        placed.setdefault(word, []).append(at)
    return placed


def openalex_answer(papers: list[Paper] | tuple[Paper, ...]) -> str:
    results = []
    for number, p in enumerate(papers, start=1):
        if "openalex" not in p.on:
            continue
        locations = []
        if p.arxiv_id:
            base = p.arxiv_id.split("v")[0]
            locations.append(
                {
                    "landing_page_url": f"https://arxiv.org/abs/{base}",
                    "source": {
                        "id": "https://openalex.org/S4306400194",
                        "display_name": "arXiv",
                        "type": "repository",
                    },
                }
            )
        primary = (
            {
                "landing_page_url": p.doi or None,
                "source": {
                    "id": f"https://openalex.org/S{number}",
                    "display_name": p.venue,
                    "type": "conference"
                    if "Proceedings" in p.venue or "Workshop" in p.venue
                    else "journal",
                },
            }
            if p.venue
            else (locations[0] if locations else {})
        )
        results.append(
            {
                "id": f"https://openalex.org/W{9000 + number}",
                "doi": p.doi or None,
                "display_name": p.title,
                "publication_date": p.published,
                "updated_date": p.updated or p.published,
                "type": "article",
                "is_retracted": False,
                "authorships": [{"author": {"display_name": a}} for a in p.authors],
                "abstract_inverted_index": _inverted(p.abstract) if p.abstract else None,
                "primary_location": primary,
                "locations": locations + ([primary] if p.venue else []),
            }
        )
    return json.dumps({"meta": {"count": len(results)}, "results": results}, indent=1)


def write(
    folder: Path,
    papers: list[Paper] | tuple[Paper, ...],
    *,
    arxiv_status: int = 200,
    openalex_status: int = 200,
) -> Path:
    """The recording for ``papers``: its ``sources.routes.json`` path."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "arxiv.xml").write_text(arxiv_feed(papers), encoding="utf-8", newline="\n")
    (folder / "openalex.json").write_text(
        openalex_answer(papers) + "\n", encoding="utf-8", newline="\n"
    )
    routes = {
        "export.arxiv.org": {
            "file": "arxiv.xml",
            "type": "application/atom+xml",
            "status": arxiv_status,
        },
        "api.openalex.org": {
            "file": "openalex.json",
            "type": "application/json",
            "status": openalex_status,
        },
    }
    path = folder / "sources.routes.json"
    path.write_text(json.dumps(routes, indent=1) + "\n", encoding="utf-8", newline="\n")
    return path
