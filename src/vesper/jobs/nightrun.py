"""The night shift's child process: ``python -m vesper.jobs.nightrun TASK``.

Runs one listed task (checked again here: only a name from ``nightshift.TASKS``, never a module
path from the command line) and writes its counts as one JSON line on stdout.
"""

import importlib
import json
import sys


def main(argv: list[str]) -> int:
    from vesper.jobs import nightshift

    if len(argv) != 1:
        return 2
    task = next((t for t in nightshift.TASKS if t.name == argv[0]), None)
    if task is None:
        return 2
    nightshift.check(task)
    module, _, function = task.target.partition(":")
    result = getattr(importlib.import_module(module), function)()
    sys.stdout.write(json.dumps(result, default=str) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
