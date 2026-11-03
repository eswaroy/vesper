"""Owner-selected textual attachments: inspect locally, bind a hash, send those exact bytes."""

import hashlib
import io
import stat
import zipfile
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError

MAX_BYTES = 5_000_000
MAX_TOTAL = 10_000_000
MAX_ATTACHMENTS = 5
TEXT_TYPES = {".txt", ".md", ".csv", ".json", ".log", ".rst"}


def _policy(path: Path) -> None:
    from vesper.memory.corpus import store as corpus
    from vesper.memory.corpus.sources import credential_like

    if credential_like(path.name) or any(p.startswith(".") for p in path.parts):
        raise PreconditionError("a private or credential-like file cannot be attached")
    if corpus.default_path().is_file():
        with corpus.CorpusStore(key=corpus.store_key()) as store:
            for source in store.sources():
                root = Path(source.path).resolve()
                if (path == root or path.is_relative_to(root)) and (
                    source.local_only or source.kind in ("local_only", "never_index")
                ):
                    raise PreconditionError("this file is marked local-only or never-index")


def _bytes(path: Path) -> bytes:
    if not path.is_absolute():
        raise PreconditionError("name the exact absolute attachment path")
    try:
        if path.is_symlink() or path.is_junction():
            raise PreconditionError("an attachment cannot be a link or junction")
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
            raise PreconditionError("an attachment must be a nonempty file of at most 5 MB")
        # Do not hydrate an online-only OneDrive file by opening it.
        if getattr(info, "st_file_attributes", 0) & (0x1000 | 0x40000 | 0x400000):
            raise PreconditionError("download this cloud placeholder yourself before attaching it")
        with path.open("rb") as handle:
            content = handle.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise PreconditionError("an attachment must be at most 5 MB")
        return content
    except OSError:
        raise PreconditionError("the selected attachment cannot be read") from None


def _text(path: Path, content: bytes) -> str:
    try:
        if path.suffix.lower() in TEXT_TYPES:
            text = content.decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError("binary")
            return text
        if path.suffix.lower() in {".docx", ".xlsx", ".pptx"}:
            # Inspect every XML part and property, not just rendered paragraphs. Refuse opaque
            # media, macros, embedded objects and ZIP bombs rather than silently missing PII.
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                if len(entries) > 2000 or sum(i.file_size for i in entries) > 20_000_000:
                    raise ValueError("archive too large")
                texts = [archive.comment.decode("utf-8-sig")]
                for entry in entries:
                    if entry.is_dir():
                        continue
                    if not entry.filename.endswith((".xml", ".rels")):
                        raise ValueError("opaque embedded content")
                    if entry.extra or entry.flag_bits & 1:
                        raise ValueError("opaque or encrypted ZIP metadata")
                    texts.extend((entry.filename, entry.comment.decode("utf-8-sig")))
                    raw = archive.read(entry).decode("utf-8-sig")
                    if "<!DOCTYPE" in raw.upper() or "<!ENTITY" in raw.upper():
                        raise ValueError("XML entities")
                    from lxml import etree

                    parser = etree.XMLParser(resolve_entities=False, no_network=True)
                    root = etree.fromstring(raw.encode(), parser=parser)
                    texts.extend((raw, "".join(root.itertext())))
                    texts.extend(root.itertext())
                    texts.extend(v for element in root.iter() for v in element.attrib.values())
                return "\n".join(texts)
    except Exception:  # noqa: BLE001 - untrusted document failures are a typed refusal, no content
        raise PreconditionError("attachment content cannot be fully inspected locally") from None
    raise PreconditionError("use a UTF-8 text/CSV/JSON or text-only DOCX/XLSX/PPTX attachment")


def _check(path: Path, content: bytes, purpose: str) -> None:
    from vesper.capabilities.tools.memory import _gate
    from vesper.safety.sensitivity import Sensitivity

    _policy(path)
    result = _gate().classify("\n".join((str(path), purpose, _text(path, content))))
    if result.level is Sensitivity.CRITICAL:
        raise PreconditionError("CRITICAL attachment content is never sent")


def select(path: str, purpose: str) -> dict[str, Any]:
    from vesper.memory.contacts import checked_text

    chosen = Path(path)
    purpose = checked_text(purpose, limit=300)
    _policy(chosen.resolve())
    content = _bytes(chosen)
    _check(chosen.resolve(), content, purpose)
    return {
        "path": str(chosen.resolve()),
        "name": chosen.name,
        "size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "purpose": purpose,
    }


def read_selected(item: dict[str, Any]) -> bytes:
    chosen = Path(item["path"])
    _policy(chosen.resolve())
    content = _bytes(chosen)
    if len(content) != item["size"] or hashlib.sha256(content).hexdigest() != item["sha256"]:
        raise PreconditionError(
            "the attachment changed since selection; select and review it again"
        )
    if chosen.name != item["name"]:
        raise PreconditionError("the attachment name changed; select and review it again")
    _check(chosen.resolve(), content, item["purpose"])
    return content
