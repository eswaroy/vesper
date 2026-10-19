"""The orb in the corner, drawn with numpy and Pillow (``cli/orbart.py``, 2026-10-19, decision 15
of documents/ui-frontend-decision.md; the owner's pick: the galaxy glass with the four dots).

What these hold: every state of decision 15 is drawn, as premultiplied pixels Windows' layered
windows take (colour never above alpha, the corners clear); a still state is drawn once and kept;
a moving one moves (the galaxy turns, the dots hop or follow the voice); each state has its own
colour, the page's. No window, no Tk: the pure part.
"""

import ast
from pathlib import Path

import numpy as np
import pytest

from vesper.cli import orbart

SIZE = 52


@pytest.fixture(scope="module")
def art():
    return orbart.OrbArt(SIZE)


def pixels(data: bytes, side: int) -> np.ndarray:
    """BGRA bytes as RGBA floats, 0-1."""
    return np.frombuffer(data, np.uint8).reshape(side, side, 4)[..., [2, 1, 0, 3]] / 255


@pytest.mark.parametrize("state", orbart.STATES)
def test_every_state_is_drawn_as_a_layered_window_takes_it(art, state):
    data = art.frame(state, 1.0, 0.05, 0.5 if state == "listening" else None)
    assert len(data) == art.side * art.side * 4 and art.side == int(np.ceil(SIZE * orbart.SCALE))
    image = pixels(data, art.side)
    assert (image[..., :3] <= image[..., 3:4] + 1 / 255).all()  # premultiplied: never above alpha
    for corner in (image[0, 0], image[0, -1], image[-1, 0], image[-1, -1]):
        assert corner[3] == 0  # clear round the orb: only its own pixels take a click
    centre = image[art.side // 2, art.side // 2]
    assert centre[3] > 0.99  # the glass itself is solid


def test_a_still_state_is_drawn_once_and_kept(art):
    first = art.frame("ready", 1.0, 0.05)
    assert art.frame("ready", 9.0, 0.05) is first  # the same picture: no work while still
    assert orbart.still("ready") and orbart.still("failed") and not orbart.still("working")


def test_a_moving_state_moves(art):
    one = pixels(art.frame("working", 1.0, 0.1), art.side)
    two = pixels(art.frame("working", 1.4, 0.4), art.side)
    assert np.abs(one - two).max() > 0.1  # the galaxy turns, the ring flows, the dots hop


def test_the_dots_follow_the_voice(art):
    quiet = orbart.OrbArt(SIZE)
    loud = orbart.OrbArt(SIZE)
    for k in range(12):  # the levels ease in, as on the page
        a = pixels(quiet.frame("listening", k / 15, 1 / 15, 0.0), quiet.side)
        b = pixels(loud.frame("listening", k / 15, 1 / 15, 1.0), loud.side)
    x0, y0 = (round(v) for v in quiet.lens)
    window = (slice(y0 - 9, y0 + 10), slice(x0 - 12, x0 + 13))
    lit_quiet = (a[window][..., :3].mean(axis=-1) > 0.8).sum()
    lit_loud = (b[window][..., :3].mean(axis=-1) > 0.8).sum()
    assert lit_loud > lit_quiet * 1.5  # taller dots: more of the window is lit


def test_each_state_glows_in_its_own_colour(art):
    """The glow round the glass carries the state, as on the page: teal listening, blue working,
    gold speaking, red for a question."""

    def glow(state: str) -> np.ndarray:
        image = pixels(art.frame(state, 2.0, 0.05, 0.3 if state == "listening" else None), art.side)
        ring = (np.hypot(*np.mgrid[0 : art.side, 0 : art.side] - art.c) > art.R * 1.05) & (
            image[..., 3] > 0.02)  # fmt: skip
        return image[ring][:, :3].sum(axis=0) / image[ring][:, 3].sum()

    teal, blue, gold, red = (glow(s) for s in ("listening", "working", "speaking", "question"))
    assert teal[1] > teal[0] and teal[2] > teal[0]  # green and blue over red
    assert gold[0] > gold[2] and red[0] > red[1] and red[0] > red[2]
    assert blue[2] > blue[0]


def test_it_reads_no_file_and_opens_nothing():
    tree = ast.parse(Path(orbart.__file__).read_text(encoding="utf-8"))
    imported = {(node.module if isinstance(node, ast.ImportFrom) else alias.name).split(".")[0]
                for node in ast.walk(tree) if isinstance(node, ast.Import | ast.ImportFrom)
                for alias in node.names}  # fmt: skip
    assert imported <= {"math", "typing", "numpy", "PIL"}
