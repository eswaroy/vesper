"""A small, deterministic research paper as a PDF, for paper.fetch.

Built the way LaTeX papers are laid out: a large title, authors, a bold "Abstract", bold
numbered headings with the number as a separate piece of text, body text at 10 pt, a
figure label that repeats a heading's words in plain text above the real heading, and a
bold "References". ``outline=True`` adds bookmarks the way hyperref does, leaving out
Abstract and References as hyperref usually does.

``tests/fixtures/paper_sample.pdf`` is this file's output (``python tests/paper_fixture.py``).
"""

from pathlib import Path

TITLE = "Counting Sheep at Scale"
AUTHORS = "A. Researcher, B. Scientist"
BODY = (
    "Sheep counting is an old method for falling asleep. We study it with care, measure it "
    "on many nights, and report what we find in plain words for the reader. "
)
# (number, title, level, page); number "" is an unnumbered heading
HEADINGS = [
    ("1", "Introduction", 1, 1),
    ("2", "Method", 1, 2),
    ("2.1", "Counting Rules", 2, 2),
    ("2.2", "Data Collection", 2, 2),
    ("3", "Results", 1, 3),
    ("4", "Conclusion", 1, 3),
]
PARAGRAPHS = 2  # of BODY under each heading


def build(path: Path, *, outline: bool = True) -> Path:
    import pymupdf

    document = pymupdf.open()
    for _ in range(3):
        document.new_page()  # all pages first: adding one orphans earlier page objects
    y = {1: 72.0, 2: 72.0, 3: 72.0}

    def put(page: int, x: float, text: str, size: float, bold: bool) -> None:
        font = "helv" if not bold else "hebo"
        document[page - 1].insert_text((x, y[page]), text, fontsize=size, fontname=font)

    def write(page: int, text: str, *, size: float = 10, bold: bool = False, x: float = 72):
        put(page, x, text, size, bold)
        y[page] += size * 1.6

    def body(page: int) -> None:
        for _ in range(PARAGRAPHS):
            words = BODY.split()
            for start in range(0, len(words), 12):
                write(page, " ".join(words[start : start + 12]))
            y[page] += 6

    write(1, TITLE, size=18, bold=True)
    write(1, AUTHORS, size=11)
    y[1] += 8
    write(1, "Abstract", size=11, bold=True)
    body(1)
    toc = []
    for number, title, level, page in HEADINGS:
        if title == "Data Collection":
            write(page, "Data Collection", size=9)  # a figure label, not the heading
            y[page] += 6
        y[page] += 4
        # The number and the title are separate pieces of text on one row, as LaTeX sets them.
        put(page, 72, number, 12 if level == 1 else 10.5, True)
        write(page, title, size=12 if level == 1 else 10.5, bold=True, x=100)
        body(page)
        toc.append([level, title, page])
    y[3] += 4
    write(3, "References", size=12, bold=True)
    write(3, "[1] C. Shepherd. On sheep. Journal of Sleep, 2001.")
    if outline:
        document.set_toc(toc)
    document.set_metadata({})
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path, garbage=4, deflate=True, no_new_id=True)
    return path


if __name__ == "__main__":
    build(Path(__file__).parent / "fixtures" / "paper_sample.pdf")
