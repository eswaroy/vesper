"""Writing slides from text: ``pptx.create_from_markdown``.

The sibling of ``docx.create_from_markdown``: the markdown was written in the conversation
and never became a file, so it comes in as text and goes out as a PowerPoint file. pandoc
(inside ``.venv``) does the rendering; python-pptx is not needed to write or to check one.

**What becomes a slide is decided here, not left to pandoc's guess.** pandoc turns the
highest heading level that has content under it into slides and makes every heading above
that a title-only section slide; a horizontal rule starts a slide with no title. That rule
depends on the whole document, so an edit at the bottom can silently change what a heading at
the top means. This module reads the markdown once with pandoc's own parser (so setext
headings, fenced code and a YAML title block are understood, as a regex would not), works out
the slide level, and hands it to pandoc explicitly. The verifier reads the same plan and
compares it with the file: the titles on the slides must be the headings the plan named, in
order, and the words of the source must be on the slides.
"""

import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from vesper.capabilities.errors import CapabilityError, PreconditionError

_NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_R_ID = "{" + _NS["r"] + "}id"
_TITLE_TYPES = {"title", "ctrTitle"}
_WORD = re.compile(r"\w[\w'’-]*")
COVERAGE = 0.9  # the share of the source's distinct words that must be on the slides


@dataclass(frozen=True, slots=True)
class SlidePlan:
    """What the markdown should become, read from the markdown alone."""

    level: int  # the heading level that makes a content slide
    titles: tuple[str, ...]  # a title slide if the markdown names a title, then each heading
    #                          at or above ``level``, in order; untitled slides are not listed
    words: frozenset[str]  # distinct lower-case words the slides must carry


@dataclass(frozen=True, slots=True)
class Slide:
    title: str
    text: str


def create_from_markdown(markdown: str, file_name: str = "slides.pptx") -> dict:
    if not markdown.strip():
        raise PreconditionError("there is no markdown to put on slides")
    _check_file_name(file_name)

    import pypandoc  # pandoc itself ships inside .venv

    plan = plan_slides(markdown)
    output = Path(file_name)
    try:
        pypandoc.convert_text(
            markdown,
            "pptx",
            format="markdown",
            outputfile=str(output),
            extra_args=[f"--slide-level={plan.level}"],
        )
    except (RuntimeError, OSError) as error:
        raise CapabilityError(f"pandoc could not write {file_name}: {error}") from None

    deck = read_deck(output)
    return {
        "artifact": output.name,
        "slides": len(deck),
        "titles": [slide.title for slide in deck if slide.title],
    }


# ------------------------------------------------------------------ the plan (from the markdown)
def plan_slides(markdown: str) -> SlidePlan:
    """The slide level, the titles and the words, from pandoc's reading of the markdown."""
    import pypandoc

    try:
        document = json.loads(pypandoc.convert_text(markdown, "json", format="markdown"))
    except (RuntimeError, OSError, ValueError) as error:
        raise CapabilityError(f"pandoc could not read the markdown: {error}") from None
    blocks = document.get("blocks", [])
    level = _slide_level(blocks)

    titles: list[str] = []
    title = _meta_text(document.get("meta", {}).get("title"))
    if title:
        titles.append(title)
    titles.extend(
        _plain(block["c"][2]) for block in blocks if _is_header(block) and block["c"][0] <= level
    )
    words: set[str] = set()
    _collect_words(blocks, words)
    if title:
        words.update(_WORD.findall(title.lower()))
    return SlidePlan(level, tuple(titles), frozenset(words))


def _slide_level(blocks: list) -> int:
    """pandoc's own default, made explicit: the highest heading level with content under it.

    A heading followed straight by another heading is a section title. If no heading has
    content under it, every heading is a slide (the deepest level present); with no headings
    at all the level is 1 and only horizontal rules divide the slides.
    """
    with_content = [
        block["c"][0]
        for block, following in zip(blocks, blocks[1:], strict=False)
        if _is_header(block) and not _is_header(following)
    ]
    if with_content:
        return min(with_content)
    levels = [block["c"][0] for block in blocks if _is_header(block)]
    return max(levels) if levels else 1


def _is_header(block: dict) -> bool:
    return block.get("t") == "Header"


def _meta_text(value: dict | None) -> str:
    if not value:
        return ""
    kind, content = value.get("t"), value.get("c")
    if kind == "MetaString":
        return " ".join(str(content).split())
    if kind == "MetaInlines":
        return _plain(content)
    if kind == "MetaBlocks":
        return " ".join(
            _plain(block["c"]) for block in content if block.get("t") in {"Para", "Plain"}
        )
    return ""


def _plain(inlines: list) -> str:
    """The text of a run of inline elements, as it reads: no markup, single spaces."""
    parts: list[str] = []
    for inline in inlines:
        kind, content = inline.get("t"), inline.get("c")
        if kind == "Str":
            parts.append(content)
        elif kind in {"Space", "SoftBreak", "LineBreak"}:
            parts.append(" ")
        elif kind in {"Code", "Math"}:
            parts.append(content[1])
        elif kind in {"Link", "Span", "Quoted"}:
            parts.append(_plain(content[1]))  # [attributes or link type, the inlines, ...]
        elif kind in {"Image", "Note"}:
            continue
        elif isinstance(content, list) and content and isinstance(content[0], dict):
            parts.append(_plain(content))
    return " ".join("".join(parts).split())


def _collect_words(node: object, found: set[str]) -> None:
    """The words a reader would see on the slides: not speaker notes, images or raw markup."""
    if isinstance(node, list):
        for item in node:
            _collect_words(item, found)
        return
    if not isinstance(node, dict):
        return
    kind, content = node.get("t"), node.get("c")
    if kind == "Str":
        found.update(_WORD.findall(content.lower()))
    elif kind in {"Code", "CodeBlock"}:
        found.update(_WORD.findall(content[1].lower()))
    elif kind == "Div" and "notes" in content[0][1]:
        return  # speaker notes go to the notes page, not onto the slide
    elif kind in {"Image", "Note", "RawBlock", "RawInline", "Math"}:
        return
    elif content is not None:
        _collect_words(content, found)


# ------------------------------------------------------------------ the deck (from the file)
def read_deck(path: Path | str) -> list[Slide]:
    """The slides of a .pptx in presentation order: each one's title and all of its text."""
    try:
        with zipfile.ZipFile(path) as package:
            order = _slide_parts(package)
            return [_read_slide(_parse(package.read(part))) for part in order]
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as error:
        raise CapabilityError(
            f"{Path(path).name} is not a readable presentation: {error}"
        ) from None


def _parse(data: bytes) -> ElementTree.Element:
    # The file was written by this process's own pandoc a moment ago; the parts are XML from a
    # package we produced, not from the network, so the stdlib parser's known weaknesses
    # (entity expansion) have nothing to attack.
    return ElementTree.fromstring(data)  # noqa: S314  our own just-written file, see above


def _slide_parts(package: zipfile.ZipFile) -> list[str]:
    presentation = _parse(package.read("ppt/presentation.xml"))
    relations = _parse(package.read("ppt/_rels/presentation.xml.rels"))
    targets = {
        rel.get("Id"): rel.get("Target") for rel in relations.findall("rel:Relationship", _NS)
    }
    return [
        "ppt/" + str(targets[slide_id.get(_R_ID)]).lstrip("/").removeprefix("ppt/")
        for slide_id in presentation.findall("p:sldIdLst/p:sldId", _NS)
    ]


def _read_slide(slide: ElementTree.Element) -> Slide:
    titles: list[str] = []
    paragraphs: list[str] = []
    for shape in slide.iter("{" + _NS["p"] + "}sp"):
        text = [_paragraph(p) for p in shape.iter("{" + _NS["a"] + "}p")]
        paragraphs.extend(text)
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", _NS)
        if placeholder is not None and placeholder.get("type") in _TITLE_TYPES:
            titles.append(" ".join(t for t in text if t))
    for table in slide.iter("{" + _NS["a"] + "}tbl"):  # tables sit in a graphic frame, not a shape
        paragraphs.extend(_paragraph(p) for p in table.iter("{" + _NS["a"] + "}p"))
    return Slide(" ".join(" ".join(titles).split()), " ".join(p for p in paragraphs if p))


def _paragraph(paragraph: ElementTree.Element) -> str:
    parts = []
    for element in paragraph:
        if element.tag == "{" + _NS["a"] + "}r":
            parts.append(element.findtext("a:t", default="", namespaces=_NS))
        elif element.tag == "{" + _NS["a"] + "}br":
            parts.append(" ")
    return " ".join("".join(parts).split())


def words_of(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _check_file_name(file_name: str) -> None:
    candidate = Path(file_name)
    if candidate.name != file_name:
        raise PreconditionError(f"file_name must be a plain file name, not {file_name!r}")
    if candidate.suffix.lower() != ".pptx":
        raise PreconditionError(f"file_name {file_name!r} must end in .pptx")
