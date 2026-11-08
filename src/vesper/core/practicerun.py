"""What runs inside the Docker sandbox when the owner's practice code is checked (W16). Never
imported by vesper itself: copied into the container's code folder as ``vesper_practice_run.py``
and called by the sandbox's own child, with the guard on (``_child.install_guard``: no network, no
programs, writes only in the run's own folder). Standard library only.

The owner's code is run as a module of its own, then the asked function against each test, each
with a two-second alarm. What comes back is, per test, whether it passed, what it returned (as
JSON, else its repr) and any exception's type and message. Nothing else leaves the container.
"""

import copy
import json
import signal
import sys

CASE_S = 2


class _TooSlow(Exception):
    pass


def _alarm(signum, frame):  # noqa: ARG001 - the signal handler's own signature
    raise _TooSlow


def _plain(value):
    if isinstance(value, tuple | list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def _same(got, expected, unordered):
    got, expected = _plain(got), _plain(expected)
    if unordered and isinstance(got, list) and isinstance(expected, list):
        return sorted(json.dumps(g, sort_keys=True) for g in got) == sorted(
            json.dumps(e, sort_keys=True) for e in expected
        )
    if isinstance(got, bool) is not isinstance(expected, bool):
        return False
    return got == expected


def _shown(value):
    try:
        json.dumps(_plain(value))
        return _plain(value)
    except (TypeError, ValueError):
        return repr(value)[:300]


def check(code, function, cases, unordered=False):
    namespace = {"__name__": "answer"}
    sys.setrecursionlimit(3000)
    use_alarm = hasattr(signal, "SIGALRM")
    if use_alarm:
        signal.signal(signal.SIGALRM, _alarm)
    try:
        if use_alarm:
            signal.alarm(CASE_S)
        exec(compile(code, "answer.py", "exec"), namespace)  # noqa: S102 - the owner's answer, inside the container only
    except _TooSlow:
        return {"timeout": True}
    except BaseException as error:  # noqa: BLE001 - whatever the owner's file raises is the finding
        return {"load_error": f"{type(error).__name__}: {str(error)[:200]}"}
    finally:
        if use_alarm:
            signal.alarm(0)
    target = namespace.get(function)
    if not callable(target):
        return {"load_error": f"NameError: {function} is not defined"}
    out = []
    for case in cases:
        if out and out[-1]["error"].startswith("TimeoutError"):
            # one test out of time is enough to say so: the rest would each wait as long
            out.append({"ok": False, "got": None, "error": "not run: an earlier test ran out "
                                                           "of time"})  # fmt: skip
            continue
        try:
            if use_alarm:
                signal.alarm(CASE_S)
            got = target(*copy.deepcopy(case["args"]))
            out.append({"ok": _same(got, case["expected"], unordered), "got": _shown(got),
                        "error": ""})  # fmt: skip
        except _TooSlow:
            out.append({"ok": False, "got": None, "error": f"TimeoutError: over {CASE_S} s"})
        except BaseException as error:  # noqa: BLE001 - reported as the test's finding
            out.append({"ok": False, "got": None,
                        "error": f"{type(error).__name__}: {str(error)[:200]}"})  # fmt: skip
        finally:
            if use_alarm:
                signal.alarm(0)
    return {"cases": out}
