"""What runs inside the container when a generated tool is validated (2026-10-18, the capability
factory; documents/engineer-features.md section 10). Never imported by vesper itself.

Copied into the container's code folder as ``vesper_factory_runner.py`` and called through the
sandbox's own child (``safety/sandbox/_child.py``), so it is the container's entrypoint, not the
generated code. Standard library only: it runs on the image's Python with the test packages
baked into it (``/opt/vesper/deps``).

It runs, each in its own process under the guard (``_child.install_guard``: the tool may write
only in its work folder, never reach a network or start a program), with a time limit:

1. the generated tests against the tool, read back from pytest's own JUnit report;
2. the same tests against each mutant, stopping at the first failure (caught) or passing
   (survived), two at a time;
3. the logged requests' parameters against the tool itself: ``run(**params)``, whether it
   answered or raised, and whether each file it says it wrote is there. The answers go back
   to vesper only to be checked against the tool's own output schema, never kept.

Every file it or the tool writes is in the container's own ``/tmp`` (memory): nothing of a
logged request's output reaches the owner's disk.
"""

import json
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DEPS = "/opt/vesper/deps"
CHILD = "/opt/vesper"
PARALLEL = 2
TMP = Path("/tmp")  # noqa: S108 - the container's own /tmp: in memory, private to this run

_PYTEST = """import sys
sys.path.insert(0, {deps!r})
sys.path.insert(0, {child!r})
import pytest
import _child
work = sys.argv[1]
_child.install_guard([work])
options = ["-q", "-p", "no:cacheprovider", "-o", "addopts=", "--basetemp", work + "/basetemp",
           "--junitxml", work + "/report.xml"]
if sys.argv[3] == "first":
    options.append("-x")
sys.exit(pytest.main([*options, sys.argv[2]]))
"""

_CASE = """import json
import sys
sys.path.insert(0, {child!r})
import _child
work, proposal, params, answer = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
_child.install_guard([work])
sys.path.insert(0, proposal)
result = {{"ok": False, "error_type": "ImportError", "error_message": "the tool did not import"}}
try:
    import tool
    value = tool.run(**json.loads(params))
    json.dumps(value)
    result = {{"ok": True, "value": value}}
except Exception as error:
    result = {{"ok": False, "error_type": type(error).__name__,
              "error_message": str(error)[:300]}}
with open(answer, "w", encoding="utf-8") as handle:
    json.dump(result, handle)
"""


def validate(proposal: str, mutants: list[str], cases: list[dict], test_timeout_s: float = 90,
             mutant_timeout_s: float = 20, case_timeout_s: float = 20, *, child: str = CHILD,
             deps: str = DEPS, tmp: str = "", commands: tuple = ()) -> dict:  # fmt: skip
    """The whole validation, in one container: the tests, the mutants, the logged requests.
    ``child``, ``deps`` and ``tmp`` are the container's own places; a test passes this
    machine's (vesper's sandbox folder, its .venv, a scratch folder) to run the same code."""
    base = Path(tmp) if tmp else TMP
    scripts = base / "vesper-runner"
    scripts.mkdir(parents=True, exist_ok=True)
    pytest_boot = scripts / "pytest_boot.py"
    pytest_boot.write_text(_PYTEST.format(deps=deps, child=child), encoding="utf-8")
    case_boot = scripts / "case_boot.py"
    case_boot.write_text(_CASE.format(child=child), encoding="utf-8")

    if commands:  # P11: what a build's documents say to run, on what is delivered
        return {"commands": [_command(c, proposal, deps, base, test_timeout_s) for c in commands]}
    tests = _pytest(pytest_boot, proposal, "tests", test_timeout_s, first=False, base=base)
    report: dict = {"tests": tests, "mutants": [], "cases": []}
    if tests["exit"] == 0 and tests["passed"] > 0:
        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            runs = pool.map(lambda item: _mutant(pytest_boot, item, mutant_timeout_s, base),
                            mutants)  # fmt: skip
            report["mutants"] = list(runs)
    for case in cases:
        report["cases"].append(_case(case_boot, proposal, case, case_timeout_s, base))
    return report


def _pytest(boot: Path, folder: str, name: str, timeout_s: float, *, first: bool,
            base: Path) -> dict:  # fmt: skip
    work = base / "work" / name
    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        process = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(boot), str(work), folder,
             "first" if first else "all"],
            cwd=work, capture_output=True, text=True, timeout=timeout_s, check=False,
            env=_private_temp(work),
        )  # fmt: skip
        exit_code, output = process.returncode, (process.stdout + process.stderr)[-2000:]
    except subprocess.TimeoutExpired:
        exit_code, output = -1, f"stopped after {timeout_s:g} s"
    found = _junit(work / "report.xml")
    found.update(exit=exit_code, seconds=round(time.monotonic() - started, 2))
    if found["total"] == 0:
        found["output"] = output  # nothing collected: what pytest said is the only clue
    return found


def _command(command: str, proposal: str, deps: str, base: Path, timeout_s: float) -> dict:
    """One documented command, in a writable copy. Only ``python``: never a shell."""
    import os
    import shlex
    import shutil

    words = shlex.split(command)
    if not words or words[0] != "python":
        return {"command": command, "exit": 126}
    work = base / "commands" / f"c{abs(hash(command)) % 1_000_000}"
    shutil.copytree(proposal, work, dirs_exist_ok=True)
    environment = {**_private_temp(work), "PYTHONPATH": os.pathsep.join([deps, str(work)])}
    try:
        done = subprocess.run(
            [sys.executable, *words[1:]], cwd=work, capture_output=True, text=True,
            timeout=timeout_s, check=False, env=environment,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return {"command": command, "exit": 124}
    return {"command": command, "exit": done.returncode}


def _private_temp(work: Path) -> dict:
    """This environment with a temporary folder inside ``work``: the guard lets a tool write in
    the temporary folder, so it is its own, never one other runs share."""
    import os

    private = work / ".tmp"
    private.mkdir(parents=True, exist_ok=True)
    return {**os.environ, "TMPDIR": str(private), "TEMP": str(private), "TMP": str(private)}


def _junit(path: Path) -> dict:
    counts = {
        "total": 0,
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "failures": [],
        "names": [],
    }
    try:
        # pytest's own report, read inside the container: a hostile one meets its limits only
        root = ElementTree.parse(path).getroot()  # noqa: S314 - see the line above
    except (OSError, ElementTree.ParseError):
        return counts
    for suite in root.iter("testsuite"):
        counts["total"] += int(suite.get("tests", 0))
        counts["failed"] += int(suite.get("failures", 0))
        counts["errors"] += int(suite.get("errors", 0))
        counts["skipped"] += int(suite.get("skipped", 0))
    for case in root.iter("testcase"):
        problems = list(case.findall("failure")) + list(case.findall("error"))
        if not problems and case.find("skipped") is None:  # P10: which ones, not just how many
            counts["names"].append(case.get("name", "?"))
        for problem in problems:
            counts["failures"].append({
                "test": case.get("name", "?"),
                "message": (problem.get("message") or problem.text or "")[:300],
            })  # fmt: skip
    counts["passed"] = counts["total"] - counts["failed"] - counts["errors"] - counts["skipped"]
    counts["failures"] = counts["failures"][:10]
    return counts


def _mutant(boot: Path, folder: str, timeout_s: float, base: Path) -> dict:
    found = _pytest(boot, folder, Path(folder).name, timeout_s, first=True, base=base)
    # Caught: a test failed, errored or the run timed out. Survived: every test still passed.
    return {"name": Path(folder).name, "killed": found["exit"] != 0, "exit": found["exit"],
            "seconds": found["seconds"]}  # fmt: skip


def _case(boot: Path, proposal: str, case: dict, timeout_s: float, base: Path) -> dict:
    work = base / "cases" / str(case["id"])
    work.mkdir(parents=True, exist_ok=True)
    answer = work / ".vesper-answer.json"  # in the tool's own folder: the guard allows only it
    started = time.monotonic()
    try:
        subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(boot), str(work), proposal,
             json.dumps(case["params"]), str(answer)],
            cwd=work, capture_output=True, text=True, timeout=timeout_s, check=False,
            env=_private_temp(work),
        )  # fmt: skip
        result = json.loads(answer.read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired:
        result = {"ok": False, "error_type": "Timeout", "error_message": f"over {timeout_s:g} s"}
    except (OSError, ValueError):
        result = {"ok": False, "error_type": "Crashed", "error_message": "no answer"}
    result["id"] = case["id"]
    result["seconds"] = round(time.monotonic() - started, 3)
    if result.get("ok"):
        value = result.get("value")
        files = {}
        for name in case.get("files", []):
            raw = value.get(name) if isinstance(value, dict) else None
            path = None
            if isinstance(raw, str) and raw:
                path = (Path(raw) if raw.startswith("/") else work / raw).resolve()
            inside = path is not None and path.is_relative_to(work.resolve())
            exists = inside and path.is_file()
            files[name] = {"exists": exists, "inside": inside,
                           "bytes": path.stat().st_size if exists else 0}  # fmt: skip
        result["files"] = files
    return result
