"""Reading text from an image, as a fallback only (Phase 5, Revision 5): off until admitted.

Where it is used: the screen route (``core/screen.py``) when UI Automation finds **no named
control** in the window in front: the window's image is read for its words, and those words go
to the screen planner labelled as read from the image, **never as controls**: a plan made from
them may only reply, never press or type (``screen.parse`` refuses steps). OCR helps vesper read
a label it could not otherwise see; acting stays tier 3 (named controls) only, and coordinates
never leave the engine (it returns lines of text, nothing else).

**Off by default, and the owner's to turn on** (``vesper ocr enable windows``): an OCR engine is
a model reading the owner's screen, and admitting a local model into real use is their decision
(plan section 28). The choice of engine is recorded with the date it was enabled.

Engines: ``windows`` (Windows' own ``Windows.Media.Ocr``: built in, offline, nothing downloaded;
315-502 ms an image end to end, ``capabilities/actions/ocr.py``). Granite-Docling-258M, the
plan's candidate, was measured on the same images and not built: 13-15 s to its first token on
this CPU, a whole read over 30 minutes (Phase 5 handover 4.14).
"""

import json
import time
from pathlib import Path
from typing import Any

from vesper.core import paths

ENGINES = ("windows",)
MAX_LINES = 120  # a window's worth of text, not a document


def settings_path() -> Path:
    return paths.data_dir() / "ocr" / "settings.json"


def status() -> dict[str, Any]:
    """The enabled engine and when it was enabled; {} while OCR is off (the default)."""
    path = settings_path()
    if not path.is_file():
        return {}
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(settings, dict) or settings.get("engine") not in ENGINES:
        return {}  # an engine this version does not know is off, never guessed
    return settings


def enabled() -> str | None:
    """The engine the owner enabled, or None (the default: OCR is off)."""
    return status().get("engine")


def enable(engine: str) -> None:
    if engine not in ENGINES:
        raise ValueError(f"engine is one of {', '.join(ENGINES)}")
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"engine": engine, "enabled_at": time.time()}), encoding="utf-8")


def disable() -> bool:
    path = settings_path()
    if not path.is_file():
        return False
    path.unlink()  # noqa: TID251 - vesper's own one-line setting, not the person's data
    return True


def read_image(png: bytes, engine: str | None = None) -> list[str]:
    """The lines of text in a PNG image, by the enabled engine; [] when OCR is off."""
    engine = engine or enabled()
    if engine is None:
        return []
    if engine == "windows":
        from vesper.capabilities.actions import ocr as windows_ocr

        return windows_ocr.read_lines(png)[:MAX_LINES]
    return []


def read_window(desk: Any, window: Any) -> list[str]:
    """The text in a window's image (the screen fallback); [] when OCR is off or it fails."""
    if enabled() is None:
        return []
    capture = getattr(desk, "capture", None)
    if capture is None:
        return []
    try:
        return read_image(capture(window))
    except Exception:  # noqa: BLE001 - a fallback that fails leaves the screen unread, as before
        return []
