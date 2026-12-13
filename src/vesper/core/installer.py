"""Setup's plan and its downloads (documents/first-run-plan.md, section 3.2).

``plan`` chooses the components for a profile and a machine and says why; ``install`` fetches what
is missing, each file over HTTPS only, capped at its pinned size and checked by size and SHA-256
before it is used, archives unpacked member by member into a staging folder and moved into place
whole. Nothing someone else put in vesper's folders is replaced: a folder that is in the way stops
setup. Not vesper's request path: setup sends nothing about the person, only fetches fixed public
addresses whose content is pinned (decision D1 of the plan; the precedent is ``embed.download``).
"""

import hashlib
import time
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from vesper.core.components import COMPONENTS, Component, Download, size_of, voice_pins
from vesper.core.machine import Machine

Progress = Callable[[str, int, int], None]  # (what, bytes done, bytes in all)

CUDA_NEEDED = (12, 4)  # the llama.cpp build is CUDA 12.4
CARD_MIB_NEEDED = 2_000  # the Q4 model needs ~1,459 MiB of the card (local_llm.VARIANTS)
SMALL_RAM_MB = 12_000  # below this, with no usable card, the smaller model (decision D5)
DISK_MARGIN_MB = 1_024
WINDOWS_11 = 22_000
MARK = ".pinned"  # in an unpacked folder: the SHA-256 of each archive it came from
RENAME_TRIES = 40  # half a second apart: a virus scan holds new programs for a moment
MSI_TIMEOUT_S = 1_800  # an administrative extract of LibreOffice: about 1.5 GB of files
_NO_WINDOW = 0x08000000


class InstallError(RuntimeError):
    """Setup cannot go on; nothing half-installed is left to be used."""


@dataclass
class Plan:
    profile: str
    components: list[Component]
    state: dict[str, str]
    why: list[str] = field(default_factory=list)
    refusal: str | None = None

    @property
    def to_fetch(self) -> list[Component]:
        return [c for c in self.components if self.state[c.name] == "missing"]

    @property
    def bytes_to_fetch(self) -> int:
        return sum(size_of(c) for c in self.to_fetch)


def cuda_usable(machine: Machine) -> bool:
    return (machine.gpu_mib is not None and machine.gpu_mib >= CARD_MIB_NEEDED
            and machine.cuda is not None and machine.cuda >= CUDA_NEEDED)  # fmt: skip


def plan(machine: Machine, profile: str = "standard", *, home: Path | None = None,
         catalogue: Iterable[Component] = COMPONENTS) -> Plan:  # fmt: skip
    """The components a profile installs on this machine, what is already in place, and why."""
    from vesper.core import paths

    home = home or paths.home()
    why: list[str] = []
    gpu = cuda_usable(machine)
    small = not gpu and machine.ram_mb is not None and machine.ram_mb < SMALL_RAM_MB
    wanted = {"cuda": gpu, "no_cuda": not gpu, "small": small, "large": not small, "": True}
    chosen = [c for c in catalogue if profile in c.profiles and wanted[c.needs]]
    if profile != "minimal":
        if gpu:
            why.append(f"NVIDIA card with {machine.gpu_mib} MiB and CUDA "
                       f"{machine.cuda[0]}.{machine.cuda[1]}: the local model runs on the "
                       "card")  # fmt: skip  # type: ignore[index]
        elif machine.gpu_mib is not None:
            why.append(f"NVIDIA card found, but {_card_reason(machine)}: the local model runs "
                       "on the CPU")  # fmt: skip
        else:
            why.append("no NVIDIA card: the local model runs on the CPU (slower, about 10 s "
                       "for a short answer)")  # fmt: skip
        if small:
            why.append(f"{machine.ram_mb // 1024} GB of memory: the smaller model (IQ3_M)")
    if machine.windows_build is not None and machine.windows_build < WINDOWS_11:
        why.append(f"vesper is made for Windows 11; this is build {machine.windows_build}, "
                   "so some actions may not work")  # fmt: skip
    state = {c.name: state_of(c, home) for c in chosen}
    result = Plan(profile, chosen, state, why)
    if machine.synced:
        result.refusal = (f"vesper's folder is inside {machine.synced}, which syncs it: its "
                          "databases would be corrupted while they are written. Move the "
                          "folder somewhere that is not synced, such as C:\\vesper")  # fmt: skip
    elif machine.disk_free_mb is not None:
        need_mb = 2 * result.bytes_to_fetch // 2**20 + DISK_MARGIN_MB
        if machine.disk_free_mb < need_mb:
            result.refusal = (f"not enough disk: about {need_mb:,} MB is needed while it "
                              f"unpacks and {machine.disk_free_mb:,} MB is free")  # fmt: skip
    return result


def _card_reason(machine: Machine) -> str:
    if machine.gpu_mib is not None and machine.gpu_mib < CARD_MIB_NEEDED:
        return f"{machine.gpu_mib} MiB is too small"
    if machine.cuda is None:
        return "its CUDA version could not be read"
    return (f"its driver supports CUDA {machine.cuda[0]}.{machine.cuda[1]}, older than "
            f"{CUDA_NEEDED[0]}.{CUDA_NEEDED[1]}")  # fmt: skip


# ------------------------------------------------------------------ what is in place
def _embedder_dir(home: Path) -> Path:
    from vesper.triage import embed

    return home / "tools" / "models" / "bge-small-en-v1.5" / embed.REVISION


def local_model_present(home: Path) -> bool:
    """Whether a local model and a llama.cpp build to run it are both here (by their files:
    nothing is started or loaded)."""
    from vesper.core.components import by_name

    def present(*names: str) -> bool:
        return any(state_of(by_name(n), home) in ("installed", "in place") for n in names)

    return present("llama.cpp-cpu", "llama.cpp-cuda") and present("qwen-q4", "qwen-iq3")


def state_of(component: Component, home: Path) -> str:
    """``installed`` (by setup, checked), ``in place`` (put there by hand, left alone),
    ``in the way`` (something else is at its place) or ``missing``."""
    if component.kind == "embedder":
        from vesper.triage import embed

        return "installed" if embed.is_installed(_embedder_dir(home)) else "missing"
    if component.kind == "voice":
        return (
            "installed" if all(_voice_file(home, p).is_file() for p in _voice_pins()) else "missing"
        )
    folder = home / component.folder
    if component.kind == "file":
        target = folder / component.check
        if not target.exists():
            return "missing"
        return ("installed" if target.stat().st_size == component.downloads[0].size
                else "in the way")  # fmt: skip
    if not folder.exists():
        return "missing"
    if _marked(folder) == [d.sha256 for d in component.downloads]:
        return "installed" if (folder / component.check).is_file() else "in the way"
    return "in place" if (folder / component.check).is_file() else "in the way"


def _marked(folder: Path) -> list[str] | None:
    try:
        return (folder / MARK).read_text(encoding="utf-8").split()
    except OSError:
        return None


# ------------------------------------------------------------------ installing
def install(chosen: Iterable[Component], *, home: Path, client: Any = None,
            on_progress: Progress | None = None) -> list[str]:  # fmt: skip
    """Install every component not yet in place; returns the names installed now."""
    import httpx

    owned = client is None
    client = client or httpx.Client(follow_redirects=True,
                                    timeout=httpx.Timeout(30, read=120))  # fmt: skip
    done: list[str] = []
    try:
        for component in chosen:
            current = state_of(component, home)
            if current in ("installed", "in place"):
                continue
            if current == "in the way":
                raise InstallError(f"{component.name}: {home / component.folder} is already "
                                   "there and is not setup's; move it away and run setup "
                                   "again")  # fmt: skip
            if component.kind == "embedder":
                from vesper.triage import embed

                embed.download(directory=_embedder_dir(home), client=client,
                               on_progress=on_progress)  # fmt: skip
            elif component.kind == "voice":
                _fetch_voice(_voice_pins())
            elif component.kind == "file":
                _install_files(component, home, client, on_progress)
            else:
                _install_archives(component, home, client, on_progress)
            done.append(component.name)
    finally:
        if owned:
            client.close()
    return done


def _install_files(component: Component, home: Path, client: Any,
                   on_progress: Progress | None) -> None:  # fmt: skip
    folder = home / component.folder
    folder.mkdir(parents=True, exist_ok=True)
    for download in component.downloads:
        target = folder / download.filename
        partial = target.with_name(target.name + ".part")
        _fetch(client, download, partial, on_progress)
        partial.replace(target)


def _install_archives(component: Component, home: Path, client: Any,
                      on_progress: Progress | None) -> None:  # fmt: skip
    folder = home / component.folder
    staging = folder.with_name(f".{folder.name}.partial")
    downloads = home / "tools" / ".downloads"
    _set_aside(staging)
    downloads.mkdir(parents=True, exist_ok=True)
    try:
        for download in component.downloads:
            archive = downloads / download.filename
            _fetch(client, download, archive, on_progress)
            try:
                if component.kind == "msi":
                    _extract_msi(archive, staging)
                else:
                    _unpack(archive, staging, strip=component.strip, only=component.only)
            finally:
                archive.unlink(missing_ok=True)  # noqa: TID251 - setup's own download, unpacked
        if not (staging / component.check).is_file():
            raise InstallError(f"{component.name}: {component.check} is not in the archive")
        marks = "\n".join(d.sha256 for d in component.downloads)
        (staging / MARK).write_text(marks + "\n", encoding="utf-8")
        _rename_when_free(staging, folder)
    except BaseException:
        _set_aside(staging)
        raise


def _fetch(client: Any, download: Download, target: Path, on_progress: Progress | None) -> None:
    """One file, HTTPS on every hop, never past its pinned size, checked before it is kept."""
    import httpx

    target.unlink(missing_ok=True)  # noqa: TID251 - setup's own unfinished download
    for attempt in (1, 2):
        try:
            _stream(client, download, target, on_progress)
            break
        except httpx.TransportError as exc:
            target.unlink(missing_ok=True)  # noqa: TID251 - setup's own unfinished download
            if attempt == 2:
                raise InstallError(f"{download.filename} could not be fetched ({exc}); run "
                                   "setup again to continue") from exc  # fmt: skip
        except BaseException:
            target.unlink(missing_ok=True)  # noqa: TID251 - setup's own unfinished download
            raise
    if target.stat().st_size != download.size or _sha256(target) != download.sha256:
        target.unlink(missing_ok=True)  # noqa: TID251 - a file that does not match its pin
        raise InstallError(f"{download.filename} does not match its pin (size or SHA-256); "
                           "it was removed and nothing was installed from it")  # fmt: skip


def _stream(client: Any, download: Download, target: Path, on_progress: Progress | None) -> None:
    with client.stream("GET", download.url) as response:
        for hop in [*response.history, response]:
            if hop.url.scheme != "https":
                raise InstallError(f"{download.filename}: a hop was not https ({hop.url.host}); "
                                   "refused")  # fmt: skip
        if response.status_code != 200:
            raise InstallError(f"{download.filename}: the server answered "
                               f"{response.status_code}")  # fmt: skip
        done = 0
        with target.open("wb") as handle:
            for chunk in response.iter_bytes(1 << 20):
                done += len(chunk)
                if done > download.size:
                    raise InstallError(f"{download.filename} is larger than its pinned "
                                       f"{download.size:,} bytes; refused")  # fmt: skip
                handle.write(chunk)
                if on_progress:
                    on_progress(download.filename, done, download.size)


def _unpack(archive: Path, destination: Path, *, strip: str,
            only: tuple[str, ...] | None) -> None:  # fmt: skip
    """Every member under ``strip``, refusing one that would land outside ``destination``."""
    try:
        source = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise InstallError(f"{archive.name} is not a readable archive") from exc
    with source:
        members = []
        for info in source.infolist():
            name = info.filename
            relative = name[len(strip) :] if name.startswith(strip) else None
            if relative is None:
                raise InstallError(f"{archive.name} holds {name!r}, outside {strip!r}")
            if relative == "" and info.is_dir():
                continue
            parts = PurePosixPath(relative).parts
            if (relative.startswith("/") or "\\" in relative
                    or any(p in ("..", "") or ":" in p for p in parts)):  # fmt: skip
                raise InstallError(f"{archive.name} holds {name!r}, which would land outside "
                                   "its folder; refused")  # fmt: skip
            if info.is_dir() or (only is not None and relative not in only):
                continue
            members.append((info, parts))
        destination.mkdir(parents=True, exist_ok=True)
        for info, parts in members:
            target = destination.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(info) as read, target.open("wb") as write:
                while block := read.read(1 << 20):
                    write.write(block)


def _extract_msi(msi: Path, target: Path) -> None:
    """An administrative extract (``msiexec /a``): the files only, nothing registered with
    Windows, no administrator; msiexec from System32, never PATH."""
    import subprocess

    from vesper.core.binaries import resolve_binary

    try:
        command = [str(resolve_binary("msiexec")), "/a", str(msi), "/qn", f"TARGETDIR={target}"]
        done = subprocess.run(command, capture_output=True, timeout=MSI_TIMEOUT_S,
                              creationflags=_NO_WINDOW, check=False)  # fmt: skip
    except subprocess.TimeoutExpired as exc:
        raise InstallError(f"{msi.name} was still unpacking after {MSI_TIMEOUT_S // 60} "
                           "minutes; run setup again") from exc  # fmt: skip
    if done.returncode not in (0, 3010):  # 3010: done, a restart suggested (not needed here)
        raise InstallError(f"{msi.name} could not be unpacked (msiexec {done.returncode})")


# ------------------------------------------------------------------ the voice files
def _voice_pins() -> tuple:
    return tuple(p for p in voice_pins() if p.url)  # a file placed by hand is never setup's


def _voice_file(home: Path, pin: Any) -> Path:
    return home / "tools" / "models" / pin.relative


def _fetch_voice(pins: tuple) -> None:
    """``core/speech``'s own fetch: through ``web.download``, each file checked against its pin."""
    from vesper.core import speech

    try:
        speech.setup_models(pins=pins)
    except speech.SpeechModelError as exc:
        raise InstallError(f"voice: {exc}") from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _set_aside(path: Path) -> None:
    """Setup's own half-unpacked folder, from a run that stopped: to the Recycle Bin."""
    if path.exists():
        from send2trash import send2trash

        send2trash(str(path))


def _rename_when_free(source: Path, target: Path) -> None:
    for _ in range(RENAME_TRIES):
        try:
            source.rename(target)
            return
        except PermissionError:
            time.sleep(0.5)
    raise InstallError(f"{source.name} is still held by another program (a virus scan?); run "
                       "setup again")  # fmt: skip


# ------------------------------------------------------------------ checking again
def verify(chosen: Iterable[Component], home: Path) -> dict[str, str]:
    """Each component checked again: files hashed against their pins; an unpacked folder by its
    mark and its check file (its archive was hashed when it was installed)."""
    found: dict[str, str] = {}
    for component in chosen:
        current = state_of(component, home)
        if current == "missing":
            found[component.name] = "missing"
        elif current == "in place":
            found[component.name] = "in place (put there by hand; setup did not check it)"
        elif component.kind == "file":
            target = home / component.folder / component.check
            ok = target.is_file() and _sha256(target) == component.downloads[0].sha256
            found[component.name] = "verified" if ok else "changed since it was installed"
        elif component.kind == "embedder":
            found[component.name] = _verify_embedder(home)
        elif component.kind == "voice":
            found[component.name] = _verify_voice(home)
        else:
            found[component.name] = ("verified" if current == "installed"
                                     else "changed since it was installed")  # fmt: skip
    return found


def _verify_embedder(home: Path) -> str:
    from vesper.triage import embed

    directory = _embedder_dir(home)
    try:
        for model_file in embed.FILES:
            model_file.verify(directory / model_file.path)
    except Exception:  # noqa: BLE001 - any failure is "changed"; the message is the result
        return "changed since it was installed"
    return "verified"


def _verify_voice(home: Path) -> str:
    from vesper.core import speech

    for pin in _voice_pins():
        path = _voice_file(home, pin)
        if not path.is_file() or speech._digest(path, pin) != pin.digest:  # noqa: SLF001 - speech's own pin rule
            return "changed since it was installed"
    return "verified"
