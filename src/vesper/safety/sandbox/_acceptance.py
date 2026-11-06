"""Trusted pytest adapter, copied into the pinned offline container (never run on the host)."""

import os
import sys
from pathlib import Path


def run(tests):
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    os.environ.pop("PYTEST_ADDOPTS", None)
    import pytest

    root = Path(__file__).parent
    project = root / "project"
    output = Path.cwd()
    sys.path[:0] = [str(project), str(project / "src")]
    os.chdir(project)

    class Counts:
        passed = failed = skipped = collected = 0

        def pytest_collection_finish(self, session):
            self.collected = len(session.items)

        def pytest_runtest_logreport(self, report):
            if report.failed:
                self.failed += 1
            elif report.skipped:
                self.skipped += 1
            elif report.when == "call" and report.passed:
                self.passed += 1

    counts = Counts()
    status = pytest.main(
        [
            "-q",
            "-c",
            str(root / "pytest.ini"),
            "--noconftest",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(output / "pytest"),
            *[str(root / "acceptance" / name) for name in tests],
        ],
        plugins=[counts],
    )
    return {
        "exit_code": int(status),
        "passed": counts.passed,
        "failed": counts.failed,
        "skipped": counts.skipped,
        "collected": counts.collected,
    }
