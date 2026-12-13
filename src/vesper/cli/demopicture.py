"""The README's picture of the tour (2026-12-13, documents/first-run.md section 6).

``vesper demo --check --picture FILE.gif`` runs the tour and draws what it printed: one window
per stop (a long stop over more than one), each paragraph appearing in turn. The words are the
tour's own, with the person's home folder written as ``C:\\Users\\you``; nothing else is changed
or invented. The same words always draw the same picture (a fixed palette, no dithering, no
clock), and Pillow writes only what changed from one frame to the next, so it stays under the
repository's 500 KB limit.
"""

from __future__ import annotations

import os
import re
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

COLS = 108
ROWS = 26
FONT_PX = 15
LINE_PX = 19
PAD_X, PAD_Y = 18, 14
BAR_PX = 30
WIDTH = 960
HEIGHT = BAR_PX + 2 * PAD_Y + ROWS * LINE_PX

STEP_MS = 450  # one paragraph after another
PAGE_MS = 2000  # a whole page, before the next
LAST_MS = 5000  # the closing page, before it starts again

BACKGROUND = (13, 17, 23)
BAR = (33, 38, 45)
COLOURS = {
    "text": (201, 209, 217),
    "dim": (139, 148, 158),
    "stop": (179, 146, 240),
    "typed": (121, 192, 255),
    "ok": (63, 185, 80),
    "skipped": (210, 153, 34),
    "failed": (248, 81, 73),
    "ask": (210, 153, 34),
}
DOTS = ((248, 81, 73), (210, 153, 34), (63, 185, 80))
SHADES = (0.25, 0.5, 0.75, 1.0)  # what anti-aliased edges are rounded to

_RESULT = re.compile(r"^\[(ok|skipped|FAILED)\] stop \d+")


def public(text: str, home: Path) -> str:
    """The tour's words with the person's home folder (either slash, any case) as everyone's."""
    for spelling in {str(home), str(home).replace("\\", "/"), home.as_posix()}:
        text = re.sub(re.escape(spelling), lambda _: "C:\\Users\\you", text, flags=re.I)
    return text


def _chunks(text: str) -> list[list[str]]:
    """The opening, each stop, and the closing, as lists of lines."""
    chunks: list[list[str]] = [[]]
    for line in text.splitlines():
        if line.startswith("--- Stop"):
            chunks.append([])
        chunks[-1].append(line)
    last = chunks[-1]
    ends = [i for i, line in enumerate(last) if _RESULT.match(line)]
    if len(chunks) > 1 and ends and ends[-1] + 1 < len(last):
        chunks[-1], closing = last[: ends[-1] + 1], last[ends[-1] + 1 :]
        chunks.append(closing)
    return [trimmed for chunk in chunks if (trimmed := _trim(chunk))]


def _trim(lines: list[str]) -> list[str]:
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return lines


def _wrapped(line: str) -> list[str]:
    if len(line) <= COLS:
        return [line]
    indent = line[: len(line) - len(line.lstrip())]
    return textwrap.wrap(line, COLS, subsequent_indent=indent + "  ", break_on_hyphens=False)


def pages(text: str) -> list[list[str]]:
    """What each window shows: no line wider than COLS, no page taller than ROWS."""
    found: list[list[str]] = []
    for chunk in _chunks(text):
        lines = [part for line in chunk for part in _wrapped(line)]
        while lines:
            found.append(lines[:ROWS])
            lines = _trim(lines[ROWS:])
    return found


def _steps(page: list[str]) -> list[int]:
    """How many lines show at each frame: a paragraph, a typed request or a result at a time."""

    def starts(i: int) -> bool:
        line = page[i]
        return not page[i - 1].strip() or line.startswith("> ") or bool(_RESULT.match(line))

    return [*(i for i in range(1, len(page)) if starts(i)), len(page)]


def _kind(line: str) -> str:
    if line.startswith("--- Stop"):
        return "stop"
    if line.startswith("> "):
        return "typed"
    if found := _RESULT.match(line):
        return found.group(1).lower()
    if line.startswith(("Go ahead?", "Undo these changes?")):
        return "ask"
    if line.startswith(("-- ", "(", "[trace")):
        return "dim"
    return "text"


def _font(bold: bool = False) -> Any:
    name = "consolab.ttf" if bold else "consola.ttf"
    path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name
    if path.is_file():
        return ImageFont.truetype(str(path), FONT_PX)
    return ImageFont.load_default(size=FONT_PX)  # Consolas is Windows'; a stand-in elsewhere


def _palette() -> Image.Image:
    colours = [BACKGROUND, BAR, *DOTS]
    for colour in COLOURS.values():
        colours += [tuple(round(b + (c - b) * t) for b, c in zip(BACKGROUND, colour, strict=True))
                    for t in SHADES]  # fmt: skip
    flat = [value for colour in dict.fromkeys(colours) for value in colour]
    palette = Image.new("P", (1, 1))
    palette.putpalette(flat + [0] * (768 - len(flat)))
    return palette


def _frame(lines: list[str], fonts: tuple[Any, Any], palette: Image.Image) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, WIDTH, BAR_PX), fill=BAR)
    for n, colour in enumerate(DOTS):
        x = 16 + n * 20
        draw.ellipse((x, 10, x + 11, 21), fill=colour)
    draw.text((84, 7), "vesper demo --check", font=fonts[0], fill=COLOURS["dim"])
    for row, line in enumerate(lines):
        kind = _kind(line)
        draw.text((PAD_X, BAR_PX + PAD_Y + row * LINE_PX), line,
                  font=fonts[1] if kind == "stop" else fonts[0], fill=COLOURS[kind])  # fmt: skip
    return image.quantize(palette=palette, dither=Image.Dither.NONE)


def render(text: str, out: Path) -> int:
    """Draw ``text`` (the tour's own output) into a looping GIF at ``out``. Its size in bytes."""
    fonts, palette = (_font(), _font(bold=True)), _palette()
    frames: list[Image.Image] = []
    durations: list[int] = []
    shown = pages(text)
    for number, page in enumerate(shown):
        steps = _steps(page)
        for at, count in enumerate(steps):
            frames.append(_frame(page[:count], fonts, palette))
            last_of_page = at == len(steps) - 1
            durations.append((LAST_MS if number == len(shown) - 1 else PAGE_MS)
                             if last_of_page else STEP_MS)  # fmt: skip
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=durations, loop=0,
                   optimize=False)  # fmt: skip
    return out.stat().st_size
