"""The README's picture of the tour, drawn from the tour's own words (cli/demopicture.py)."""

from pathlib import Path

from PIL import Image

from vesper.cli import demopicture


def transcript(stops: int = 8, lines: int = 30) -> str:
    """A tour's shape: an opening, numbered stops, a closing line."""
    parts = ["vesper demo: seven stops, offline, with no key.", "  C:\\Users\\you\\AppData"]
    for n in range(1, stops + 1):
        parts += ["", f"--- Stop {n}: A stop", "Why it is here.", "", f'> vesper "request {n}"']
        parts += [f"  line {k} of stop {n} " + "x" * (k % 140) for k in range(lines)]
        parts.append(f"[ok] stop {n}: checked")
    parts += ["", f"{stops} of {stops} stops checked."]
    return "\n".join(parts)


def test_the_home_folder_never_reaches_the_picture():
    home = Path("C:/Users/Someone")
    said = demopicture.public(
        r"in C:\Users\Someone\AppData\Local\vesper\demo and c:\users\someone\x and "
        "C:/Users/Someone/y", home)  # fmt: skip
    assert "someone" not in said.lower()
    assert said.count(r"C:\Users\you") == 3


def test_every_page_fits_the_window_and_each_stop_starts_its_own():
    pages = demopicture.pages(transcript())
    for page in pages:
        assert len(page) <= demopicture.ROWS
        assert all(len(line) <= demopicture.COLS for line in page)
    starts = [i for i, page in enumerate(pages) if page and page[0].startswith("--- Stop")]
    assert len(starts) == 8


def test_no_line_is_lost_or_reordered():
    text = transcript()
    drawn = "".join(line for page in demopicture.pages(text) for line in page)
    assert "".join(drawn.split()) == "".join(text.split())  # a long path may wrap mid-word


def test_the_picture_is_a_looping_gif_small_enough_for_the_repository(tmp_path):
    out = tmp_path / "tour.gif"
    size = demopicture.render(transcript(), out)
    assert size == out.stat().st_size < 500_000  # the pre-commit hook's limit
    with Image.open(out) as picture:
        assert picture.format == "GIF"
        assert picture.n_frames > 8
        assert picture.info.get("loop") == 0


def test_the_same_words_draw_the_same_picture(tmp_path):
    text = transcript(stops=3, lines=12)
    demopicture.render(text, tmp_path / "a.gif")
    demopicture.render(text, tmp_path / "b.gif")
    assert (tmp_path / "a.gif").read_bytes() == (tmp_path / "b.gif").read_bytes()
