"""``paper.download`` — fetch a paper's PDF (an arXiv paper, or a PDF's own address) and save
it, exactly as published, into a folder the person chooses.

``paper.fetch`` extracts a paper into titled sections inside vesper's own run folder (a TOOL:
deterministic, but it never reaches the person's files). This is the sibling ACTION for
"just get me the file, where I say" — the PDF is never opened or parsed here, only checked by
its content type and, after writing, by its own bytes; a password-protected or scanned PDF
that ``paper.fetch`` would refuse is saved here without complaint, because nothing here reads
it.

Two phases, as every ACTION:

- **Plan (read-only)**: the reference is resolved the same way ``paper.fetch`` resolves one
  (an arXiv id or address, or a PDF's own address). For an arXiv paper, its title is read from
  arXiv's own record (``export.arxiv.org``, through ``web.get``) so the gate can say what the
  paper is, not just its id — and so a wrong id is caught before anything is confirmed. The
  folder must exist and pass the file actions' guards; the computed file name must not already
  be there, because this never overwrites.
- **Apply**: the PDF itself is fetched (through ``web.get``, the same egress gate and size cap
  as ``paper.fetch``) and written through the undo journal's ``create_file``, so nothing but
  the finished file ever appears in the person's folder and ``vesper undo`` removes it in one
  step.
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vesper.capabilities.actions.filesystem import PlanError, _checked
from vesper.capabilities.errors import CapabilityError as ToolCapabilityError
from vesper.capabilities.errors import PreconditionError as ToolPreconditionError
from vesper.capabilities.tools import paper as paper_tool
from vesper.capabilities.tools import web
from vesper.safety.undo import UndoError

MAX_PDF_BYTES = paper_tool.MAX_PDF_BYTES
_GENERIC_NAME = "downloaded-paper.pdf"


def _reference(paper: str):
    """``paper.reference``, with its refusal turned into the file actions' own
    ``PlanError`` (the two packages raise different exception classes for the same
    thing; ``gh.clone``'s lookup does the same conversion at this exact boundary)."""
    try:
        return paper_tool.reference(paper)
    except ToolPreconditionError as error:
        raise PlanError(str(error)) from None


@dataclass(frozen=True, slots=True)
class PaperChange:
    """What the gate shows: the one new file the download creates. Its size is not known
    until the PDF is fetched, so it is not claimed."""

    target: Path
    what: str
    operation: str = "create"

    def describe(self) -> str:
        return f"download {self.what} as {self.target}"

    def as_dict(self) -> dict[str, Any]:
        return {"operation": "create", "target": str(self.target), "what": self.what}


@dataclass(slots=True)
class PaperDownloadPlan:
    """What will be fetched, and exactly where it will land. Nothing has been fetched yet."""

    reference: str  # exactly what the person named
    kind: str  # "arxiv" or "pdf"
    value: str  # the arXiv id, or the PDF's own address
    title: str
    folder: Path
    target: Path
    changes: list[PaperChange] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        return {
            "changes": [c.as_dict() for c in self.changes],
            "target": str(self.target),
            "title": self.title,
            "kind": self.kind,
        }


def download_egress(paper: str, **_: object) -> list[tuple[str, str]]:
    """What ``apply`` sends, and where, for the gate to show — the same as ``paper.fetch``'s,
    since planning and applying resolve the same reference."""
    return paper_tool.fetch_egress(paper)


def _name_from_url(url: str) -> str:
    tail = Path(urlsplit(url).path).name
    return tail if tail.lower().endswith(".pdf") else _GENERIC_NAME


class PaperDownloadAction:
    """The ACTION handler: calling it plans (read-only); ``apply`` fetches and writes."""

    def __call__(self, **params: Any) -> PaperDownloadPlan:
        return self.plan(**params)

    def plan(self, paper: str, folder: str, client=None, resolve=None) -> PaperDownloadPlan:
        """``client`` and ``resolve`` exist for tests, as in ``paper.fetch``."""
        ref = _reference(paper)
        base = _checked(Path(folder), {})
        if not base.is_dir():
            raise PlanError(f"folder {base} does not exist; vesper does not create it silently")
        title = ""
        if ref.kind == "arxiv":
            owned = client is None
            metadata_client = client or web.open_client("application/atom+xml;q=0.9")
            try:
                title, _authors = paper_tool._arxiv_metadata(metadata_client, ref.value, resolve)
            except (ToolPreconditionError, ToolCapabilityError) as error:
                raise PlanError(str(error)) from None
            finally:
                if owned:
                    metadata_client.close()
            name = paper_tool._slug(title) or ref.value.replace("/", "-")
            filename = f"{name}.pdf"
        else:
            filename = _name_from_url(ref.value)
        target = base / filename
        if target.exists():
            raise PlanError(f"{target} already exists; a download never goes into or over it")
        what = f"the paper {title!r}" if title else f"the PDF at {ref.value}"
        plan = PaperDownloadPlan(paper, ref.kind, ref.value, title, base, target)
        plan.changes = [PaperChange(target, what)]
        return plan

    def apply(
        self, plan: PaperDownloadPlan, *, journal: Any, trace_id: str, client=None, resolve=None
    ) -> dict[str, Any]:
        """``client`` and ``resolve`` exist for tests, as in ``paper.fetch``."""
        if plan.target.exists():
            raise PlanError(f"{plan.target} already exists; a download never goes into or over it")
        pdf_url = f"{paper_tool.ARXIV}/pdf/{plan.value}" if plan.kind == "arxiv" else plan.value
        owned = client is None
        client = client or web.open_client("application/pdf")
        try:
            fetched = web.get(
                client, pdf_url, check_type=paper_tool._pdf_only, resolve=resolve,
                max_bytes=MAX_PDF_BYTES, what="PDF",
            )  # fmt: skip
        finally:
            if owned:
                client.close()

        # Written through the journal's own primitive, not FilePlan.create_file: that method
        # caps every new file at notes' 200 KB (a rule for text the person typed, deliberately
        # kept), and a paper is binary and up to MAX_PDF_BYTES, already capped by web.get.
        # The journal never overwrites: a name taken since planning is refused, not replaced.
        body = fetched.body
        try:
            entry = journal.create_file(
                trace_id, plan.target, lambda handle, data=body: handle.write(data)
            )
        except (OSError, UndoError) as error:
            raise PlanError(f"could not save {plan.target.name}: {error}") from None
        return {
            "planned": 1,
            "applied": [
                {
                    "operation": "create",
                    "target": str(plan.target),
                    "undo_id": entry.id,
                    "bytes": len(body),
                }
            ],
            "skipped": [],
            "journal": str(journal.directory),
            "paper": plan.reference,
            "title": plan.title,
            "path": str(plan.target),
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
        }


download_paper = PaperDownloadAction()
