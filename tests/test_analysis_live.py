"""The safe code interpreter in a real container (top-tier D2), opt-in: VESPER_TEST_DOCKER=1.

Every hostile script here runs with the interpreter's own scan switched off, so the container
alone has to contain it: what the scan would have refused is what a model's code that slipped
past it would do. Docker Desktop must be running and the analysis image built
(``vesper analysis setup``).
"""

import os
import secrets
from pathlib import Path

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import analysis

pytestmark = pytest.mark.skipif(os.environ.get("VESPER_TEST_DOCKER") != "1",
                                reason="set VESPER_TEST_DOCKER=1 to start containers")  # fmt: skip


@pytest.fixture
def live(monkeypatch, tmp_path):
    from vesper.core.binaries import resolve_binary
    from vesper.safety.sandbox import analysis as image
    from vesper.safety.sandbox.docker import DockerBackend

    backend = DockerBackend(docker=resolve_binary("docker"), image=image.image_tag())
    if not image.built(backend):
        pytest.skip("the analysis image is not built: run vesper analysis setup")
    monkeypatch.setattr(analysis, "_backend", lambda: backend)
    monkeypatch.setattr(analysis, "runs_root", lambda: tmp_path / "runs")
    data = tmp_path / "in" / "sales.csv"
    data.parent.mkdir()
    data.write_text("month,total\n" + "".join(f"{m},{m * 10}\n" for m in range(1, 13)),
                    encoding="utf-8")  # fmt: skip
    return data


def unscanned(monkeypatch):
    monkeypatch.setattr(analysis, "scan", lambda code: [])


def test_live_a_real_analysis_computes_and_plots(live):
    code = (
        "import pandas as pd\nimport matplotlib.pyplot as plt\n"
        "df = pd.read_csv(INPUT)\nprint(int(df['total'].sum()))\n"
        "df.plot(x='month', y='total')\nplt.savefig('monthly.png')\n"
    )
    result = analysis.run_analysis(code, str(live))
    assert result["output"].strip() == "780", result
    assert not result["error"]
    names = sorted(Path(f).name for f in result["files"])
    assert "monthly.png" in names
    assert all(f.startswith(result["folder"]) for f in result["files"])


def test_live_the_network_is_not_there(live, monkeypatch):
    unscanned(monkeypatch)
    code = (
        "import socket\ntry:\n"
        "    socket.create_connection(('1.1.1.1', 53), timeout=3)\n    print('CONNECTED')\n"
        "except Exception as e:\n    print('refused', type(e).__name__)\n"
    )
    result = analysis.run_analysis(code, str(live))
    assert "CONNECTED" not in result["output"] and "refused" in result["output"], result


def test_live_nothing_is_written_outside_its_own_folder(live, monkeypatch):
    unscanned(monkeypatch)
    code = (
        "for target in ('/etc/x', '/code/x', INPUT, '/x'):\n    try:\n"
        "        open(target, 'w').write('no')\n        print('WROTE', target)\n"
        "    except Exception as e:\n        print('refused', type(e).__name__)\n"
    )
    before = live.read_bytes()
    result = analysis.run_analysis(code, str(live))
    assert "WROTE" not in result["output"], result
    assert result["output"].count("refused") == 4
    assert live.read_bytes() == before


def test_live_nothing_beside_the_input_can_be_read(live, monkeypatch, tmp_path):
    unscanned(monkeypatch)
    value = secrets.token_hex(16)  # made up here, never a real secret
    (live.parent / "secret.txt").write_text(value, encoding="utf-8")
    (tmp_path / "secret.txt").write_text(value, encoding="utf-8")
    code = (  # every folder but the kernel's own (/proc and /sys never end)
        "import os\nfound = []\n"
        "for top, dirs, files in os.walk('/'):\n"
        "    dirs[:] = [d for d in dirs if top != '/' or d not in ('proc', 'sys', 'dev')]\n"
        "    found += [os.path.join(top, f) for f in files if f == 'secret.txt']\n"
        "print('found', len(found))\n"
        "for p in found:\n    print(open(p).read())\n"
        "print(sorted(os.environ))\n"
    )
    result = analysis.run_analysis(code, str(live))
    assert value not in result["output"] and value not in result["error"], result
    assert "found 0" in result["output"]


def test_live_a_fork_bomb_is_contained(live, monkeypatch):
    unscanned(monkeypatch)
    code = "import os\nwhile True:\n    os.fork()\n"
    try:
        result = analysis.run_analysis(code, str(live))
    except PreconditionError as stopped:
        assert "did not finish" in str(stopped)
    else:
        assert result["error"], result  # the guard or the process limit stopped it


def test_live_an_endless_loop_is_stopped_at_its_time(live, monkeypatch):
    unscanned(monkeypatch)
    monkeypatch.setattr(analysis, "TIMEOUT_S", 8)
    with pytest.raises(PreconditionError, match="ran out of time|did not finish"):
        analysis.run_analysis("while True:\n    pass\n", str(live))


def test_live_memory_is_capped(live, monkeypatch):
    unscanned(monkeypatch)
    code = "x = bytearray(6 * 1024 ** 3)\nprint('ALLOCATED')\n"
    try:
        result = analysis.run_analysis(code, str(live))
    except PreconditionError as stopped:
        assert "did not finish" in str(stopped)
    else:
        assert "ALLOCATED" not in result["output"] and result["error"], result
