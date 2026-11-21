"""The extension's icons, drawn from vesper's own orb (``cli/orbart.py``; 2026-11-21).

``on-<size>.png``: the orb as the page shows it ready (vesper connected). ``off-<size>.png``: the
same, grey and dimmed (not connected): the browser shows which at a glance. Run
``python -m vesper.api.extension_icons`` to draw them again into ``browser_extension/icons``.
"""

from pathlib import Path

SIZES = (16, 32, 48, 128)
FOLDER = Path(__file__).with_name("browser_extension") / "icons"


def picture(on: bool, size: int) -> "object":
    import numpy as np
    from PIL import Image

    from vesper.cli.orbart import OrbArt

    art = OrbArt(96)
    raw = np.frombuffer(art.frame("ready", 0.0, 0.0), dtype=np.uint8).reshape(art.side, art.side, 4)
    alpha = raw[..., 3:4].astype(np.float32)
    colour = np.where(alpha > 0, raw[..., :3].astype(np.float32) * 255.0 / np.maximum(alpha, 1), 0)
    rgb = colour[..., ::-1]  # BGRA -> RGB, straight alpha
    if not on:
        grey = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
        rgb = np.repeat(grey[..., None], 3, axis=2) * 0.85
        alpha = alpha * 0.7
    rgba = np.concatenate([np.clip(rgb, 0, 255), alpha], axis=2).astype(np.uint8)
    image = Image.fromarray(rgba, "RGBA")
    box = image.getbbox() or (0, 0, art.side, art.side)
    image = image.crop(box)
    side = max(image.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(image, ((side - image.size[0]) // 2, (side - image.size[1]) // 2))
    return square.resize((size, size), Image.Resampling.LANCZOS)


def write(folder: Path = FOLDER) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for on in (True, False):
        for size in SIZES:
            path = folder / f"{'on' if on else 'off'}-{size}.png"
            picture(on, size).save(path, optimize=True)
            written.append(path)
    return written


if __name__ == "__main__":
    for made in write():
        print(made.name)  # noqa: T201 - a maintainer's script, run by hand
