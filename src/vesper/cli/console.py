"""Terminal output rules shared by every command.

Two separate problems, both of which showed up as "?" in real output:

- **A pipe or file** on Windows falls back to a legacy code page, which turns Telugu,
  Hindi or emoji in a *result* into "?". UTF-8 fixes that, and it is what a file is
  expected to contain anyway.
- **A console** on a legacy code page cannot print an em dash or an ellipsis at all.
  Content gets ``errors="replace"`` because losing a character beats crashing a run
  that already did its work — but vesper's *own* wording must never need replacing, so
  the text this package prints stays ASCII.
"""

import sys


def tolerant_stdout() -> None:
    """Never fail a finished run because of a character the terminal cannot show."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        if stream.isatty():
            reconfigure(errors="replace")
        else:
            reconfigure(encoding="utf-8", errors="replace")
