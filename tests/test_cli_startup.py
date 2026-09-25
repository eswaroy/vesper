"""Building the command-line parser must stay cheap.

Every `vesper` command builds the parser first, so anything imported while it is built is
paid by every command: `vesper --version` once cost about 1.1 s because the `eval` and
`capabilities` modules imported the registry, the golden-set machinery, numpy and the
SQLite extensions at the top. p95 latency decides whether vesper is used at all
(guardrails, section 4), so the cost of importing is guarded like any other budget.
"""

import subprocess
import sys

# Modules a command imports when it runs, and that building the parser must not.
HEAVY = (
    "numpy",
    "onnxruntime",
    "sqlite_vec",
    "sqlcipher3",
    "pymupdf",
    "trafilatura",
    "openpyxl",
    "docx",
    "vesper.eval",
    "vesper.capabilities.registry",
    "vesper.safety.side_effects",
    "vesper.memory.traces",
)

PROBE = """
import sys
from vesper.cli.main import build_parser
build_parser()
loaded = [name for name in {heavy!r} if name in sys.modules]
print(",".join(loaded))
"""


def test_building_the_parser_imports_nothing_heavy():
    done = subprocess.run(
        [sys.executable, "-c", PROBE.format(heavy=HEAVY)], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    loaded = [name for name in done.stdout.strip().split(",") if name]
    assert loaded == [], f"the parser now imports {loaded}; import them inside the command"


def test_the_version_command_still_works_without_them():
    from vesper import __version__
    from vesper.cli.main import main

    done = subprocess.run(
        [sys.executable, "-c", "from vesper.cli.main import main; main(['--version'])"],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0 and __version__ in done.stdout
    assert callable(main)
