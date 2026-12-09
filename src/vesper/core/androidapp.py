"""vesper's Android wrapper, built on this laptop (E6, 2026-12-09; documents/android-wrapper.md).

A thin installed app around the page the phone already uses (W13): a quick settings tile and the
phone's assistant gesture open the capture box, the icon opens the page, and one shortcut opens
the battery settings where the owner lets the browser that carries vesper's notifications run
unrestricted. The share target, offline capture and push are the installed page's own. The app
holds **no permission**, not even the internet, and no logic: it hands the phone's browser the
page's own addresses on the owner's tailnet.

**The kit** (``setup``): Microsoft's OpenJDK 21 and Google's Android build-tools 36.1 and
platform 36, each pinned here by size and SHA-256 (Google's index gives SHA-1, Microsoft's page
SHA-256; both were checked when these pins were written), fetched through ``web.download`` (the
egress gate on every hop, no signed redirect needed) or taken from archives already on the
laptop (``archives_from``), and unpacked into ``tools/android`` member by member (nothing outside
its folder). No Gradle, no Android Studio, no library: aapt2, javac, d8, zipalign and apksigner.

**The build** (``build``): the tailnet name is written into the app at build time (never
committed), the app signed with a key made once on this laptop (``data/phone/app/signing.p12``,
its password in the vault as ``SIGNING_SECRET``, handed to the tools only in an environment
variable), and kept as ``data/phone/app/vesper.apk`` with ``build.json`` (name, version, size,
SHA-256). The page hands it only to a phone of the name it was built for (``apk_for``);
installing it is the owner's.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from xml.sax.saxutils import escape

SOURCES = Path(__file__).resolve().parents[1] / "api" / "android_app"
ICON = Path(__file__).resolve().parents[1] / "api" / "static" / "icon-192.png"
PACKAGE = "dev.vesper.phone"
MIN_SDK, TARGET_SDK = 26, 36  # Android 8 (tiles and shortcuts) up; Android 16's rules
SIGNING_SECRET = "android_signing_password"  # noqa: S105 - the vault's name for it
PASSWORD_ENV = "VESPER_ANDROID_SIGNING"  # noqa: S105 - a variable's name, not a value
ALIAS = "vesper"
STEP_TIMEOUT_S = 300


class AppError(RuntimeError):
    """The kit or a build step said no: the words say which and why."""


@dataclass(frozen=True, slots=True)
class Archive:
    name: str  # the folder under tools/android
    url: str
    size: int
    sha256: str
    strip: str  # the archive's own top folder
    only: tuple[str, ...] | None = None  # the members kept (relative to ``strip``); None: all
    check: str = ""  # a file that must be there once unpacked

    @property
    def filename(self) -> str:
        return self.url.rsplit("/", 1)[-1]


ARCHIVES: tuple[Archive, ...] = (
    Archive("jdk", "https://aka.ms/download-jdk/microsoft-jdk-21.0.13.1-1-windows-x64.zip",
            202_060_375, "206e1fff36e6651cf3317901f185b66e755b4a4cbac916260b3595444deb5452",
            "jdk-21.0.13.1+2/", None, "bin/javac.exe"),
    Archive("build-tools", "https://dl.google.com/android/repository/build-tools_r36.1_windows.zip",
            59_366_211, "23189d2d52b40a070a05e9cf7e497c9563f67fee76902e8fd3135ef29ef4dbeb",
            "android-16/", None, "lib/d8.jar"),
    Archive("platform", "https://dl.google.com/android/repository/platform-36_r02.zip",
            65_878_410, "37607369a28c5b640b3a7998868d45898ebcb777565a0e85f9acf36f29631d2e",
            "android-36/", ("android.jar",), "android.jar"),
)  # fmt: skip
_MARK = ".pinned"  # holds the archive's SHA-256 once unpacked whole


def kit_dir() -> Path:
    from vesper.core.paths import tools_dir

    return tools_dir() / "android"


def app_dir() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "phone" / "app"


# ------------------------------------------------------------------ the kit
def installed(archive: Archive) -> bool:
    folder = kit_dir() / archive.name
    try:
        marked = (folder / _MARK).read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return marked == archive.sha256 and (folder / archive.check).is_file()


def problems() -> list[str]:
    return [f"{a.name} is not set up: type `vesper remote app setup`"
            for a in ARCHIVES if not installed(a)]  # fmt: skip


def extract(archive: Path, destination: Path, *, strip: str,
            only: tuple[str, ...] | None = None) -> int:  # fmt: skip
    """Unpack the members under ``strip`` into ``destination`` (made new), refusing any member
    that is outside ``strip`` or would land outside ``destination``. Returns the files written."""
    written = 0
    with zipfile.ZipFile(archive) as source:
        members = []
        for info in source.infolist():
            if not info.filename.startswith(strip):
                raise AppError(f"{archive.name} holds {info.filename!r}, outside {strip}")
            relative = info.filename[len(strip) :]
            parts = PurePosixPath(relative).parts
            if (relative.startswith("/") or any(p in ("..", "") or ":" in p for p in parts)
                    or "\\" in relative):  # fmt: skip
                if info.is_dir() and relative == "":
                    continue
                raise AppError(f"{archive.name} holds {info.filename!r}, which would land "
                               "outside its folder")  # fmt: skip
            if info.is_dir() or (only is not None and relative not in only):
                continue
            members.append((info, parts))
        destination.mkdir(parents=True)
        for info, parts in members:
            target = destination.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(info) as read, target.open("xb") as write:
                shutil.copyfileobj(read, write, 1 << 20)
            written += 1
    return written


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _set_aside(path: Path) -> None:
    """A half-unpacked folder of vesper's own, from a run that stopped: to the Recycle Bin."""
    if path.exists():
        from send2trash import send2trash

        send2trash(str(path))


RENAME_TRIES = 40  # half a second apart: Windows' virus scan holds new programs a moment


def _rename_when_free(source: Path, target: Path) -> None:
    """Rename a folder just unpacked, waiting while Windows' virus scan still holds it (found
    live: the JDK's folder was refused, WinError 5, straight after unpacking)."""
    for _ in range(RENAME_TRIES):
        try:
            source.rename(target)
            return
        except PermissionError:
            time.sleep(0.5)
    raise AppError(f"{source.name} is still held by another program (a virus scan?) after "
                   f"{RENAME_TRIES // 2} s; type `vesper remote app setup` again")  # fmt: skip


def setup(client: Any = None, resolve: Any = None, *,
          archives_from: Path | None = None) -> list[str]:  # fmt: skip
    """Fetch, check and unpack every archive not yet in place; returns the names set up now.
    An archive already in ``archives_from`` is used when it matches its pin, so nothing is
    fetched twice. A file that does not match its pin installs nothing."""
    from vesper.capabilities.tools import web

    kit = kit_dir()
    done: list[str] = []
    owned = client is None
    for archive in ARCHIVES:
        if installed(archive):
            continue
        local = archives_from / archive.filename if archives_from is not None else None
        fetched = None
        if local is not None and local.is_file():
            source = local
        else:
            downloads = kit / "downloads"
            downloads.mkdir(parents=True, exist_ok=True)
            fetched = source = downloads / archive.filename
            fetched.unlink(missing_ok=True)  # an earlier, unfinished fetch of vesper's own
            if client is None:
                client = web.open_client("*/*")
            web.download(client, archive.url, fetched, max_bytes=archive.size, resolve=resolve,
                         what=archive.filename)  # fmt: skip
        try:
            if source.stat().st_size != archive.size or _sha256(source) != archive.sha256:
                raise AppError(f"{archive.name}: {archive.filename} does not match its pin; "
                               "nothing was installed")  # fmt: skip
            partial = kit / f"{archive.name}.partial"
            _set_aside(partial)
            extract(source, partial, strip=archive.strip, only=archive.only)
            (partial / _MARK).write_text(archive.sha256 + "\n", encoding="utf-8")
            if not (partial / archive.check).is_file():
                raise AppError(f"{archive.name}: {archive.check} is missing from the archive")
            _set_aside(kit / archive.name)
            _rename_when_free(partial, kit / archive.name)
        finally:
            if fetched is not None:
                fetched.unlink(missing_ok=True)  # vesper's own download, unpacked or refused
        done.append(archive.name)
    if owned and client is not None:
        client.close()
    return done


# ------------------------------------------------------------------ the build
@dataclass(frozen=True, slots=True)
class Built:
    apk: Path
    host: str
    version_code: int
    size: int
    sha256: str
    built_at: float


def _record() -> Path:
    return app_dir() / "build.json"


def current() -> Built | None:
    try:
        data = json.loads(_record().read_text(encoding="utf-8"))
        return Built(app_dir() / "vesper.apk", str(data["host"]), int(data["version_code"]),
                     int(data["size"]), str(data["sha256"]), float(data["built_at"]))  # fmt: skip
    except (OSError, ValueError, KeyError, TypeError):
        return None


def apk_for(host: str) -> Path | None:
    """The app built for this tailnet name, only while it is still the file that was built."""
    built = current()
    if built is None or built.host != host or not built.apk.is_file():
        return None
    if built.apk.stat().st_size != built.size or _sha256(built.apk) != built.sha256:
        return None
    return built.apk


def _run(args: list[str], env: dict[str, str]) -> None:
    """One build step: the program by its absolute path, no shell, its output read for why."""
    try:
        done = subprocess.run(  # noqa: S603 - pinned programs from KNOWN_BINARIES, no shell
            args, env={**os.environ, **env}, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=STEP_TIMEOUT_S, check=False)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AppError(f"{Path(args[0]).stem} could not run ({error})") from None
    if done.returncode != 0:
        said = (done.stderr or done.stdout or "").strip().splitlines()
        tail = " / ".join(said[-3:])[:600]
        raise AppError(f"{Path(args[0]).stem} stopped ({done.returncode}): {tail}")


def _password(vault: Any, keystore: Path) -> tuple[str, bool]:
    """(the signing password, whether the key is still to be made)."""
    if keystore.is_file():
        if not vault.has(SIGNING_SECRET):
            raise AppError(
                f"the app's signing key is here but its password is not in the vault "
                f"({SIGNING_SECRET}); without it no update can be signed. Move "
                f"{keystore.name} aside only if you mean to uninstall the app on the phone"
            )
        return vault.require([SIGNING_SECRET])[SIGNING_SECRET].reveal(), False
    if vault.has(SIGNING_SECRET):
        return vault.require([SIGNING_SECRET])[SIGNING_SECRET].reveal(), True
    password = secrets.token_urlsafe(32)
    vault.set(SIGNING_SECRET, password)
    return password, True


def build(host: str, *, run: Callable[[list[str], dict[str, str]], None] | None = None,
          vault: Any = None, clock: Callable[[], float] = time.time) -> Built:  # fmt: skip
    """Build, sign and keep the app for this tailnet name (``vesper remote app build``)."""
    from vesper.api import remote
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        host = remote.tailnet_name(host)
    except remote.SettingsError as error:
        raise AppError(str(error)) from None
    missing = problems()
    if missing:
        raise AppError("; ".join(missing))
    try:
        java, javac, keytool, aapt2, zipalign = (
            resolve_binary(n)
            for n in ("android_java", "android_javac", "android_keytool", "aapt2", "zipalign")
        )
    except BinaryUnavailableError as error:
        raise AppError(f"{error}; type `vesper remote app setup`") from None
    kit = kit_dir()
    android_jar = kit / "platform" / "android.jar"
    lib = kit / "build-tools" / "lib"
    d8, apksigner = lib / "d8.jar", lib / "apksigner.jar"
    run = run or _run
    if vault is None:
        from vesper.safety.secrets import SecretsVault

        vault = SecretsVault()
    out = app_dir()
    out.mkdir(parents=True, exist_ok=True)
    keystore = out / "signing.p12"
    before = current()
    version = (before.version_code + 1) if before is not None else 1
    java_env = {"JAVA_HOME": str(kit / "jdk")}
    with tempfile.TemporaryDirectory(prefix="vesper-android-") as scratch:
        work = Path(scratch)
        res = work / "res"
        shutil.copytree(SOURCES / "res", res)
        (res / "values" / "page.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
            f'    <string name="page">https://{escape(host)}/</string>\n</resources>\n',
            encoding="utf-8")  # fmt: skip
        (res / "mipmap").mkdir()
        shutil.copyfile(ICON, res / "mipmap" / "icon.png")
        compiled, unsigned = work / "compiled.zip", work / "unsigned.apk"
        gen, classes, dex = work / "gen", work / "classes", work / "dex"
        for folder in (gen, classes, dex):
            folder.mkdir()
        run([str(aapt2), "compile", "--dir", str(res), "-o", str(compiled)], {})
        run([str(aapt2), "link", "-I", str(android_jar),
             "--manifest", str(SOURCES / "AndroidManifest.xml"),
             "--min-sdk-version", str(MIN_SDK), "--target-sdk-version", str(TARGET_SDK),
             "--version-code", str(version), "--version-name", f"1.{version}",
             "--java", str(gen), "-o", str(unsigned), str(compiled)], {})  # fmt: skip
        java_files = (*(SOURCES / "java").rglob("*.java"), *gen.rglob("*.java"))
        sources = sorted(str(p) for p in java_files)
        run([str(javac), "--release", "11", "-encoding", "UTF-8", "-Xlint:none", "-nowarn",
             "-classpath", str(android_jar), "-d", str(classes), *sources], java_env)  # fmt: skip
        class_files = sorted(str(p) for p in classes.rglob("*.class"))
        run([str(java), "-cp", str(d8), "com.android.tools.r8.D8", "--release",
             "--min-api", str(MIN_SDK), "--lib", str(android_jar), "--output", str(dex),
             *class_files], java_env)  # fmt: skip
        with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as apk:
            apk.write(dex / "classes.dex", "classes.dex")
        aligned, signed = work / "aligned.apk", work / "signed.apk"
        run([str(zipalign), "-p", "-f", "4", str(unsigned), str(aligned)], {})
        password, make_key = _password(vault, keystore)
        secret_env = {**java_env, PASSWORD_ENV: password}
        if make_key:
            run([str(keytool), "-genkeypair", "-keystore", str(keystore), "-storetype", "PKCS12",
                 "-alias", ALIAS, "-keyalg", "RSA", "-keysize", "3072", "-validity", "10000",
                 "-dname", "CN=vesper", "-storepass:env", PASSWORD_ENV,
                 "-keypass:env", PASSWORD_ENV], secret_env)  # fmt: skip
        run([str(java), "-jar", str(apksigner), "sign", "--ks", str(keystore),
             "--ks-key-alias", ALIAS, "--ks-pass", f"env:{PASSWORD_ENV}",
             "--out", str(signed), str(aligned)], secret_env)  # fmt: skip
        run([str(java), "-jar", str(apksigner), "verify", str(signed)], java_env)
        apk = out / "vesper.apk"
        signed.replace(apk)  # vesper's own build output, replaced by the newer build
    built = Built(apk, host, version, apk.stat().st_size, _sha256(apk), clock())
    record = {k: v for k, v in asdict(built).items() if k != "apk"}
    temporary = _record().with_suffix(".json.tmp")
    temporary.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(_record())
    return built
