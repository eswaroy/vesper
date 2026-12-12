"""Where vesper's external programs live. Never ``PATH``.

All dependencies are project-local (CLAUDE.md): LibreOffice is unpacked under
``tools/``, FFmpeg and pandoc ship inside ``.venv`` packages. Resolving a program by
bare name would run whatever happens to be first on ``PATH`` — a different version
at best, a planted binary at worst — so a spec's ``binary_available`` precondition
names a program from this table and nothing else.

Adding a program means adding a row here, with its project-local location.
"""

from collections.abc import Callable
from pathlib import Path

from vesper.core.paths import tools_dir


def _soffice() -> Path:
    return tools_dir() / "libreoffice" / "program" / "soffice.com"


def _soffice_service() -> Path:
    # The GUI-subsystem executable: no console window when it runs as a listener.
    return tools_dir() / "libreoffice" / "program" / "soffice.exe"


def _office_python() -> Path:
    # LibreOffice's bundled Python, the only interpreter with the ``uno`` module.
    return tools_dir() / "libreoffice" / "program" / "python.exe"


def _rg() -> Path:
    # ripgrep's official prebuilt release, checksum-verified (tools/ripgrep/SOURCE.txt).
    return tools_dir() / "ripgrep" / "rg.exe"


def _ffmpeg() -> Path:
    import imageio_ffmpeg  # the FFmpeg binary shipped inside .venv

    return Path(imageio_ffmpeg.get_ffmpeg_exe())


def _pandoc() -> Path:
    import pypandoc  # pypandoc_binary ships pandoc inside .venv

    return Path(pypandoc.get_pandoc_path())


def _git() -> Path:
    # MinGit, Git for Windows' portable build, checksum-verified (tools/git/SOURCE.txt). Used by
    # gh.clone only, with hooks, submodules and redirects off (capabilities/actions/clone.py).
    return tools_dir() / "git" / "cmd" / "git.exe"


def _powershell() -> Path:
    # Windows PowerShell 5.1, part of Windows: from SystemRoot, never PATH. Used only to show
    # a toast (core/notify.py), with a fixed script; nothing a person typed becomes code.
    import os

    root = Path(os.environ.get("SYSTEMROOT", "C:/Windows"))
    return root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def _llama_server() -> Path:
    # llama.cpp b11371, CUDA 12.4 build, checksum-verified (tools/llama.cpp/SOURCE.txt). Used by
    # the local model rung only (core/local_llm.py), which bounds its GPU and RAM use.
    return tools_dir() / "llama.cpp" / "llama-server.exe"


def _llama_server_cpu() -> Path:
    # The same release's CPU-only build (no CUDA backend), checksum-verified
    # (tools/llama.cpp-cpu/SOURCE.txt), for the local rung's CPU mode only: the CUDA build run
    # with the GPU hidden crashed in 15 of 39 measured runs on this laptop, this one in 0 of 28.
    return tools_dir() / "llama.cpp-cpu" / "llama-server.exe"


def _nvidia_smi() -> Path:
    # Installed by the NVIDIA driver into System32: from SystemRoot, never PATH. Read-only use:
    # how much GPU memory is used and how hot it is (core/local_llm.py's limits).
    import os

    return Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "nvidia-smi.exe"


def _claude_code() -> Path:
    # The owner's own Claude Code, where its native installer puts it (%USERPROFILE%\.local\bin).
    # A written exception to "project-local": vesper hands work to the owner's own tool, signed
    # in as them, rather than a copy; it updates itself, so it is not pinned by hash
    # (code.delegate, 2026-10-16; capabilities/actions/codeagent.py restricts what it may do).
    import os

    return Path(os.environ.get("USERPROFILE", "")) / ".local" / "bin" / "claude.exe"


def _docker() -> Path:
    # Docker Desktop's own client, where its installer puts it. A written exception to
    # "project-local", like claude_code: Docker is the sandbox for code nobody has reviewed
    # (CLAUDE.md: "Docker/WSL2 exists only as the sandbox"), installed by the owner; vesper
    # never installs it (safety/sandbox/docker.py, 2026-10-18).
    import os

    root = Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
    return root / "Docker" / "Docker" / "resources" / "bin" / "docker.exe"


def _powercfg() -> Path:
    # Windows' own power settings program (W13, `vesper remote stay`): read to say what the lid
    # does, and changed only by that command, typed by the owner.
    import os

    return Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "powercfg.exe"


def _msiexec() -> Path:
    # Windows Installer, used by `vesper setup --profile full` only, for an administrative extract
    # of LibreOffice's pinned MSI (msiexec /a: files only, nothing registered, no administrator).
    import os

    return Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "msiexec.exe"


def _tailscale() -> Path:
    # Tailscale's own command line, where its installer puts it. A written exception to
    # "project-local", like docker: the owner installs Tailscale to reach the page from their
    # phone (api/remote.py, 2026-10-18); vesper only reads `tailscale status --json` to fill in
    # the tailnet name and login, and never changes Tailscale's settings.
    import os

    root = Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
    return root / "Tailscale" / "tailscale.exe"


def _java() -> Path:
    # A Java runtime (21 or later) in tools/java, installed by the owner for signal-cli only
    # (core/signalchannel.py, 2026-11-22; vesper signal setup says which and where).
    return tools_dir() / "java" / "bin" / "java.exe"


def _android(*parts: str) -> Callable[[], Path]:
    # E6 (2026-12-09): the Android wrapper's build kit in tools/android, fetched and checked by
    # `vesper remote app setup` (core/androidapp.py: Microsoft's OpenJDK 21 and Google's
    # build-tools 36.1, each pinned by SHA-256). Run only to build the owner's own wrapper.
    return lambda: tools_dir().joinpath("android", *parts)


KNOWN_BINARIES: dict[str, Callable[[], Path]] = {
    "soffice": _soffice,
    "soffice_service": _soffice_service,
    "office_python": _office_python,
    "ffmpeg": _ffmpeg,
    "pandoc": _pandoc,
    "rg": _rg,
    "git": _git,
    "powershell": _powershell,
    "llama_server": _llama_server,
    "llama_server_cpu": _llama_server_cpu,
    "nvidia_smi": _nvidia_smi,
    "claude_code": _claude_code,
    "docker": _docker,
    "tailscale": _tailscale,
    "powercfg": _powercfg,
    "msiexec": _msiexec,
    "java": _java,
    "android_java": _android("jdk", "bin", "java.exe"),
    "android_javac": _android("jdk", "bin", "javac.exe"),
    "android_keytool": _android("jdk", "bin", "keytool.exe"),
    "aapt2": _android("build-tools", "aapt2.exe"),
    "zipalign": _android("build-tools", "zipalign.exe"),
}


class BinaryUnavailableError(LookupError):
    """A program is unknown to vesper or not installed where it should be."""


def resolve_binary(name: str) -> Path:
    """The absolute path of a known program, or BinaryUnavailableError saying why."""
    locate = KNOWN_BINARIES.get(name)
    if locate is None:
        raise BinaryUnavailableError(
            f"{name!r} is not a known program; add it to KNOWN_BINARIES with its "
            f"project-local location (known: {', '.join(sorted(KNOWN_BINARIES))})"
        )
    try:
        path = locate()
    except (ImportError, OSError, RuntimeError) as error:
        raise BinaryUnavailableError(f"{name} is not installed in this project ({error})") from None
    if not path.is_file():
        raise BinaryUnavailableError(f"{name} is not installed: expected it at {path}")
    return path
