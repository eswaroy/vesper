"""Docker backend: CONTAINER isolation, the only backend that may run code nobody has reviewed
(plan section 21 and Phase 7; built 2026-10-18 with the capability factory,
documents/engineer-features.md section 10).

Every limit is one of ``docker run``'s own flags, enforced by Docker (its Linux VM, cgroups
and namespaces), not by vesper. Measured on this laptop with Docker Desktop's engine 29.1.5:

- **network**: ``--network none``, no interface but loopback (a connection and a DNS lookup
  both fail inside);
- **filesystem**: ``--read-only`` root; the code, the inputs and vesper's child script mounted
  read-only; one writable output folder; a small ``/tmp`` in memory. Nothing else of this
  machine is visible inside (a write to ``/``, ``/etc`` or the code folder fails);
- **memory**: ``--memory`` with ``--memory-swap`` the same, so no swap beyond it (a 600 MB
  allocation under a 256 MB cap was killed, exit 137);
- **cpu**: ``--cpus``; **processes**: ``--pids-limit`` (the 16th process under 16 refused);
- **privileges**: every capability dropped, no new privileges, user 65534 (nobody);
- **timeout**: the container is named, killed at the deadline (``docker kill``) and removed;
- **logs**: ``--log-driver none``: what the code prints is never kept by Docker.

Nothing of vesper's environment reaches it: no key, no path, no variable but the image's own.
The image is built once (``build_image``, which ``vesper factory setup`` runs) from a base pinned
by digest, with the test packages copied from vesper's own .venv; a run never pulls, installs
or reaches the network. The child is vesper's own ``_child.py``: the pass-through backend's
protocol, JSON in, JSON out, the result in a file the code's printing cannot confuse.
"""

import contextlib
import csv
import hashlib
import importlib.metadata
import io
import json
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from vesper.safety.sandbox.contract import (
    Enforcement,
    Isolation,
    Outcome,
    SandboxRefusedError,
    SandboxRequest,
    SandboxResult,
)
from vesper.safety.sandbox.passthrough import (
    _changed_files,
    _kill_tree,
    _process_group_options,
    _read_result,
    _result,
    _wait,
)

# python:3.12-slim as pulled on 2026-10-18 (Python 3.12.15, built 2026-10-06): the same minor
# version as vesper's own 3.12, so code that passes here behaves the same once approved.
BASE_IMAGE = "python@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1"
BASE_TAG = "python:3.12-slim"
REPOSITORY = "vesper-sandbox"
LABEL = "vesper.sandbox"
# pytest 9 and what it needs, copied from vesper's own .venv: pure Python, measured to run
# in the container. Baked into the image: read over the mount, pytest took 1.0 s to import,
# from the image 0.63 s.
TEST_PACKAGES = ("pytest", "pluggy", "iniconfig", "packaging", "pygments")
DEPS = "/opt/vesper/deps"
CHILD = "/opt/vesper/_child.py"
CODE = "/code"
OUT = "/io/out"
CTL = "/io/ctl"
INPUTS = "/io/in"
TMP = "/tmp"  # noqa: S108 - the container's own /tmp: in memory, private to one run
USER = "65534:65534"  # nobody
PIDS_LIMIT = 256
TMP_MB = 256
STATUS_TTL_S = 30.0  # how long a look at Docker (running? image built?) is trusted
ASK_DOCKER_S = 10.0  # one docker command that only asks something
BUILD_S = 600.0
_CHILD_SCRIPT = Path(__file__).with_name("_child.py")
_DOCKERFILE = """FROM {base}
COPY deps {deps}
RUN python -m compileall -q {deps}
LABEL {label}="1" {label}.packages="{packages}"
"""


def binary() -> Path | None:
    """Docker Desktop's own docker.exe (``KNOWN_BINARIES``), or None when it is not installed."""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        return resolve_binary("docker")
    except BinaryUnavailableError:
        return None


def packages() -> list[str]:
    """``name==version`` of each test package in vesper's .venv, in a fixed order."""
    return [
        f"{name}=={importlib.metadata.version(name)}" for name in TEST_PACKAGES
    ]  # fmt: skip


def image_tag(pinned: list[str] | None = None) -> str:
    """``vesper-sandbox:<12 hex>``: the base, the packages and the Dockerfile, hashed. A new
    pytest in .venv means a new tag, so a stale image is never taken for the current one."""
    digest = hashlib.sha256(
        json.dumps([BASE_IMAGE, pinned or packages(), _DOCKERFILE]).encode()
    ).hexdigest()
    return f"{REPOSITORY}:{digest[:12]}"


def mount(source: Path, target: str, *, readonly: bool) -> str:
    """One ``--mount`` value. CSV, as Docker reads it, so a comma in a path is quoted
    (measured: a folder named "a,b dir" mounts)."""
    fields = ["type=bind", f"source={source}", f"target={target}"]
    if readonly:
        fields.append("readonly")
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="").writerow(fields)
    return buffer.getvalue()


class PathMap:
    """Where the request's files are inside the container, and back again."""

    def __init__(self, request: SandboxRequest) -> None:
        self.inputs: dict[str, str] = {}
        for number, path in enumerate(request.inputs):
            self.inputs[str(Path(path))] = str(PurePosixPath(INPUTS) / str(number) / path.name)
        self.output = Path(request.output_dir) if request.output_dir is not None else None

    def inward(self, value: Any) -> Any:
        if isinstance(value, Mapping):
            return {key: self.inward(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.inward(item) for item in value]
        if not isinstance(value, str):
            return value
        if str(Path(value)) in self.inputs:
            return self.inputs[str(Path(value))]
        if self.output is not None:
            with contextlib.suppress(ValueError):
                relative = Path(value).relative_to(self.output)
                return str(PurePosixPath(OUT, *relative.parts))
        return value

    def outward(self, value: Any) -> Any:
        if isinstance(value, Mapping):
            return {key: self.outward(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.outward(item) for item in value]
        if not isinstance(value, str):
            return value
        if self.output is not None and (value == OUT or value.startswith(OUT + "/")):
            return str(self.output.joinpath(*PurePosixPath(value).relative_to(OUT).parts))
        for host, inside in self.inputs.items():
            if value == inside:
                return host
        return value


class DockerBackend:
    name = "docker"
    isolation = Isolation.CONTAINER
    enforced = Enforcement(timeout=True, memory=True, cpu=True, network=True, filesystem=True)

    def __init__(
        self,
        *,
        docker: Path | None = None,
        image: str | None = None,
        runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        popen: Callable[..., subprocess.Popen] = subprocess.Popen,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._docker = docker
        self._image = image
        self._runner = runner
        self._popen = popen
        self._clock = clock
        self._status: tuple[float, str | None, str | None] | None = None  # when, why not, id

    # ------------------------------------------------------------------ availability
    @property
    def docker(self) -> Path | None:
        return self._docker if self._docker is not None else binary()

    @property
    def image(self) -> str:
        return self._image or image_tag()

    def available(self) -> bool:
        return self.unavailable_reason() is None

    def unavailable_reason(self) -> str | None:
        """Why no container can run now, in words the owner can act on; None when one can."""
        now = self._clock()
        if self._status is not None and now - self._status[0] < STATUS_TTL_S:
            return self._status[1]
        reason, image_id = self._look()
        self._status = (now, reason, image_id)
        return reason

    def _look(self) -> tuple[str | None, str | None]:
        docker = self.docker
        if docker is None or not docker.is_file():
            return "Docker is not installed (vesper uses Docker Desktop's own docker.exe)", None
        version = self.ask(["version", "--format", "{{.Server.Version}}"])
        if version is None or version.returncode != 0 or not version.stdout.strip():
            return "Docker Desktop is not running: start it (docker desktop start)", None
        found = self.ask(["image", "inspect", "--format", "{{.Id}}", self.image])
        if found is None or found.returncode != 0 or not found.stdout.strip():
            return "the sandbox image is not built yet: run vesper factory setup", None
        return None, found.stdout.strip().splitlines()[0]

    def ask(self, arguments: list[str], timeout: float = ASK_DOCKER_S) -> Any:
        """One docker command that changes nothing; None when it could not be run in time."""
        docker = self.docker
        if docker is None:
            return None
        try:
            return self._runner(
                [str(docker), *arguments], capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, check=False, stdin=subprocess.DEVNULL,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired):
            return None

    def refusal(self, request: SandboxRequest) -> str | None:
        if request.code_dir is None:
            return "runs only code from a folder it is given (code_dir)"
        if request.limits.network:
            return "never gives code a network"
        module = Path(request.code_dir, *request.module.split("."))
        if not (module.with_suffix(".py").is_file() or (module / "__init__.py").is_file()):
            return f"module {request.module!r} is not in the code folder"
        missing = [str(path) for path in request.inputs if not Path(path).exists()]
        if missing:
            return f"an input is not there: {missing[0]}"
        return None

    # ------------------------------------------------------------------ running
    def command(self, request: SandboxRequest, ctl: Path, name: str, paths: PathMap) -> list[str]:
        """The whole ``docker run``: every limit a flag, every mount explicit."""
        limits = request.limits
        command = [
            str(self.docker), "run", "--rm", "--name", name, "--label", f"{LABEL}=1",
            "--network", "none", "--read-only",
            "--tmpfs", f"{TMP}:rw,noexec,nosuid,nodev,size={TMP_MB}m",
            "--memory", f"{limits.memory_mb}m", "--memory-swap", f"{limits.memory_mb}m",
            "--cpus", f"{limits.cpus:g}", "--pids-limit", str(PIDS_LIMIT),
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", USER,
            "--log-driver", "none",
            "--workdir", OUT if request.output_dir is not None else TMP,
            "--mount", mount(_CHILD_SCRIPT, CHILD, readonly=True),
            "--mount", mount(Path(request.code_dir or "."), CODE, readonly=True),
            "--mount", mount(ctl, CTL, readonly=False),
        ]  # fmt: skip
        for host, inside in paths.inputs.items():
            command += ["--mount", mount(Path(host), inside, readonly=True)]
        if request.output_dir is not None:
            command += ["--mount", mount(Path(request.output_dir), OUT, readonly=False)]
        image = self._status[2] if self._status is not None and self._status[2] else self.image
        command += [image, "python", "-I", "-B", "-X", "utf8", CHILD, f"{CTL}/request.json"]
        return command

    def run(self, request: SandboxRequest) -> SandboxResult:
        refusal = self.refusal(request)
        if refusal is not None:  # defence in depth: never trust that the caller selected us
            raise SandboxRefusedError(f"{self.name}: {refusal}")
        reason = self.unavailable_reason()
        if reason is not None:
            raise SandboxRefusedError(f"{self.name}: {reason}")
        started = time.perf_counter()
        started_wall = time.time()
        name = f"vesper-sbx-{request.run_id}"
        paths = PathMap(request)
        with tempfile.TemporaryDirectory(prefix="vesper-docker-") as scratch:
            ctl = Path(scratch)
            (ctl / "request.json").write_text(
                json.dumps(
                    {
                        "entrypoint": request.entrypoint,
                        "params": paths.inward(dict(request.params)),
                        "result_path": f"{CTL}/result.json",
                        "sys_path": [CODE, DEPS],
                        "preload": list(request.preload),
                        "guard": (
                            [OUT if request.output_dir is not None else TMP]
                            if request.confine_writes
                            else None
                        ),
                    }
                ),
                encoding="utf-8",
            )
            process = self._popen(
                self.command(request, ctl, name, paths), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_process_group_options(),
            )  # fmt: skip
            timed_out, cancelled, stdout, stderr = _wait(
                process, request, kill=lambda: self._kill(name, process)
            )
            payload = _read_result(ctl / "result.json")
            self._remove(name)  # --rm does this, unless the client was killed first
        result = _result(
            request, backend=self, timed_out=timed_out, cancelled=cancelled,
            exit_code=process.returncode, payload=payload, stdout=stdout, stderr=stderr,
            duration_ms=(time.perf_counter() - started) * 1000,
            outputs=_changed_files(request.output_dir, since=started_wall),
        )  # fmt: skip
        return _explained(result, paths, request)

    def _kill(self, name: str, process: subprocess.Popen) -> None:
        """Stop the container itself (killing docker's client would leave it running)."""
        self.ask(["kill", name], timeout=15.0)
        _kill_tree(process)

    def _remove(self, name: str) -> None:
        self.ask(["rm", "--force", name], timeout=15.0)

    # ------------------------------------------------------------------ the image
    def build_image(self, *, site_packages: Path | None = None) -> str:
        """Build the sandbox image from the pinned base, offline: the base must be here
        (``ensure_base``). Returns the image's id. Raises RuntimeError saying why not."""
        pinned = packages()
        tag = image_tag(pinned)
        with tempfile.TemporaryDirectory(prefix="vesper-sandbox-image-") as scratch:
            context = Path(scratch)
            copy_test_packages(context / "deps", site_packages)
            (context / "Dockerfile").write_text(
                _DOCKERFILE.format(base=BASE_IMAGE, deps=DEPS, label=LABEL,
                                   packages=" ".join(pinned)),
                encoding="utf-8",
            )  # fmt: skip
            built = self.ask(
                ["build", "--network", "none", "--pull=false", "--quiet", "--tag", tag,
                 str(context)], timeout=BUILD_S,
            )  # fmt: skip
        if built is None or built.returncode != 0:
            detail = (built.stderr or "").strip().splitlines()[-1:] if built is not None else []
            raise RuntimeError("docker could not build the sandbox image"
                               + (f": {detail[0]}" if detail else ""))  # fmt: skip
        self._status = None
        return built.stdout.strip().splitlines()[-1] if built.stdout.strip() else tag

    def has_base(self) -> bool:
        found = self.ask(["image", "inspect", "--format", "{{.Id}}", BASE_IMAGE])
        return found is not None and found.returncode == 0

    def pull_base(self) -> None:
        """Fetch the pinned base by its digest (Docker's own download from Docker Hub; the owner
        is asked first by ``vesper factory setup``)."""
        pulled = self.ask(["pull", BASE_IMAGE], timeout=BUILD_S)
        if pulled is None or pulled.returncode != 0:
            raise RuntimeError(f"docker could not fetch {BASE_TAG} ({BASE_IMAGE})")


def copy_test_packages(destination: Path, site_packages: Path | None = None) -> list[str]:
    """Copy the files each test package installed (its own record, never a guess) into
    ``destination``: the build folder's ``deps``. Returns the top-level names copied."""
    destination.mkdir(parents=True, exist_ok=True)
    copied: set[str] = set()
    for name in TEST_PACKAGES:
        distribution = importlib.metadata.distribution(name)
        for entry in distribution.files or ():
            parts = PurePosixPath(str(entry)).parts
            if not parts or parts[0].startswith("..") or parts[0].endswith(".dist-info"):
                continue
            if "__pycache__" in parts or parts[0] in {"bin", "Scripts"}:
                continue
            source = Path(distribution.locate_file(entry))
            if site_packages is not None:
                source = site_packages.joinpath(*parts)
            if not source.is_file():
                continue
            target = destination.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            copied.add(parts[0])
    return sorted(copied)


def _explained(result: SandboxResult, paths: PathMap, request: SandboxRequest) -> SandboxResult:
    """Container paths in the value mapped back to this machine's; Docker's own exit codes in
    words (125: it could not start the container; 137: killed, over memory or stopped)."""
    from dataclasses import replace

    value = paths.outward(result.value) if result.outcome is Outcome.OK else result.value
    message = result.error_message
    if result.outcome is Outcome.CRASHED and result.exit_code == 125:
        first = (result.stderr or "").strip().splitlines()[:1]
        message = "Docker could not start the container" + (f": {first[0]}" if first else "")
    elif result.outcome is Outcome.CRASHED and result.exit_code == 137:
        message = (f"killed by Docker (exit 137): over its {request.limits.memory_mb} MB of "
                   "memory, or stopped")  # fmt: skip
    return replace(result, value=value, error_message=message)
