"""PostToolUse hook for Edit, Write and MultiEdit (.claude/stack.yaml, ruff-after-edit): a Python
file just written is checked by the project's ruff with the project's rules, and anything found
goes straight back to Claude (exit 2), before pre-commit would stop the commit. It only reports:
it never rewrites the file, so the next edit's text still matches. Vendored skills are skipped
(ruff's own exclusions, forced). Standard library only, run with -I -S.
"""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RUFF = ROOT / ".venv" / "Scripts" / "ruff.exe"
CONFIG = ROOT / "pyproject.toml"


def findings(path: Path) -> str:
    """What ruff says about one file (empty when clean)."""
    base = [str(RUFF)]
    lint = [
        *base,
        "check",
        "--force-exclude",
        "--config",
        str(CONFIG),
        "--output-format",
        "concise",
        str(path),
    ]
    form = [*base, "format", "--check", "--force-exclude", "--config", str(CONFIG), str(path)]
    said = []
    checked = subprocess.run(lint, capture_output=True, text=True, cwd=ROOT, timeout=20)
    if checked.returncode != 0:
        said.append(checked.stdout.strip() or checked.stderr.strip())
    formatted = subprocess.run(form, capture_output=True, text=True, cwd=ROOT, timeout=20)
    if formatted.returncode != 0:
        said.append(f"ruff format would reformat {path.name} (run .venv/Scripts/ruff.exe format)")
    return "\n".join(s for s in said if s)


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    name = str((event.get("tool_input") or {}).get("file_path", ""))
    if not name.endswith(".py") or not RUFF.exists():
        return 0
    path = Path(name)
    if not path.is_file():
        return 0
    said = findings(path)
    if said:
        sys.stderr.write(f"ruff-after-edit: {path.name}\n{said}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
