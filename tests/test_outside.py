"""``vesper setup --outside``: what vesper put outside its folder, by name, never a value."""

from pathlib import Path
from types import SimpleNamespace

from vesper.core import outside


def nothing(**kw):
    base = dict(vault_names=lambda: [], browsers=lambda: [], signin=lambda: None,
                core_signin=lambda: None, stays=lambda: False, local=None, profile=None,
                grant=lambda: None, served=lambda: None)  # fmt: skip
    base.update(kw)
    return base


def test_a_clean_machine_has_nothing_outside(tmp_path):
    assert outside.read(**nothing(local=tmp_path / "local", profile=tmp_path / "me")) == []


def test_every_kind_is_found_with_the_command_that_removes_it(tmp_path):
    local, me = tmp_path / "local", tmp_path / "me"
    (local / "vesper" / "agents" / "abc").mkdir(parents=True)
    (local / "vesper" / "demo" / "20261213-101500").mkdir(parents=True)
    (me / ".vscode" / "extensions" / "eswaroy.vesper-0.3.0").mkdir(parents=True)
    found = outside.read(**nothing(
        vault_names=lambda: ["gemini_api_key", "groq_api_key"],
        browsers=lambda: ["Chrome", "Edge"], signin=lambda: "x", core_signin=lambda: "y",
        stays=lambda: True, local=local, profile=me, grant=lambda: SimpleNamespace(),
        served=lambda: "https://laptop.example.ts.net"))  # fmt: skip
    removes = {f.remove for f in found}
    assert "vesper secrets rm gemini_api_key" in removes
    assert "vesper secrets rm groq_api_key" in removes
    assert "vesper browser remove" in removes
    assert "vesper remote startup off" in removes
    assert "vesper core startup off" in removes
    assert "vesper remote stay off" in removes
    assert "vesper google revoke" in removes
    assert "code --uninstall-extension eswaroy.vesper" in removes
    assert "tailscale serve --https=443 off" in removes
    assert any(str(local / "vesper") in f.where and "demo" in f.what for f in found)


def test_no_value_is_ever_read_from_the_vault(tmp_path):
    calls: list[str] = []

    class Vault:
        def names(self):
            calls.append("names")
            return [SimpleNamespace(name="kaggle_key", present=True),
                    SimpleNamespace(name="stale", present=False)]  # fmt: skip

        def require(self, names):  # pragma: no cover - must never be called
            raise AssertionError("a value was asked for")

    found = outside.read(**nothing(vault_names=outside.vault_names(Vault), local=tmp_path,
                                   profile=tmp_path))  # fmt: skip
    assert [f.remove for f in found] == ["vesper secrets rm kaggle_key"]
    assert calls == ["names"]


def test_a_reader_that_fails_is_said_and_the_rest_still_read(tmp_path):
    def broken():
        raise OSError("locked")

    found = outside.read(**nothing(vault_names=broken, browsers=lambda: ["Chrome"],
                                   local=tmp_path, profile=tmp_path))  # fmt: skip
    assert any("could not be read" in f.what and f.remove == "" for f in found)
    assert any(f.remove == "vesper browser remove" for f in found)


def test_the_real_readers_run_on_a_scratch_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "me"))
    found = outside.read(vault_names=lambda: [], browsers=lambda: [], signin=lambda: None,
                         core_signin=lambda: None, served=lambda: None)  # fmt: skip
    assert all(isinstance(f.what, str) for f in found)
    assert not Path(tmp_path / "local").exists()  # reading makes nothing
