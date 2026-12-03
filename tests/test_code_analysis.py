"""The safe code interpreter (top-tier D2): code a model wrote runs only in the Docker sandbox.

No Docker is run here: the runner that goes into the container is called directly, and the
handler's sandbox is a stand-in. tests/test_sandbox_docker.py's opt-in live test runs the image.
"""

import json
from pathlib import Path

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import analysis, analysisrun


# ------------------------------------------------------------------ the runner, in the container
def test_the_runner_returns_what_the_code_printed_and_the_files_it_made(tmp_path, monkeypatch):
    data = tmp_path / "sales.csv"
    data.write_text("month,total\n1,10\n2,20\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    code = ("import csv\nrows = list(csv.DictReader(open(INPUT)))\n"
            "print(sum(int(r['total']) for r in rows))\n"
            "open('totals.txt', 'w').write('30')\n")  # fmt: skip
    found = analysisrun.run(code, str(data))
    assert found["output"].strip() == "30" and found["error"] == ""
    assert "totals.txt" in found["files"] and not found["truncated"]


def test_the_runner_reports_an_error_and_cuts_long_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    broke = analysisrun.run("raise ValueError('no column named total')", "x.csv")
    assert broke["error"].startswith("ValueError: no column named total")
    long = analysisrun.run("print('x' * 80000)", "x.csv")
    assert long["truncated"] and len(long["output"]) <= analysisrun.MAX_OUTPUT


# ------------------------------------------------------------------ the scan, before anything runs
@pytest.mark.parametrize("code", [
    "import pandas as pd\ndf = pd.read_csv(INPUT)\nprint(df.describe())",
    "import matplotlib.pyplot as plt\nimport numpy as np\nplt.plot(np.arange(3))\n"
    "plt.savefig('a.png')",
    "from collections import Counter\nimport statistics, math, json, csv, datetime, re",
])  # fmt: skip
def test_analysis_code_with_the_allowed_libraries_passes_the_scan(code):
    assert analysis.scan(code) == []


@pytest.mark.parametrize(("code", "said"), [
    ("import os\nos.system('rm -rf /')", "os"),
    ("import socket", "socket"),
    ("import subprocess", "subprocess"),
    ("from urllib import request", "urllib"),
    ("__import__('os')", "__import__"),
    ("exec('print(1)')", "exec"),
    ("eval('1+1')", "eval"),
    ("import requests", "requests"),
    ("def f(:\n  pass", "not Python"),
])  # fmt: skip
def test_anything_else_is_refused_before_it_runs(code, said):
    found = analysis.scan(code)
    assert found and any(said in problem for problem in found)


# ------------------------------------------------------------------ the handler
class StandInBackend:
    """Docker as the handler sees it: available or not, and the one run it is asked for."""

    def __init__(self, why_not=None, value=None):
        self.why_not, self.value, self.requests = why_not, value, []

    def unavailable_reason(self):
        return self.why_not


@pytest.fixture
def data(tmp_path):
    path = tmp_path / "sales.csv"
    path.write_text("month,total\n1,10\n", encoding="utf-8")
    return path


def test_the_code_runs_only_in_the_docker_sandbox_with_the_file_read_only(
    data, tmp_path, monkeypatch
):
    seen = {}

    def run(request, backends):
        from types import SimpleNamespace

        from vesper.safety.sandbox import CodeTrust

        seen["request"], seen["backends"] = request, backends
        assert request.trust is CodeTrust.UNTRUSTED and request.confine_writes
        assert [Path(p) for p in request.inputs] == [data]
        assert not request.limits.network
        assert request.preload == ("numpy", "pandas", "matplotlib", "matplotlib.pyplot")
        (Path(request.output_dir) / "chart.png").write_bytes(b"\x89PNG")
        value = {"output": "30\n", "truncated": False, "error": "", "files": ["chart.png"]}
        return SimpleNamespace(ok=True, value=value, error_type=None, error_message=None)

    backend = StandInBackend()
    monkeypatch.setattr(analysis, "_backend", lambda: backend)
    monkeypatch.setattr(analysis, "run_in_sandbox", run)
    monkeypatch.setattr(analysis, "runs_root", lambda: tmp_path / "runs")
    found = analysis.run_analysis("import csv\nprint(30)", str(data))
    assert seen["backends"] == [backend]
    assert found["output"] == "30\n" and found["error"] == ""
    assert [Path(f).name for f in found["files"]] == ["chart.png"]
    assert all(Path(f).is_file() and "runs" in Path(f).parts for f in found["files"])
    assert found["code_sha256"] and found["lines"] == 2
    assert "code a model wrote" in found["said"]


def test_without_docker_nothing_runs_and_it_is_said(data, monkeypatch):
    not_running = StandInBackend("Docker Desktop is not running: start it")
    monkeypatch.setattr(analysis, "_backend", lambda: not_running)
    monkeypatch.setattr(analysis, "run_in_sandbox", lambda *a: pytest.fail("ran without Docker"))
    with pytest.raises(PreconditionError, match="Docker Desktop is not running"):
        analysis.run_analysis("print(1)", str(data))


def test_a_missing_image_names_the_analysis_setup(data, monkeypatch):
    monkeypatch.setattr(analysis, "_backend",
                        lambda: StandInBackend("the sandbox image is not built yet: run vesper "
                                               "factory setup"))  # fmt: skip
    with pytest.raises(PreconditionError, match="vesper analysis setup"):
        analysis.run_analysis("print(1)", str(data))


def test_a_parquet_file_is_said_to_be_unread_and_nothing_runs(tmp_path, monkeypatch):
    table = tmp_path / "sales.parquet"
    table.write_bytes(b"PAR1")
    monkeypatch.setattr(analysis, "_backend", lambda: StandInBackend())
    monkeypatch.setattr(analysis, "run_in_sandbox", lambda *a: pytest.fail("ran on Parquet"))
    with pytest.raises(PreconditionError, match="Parquet"):
        analysis.run_analysis("print(1)", str(table))


def test_code_the_scan_refuses_never_reaches_docker(data, monkeypatch):
    monkeypatch.setattr(analysis, "_backend", lambda: StandInBackend())
    monkeypatch.setattr(analysis, "run_in_sandbox", lambda *a: pytest.fail("refused code ran"))
    with pytest.raises(PreconditionError, match="socket"):
        analysis.run_analysis("import socket", str(data))


def test_the_gate_shows_the_code_and_what_it_may_read(data):
    shown = analysis.shows({"code": "import pandas as pd\nprint(1)", "path": str(data)})
    assert any("sales.csv" in line for line in shown["runs"])
    assert any("no network" in line for line in shown["runs"])
    assert shown["code"] == "import pandas as pd\nprint(1)"
    json.dumps(shown)


def _gate(data, code="import pandas as pd\nprint(1)"):
    from vesper.capabilities.loader import resolve_entrypoint
    from vesper.capabilities.registry import Registry
    from vesper.safety import confirm, side_effects

    spec = Registry.load().get("code.run_analysis")
    params = {"code": code, "path": str(data)}
    shown = resolve_entrypoint(spec).shows(params)
    assessment = side_effects.assess("", spec.side_effects)
    return confirm.decide(spec, assessment, params, runs=shown["runs"], code=shown["code"])


def test_the_mid_chain_question_shows_the_code_on_the_terminal_and_the_page(data):
    import io

    from vesper.api.present import approval, gate_view
    from vesper.cli.request import print_gate

    gate = _gate(data)
    assert gate.required and not gate.always  # CONFIRM: a question
    out = io.StringIO()
    print_gate(gate, file=out, limit=3)
    printed = out.getvalue()
    assert "import pandas as pd" in printed and "print(1)" in printed and "no network" in printed
    view = gate_view(gate)
    assert ["code", "import pandas as pd\nprint(1)"] in view["rows"]
    assert any(label == "runs" and "no network" in text for label, text in view["rows"])
    assert approval(gate)[0] == "Run this code in the sealed sandbox?"


def test_a_long_script_is_shown_whole_never_cut_by_the_limit(data):
    import io

    from vesper.cli.request import print_gate

    code = "\n".join(f"print({n})" for n in range(40)) + "\nprint(INPUT)"
    out = io.StringIO()
    print_gate(_gate(data, code), file=out, limit=3)
    assert "print(39)" in out.getvalue() and "print(INPUT)" in out.getvalue()


# ------------------------------------------------------------------ the model that writes it
COLUMNS = [
    "month: number, 12 of 12 filled, 12 distinct",
    "total: number, 12 of 12 filled, 9 distinct",
]


def test_the_model_sees_the_words_and_the_columns_never_a_value():
    from vesper.capabilities.models.analysis import write_analysis

    messages = write_analysis.messages({"asked": "plot monthly totals of sales.csv",
                                        "columns": COLUMNS, "format": "csv"})  # fmt: skip
    said = "\n".join(m["content"] for m in messages)
    assert "month: number" in said and "plot monthly totals" in said
    assert "INPUT" in said and "savefig" in said
    assert messages[0]["role"] == "system"


def test_the_answers_code_is_read_from_its_block():
    from vesper.capabilities.models.analysis import write_analysis

    found = write_analysis.parse("Here:\n```python\nimport pandas as pd\nprint(1)\n```\n", {})
    assert found["code"] == "import pandas as pd\nprint(1)"
    with pytest.raises(ValueError):
        write_analysis.parse("no code at all", {})


def test_the_check_sends_unsafe_or_unused_code_back_for_a_repair():
    from vesper.verify.checks.analysis import analysis_code_is_safe

    good = analysis_code_is_safe({"code": "import pandas as pd\ndf = pd.read_csv(INPUT)"}, {}, None)
    assert good.passed
    bad = analysis_code_is_safe({"code": "import socket\nprint(INPUT)"}, {}, None)
    assert not bad.passed and bad.repairable and "socket" in bad.reason
    unread = analysis_code_is_safe({"code": "print(42)"}, {}, None)
    assert not unread.passed and "INPUT" in unread.reason


# ------------------------------------------------------------------ the acceptance's two rules
def test_no_path_runs_the_code_on_this_machine():
    """The handler's one backend is the container; the sandbox itself refuses untrusted code
    any backend that is not one (it never falls back to this machine)."""
    from vesper.safety.sandbox import CodeTrust, Isolation, SandboxRequest, run_in_sandbox
    from vesper.safety.sandbox.docker import DockerBackend
    from vesper.safety.sandbox.passthrough import PassThroughBackend

    assert isinstance(analysis._backend(), DockerBackend)
    assert analysis._backend().isolation is Isolation.CONTAINER
    request = SandboxRequest(entrypoint="vesper_analysis_run:run", params={},
                             trust=CodeTrust.UNTRUSTED)  # fmt: skip
    with pytest.raises(Exception, match="(?i)untrusted|refus|container"):
        run_in_sandbox(request, [PassThroughBackend()])


CELLS = ("Zanzibar-7731", "Quokka-5150", "98765.4321", "31337.0042", "2031-07-19")


def test_no_cell_value_is_in_the_model_request_on_the_real_composite(tmp_path, monkeypatch,
                                                                     db_path):  # fmt: skip
    """data.analyze end to end: data.inspect reads the file, model.write_analysis is asked
    through the real model runtime (a recorded provider), code.run_analysis runs (the container
    stood in). Every byte sent to the model is searched for every cell of the file."""
    import json as _json
    from types import SimpleNamespace

    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.cascade import TraceBreaker
    from vesper.core.composite import CompositeRunner, CompositeStatus
    from vesper.core.executor import Executor
    from vesper.core.governor import Governor
    from vesper.core.model_registry import ladder
    from vesper.core.model_runtime import ModelRuntime
    from vesper.memory.traces import TraceStore
    from vesper.safety.sensitivity import EgressGate

    data = tmp_path / "orders.csv"
    data.write_text(f"region,total,day\n{CELLS[0]},{CELLS[2]},{CELLS[4]}\n"
                    f"{CELLS[1]},{CELLS[3]},2031-07-20\n", encoding="utf-8")  # fmt: skip
    code = ("import pandas as pd\ndf = pd.read_csv(INPUT)\n"
            "print(df.groupby('region')['total'].sum())\n")  # fmt: skip
    recorder = Recorder({GEMINI_HOST: ok(f"```python\n{code}```"), GROQ_HOST: ok("unused")})
    ran = {}

    def run(request, backends):
        ran["code"] = request.params["code"]
        value = {"output": "two regions\n", "truncated": False, "error": "", "files": []}
        return SimpleNamespace(ok=True, value=value, error_type=None, error_message=None)

    monkeypatch.setattr(analysis, "_backend", lambda: StandInBackend())
    monkeypatch.setattr(analysis, "run_in_sandbox", run)
    monkeypatch.setattr(analysis, "runs_root", lambda: tmp_path / "runs")
    registry = Registry.load(embedder=RealisticEmbedder())
    vault = vault_with_keys()
    with TraceStore(db_path) as store:
        models = ModelRuntime(ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
                              Governor(store.spend_since),
                              TraceBreaker(store.recent_provider_attempts))  # fmt: skip
        runner = CompositeRunner(Executor(runs_root=tmp_path / "runs", models=models), registry,
                                 tasks_root=tmp_path / "tasks")  # fmt: skip
        asked = []
        result = runner.run(
            registry.get("data.analyze"),
            {"asked": "total per region in orders.csv", "path": str(data)},
            confirm_step=lambda spec, params, plan, **k: asked.append(spec.id) or True,
        )  # fmt: skip
    assert result.status is CompositeStatus.SUCCEEDED, result.reason
    assert asked == ["code.run_analysis"] and ran["code"].strip() == code.strip()
    assert recorder.requests, "the model was never asked"
    sent = "".join(request.content.decode("utf-8") for request in recorder.requests)
    for cell in CELLS:
        assert cell not in sent, cell
    messages = _json.loads(recorder.requests[0].content)["messages"]
    assert "region" in messages[-1]["content"] and "total" in messages[-1]["content"]
