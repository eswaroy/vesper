"""E6: vesper's Android wrapper (core/androidapp.py, api/android_app/, `vesper remote app`).

The build is driven by a stand-in for the toolchain here; a real build runs only with
VESPER_TEST_ANDROID=1 (it needs the kit in tools/android, which `vesper remote app setup`
fetches). No test reaches the network, the owner's vault or the owner's data folder.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
from pathlib import Path

import pytest

from vesper.core import androidapp, binaries

SOURCES = Path(androidapp.SOURCES)
HOST = "laptop.tail1234.ts.net"


# ------------------------------------------------------------------ what the app is
def test_the_app_asks_for_no_permission_and_answers_the_assistant_gesture():
    manifest = (SOURCES / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert "uses-permission" not in manifest  # not even the internet
    assert 'package="dev.vesper.phone"' in manifest
    assert "android.intent.action.ASSIST" in manifest
    assert "android.intent.category.DEFAULT" in manifest
    assert "android.service.quicksettings.action.QS_TILE" in manifest
    assert "BIND_QUICK_SETTINGS_TILE" in manifest
    # Every component with an intent filter says whether it is exported (Android 12 and later).
    assert manifest.count('android:exported="true"') == 2


def test_the_app_has_no_logic_of_its_own_and_never_reaches_the_network():
    code = "\n".join(p.read_text(encoding="utf-8") for p in SOURCES.rglob("*.java"))
    for forbidden in ("java.net", "HttpURLConnection", "WebView", "Socket", "okhttp",
                      "SharedPreferences", "openFileOutput", "http://"):  # fmt: skip
        assert forbidden not in code
    # Only the page's own address, written in at build time, is ever opened.
    assert "R.string.page" in code
    assert "https://" not in code


def test_no_tailnet_name_is_committed_with_the_app():
    for path in SOURCES.rglob("*"):
        if path.is_file():
            assert ".ts.net" not in path.read_text(encoding="utf-8", errors="replace")


# ------------------------------------------------------------------ the pinned kit
def test_every_archive_is_pinned_by_size_and_sha256_at_a_fixed_https_address():
    names = set()
    for archive in androidapp.ARCHIVES:
        names.add(archive.name)
        assert archive.url.startswith(("https://dl.google.com/android/repository/",
                                       "https://aka.ms/download-jdk/"))  # fmt: skip
        assert re.fullmatch(r"[0-9a-f]{64}", archive.sha256)
        assert archive.size > 1_000_000
        assert archive.strip.endswith("/")
    assert names == {"jdk", "build-tools", "platform"}


def _zip(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as f:
        for name, data in members.items():
            f.writestr(name, data)
    return path


def test_extraction_strips_the_top_folder_and_keeps_only_what_is_asked(tmp_path):
    archive = _zip(tmp_path / "a.zip", {"top/android.jar": b"jar", "top/other/x.txt": b"x",
                                        "top/": b""})  # fmt: skip
    out = tmp_path / "out"
    count = androidapp.extract(archive, out, strip="top/", only=("android.jar",))
    assert count == 1
    assert (out / "android.jar").read_bytes() == b"jar"
    assert not (out / "other").exists()


@pytest.mark.parametrize("bad", ["top/../evil.txt", "top/C:/evil.txt", "top//abs.txt",
                                 "elsewhere/x.txt"])  # fmt: skip
def test_extraction_refuses_a_member_that_would_land_outside_its_folder(tmp_path, bad):
    archive = _zip(tmp_path / "a.zip", {"top/ok.txt": b"ok", bad: b"evil"})
    with pytest.raises(androidapp.AppError):
        androidapp.extract(archive, tmp_path / "out", strip="top/")
    assert not (tmp_path / "evil.txt").exists()


def _stand_in_kit(monkeypatch, tmp_path) -> dict[str, Path]:
    """Three small archives shaped like the real ones, pinned in place of the real pins."""
    folder = tmp_path / "archives"
    folder.mkdir()
    made = {
        "jdk": {"jdk-x/bin/java.exe": b"java", "jdk-x/bin/javac.exe": b"javac",
                "jdk-x/bin/keytool.exe": b"keytool"},
        "build-tools": {"android-16/aapt2.exe": b"aapt2", "android-16/zipalign.exe": b"z",
                        "android-16/lib/d8.jar": b"d8", "android-16/lib/apksigner.jar": b"s"},
        "platform": {"android-36/android.jar": b"android", "android-36/data/big.bin": b"big"},
    }  # fmt: skip
    archives, paths = [], {}
    for real in androidapp.ARCHIVES:
        path = _zip(folder / real.filename, made[real.name])
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        top = next(iter(made[real.name])).split("/")[0] + "/"
        archives.append(androidapp.Archive(real.name, real.url, path.stat().st_size, digest,
                                           top, real.only, real.check))  # fmt: skip
        paths[real.name] = path
    monkeypatch.setattr(androidapp, "ARCHIVES", tuple(archives))
    monkeypatch.setattr(androidapp, "kit_dir", lambda: tmp_path / "tools" / "android")
    return paths


def test_setup_installs_each_archive_once_from_archives_already_here(monkeypatch, tmp_path):
    _stand_in_kit(monkeypatch, tmp_path)
    assert len(androidapp.problems()) == 3
    done = androidapp.setup(archives_from=tmp_path / "archives", client=_no_network())
    assert done == ["jdk", "build-tools", "platform"]
    kit = tmp_path / "tools" / "android"
    assert (kit / "jdk" / "bin" / "javac.exe").read_bytes() == b"javac"
    assert (kit / "build-tools" / "lib" / "d8.jar").is_file()
    assert (kit / "platform" / "android.jar").is_file()
    assert not (kit / "platform" / "data").exists()  # only android.jar is kept
    assert androidapp.problems() == []
    assert androidapp.setup(archives_from=tmp_path / "archives", client=_no_network()) == []


def test_a_folder_held_for_a_moment_after_unpacking_is_waited_for(monkeypatch, tmp_path):
    # Found live: Windows' virus scan holds a folder of new programs for a moment, and renaming
    # it straight away was refused (WinError 5).
    _stand_in_kit(monkeypatch, tmp_path)
    real, refusals = Path.rename, []

    def rename(self, target):
        if self.name.endswith(".partial") and len(refusals) < 3:
            refusals.append(self.name)
            raise PermissionError(5, "Access is denied")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    monkeypatch.setattr(androidapp.time, "sleep", lambda s: None)
    assert androidapp.setup(archives_from=tmp_path / "archives", client=_no_network())
    assert len(refusals) == 3 and androidapp.problems() == []


def test_a_folder_held_for_too_long_is_said_not_left_half_done(monkeypatch, tmp_path):
    _stand_in_kit(monkeypatch, tmp_path)

    def rename(self, target):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(Path, "rename", rename)
    monkeypatch.setattr(androidapp.time, "sleep", lambda s: None)
    with pytest.raises(androidapp.AppError, match="held"):
        androidapp.setup(archives_from=tmp_path / "archives", client=_no_network())
    assert not (tmp_path / "tools" / "android" / "jdk").exists()


def test_an_archive_that_does_not_match_its_pin_installs_nothing(monkeypatch, tmp_path):
    paths = _stand_in_kit(monkeypatch, tmp_path)
    with zipfile.ZipFile(paths["platform"], "a") as f:
        f.writestr("android-36/extra.txt", b"tampered")
    with pytest.raises(androidapp.AppError, match="platform"):
        androidapp.setup(archives_from=tmp_path / "archives", client=_no_network())
    assert not (tmp_path / "tools" / "android" / "platform").exists()


def test_setup_fetches_a_missing_archive_through_vespers_download(monkeypatch, tmp_path):
    paths = _stand_in_kit(monkeypatch, tmp_path)
    fetched = []

    def download(client, url, destination, *, max_bytes, resolve=None, what="file", **_):
        name = next(a.name for a in androidapp.ARCHIVES if a.url == url)
        fetched.append((name, max_bytes))
        Path(destination).write_bytes(paths[name].read_bytes())
        return type("Got", (), {"sha256": hashlib.sha256(paths[name].read_bytes()).hexdigest(),
                                "size": paths[name].stat().st_size})()  # fmt: skip

    from vesper.capabilities.tools import web

    monkeypatch.setattr(web, "download", download)
    assert androidapp.setup(client=object()) == ["jdk", "build-tools", "platform"]
    assert [n for n, _ in fetched] == ["jdk", "build-tools", "platform"]
    assert all(cap == a.size for (_, cap), a in zip(fetched, androidapp.ARCHIVES, strict=True))
    assert not list((tmp_path / "tools" / "android").glob("downloads/*.zip"))


def _no_network():
    class Refuse:
        def __getattr__(self, name):
            raise AssertionError("no network in this test")

    return Refuse()


# ------------------------------------------------------------------ the build
class FakeVault:
    def __init__(self, values=None):
        self.values = dict(values or {})

    def has(self, name):
        return name in self.values

    def set(self, name, value):
        self.values[name] = value

    def require(self, names):
        from vesper.safety.secrets import SecretValue

        return {n: SecretValue(self.values[n]) for n in names}


class FakeTools:
    """Stands in for aapt2, javac, d8, zipalign, keytool and apksigner: writes what each would."""

    def __init__(self):
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, args, env):
        self.calls.append((list(args), dict(env)))
        program = Path(args[0]).name
        flags = dict(zip(args, args[1:], strict=False))
        if program == "aapt2.exe" and args[1] == "compile":
            Path(flags["-o"]).write_bytes(b"compiled")
        elif program == "aapt2.exe" and args[1] == "link":
            gen = Path(flags["--java"]) / "dev" / "vesper" / "phone"
            gen.mkdir(parents=True)
            (gen / "R.java").write_text("package dev.vesper.phone; class R {}", encoding="utf-8")
            with zipfile.ZipFile(flags["-o"], "w") as f:
                f.writestr("AndroidManifest.xml", b"binary manifest")
        elif program == "javac.exe":
            out = Path(flags["-d"]) / "dev" / "vesper" / "phone"
            out.mkdir(parents=True)
            (out / "Open.class").write_bytes(b"class")
        elif program == "java.exe" and "com.android.tools.r8.D8" in args:
            (Path(flags["--output"]) / "classes.dex").write_bytes(b"dex")
        elif program == "zipalign.exe":
            Path(args[-1]).write_bytes(Path(args[-2]).read_bytes())
        elif program == "keytool.exe":
            Path(flags["-keystore"]).write_bytes(b"keystore")
        elif program == "java.exe" and "sign" in args:
            Path(flags["--out"]).write_bytes(Path(args[-1]).read_bytes())

    def programs(self):
        out = []
        for args, _ in self.calls:
            name = Path(args[0]).name
            if name == "java.exe":
                name = "d8" if "com.android.tools.r8.D8" in args else "apksigner " + args[3]
            elif name == "aapt2.exe":
                name = "aapt2 " + args[1]
            out.append(name)
        return out


@pytest.fixture
def kit(monkeypatch, tmp_path):
    kit = tmp_path / "tools" / "android"
    for relative in ("jdk/bin/java.exe", "jdk/bin/javac.exe", "jdk/bin/keytool.exe",
                     "build-tools/aapt2.exe", "build-tools/zipalign.exe",
                     "build-tools/lib/d8.jar", "build-tools/lib/apksigner.jar",
                     "platform/android.jar"):  # fmt: skip
        (kit / relative).parent.mkdir(parents=True, exist_ok=True)
        (kit / relative).write_bytes(b"x")
    monkeypatch.setattr(androidapp, "kit_dir", lambda: kit)
    monkeypatch.setattr(androidapp, "problems", lambda: [])
    for name, relative in (("android_java", "jdk/bin/java.exe"),
                           ("android_javac", "jdk/bin/javac.exe"),
                           ("android_keytool", "jdk/bin/keytool.exe"),
                           ("aapt2", "build-tools/aapt2.exe"),
                           ("zipalign", "build-tools/zipalign.exe")):  # fmt: skip
        monkeypatch.setitem(binaries.KNOWN_BINARIES, name, lambda r=relative: kit / r)
    monkeypatch.setattr(androidapp, "app_dir", lambda: tmp_path / "data" / "phone" / "app")
    return kit


def test_a_build_runs_the_toolchain_in_order_and_keeps_the_signed_app(kit, tmp_path):
    tools, vault = FakeTools(), FakeVault()
    built = androidapp.build(HOST, run=tools, vault=vault)
    assert tools.programs() == ["aapt2 compile", "aapt2 link", "javac.exe", "d8",
                                "zipalign.exe", "keytool.exe", "apksigner sign",
                                "apksigner verify"]  # fmt: skip
    assert built.host == HOST and built.version_code == 1
    assert built.apk == tmp_path / "data" / "phone" / "app" / "vesper.apk"
    with zipfile.ZipFile(built.apk) as f:
        assert f.read("classes.dex") == b"dex"
    assert built.sha256 == hashlib.sha256(built.apk.read_bytes()).hexdigest()
    kept = json.loads((built.apk.parent / "build.json").read_text(encoding="utf-8"))
    assert kept["host"] == HOST and kept["version_code"] == 1 and kept["sha256"] == built.sha256
    assert androidapp.current() == built


def test_the_page_address_is_written_in_at_build_time(kit, monkeypatch):
    seen = {}
    tools = FakeTools()

    def run(args, env):
        if Path(args[0]).name == "aapt2.exe" and args[1] == "compile":
            res = Path(args[args.index("--dir") + 1])
            seen["page"] = (res / "values" / "page.xml").read_text(encoding="utf-8")
            seen["icon"] = (res / "mipmap" / "icon.png").read_bytes()[:8]
        tools(args, env)

    androidapp.build(HOST, run=run, vault=FakeVault())
    assert f'<string name="page">https://{HOST}/</string>' in seen["page"]
    assert seen["icon"] == b"\x89PNG\r\n\x1a\n"


def test_the_signing_password_never_appears_in_a_command_line(kit):
    tools, vault = FakeTools(), FakeVault()
    androidapp.build(HOST, run=tools, vault=vault)
    password = vault.values[androidapp.SIGNING_SECRET]
    assert len(password) >= 32
    for args, _env in tools.calls:
        assert all(password not in a for a in args)
    keytool = next(c for c in tools.calls if Path(c[0][0]).name == "keytool.exe")
    assert keytool[1][androidapp.PASSWORD_ENV] == password
    assert "-storepass:env" in keytool[0]
    sign = next(c for c in tools.calls if "sign" in c[0])
    assert f"env:{androidapp.PASSWORD_ENV}" in sign[0]


def test_a_second_build_keeps_the_same_key_and_counts_up(kit):
    tools, vault = FakeTools(), FakeVault()
    androidapp.build(HOST, run=tools, vault=vault)
    password = vault.values[androidapp.SIGNING_SECRET]
    again = FakeTools()
    built = androidapp.build(HOST, run=again, vault=vault)
    assert "keytool.exe" not in again.programs()  # the same key, so the phone can update
    assert vault.values[androidapp.SIGNING_SECRET] == password
    assert built.version_code == 2


def test_a_key_whose_password_is_gone_is_refused_not_replaced(kit):
    androidapp.build(HOST, run=FakeTools(), vault=FakeVault())
    with pytest.raises(androidapp.AppError, match="password"):
        androidapp.build(HOST, run=FakeTools(), vault=FakeVault())


@pytest.mark.parametrize("bad", ["example.com", "laptop.ts.net/evil", "a<b>.ts.net", ""])
def test_a_build_for_anything_but_a_tailnet_name_is_refused(kit, bad):
    tools = FakeTools()
    with pytest.raises(androidapp.AppError):
        androidapp.build(bad, run=tools, vault=FakeVault())
    assert tools.calls == []


def test_a_failing_step_says_which_and_keeps_nothing(kit, tmp_path):
    def run(args, env):
        if Path(args[0]).name == "javac.exe":
            raise androidapp.AppError("javac stopped: error: cannot find symbol")
        FakeTools()(args, env)

    with pytest.raises(androidapp.AppError, match="javac"):
        androidapp.build(HOST, run=run, vault=FakeVault())
    assert not (tmp_path / "data" / "phone" / "app" / "vesper.apk").exists()


def test_a_build_without_the_kit_says_how_to_set_it_up(monkeypatch, tmp_path):
    monkeypatch.setattr(androidapp, "kit_dir", lambda: tmp_path / "nothing")
    with pytest.raises(androidapp.AppError, match="vesper remote app setup"):
        androidapp.build(HOST, run=FakeTools(), vault=FakeVault())


def test_the_app_is_handed_only_for_the_name_it_was_built_for(kit):
    built = androidapp.build(HOST, run=FakeTools(), vault=FakeVault())
    assert androidapp.apk_for(HOST) == built.apk
    assert androidapp.apk_for("other.tail1234.ts.net") is None
    built.apk.write_bytes(b"changed since")
    assert androidapp.apk_for(HOST) is None  # a file that is not what was built is not handed


# ------------------------------------------------------------------ the page hands it over
def test_the_phone_downloads_the_app_built_for_its_own_name(kit, monkeypatch):
    from vesper.api import phone, remote

    built = androidapp.build(HOST, run=FakeTools(), vault=FakeVault())
    monkeypatch.setattr(remote, "current", lambda: remote.Settings(HOST, "you@github", 0.0))
    status, body, kind, name = phone.android_app()
    assert status == 200 and body == built.apk.read_bytes()
    assert kind == "application/vnd.android.package-archive" and name == "vesper.apk"


def test_no_app_is_handed_when_none_was_built_or_remote_access_is_off(kit, monkeypatch):
    from vesper.api import phone, remote

    monkeypatch.setattr(remote, "current", lambda: remote.Settings(HOST, "you@github", 0.0))
    status, body, _, _ = phone.android_app()
    assert status == 404 and b"vesper remote app build" in body
    androidapp.build(HOST, run=FakeTools(), vault=FakeVault())
    monkeypatch.setattr(remote, "current", lambda: None)
    assert phone.android_app()[0] == 404
    monkeypatch.setattr(
        remote, "current", lambda: remote.Settings("other.tail9.ts.net", "you@github", 0.0)
    )
    status, body, _, _ = phone.android_app()
    assert status == 409 and b"vesper remote app build" in body


def test_only_an_unlocked_paired_phone_may_download_the_app():
    from vesper.api import remote

    settings = remote.turn_on(HOST, "owner@example.com", now=1000.0)
    headers = {
        "host": HOST,
        "x-forwarded-proto": "https",
        "origin": f"https://{HOST}",
        "tailscale-user-login": "owner@example.com",
        "sec-fetch-site": "same-origin",
    }
    assert remote.refusal("/api/phone/app", headers, remote.Pairing(), settings)[0] == 401
    pairing = remote.Pairing()
    token = pairing.pair(pairing.new_code()[0], settings.since)
    unlocked = {**headers, "x-vesper-token": token}
    assert remote.refusal("/api/phone/app", unlocked, pairing, settings) is None
    restarted = remote.Pairing()  # known, not unlocked: hands things in, nothing else
    assert remote.refusal("/api/phone/app", unlocked, restarted, settings)[0] == 423


# ------------------------------------------------------------------ the command
def test_status_says_what_is_missing_and_what_was_built(kit, monkeypatch, capsys):
    from vesper.cli import remote as cli

    assert cli.main_app(["status"]) == 0
    assert "not built yet" in capsys.readouterr().out
    androidapp.build(HOST, run=FakeTools(), vault=FakeVault())
    assert cli.main_app(["status"]) == 0
    out = capsys.readouterr().out
    assert HOST in out and "version 1" in out


def test_build_takes_the_name_remote_access_was_switched_on_with(kit, monkeypatch, capsys):
    from vesper.api import remote
    from vesper.cli import remote as cli

    made = {}
    monkeypatch.setattr(remote, "described", lambda: {"host": HOST, "on": False})
    monkeypatch.setattr(androidapp, "build", lambda host, **_: made.setdefault("host", host)
                        or None)  # fmt: skip
    monkeypatch.setattr(cli, "_built_line", lambda built: "built")
    assert cli.main_app(["build"]) == 0
    assert made["host"] == HOST


def test_build_with_no_name_known_says_how_to_give_one(kit, monkeypatch, capsys):
    from vesper.api import remote
    from vesper.cli import remote as cli

    monkeypatch.setattr(remote, "described", lambda: {"host": None, "on": False})
    assert cli.main_app(["build"]) == 1
    assert "--host" in capsys.readouterr().out


# ------------------------------------------------------------------ a real build (opt-in)
@pytest.mark.skipif(
    os.environ.get("VESPER_TEST_ANDROID") != "1",
    reason="set VESPER_TEST_ANDROID=1 after `vesper remote app setup`",
)
def test_a_real_build_makes_a_signed_app_that_asks_for_nothing(monkeypatch, tmp_path):
    import subprocess

    real_kit = Path(__file__).resolve().parents[1] / "tools" / "android"
    monkeypatch.setattr(androidapp, "kit_dir", lambda: real_kit)
    monkeypatch.setattr(androidapp, "app_dir", lambda: tmp_path / "app")
    built = androidapp.build("example-laptop.tail0000.ts.net", vault=FakeVault())
    badging = subprocess.run(  # noqa: S603 - the pinned aapt2 on vesper's own build
        [str(real_kit / "build-tools" / "aapt2.exe"), "dump", "badging", str(built.apk)],
        capture_output=True, text=True, check=True).stdout  # fmt: skip
    assert "package: name='dev.vesper.phone'" in badging
    assert "uses-permission" not in badging
    assert "targetSdkVersion:'36'" in badging
    with zipfile.ZipFile(io.BytesIO(built.apk.read_bytes())) as f:
        assert "classes.dex" in f.namelist()
