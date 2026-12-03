"""What runs inside the Docker sandbox when code a model wrote analyses the owner's file (D2).

Never imported by vesper itself: copied into the container's code folder as
``vesper_analysis_run.py`` and called by the sandbox's own child, with the guard on
(``_child.install_guard``: no network, no programs, writes only in the run's own folder) inside a
container with no network, a read-only root, the owner's file mounted read-only and one writable
output folder (the working folder). Standard library only; the code it runs may use the analysis
image's pandas, numpy and matplotlib.

The code sees one name, ``INPUT``: the path of the file inside the container. What comes back is
what it printed (cut at ``MAX_OUTPUT``), the error if it raised, and the files it left in the
working folder. Any figure it drew and did not save is saved as ``figure_N.png``.
"""

import contextlib
import io
import sys
from pathlib import Path

MAX_OUTPUT = 50_000


def _save_open_figures() -> None:
    plt = sys.modules.get("matplotlib.pyplot")
    if plt is None:
        return
    for number in plt.get_fignums():
        name = f"figure_{number}.png"
        if not Path(name).exists():
            plt.figure(number).savefig(name, dpi=110, bbox_inches="tight")


def run(code, data_path):
    captured = io.StringIO()
    namespace = {"__name__": "__analysis__", "INPUT": data_path}
    error = ""
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            exec(compile(code, "analysis.py", "exec"), namespace)  # noqa: S102 - a model's code, inside the container only
            _save_open_figures()
    except BaseException as raised:  # noqa: BLE001 - whatever the code raises is the finding
        error = f"{type(raised).__name__}: {str(raised)[:300]}"
    text = captured.getvalue()
    files = sorted(path.name for path in Path().iterdir() if path.is_file())
    return {"output": text[:MAX_OUTPUT], "truncated": len(text) > MAX_OUTPUT, "error": error,
            "files": files}  # fmt: skip
