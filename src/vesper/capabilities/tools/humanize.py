"""humanize.lint (P8): where a document may read as machine-written. Changes nothing, no model."""

from typing import Any

POLICY = (
    "These are only potential signs, not proof of anything: people write this way too, and AI "
    "detectors have real error rates. This is an editing aid and makes no claim about detectors."
)


def lint(document: str, asked: str = "", **_: object) -> dict[str, Any]:
    from vesper.capabilities.actions.humanize import VENUE_NOTE, read_document
    from vesper.core.humanize import pipeline, tells, voice

    path, source, kind = read_document(document)
    rows = pipeline.lint_document(source, kind, voice=voice.load())
    per_1000 = tells.density(len(rows), source)
    plural = "" if len(rows) == 1 else "s"
    said = f"{len(rows)} possible tell{plural} in {path.name} ({per_1000} per 1,000 words)."
    said += f" {POLICY}"
    if kind == "tex":
        said += f" {VENUE_NOTE}"
    return {
        "said": said, "count": len(rows), "per_1000": per_1000,
        "tells": [{"path": row["tell"], "line": row["line"], "text": row["text"]} for row in rows],
    }  # fmt: skip
