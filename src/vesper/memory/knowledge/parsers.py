"""Reading a source by its own structure (P3): a formula stays a formula, a passage has a type.

Text extraction from a PDF scored 0 on arXiv maths in a public benchmark, so the structured form
is read first: TeX (an arXiv e-print, a book's source), Markdown (Dive into Deep Learning) and
CNXML (OpenStax). Each reader gives ``Block``s: a kind (prose, definition, theorem, proof, example,
exercise, solution, code, equation), where it sits, its text with the maths as LaTeX, and the terms
it defines.

Rules only. **An equation, a code block or a table is an atom**: ``chunk_blocks`` packs blocks up to
a size and never cuts one. A theorem and its proof, or an exercise and its solution, are linked by
``pair_index``. Nothing here runs a document's code, follows a link or reads a passage as an
instruction: library text is data.
"""

import re
import xml.etree.ElementTree as ET  # noqa: S405 - CNXML from a pinned, reviewed source; no entities
from dataclasses import dataclass, field
from typing import Any

SEPARATOR = " > "
TARGET_TOKENS = 350  # replaced by S9's measurement
KINDS = ("prose", "definition", "theorem", "proof", "example", "exercise", "solution", "code",
         "equation")  # fmt: skip

_ENVIRONMENTS = {
    "definition": "definition", "defn": "definition", "theorem": "theorem", "lemma": "theorem",
    "proposition": "theorem", "corollary": "theorem", "proof": "proof", "example": "example",
    "exercise": "exercise", "problem": "exercise", "solution": "solution",
}  # fmt: skip
_ATOMS = ("equation", "align", "gather", "multline", "eqnarray", "split", "table", "tabular",
          "verbatim", "lstlisting", "algorithm", "minted")  # fmt: skip
_CODE_LIKE = ("table", "tabular", "verbatim", "lstlisting", "algorithm", "minted")
_SECTIONING = {"part": 0, "chapter": 1, "section": 2, "subsection": 3, "subsubsection": 4}
_WORD = re.compile(r"\\([a-zA-Z]+)|([a-zA-Z0-9]+)")


@dataclass(slots=True)
class Block:
    kind: str
    text: str
    where: tuple[str, ...] = ()
    term: str = ""
    terms: list[str] = field(default_factory=list)
    atom: bool = False


@dataclass(slots=True)
class Parsed:
    title: str
    authors: str
    blocks: list[Block]
    parser: str


def math_tokens(latex: str) -> list[str]:
    """A formula as search words: command names and symbols, markup dropped."""
    skip = {"left", "right", "begin", "end", "mathrm", "mathbf", "mathcal", "mathbb", "text"}
    found = []
    for command, word in _WORD.findall(latex):
        token = (command or word).lower()
        if token and token not in skip:
            found.append(token)
    return found


# ------------------------------------------------------------------ TeX
_COMMENT = re.compile(r"(?<!\\)%.*")
_BRACED = r"\{((?:[^{}]|\{[^{}]*\})*)\}"
_TITLE = re.compile(r"\\title(?:\[[^\]]*\])?" + _BRACED)
_AUTHOR = re.compile(r"\\author(?:\[[^\]]*\])?" + _BRACED)
_NEWTHEOREM = re.compile(r"\\(?:newtheorem|declaretheorem)\*?\{(\w+)\}(?:\[\w+\])?\{(\w+)\}")
_HEAD = re.compile(r"\\(part|chapter|section|subsection|subsubsection)\*?(?:\[[^\]]*\])?" + _BRACED)
_ENV = re.compile(r"\\begin\{(\w+\*?)\}(?:\[([^\]]*)\])?")
_DROP_ARG = re.compile(r"\\(?:title|author|date|thanks|label|bibliography|bibliographystyle"
                       r"|maketitle|tableofcontents|index"
                       r"|vspace|hspace|footnotemark|noindent|centering|clearpage|newpage)\*?"
                       r"(?:\{[^{}]*\})?")  # fmt: skip
_LAYOUT = re.compile(
    r"\\(?:begingroup|endgroup|renewcommand|setlength|setcounter|small|footnotesize|normalsize"
    r"|hline|toprule|midrule|bottomrule|smallskip|medskip|bigskip)\b\*?(?:\{[^{}]*\})*(?:\[[^\]]*\])?"
    r"(?:\{[^{}]*\})*"
)
_CITE = re.compile(r"~?\\(?:cite|citep|citet|citealp|parencite|autocite|ref|eqref|cref|Cref"
                   r"|autoref)"
                   r"\*?(?:\[[^\]]*\])*\{[^{}]*\}")  # fmt: skip
_STYLE = re.compile(r"\\(?:textbf|textit|emph|underline|textsc|texttt)\{([^{}]*)\}")
_BOLD = re.compile(r"\\(?:textbf|emph)\{([^{}]{2,60})\}")
_DISPLAY = re.compile(r"\\\[.*?\\\]|\$\$.*?\$\$", re.DOTALL)
_BLANK = re.compile(r"\n\s*\n")


def _strip(text: str) -> str:
    return _COMMENT.sub("", text)


def expand_inputs(main: str, files: dict[str, str]) -> str:
    """``\\input{x}`` and ``\\include{x}`` replaced by the files of the same e-print, once each."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        for candidate in (name, f"{name}.tex"):
            if candidate in files:
                return files.pop(candidate)
        return ""

    pattern = re.compile(r"\\(?:input|include)\{([^{}]+)\}")
    for _ in range(4):
        expanded = pattern.sub(replace, main)
        if expanded == main:
            break
        main = expanded
    return main


def _clean_tex(text: str) -> str:
    text = _LAYOUT.sub("", _CITE.sub("", _DROP_ARG.sub("", text)))
    for _ in range(3):
        text = _STYLE.sub(r"\1", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _prose(text: str, where: tuple[str, ...], kind: str = "prose", term: str = "") -> list[Block]:
    """Paragraphs, with displayed maths as atoms of their own."""
    blocks: list[Block] = []
    last = 0
    for match in _DISPLAY.finditer(text):
        blocks += _paragraphs(text[last : match.start()], where, kind, term)
        blocks.append(Block("equation", match.group(0).strip(), where, atom=True))
        last = match.end()
    return blocks + _paragraphs(text[last:], where, kind, term)


def _paragraphs(text: str, where: tuple[str, ...], kind: str, term: str) -> list[Block]:
    out = []
    for part in _BLANK.split(text):
        cleaned = _clean_tex(part)
        if cleaned:
            found = [m.group(1) for m in _BOLD.finditer(part)]
            out.append(Block(kind, cleaned, where, term, found))
    return out


def _environment_end(text: str, name: str, start: int) -> int:
    """Where this environment closes (nesting of the same name counted), or -1."""
    depth, position = 1, start
    pattern = re.compile(r"\\(begin|end)\{" + re.escape(name) + r"\}")
    while depth:
        found = pattern.search(text, position)
        if found is None:
            return -1
        depth += 1 if found.group(1) == "begin" else -1
        position = found.end()
    return position


def _walk_tex(
    text: str, where: tuple[str, ...], custom: dict[str, str], levels: dict[str, Any]
) -> list[Block]:
    blocks: list[Block] = []
    position = 0
    while position < len(text):
        head = _HEAD.search(text, position)
        env = _ENV.search(text, position)
        if head is None and env is None:
            blocks += _prose(text[position:], where)
            break
        if env is None or (head is not None and head.start() < env.start()):
            blocks += _prose(text[position : head.start()], where)
            depth = _SECTIONING[head.group(1)]
            stack = levels.get("_stack", ())
            kept = tuple(w for w, d in zip(where, stack, strict=False) if d < depth)
            kept_depths = [d for d in stack if d < depth]
            where = (*kept, _clean_tex(head.group(2)))
            levels["_stack"] = [*kept_depths, depth]
            position = head.end()
            continue
        blocks += _prose(text[position : env.start()], where)
        name = env.group(1).rstrip("*")
        full = env.group(1)
        close = _environment_end(text, full, env.end())
        if close == -1:
            position = env.end()
            continue
        inner_end = text.rfind(r"\end{" + full + "}", env.end(), close)
        inner = text[env.end() : inner_end]
        kind = custom.get(name) or _ENVIRONMENTS.get(name)
        if name in _ATOMS:
            sort = "code" if name in _CODE_LIKE else "equation"
            blocks.append(Block(sort, text[env.start() : close].strip(), where, atom=True))
        elif kind:
            term = _clean_tex(env.group(2) or "")
            inner_blocks = _walk_tex(inner, where, custom, dict(levels))
            for block in inner_blocks:
                if block.kind == "prose":
                    block.kind, block.term = kind, term
                    if term and term not in block.terms:
                        block.terms.append(term)
            blocks += inner_blocks
        else:
            blocks += _walk_tex(inner, where, custom, dict(levels))
        position = close
    return blocks


def parse_tex(text: str) -> Parsed:
    source = _strip(text)
    title = _TITLE.search(source)
    author = _AUTHOR.search(source)
    custom = {}
    for name, display in _NEWTHEOREM.findall(source):
        mapped = _ENVIRONMENTS.get(display.lower())
        if mapped:
            custom[name] = mapped
    begin = source.find(r"\begin{document}")
    end = source.rfind(r"\end{document}")
    body = source[begin + len(r"\begin{document}") if begin >= 0 else 0 : end if end > 0 else None]
    blocks = _walk_tex(body, (), custom, {})
    return Parsed(_clean_tex(title.group(1)) if title else "",
                  _clean_tex(author.group(1)) if author else "", blocks, "tex")  # fmt: skip


def read_eprint(data: bytes, *, max_bytes: int = 40_000_000) -> str | None:
    """An arXiv e-print (gzip, usually of a tar) as one TeX text, or None when it holds none.
    Read in memory, members never written to disk: an archive is untrusted."""
    import gzip
    import io
    import tarfile

    try:
        raw = gzip.decompress(data)
    except (OSError, EOFError):
        return None
    if len(raw) > max_bytes:
        return None
    try:
        archive = tarfile.open(fileobj=io.BytesIO(raw))  # noqa: SIM115 - closed below
    except tarfile.TarError:
        text = raw.decode("utf-8", "replace")
        return text if "\\begin{document}" in text else None
    files: dict[str, str] = {}
    with archive:
        for member in archive.getmembers():
            if member.isfile() and member.name.lower().endswith(".tex") and member.size < max_bytes:
                handle = archive.extractfile(member)
                if handle is not None:
                    files[member.name] = handle.read().decode("utf-8", "replace")
    mains = [n for n, body in files.items() if "\\begin{document}" in body]
    if not mains:
        return None
    main = max(mains, key=lambda n: len(files[n]))
    return expand_inputs(files.pop(main), files)


# ------------------------------------------------------------------ Markdown (D2L's dialect)
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_MD_LABEL = re.compile(r"^\s*:(?:label|eqlabel|numref|width|begin_tab|end_tab):?`?[^`]*`?\s*$")
_MD_ROLE = re.compile(r":(?:numref|eqref|cite|citet|citep|ref):`[^`]*`")
_MD_FENCE = re.compile(r"^\s*```(.*)$")
_MD_DISPLAY = re.compile(r"\$\$.*?\$\$", re.DOTALL)
_MD_BOLD = re.compile(r"\*\*([^*]{2,60})\*\*")
_EXERCISES = re.compile(r"exercises?|problems?", re.IGNORECASE)


def parse_markdown(text: str) -> Parsed:
    blocks: list[Block] = []
    where: tuple[str, ...] = ()
    depths: list[int] = []
    title = ""
    buffer: list[str] = []

    def flush() -> None:
        if not buffer:
            return
        kind = "exercise" if where and _EXERCISES.fullmatch(where[-1]) else "prose"
        joined = _MD_ROLE.sub("", "\n".join(buffer))
        last = 0
        for match in _MD_DISPLAY.finditer(joined):
            blocks.extend(_md_paragraphs(joined[last : match.start()], where, kind))
            blocks.append(Block("equation", match.group(0).strip(), where, atom=True))
            last = match.end()
        blocks.extend(_md_paragraphs(joined[last:], where, kind))
        buffer.clear()

    lines = iter(text.splitlines())
    for line in lines:
        fence = _MD_FENCE.match(line)
        if fence:
            flush()
            code = []
            for inner in lines:
                if _MD_FENCE.match(inner):
                    break
                if not inner.startswith("%%tab"):
                    code.append(inner)
            body = "\n".join(code).strip()
            if body and _keeps_tab(fence.group(1), text):
                blocks.append(Block("code", body, where, atom=True))
            continue
        heading = _MD_HEADING.match(line)
        if heading:
            flush()
            depth = len(heading.group(1))
            name = heading.group(2).strip()
            if not title:
                title = name
            kept = [(w, d) for w, d in zip(where, depths, strict=False) if d < depth]
            where = (*[w for w, _ in kept], name)
            depths = [*[d for _, d in kept], depth]
            continue
        if _MD_LABEL.match(line):
            continue
        buffer.append(line)
    flush()
    return Parsed(title, "", blocks, "markdown")


def _keeps_tab(info: str, text: str) -> bool:
    """D2L's cells are per framework: keep PyTorch's and the framework-free ones."""
    if "#tab" not in info and "tab" not in info:
        return True
    return "pytorch" in info or "all" in info


def _md_paragraphs(text: str, where: tuple[str, ...], kind: str) -> list[Block]:
    out = []
    for part in _BLANK.split(text):
        cleaned = part.strip()
        if cleaned:
            terms = [m.group(1) for m in _MD_BOLD.finditer(cleaned)]
            out.append(Block(kind, cleaned, where, "", terms))
    return out


# ------------------------------------------------------------------ CNXML (OpenStax)
_CN = "{http://cnx.rice.edu/cnxml}"
_MATH = "{http://www.w3.org/1998/Math/MathML}"


def _math_text(node: ET.Element) -> str:
    annotation = node.find(f".//{_MATH}annotation")
    if annotation is not None and annotation.text:
        return annotation.text.strip()
    return " ".join(part.strip() for part in node.itertext() if part.strip())


def _inline(node: ET.Element, terms: list[str]) -> str:
    """A node's text, inline maths kept, its defined terms collected."""
    parts = [node.text or ""]
    for child in node:
        if child.tag == f"{_MATH}math":
            parts.append(f" ${_math_text(child)}$ ")
        elif child.tag == f"{_CN}term":
            word = "".join(child.itertext()).strip()
            terms.append(word)
            parts.append(word)
        else:
            parts.append(_inline(child, terms))
        parts.append(child.tail or "")
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _walk_cnxml(node: ET.Element, where: tuple[str, ...], kind: str, blocks: list[Block]) -> None:
    tags = {"example": "example", "exercise": "exercise", "problem": "exercise",
            "solution": "solution"}  # fmt: skip
    for child in node:
        tag = child.tag.replace(_CN, "")
        if tag == "note" and any(word in child.get("class", "")
                                 for word in ("teacher", "objectives")):  # fmt: skip
            continue  # OpenStax's notes for instructors are not the book's text
        if tag in ("figure", "media", "metadata", "label"):
            continue
        if tag == "item":
            terms: list[str] = []
            words = _inline(child, terms)
            if words:
                blocks.append(Block(kind, words, where, "", terms))
            continue
        if tag == "table":
            rows = [
                " | ".join(_inline(cell, []) for cell in row) for row in child.iter(f"{_CN}row")
            ]
            if rows:
                blocks.append(Block("code", "\n".join(rows), where, atom=True))
            continue
        if tag == "section":
            heading = child.find(f"{_CN}title")
            name = "".join(heading.itertext()).strip() if heading is not None else ""
            _walk_cnxml(child, (*where, name) if name else where, kind, blocks)
        elif tag == "para":
            terms: list[str] = []
            text = _inline(child, terms)
            if text:
                blocks.append(Block(kind, text, where, "", terms))
        elif tag == "equation":
            math = child.find(f"{_MATH}math")
            if math is not None:
                blocks.append(Block("equation", f"$${_math_text(math)}$$", where, atom=True))
        elif tag == "title":
            continue
        else:
            _walk_cnxml(child, where, tags.get(tag, kind), blocks)


def parse_cnxml(text: str) -> Parsed:
    root = ET.fromstring(text)  # noqa: S314 - pinned OpenStax sources; XML entities are not expanded
    title = root.find(f"{_CN}title")
    content = root.find(f"{_CN}content")
    blocks: list[Block] = []
    if content is not None:
        _walk_cnxml(content, (), "prose", blocks)
    name = "".join(title.itertext()).strip() if title is not None else ""
    return Parsed(name, "", blocks, "cnxml")


# ------------------------------------------------------------------ passages
_PAIRS = {"proof": "theorem", "solution": "exercise"}


_OPENING = (
    (re.compile(r"^(?:definition|def\.)\b", re.I), "definition"),
    (re.compile(r"^(?:theorem|lemma|proposition|corollary)\b", re.I), "theorem"),
    (re.compile(r"^proof\b[.:]?", re.I), "proof"),
    (re.compile(r"^example\b", re.I), "example"),
    (re.compile(r"^exercise\b", re.I), "exercise"),
    (re.compile(r"^solution\b[.:]?", re.I), "solution"),
)
_DEFINES = re.compile(
    r"\b(?:is|are)\s+(?:defined\s+as|called|known\s+as|referred\s+to\s+as)\b|\bwe\s+define\b"
    r"|\brefers\s+to\b",
    re.IGNORECASE,
)


def _typed(block: Block) -> str:
    """A block's kind: its environment's, else what its opening words or a defining verb say."""
    if block.kind != "prose":
        return block.kind
    for pattern, kind in _OPENING:
        if pattern.match(block.text):
            return kind
    return "definition" if _DEFINES.search(block.text[:400]) else "prose"


def _tokens(text: str) -> int:
    return int(len(text.split()) * 1.3)


def chunk_blocks(
    blocks: list[Block], title: str, *, target_tokens: int = TARGET_TOKENS
) -> list[dict[str, Any]]:
    """Blocks packed into passages of about ``target_tokens``; an atom is never cut."""
    chunks: list[dict[str, Any]] = []

    def emit(run: list[Block]) -> None:
        if not run:
            return
        terms = [t for b in run for t in b.terms]
        text = "\n\n".join(b.text for b in run)
        chunks.append({
            "text": text, "type": run[0].kind if run[0].kind != "equation" else "prose",
            "header": SEPARATOR.join((title, *run[0].where)), "terms": list(dict.fromkeys(terms)),
            "term": run[0].term, "tokens": _tokens(text),
        })  # fmt: skip

    run: list[Block] = []
    size = 0
    for block in blocks:
        block.kind = _typed(block)
        kind = "prose" if block.kind == "equation" else block.kind
        current = "prose" if not run else ("prose" if run[0].kind == "equation" else run[0].kind)
        same = run and run[0].where == block.where and (kind == current or block.kind == "equation")
        added = _tokens(block.text)
        if run and (
            not same
            or (size + added > target_tokens and not block.atom)
            or (size + added > target_tokens * 2)
        ):
            emit(run)
            run, size = [], 0
        if not block.atom and added > target_tokens * 2:
            for piece in _split_words(block.text, target_tokens):
                emit([Block(block.kind, piece, block.where, block.term, block.terms)])
            continue
        run.append(block)
        size += added
    emit(run)
    for index, chunk in enumerate(chunks):
        partner = _PAIRS.get(chunk["type"])
        if partner is None:
            continue
        for earlier in range(index - 1, -1, -1):
            if chunks[earlier]["type"] == partner:
                chunk["pair_index"] = earlier
                break
    return chunks


def _split_words(text: str, target_tokens: int) -> list[str]:
    words = text.split()
    size = max(1, int(target_tokens / 1.3))
    return [" ".join(words[i : i + size]) for i in range(0, len(words), size)]
