"""The Docker backend and the guard for code the factory wrote (2026-10-18).

Every docker call here goes to a fake runner: no test starts a container or asks the owner's
Docker anything (conftest's ``never_a_real_docker``). The guard is real: it runs in the
pass-through backend's child process, as it will for an approved tool. One live test runs a
container when VESPER_TEST_DOCKER=1.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from vesper.safety import sandbox
from vesper.safety.sandbox import (
    CodeTrust,
    Isolation,
    Outcome,
    ResourceLimits,
    SandboxRefusedError,
    SandboxRequest,
)
from vesper.safety.sandbox import docker as docker_module
from vesper.safety.sandbox.docker import CHILD, CODE, CTL, OUT, DockerBackend, PathMap, mount
from vesper.safety.sandbox.passthrough import PassThroughBackend

TESTS_DIR = Path(__file__).parent


class Answers:
    """A fake docker: what each command answers, and every command asked."""

    def __init__(self, *, running=True, image=True, image_id="sha256:" + "a" * 64):
        self.running, self.image, self.image_id = running, image, image_id
        self.asked: list[list[str]] = []

    def __call__(self, command, **kwargs):
        self.asked.append(command[1:])
        verb = command[1:3]
        if verb[0] == "version":
            out = "29.1.5\n" if self.running else ""
            return subprocess.CompletedProcess(command, 0 if self.running else 1, out, "")
        if verb == ["image", "inspect"]:
            ok = self.image
            return subprocess.CompletedProcess(command, 0 if ok else 1,
                                               self.image_id + "\n" if ok else "", "")  # fmt: skip
        return subprocess.CompletedProcess(command, 0, "", "")


class Container:
    """A fake ``docker run``: reads the request the backend wrote and answers as the child."""

    def __init__(self, answer=None, *, exit_code=0, hang=False, write=None):
        self.answer, self.exit_code, self.hang, self.write = answer, exit_code, hang, write
        self.command: list[str] = []
        self.request: dict = {}
        self.returncode = None
        self.pid = os.getpid()  # never killed: the backend's kill goes to the fake runner

    def __call__(self, command, **kwargs):
        self.command = command
        ctl = Path(_mount_source(command, CTL))
        self.request = json.loads((ctl / "request.json").read_text(encoding="utf-8"))
        if self.write is not None:
            self.write(self.request)
        if self.answer is not None:
            (ctl / "result.json").write_text(json.dumps(self.answer), encoding="utf-8")
        return self

    def communicate(self, timeout=None):
        if self.hang and self.returncode is None and timeout is not None:
            raise subprocess.TimeoutExpired("docker", timeout)  # until docker kill has run
        self.returncode = self.exit_code if self.returncode is None else self.returncode
        return b"printed", b"" if self.exit_code != 125 else b"docker: invalid mount\n"

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = 137


def _mount_source(command, target):
    for position, part in enumerate(command):
        if part == "--mount" and f"target={target}" in command[position + 1]:
            fields = next(iter(__import__("csv").reader([command[position + 1]])))
            return next(f.split("=", 1)[1] for f in fields if f.startswith("source="))
    raise AssertionError(f"no mount for {target}")


@pytest.fixture
def code(tmp_path):
    folder = tmp_path / "code"
    folder.mkdir()
    (folder / "tool.py").write_text("def run(text):\n    return {'n': len(text)}\n")
    return folder


def backend(runner=None, popen=None, **kwargs):
    return DockerBackend(docker=Path(__file__), image="vesper-sandbox:test",
                         runner=runner or Answers(), popen=popen or Container({"ok": True}),
                         **kwargs)  # fmt: skip


def untrusted(code, **kwargs):
    return SandboxRequest(entrypoint="tool:run", params=kwargs.pop("params", {"text": "abc"}),
                          trust=CodeTrust.UNTRUSTED, code_dir=code, **kwargs)  # fmt: skip


# ------------------------------------------------------------------ availability
def test_it_says_why_no_container_can_run_and_trusts_a_look_for_a_while(code):
    assert DockerBackend().unavailable_reason().startswith("Docker is not installed")
    down = Answers(running=False)
    assert "start it (docker desktop start)" in backend(down).unavailable_reason()
    unbuilt = Answers(image=False)
    assert "run vesper factory setup" in backend(unbuilt).unavailable_reason()
    ready = Answers()
    clock = iter([0.0, 10.0, 40.0])
    looked = backend(ready, clock=lambda: next(clock))
    assert looked.available() and looked.available()  # the second inside 30 s: not asked again
    assert sum(1 for asked in ready.asked if asked[0] == "version") == 1
    assert looked.available()
    assert sum(1 for asked in ready.asked if asked[0] == "version") == 2


def test_reviewed_code_never_asks_docker_anything(tmp_path):
    runner = Answers()
    docker = backend(runner)
    passthrough = PassThroughBackend(allowed_packages=("sandbox_tools",),
                                     extra_sys_path=(TESTS_DIR,))  # fmt: skip
    request = SandboxRequest(entrypoint="sandbox_tools:add", params={"a": 1, "b": 2},
                             trust=CodeTrust.REVIEWED)  # fmt: skip
    assert sandbox.select_backend(request, [docker, passthrough]) is passthrough
    assert runner.asked == []


def test_generated_code_is_refused_with_the_reason_when_docker_cannot_run_it(code):
    request = untrusted(code)
    with pytest.raises(SandboxRefusedError, match="docker: Docker is not installed"):
        sandbox.select_backend(request)  # the default backends, Docker "not installed" in tests
    with pytest.raises(SandboxRefusedError, match="runs only inside the Docker sandbox"):
        sandbox.select_backend(request)


def test_what_the_container_refuses_before_starting(code, tmp_path):
    docker = backend()
    assert docker.refusal(untrusted(code)) is None
    loose = SandboxRequest(entrypoint="tool:run", params={}, trust=CodeTrust.UNTRUSTED)
    assert "code_dir" in docker.refusal(loose)
    networked = untrusted(code, limits=ResourceLimits(network=True))
    assert "never gives code a network" in docker.refusal(networked)
    elsewhere = SandboxRequest(entrypoint="other:run", params={}, trust=CodeTrust.UNTRUSTED,
                               code_dir=code)  # fmt: skip
    assert "not in the code folder" in docker.refusal(elsewhere)
    gone = untrusted(code, inputs=(tmp_path / "missing.txt",))
    assert "not there" in docker.refusal(gone)


# ------------------------------------------------------------------ the command
def test_every_limit_is_a_flag_and_every_mount_explicit(code, tmp_path):
    source = tmp_path / "in put, one.txt"  # a comma and a space in the name
    source.write_text("hello")
    out = tmp_path / "run"
    out.mkdir()
    container = Container({"ok": True, "value": {"n": 5}})
    docker = backend(popen=container)
    request = untrusted(code, params={"path": str(source)}, inputs=(source,), output_dir=out,
                        limits=ResourceLimits(timeout_s=30, memory_mb=1024, cpus=1.5))  # fmt: skip
    docker.run(request)
    command = container.command
    flags = " ".join(command)
    for expected in ("run --rm", "--network none", "--read-only", "--memory 1024m",
                     "--memory-swap 1024m", "--cpus 1.5", "--pids-limit 256", "--cap-drop ALL",
                     "--security-opt no-new-privileges", "--user 65534:65534",
                     "--log-driver none", f"--workdir {OUT}", f"--label {docker_module.LABEL}=1",
                     "-I -B -X utf8"):  # fmt: skip
        assert expected in flags
    assert "noexec" in flags and f"{docker_module.TMP}:rw" in flags
    assert command[command.index("python") - 1] == "sha256:" + "a" * 64  # run by the image's id
    mounts = [command[i + 1] for i, part in enumerate(command) if part == "--mount"]
    assert any(f"target={CHILD}" in m and m.endswith("readonly") for m in mounts)
    assert any(f"target={CODE}" in m and m.endswith("readonly") for m in mounts)
    assert any(f"target={OUT}" in m and not m.endswith("readonly") for m in mounts)
    inputs = [m for m in mounts if "target=/io/in/" in m]
    assert len(inputs) == 1 and inputs[0].endswith("readonly") and '"source=' in inputs[0]
    assert container.request["params"] == {"path": "/io/in/0/in put, one.txt"}
    assert container.request["sys_path"] == [CODE, docker_module.DEPS]
    assert "-e" not in command and "--env" not in command  # nothing of vesper's environment


def test_a_mount_with_a_comma_is_quoted_as_docker_reads_it(tmp_path):
    value = mount(tmp_path / "a,b dir", "/x", readonly=True)
    assert value.startswith('type=bind,"source=') and value.endswith(",target=/x,readonly")
    assert "a,b dir" in value


def test_paths_go_in_and_come_back_out(tmp_path):
    source, out = tmp_path / "data.csv", tmp_path / "run"
    source.write_text("a,b")
    out.mkdir()
    request = SandboxRequest(entrypoint="tool:run", params={}, trust=CodeTrust.UNTRUSTED,
                             inputs=(source,), output_dir=out)  # fmt: skip
    paths = PathMap(request)
    assert paths.inward({"p": str(source), "o": str(out / "x.json"), "t": "plain words"}) == {
        "p": "/io/in/0/data.csv", "o": f"{OUT}/x.json", "t": "plain words"}  # fmt: skip
    assert paths.outward({"file": f"{OUT}/sub/x.json", "n": 3, "names": [f"{OUT}/a"]}) == {
        "file": str(out / "sub" / "x.json"), "n": 3, "names": [str(out / "a")]}  # fmt: skip
    assert paths.outward("/io/in/0/data.csv") == str(source)


# ------------------------------------------------------------------ outcomes
def test_a_value_is_returned_with_its_files_mapped_back(code, tmp_path):
    out = tmp_path / "run"
    out.mkdir()

    def writes(request):
        (out / "result.txt").write_text("done")

    container = Container({"ok": True, "value": {"file": f"{OUT}/result.txt"}}, write=writes)
    result = backend(popen=container).run(untrusted(code, output_dir=out))
    assert result.ok and result.backend == "docker" and result.isolation is Isolation.CONTAINER
    assert result.value == {"file": str(out / "result.txt")}
    assert out / "result.txt" in result.outputs
    assert result.enforced.network and result.enforced.memory and result.enforced.filesystem


def test_dockers_own_exit_codes_are_said_in_words(code):
    started = backend(popen=Container(None, exit_code=125)).run(untrusted(code))
    assert started.outcome is Outcome.CRASHED
    assert started.error_message.startswith("Docker could not start the container")
    killed = backend(popen=Container(None, exit_code=137)).run(untrusted(code))
    assert killed.outcome is Outcome.CRASHED
    assert "over its 2048 MB of memory" in killed.error_message
    answer = {"ok": False, "error_type": "ValueError", "error_message": "bad input"}
    raised = backend(popen=Container(answer)).run(untrusted(code))
    assert raised.outcome is Outcome.RAISED and raised.error_type == "ValueError"


def test_at_the_deadline_the_container_itself_is_killed_and_removed(code, monkeypatch):
    monkeypatch.setattr(docker_module, "_kill_tree", lambda process: None)
    runner = Answers()
    container = Container(None, hang=True)
    result = backend(runner, popen=container).run(
        untrusted(code, limits=ResourceLimits(timeout_s=0.01))
    )
    assert result.outcome is Outcome.TIMEOUT
    name = container.command[container.command.index("--name") + 1]
    assert ["kill", name] in runner.asked and ["rm", "--force", name] in runner.asked


def test_the_guard_is_asked_for_in_the_container_too(code, tmp_path):
    container = Container({"ok": True, "value": {}})
    backend(popen=container).run(untrusted(code, confine_writes=True))
    assert container.request["guard"] == [docker_module.TMP]
    out = tmp_path / "run"
    out.mkdir()
    backend(popen=container).run(untrusted(code, confine_writes=True, output_dir=out))
    assert container.request["guard"] == [OUT]
    backend(popen=container).run(untrusted(code))
    assert container.request["guard"] is None


def test_the_image_is_tagged_by_what_is_in_it():
    one = docker_module.image_tag(["pytest==9.1.1"])
    assert one == docker_module.image_tag(["pytest==9.1.1"])
    assert one != docker_module.image_tag(["pytest==9.2.0"])
    assert one.startswith("vesper-sandbox:") and len(one.split(":")[1]) == 12


def test_the_test_packages_are_copied_from_their_own_record(tmp_path):
    copied = docker_module.copy_test_packages(tmp_path / "deps")
    assert {"_pytest", "pytest", "pluggy", "iniconfig", "packaging", "pygments"} <= set(copied)
    assert (tmp_path / "deps" / "_pytest" / "python.py").is_file()
    assert not list((tmp_path / "deps").rglob("__pycache__"))
    assert not list((tmp_path / "deps").rglob("*.dist-info"))


# ------------------------------------------------------------------ the guard (real child)
@pytest.fixture
def guarded(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    passthrough = PassThroughBackend(allowed_packages=("sandbox_tools",),
                                     extra_sys_path=(TESTS_DIR,))  # fmt: skip

    def call(function, confine=True, preload=(), **params):
        request = SandboxRequest(entrypoint=f"sandbox_tools:{function}", params=params,
                                 trust=CodeTrust.REVIEWED, output_dir=run,
                                 confine_writes=confine, preload=preload)  # fmt: skip
        return sandbox.run_in_sandbox(request, [passthrough])

    return call, run


def test_the_guard_lets_a_tool_write_only_in_its_own_folder(guarded, tmp_path):
    call, run = guarded
    assert call("write_to", path=str(run / "ok.txt")).ok
    outside = tmp_path / "outside.txt"
    refused = call("write_to", path=str(outside))
    assert refused.outcome is Outcome.RAISED and refused.error_type == "PermissionError"
    assert "vesper's guard" in refused.error_message and not outside.exists()
    assert call("write_to", confine=False, path=str(outside)).ok  # unguarded code as before


def test_the_guard_refuses_the_network_and_programs(guarded):
    call, _ = guarded
    for function in ("connect_out", "start_a_program"):
        result = call(function)
        assert result.outcome is Outcome.RAISED and result.error_type == "PermissionError"


def test_reviewed_libraries_load_before_the_guard_and_the_codes_own_native_code_is_refused(
    guarded,
):
    """D2: numpy's own start loads native code (ctypes opens the process itself), so the
    analysis libraries are imported before the guard; what the code then loads is refused."""
    call, _ = guarded
    assert call("already_imported", name="xml.dom.minidom").value == {"imported": False}
    loaded = call("already_imported", preload=("xml.dom.minidom",), name="xml.dom.minidom")
    assert loaded.value == {"imported": True}
    refused = call("load_native", preload=("ctypes",))
    assert refused.outcome is Outcome.RAISED and refused.error_type == "PermissionError"


@pytest.mark.parametrize("name", ["os; import x", "../evil", "", "a..b"])
def test_a_preload_is_a_module_name(name, tmp_path):
    with pytest.raises(ValueError, match="preload"):
        SandboxRequest(entrypoint="m:f", params={}, trust=CodeTrust.REVIEWED,
                       preload=(name,)).validate()  # fmt: skip


def test_the_guard_refuses_removing_or_moving_what_is_not_the_tools(guarded, tmp_path):
    call, run = guarded
    theirs = tmp_path / "theirs.txt"
    theirs.write_text("keep me")
    assert call("remove_file", path=str(theirs)).error_type == "PermissionError"
    assert call("move_out", source=str(theirs), destination=str(run / "t.txt")).error_type == (
        "PermissionError")  # fmt: skip
    assert theirs.read_text() == "keep me"
    mine = run / "mine.txt"
    mine.write_text("x")
    assert call("remove_file", path=str(mine)).ok and not mine.exists()


# ------------------------------------------------------------------ live (opt-in)
@pytest.mark.skipif(os.environ.get("VESPER_TEST_DOCKER") != "1",
                    reason="set VESPER_TEST_DOCKER=1 to start real containers")  # fmt: skip
def test_live_a_container_runs_code_and_refuses_everything_else(tmp_path):
    from vesper.core.binaries import resolve_binary

    live = DockerBackend(docker=resolve_binary("docker"))
    if not live.has_base():
        pytest.skip("the pinned base is not here: run vesper factory setup")
    if not live.available():
        live.build_image()
    assert live.available(), live.unavailable_reason()
    code = tmp_path / "code"
    code.mkdir()
    (code / "probe.py").write_text(
        "import socket, pathlib\n"
        "def run(path):\n"
        "    out = {'read': pathlib.Path(path).read_text()}\n"
        "    pathlib.Path('made.txt').write_text('ok')\n"
        "    out['file'] = str(pathlib.Path('made.txt').resolve())\n"
        "    for target in ('/etc/x', '/code/x'):\n"
        "        try:\n"
        "            pathlib.Path(target).write_text('no')\n"
        "            out[target] = 'WROTE'\n"
        "        except OSError:\n"
        "            out[target] = 'refused'\n"
        "    try:\n"
        "        socket.create_connection(('1.1.1.1', 53), timeout=2)\n"
        "        out['net'] = 'CONNECTED'\n"
        "    except OSError:\n"
        "        out['net'] = 'refused'\n"
        "    return out\n"
    )
    source = tmp_path / "in.txt"
    source.write_text("hello")
    out = tmp_path / "run"
    out.mkdir()
    result = live.run(SandboxRequest(entrypoint="probe:run", params={"path": str(source)},
                                     trust=CodeTrust.UNTRUSTED, code_dir=code, inputs=(source,),
                                     output_dir=out))  # fmt: skip
    assert result.ok, (result.error_type, result.error_message, result.stderr)
    assert result.value["read"] == "hello"
    assert result.value["file"] == str(out / "made.txt") and (out / "made.txt").read_text() == "ok"
    assert result.value["/etc/x"] == result.value["/code/x"] == result.value["net"] == "refused"
    slow = SandboxRequest(entrypoint="probe:run", params={"path": str(source)},
                          trust=CodeTrust.UNTRUSTED, code_dir=code, inputs=(source,),
                          limits=ResourceLimits(timeout_s=0.5))  # fmt: skip
    assert live.run(slow).outcome in {Outcome.TIMEOUT, Outcome.OK}
