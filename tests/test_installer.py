"""The first-run installer (documents/first-run-plan.md): pinned components, the plan for a
machine, and safe downloads. No test reaches the network: every fetch is a MockTransport."""

import hashlib
import io
import re
import zipfile
from pathlib import Path

import httpx
import pytest

from vesper.core import components, installer
from vesper.core.components import Component, Download
from vesper.core.machine import Machine

REPO = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ the pins agree everywhere
def test_qwen_pins_are_the_local_models_own():
    from vesper.core import local_llm

    pinned = {v.file: (v.size, v.sha256) for v in local_llm.VARIANTS}
    for component in components.COMPONENTS:
        for download in component.downloads:
            if download.url.endswith(".gguf"):
                name = download.url.rsplit("/", 1)[-1]
                assert pinned[name] == (download.size, download.sha256)
                assert component.folder == f"models/{local_llm.MODEL_FOLDER}"


def test_ci_fetches_only_through_vesper_setup():
    # One list of pins (core/components.py): CI gets its tools the way a user does, so a workflow
    # holds no address or hash of its own that could drift from it.
    for workflow in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        text = workflow.read_text(encoding="utf-8")
        assert "releases/download" not in text, workflow.name
        assert "huggingface.co" not in text, workflow.name
        assert not re.search(r"\b(curl|wget|Invoke-WebRequest|iwr)\b", text), workflow.name
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert ci.count("vesper.cli.main setup --profile minimal --yes") == 2  # gates and tests


def test_every_download_is_pinned_and_https():
    for component in components.COMPONENTS:
        for download in component.downloads:
            assert download.url.startswith("https://")
            assert re.fullmatch(r"[0-9a-f]{64}", download.sha256)
            assert download.size > 0
            assert "/main/" not in download.url and "latest" not in download.url


def test_the_embedder_is_one_component_of_every_profile():
    embedder = components.by_name("embedder")
    assert set(embedder.profiles) == {"minimal", "standard", "full"}


# ------------------------------------------------------------------ the plan for a machine
def machine(**kw) -> Machine:
    values = {"windows_build": 26100, "ram_mb": 16_000, "disk_free_mb": 50_000,
              "gpu_mib": None, "cuda": None, "synced": None}  # fmt: skip
    values.update(kw)
    return Machine(**values)


def names(plan) -> list[str]:
    return [c.name for c in plan.components]


def test_minimal_is_tools_only():
    assert names(installer.plan(machine(), "minimal")) == ["embedder", "git", "ripgrep"]


def test_standard_without_a_card_is_the_cpu_build_and_q4():
    plan = installer.plan(machine(), "standard")
    assert names(plan)[-2:] == ["llama.cpp-cpu", "qwen-q4"]


def test_standard_with_a_usable_nvidia_card_is_the_cuda_build():
    plan = installer.plan(machine(gpu_mib=2048, cuda=(12, 5)), "standard")
    assert "llama.cpp-cuda" in names(plan) and "llama.cpp-cpu" not in names(plan)


@pytest.mark.parametrize("gpu, cuda", [(2048, (12, 2)), (1024, (12, 8)), (4096, None)])
def test_an_old_driver_or_a_small_card_gets_the_cpu_build(gpu, cuda):
    plan = installer.plan(machine(gpu_mib=gpu, cuda=cuda), "standard")
    assert "llama.cpp-cpu" in names(plan) and "llama.cpp-cuda" not in names(plan)
    assert any("CPU" in line for line in plan.why)


def test_little_memory_and_no_card_takes_the_smaller_model():
    assert names(installer.plan(machine(ram_mb=8_000), "standard"))[-1] == "qwen-iq3"


def test_the_plan_counts_the_bytes_still_to_fetch(tmp_path):
    plan = installer.plan(machine(), "minimal", home=tmp_path)
    assert plan.bytes_to_fetch == sum(components.size_of(c) for c in plan.components)


def test_a_component_already_in_place_is_not_fetched_again(tmp_path):
    (tmp_path / "tools" / "ripgrep").mkdir(parents=True)
    (tmp_path / "tools" / "ripgrep" / "rg.exe").write_bytes(b"put there by hand")
    plan = installer.plan(machine(), "minimal", home=tmp_path)
    assert plan.state["ripgrep"] == "in place"
    assert "ripgrep" not in [c.name for c in plan.to_fetch]


def test_too_little_disk_is_refused():
    plan = installer.plan(machine(disk_free_mb=500), "standard")
    assert plan.refusal and "disk" in plan.refusal


def test_a_synced_folder_is_refused_first():
    plan = installer.plan(machine(synced="OneDrive"), "minimal")
    assert plan.refusal and "OneDrive" in plan.refusal


def test_windows_10_is_said():
    plan = installer.plan(machine(windows_build=19045), "minimal")
    assert any("Windows 11" in line for line in plan.why)


# ------------------------------------------------------------------ fetching
def zipped(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def served(payloads: dict[str, bytes], seen: list[str] | None = None) -> httpx.Client:
    def answer(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(request.url))
        body = payloads.get(str(request.url))
        return httpx.Response(200, content=body) if body is not None else httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(answer))


def pinned(url: str, body: bytes) -> Download:
    return Download(url, hashlib.sha256(body).hexdigest(), len(body))


def test_a_file_component_is_fetched_checked_and_put_in_place(tmp_path):
    body = b"weights" * 100
    part = Component("model", "a model", "models/m", (pinned("https://x.test/m.gguf", body),),
                     check="m.gguf", kind="file", profiles=("standard",))  # fmt: skip
    installer.install([part], home=tmp_path, client=served({"https://x.test/m.gguf": body}))
    assert (tmp_path / "models" / "m" / "m.gguf").read_bytes() == body
    assert installer.state_of(part, tmp_path) == "installed"


def test_a_zip_component_is_unpacked_whole_with_its_mark(tmp_path):
    body = zipped({"tool/bin/tool.exe": b"exe", "tool/readme.txt": b"hi"})
    part = Component("tool", "a tool", "tools/tool", (pinned("https://x.test/t.zip", body),),
                     check="bin/tool.exe", strip="tool/", profiles=("minimal",))  # fmt: skip
    installer.install([part], home=tmp_path, client=served({"https://x.test/t.zip": body}))
    assert (tmp_path / "tools" / "tool" / "bin" / "tool.exe").read_bytes() == b"exe"
    assert installer.state_of(part, tmp_path) == "installed"


def test_two_archives_unpack_into_one_folder(tmp_path):
    one, two = zipped({"a.exe": b"a"}), zipped({"b.dll": b"b"})
    part = Component("pair", "two", "tools/pair",
                     (pinned("https://x.test/1.zip", one), pinned("https://x.test/2.zip", two)),
                     check="a.exe", profiles=("standard",))  # fmt: skip
    client = served({"https://x.test/1.zip": one, "https://x.test/2.zip": two})
    installer.install([part], home=tmp_path, client=client)
    assert {p.name for p in (tmp_path / "tools" / "pair").iterdir()} >= {"a.exe", "b.dll"}


def test_a_file_that_does_not_match_its_pin_leaves_nothing(tmp_path):
    good, bad = b"the real one", b"the fake one"
    part = Component("model", "m", "models/m", (pinned("https://x.test/m.gguf", good),),
                     check="m.gguf", kind="file", profiles=("standard",))  # fmt: skip
    with pytest.raises(installer.InstallError, match="does not match"):
        installer.install([part], home=tmp_path, client=served({"https://x.test/m.gguf": bad}))
    assert not (tmp_path / "models" / "m" / "m.gguf").exists()
    assert not list(tmp_path.rglob("*.part"))


def test_a_download_larger_than_its_pin_is_stopped(tmp_path):
    part = Component("model", "m", "models/m", (Download("https://x.test/m.gguf", "0" * 64, 4),),
                     check="m.gguf", kind="file", profiles=("standard",))  # fmt: skip
    with pytest.raises(installer.InstallError, match="larger"):
        installer.install([part], home=tmp_path,
                          client=served({"https://x.test/m.gguf": b"x" * 100}))  # fmt: skip
    assert not list(tmp_path.rglob("*.part"))


@pytest.mark.parametrize("member", ["../evil.exe", "/abs.exe", "C:/evil.exe", "a\\..\\b.exe"])
def test_an_archive_member_outside_its_folder_is_refused(tmp_path, member):
    body = zipped({member: b"x"})
    part = Component("tool", "t", "tools/tool", (pinned("https://x.test/t.zip", body),),
                     check="x", profiles=("minimal",))  # fmt: skip
    with pytest.raises(installer.InstallError):
        installer.install([part], home=tmp_path, client=served({"https://x.test/t.zip": body}))
    assert not (tmp_path / "tools" / "tool").exists()
    assert not (tmp_path.parent / "evil.exe").exists()


def test_a_folder_someone_else_put_there_is_never_replaced(tmp_path):
    folder = tmp_path / "tools" / "tool"
    folder.mkdir(parents=True)
    (folder / "notes.txt").write_text("mine", encoding="utf-8")
    body = zipped({"bin/tool.exe": b"exe"})
    part = Component("tool", "t", "tools/tool", (pinned("https://x.test/t.zip", body),),
                     check="bin/tool.exe", profiles=("minimal",))  # fmt: skip
    with pytest.raises(installer.InstallError, match="already"):
        installer.install([part], home=tmp_path, client=served({"https://x.test/t.zip": body}))
    assert (folder / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_a_redirect_to_plain_http_is_refused(tmp_path):
    body = b"payload"

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "x.test":
            return httpx.Response(302, headers={"location": "http://cdn.test/m.gguf"})
        return httpx.Response(200, content=body)

    part = Component("model", "m", "models/m", (pinned("https://x.test/m.gguf", body),),
                     check="m.gguf", kind="file", profiles=("standard",))  # fmt: skip
    client = httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=True)
    with pytest.raises(installer.InstallError, match="https"):
        installer.install([part], home=tmp_path, client=client)


def test_installing_twice_fetches_nothing_the_second_time(tmp_path):
    body = b"weights"
    part = Component("model", "m", "models/m", (pinned("https://x.test/m.gguf", body),),
                     check="m.gguf", kind="file", profiles=("standard",))  # fmt: skip
    seen: list[str] = []
    client = served({"https://x.test/m.gguf": body}, seen)
    installer.install([part], home=tmp_path, client=client)
    installer.install([part], home=tmp_path, client=client)
    assert len(seen) == 1


def test_verify_finds_a_changed_file(tmp_path):
    body = b"weights"
    part = Component("model", "m", "models/m", (pinned("https://x.test/m.gguf", body),),
                     check="m.gguf", kind="file", profiles=("standard",))  # fmt: skip
    installer.install([part], home=tmp_path, client=served({"https://x.test/m.gguf": body}))
    assert installer.verify([part], tmp_path) == {"model": "verified"}
    (tmp_path / "models" / "m" / "m.gguf").write_bytes(b"weightz")
    assert installer.verify([part], tmp_path) == {"model": "changed since it was installed"}


# ------------------------------------------------------------------ the full profile
def test_full_adds_libreoffice_and_the_voice_files():
    full = names(installer.plan(machine(), "full"))
    assert {"libreoffice", "voice"} <= set(full)
    assert not {"libreoffice", "voice"} & set(names(installer.plan(machine(), "standard")))


def test_the_libreoffice_pin_is_the_archives_and_unpacks_where_vesper_looks():
    office = components.by_name("libreoffice")
    (download,) = office.downloads
    assert download.url.startswith("https://downloadarchive.documentfoundation.org/")
    assert office.kind == "msi"
    assert office.folder == "tools/libreoffice"
    assert office.check == "program/soffice.exe"


def test_the_voice_component_is_speechs_own_pins():
    from vesper.core import speech

    fetched = [p for p in (*speech.PINNED, *speech.TURN_FILES) if p.url]
    assert components.size_of(components.by_name("voice")) == sum(p.size for p in fetched)


def test_an_msi_is_extracted_by_msiexec_into_staging_then_moved(tmp_path, monkeypatch):
    body = b"an msi"
    extracted: list[tuple[str, str]] = []

    def extract(msi, target):
        extracted.append((msi.name, target.name))
        (target / "program").mkdir(parents=True)
        (target / "program" / "soffice.exe").write_bytes(b"MZ")

    monkeypatch.setattr(installer, "_extract_msi", extract)
    part = Component("office", "o", "tools/office", (pinned("https://x.test/lo.msi", body),),
                     check="program/soffice.exe", kind="msi", profiles=("full",))  # fmt: skip
    client = served({"https://x.test/lo.msi": body})
    assert installer.install([part], home=tmp_path, client=client) == ["office"]
    assert extracted == [("lo.msi", ".office.partial")]
    assert installer.state_of(part, tmp_path) == "installed"
    assert not (tmp_path / "tools" / ".downloads" / "lo.msi").exists()


def test_an_msi_that_does_not_hold_its_program_leaves_nothing(tmp_path, monkeypatch):
    body = b"an msi"
    monkeypatch.setattr(installer, "_extract_msi", lambda msi, target: target.mkdir(parents=True))
    monkeypatch.setattr(installer, "_set_aside", lambda path: _remove_tree(path))
    part = Component("office", "o", "tools/office", (pinned("https://x.test/lo.msi", body),),
                     check="program/soffice.exe", kind="msi", profiles=("full",))  # fmt: skip
    with pytest.raises(installer.InstallError, match="soffice.exe"):
        installer.install([part], home=tmp_path, client=served({"https://x.test/lo.msi": body}))
    assert not (tmp_path / "tools" / "office").exists()
    assert not (tmp_path / "tools" / ".office.partial").exists()


def _remove_tree(path: Path) -> None:
    import shutil

    if path.exists():
        shutil.rmtree(path)  # noqa: TID251 - a test's own scratch folder


def test_the_voice_files_are_installed_and_verified_under_home(tmp_path, monkeypatch):
    from vesper.core import speech

    body = b"voice weights"
    pin = speech.Pinned("stt/model.bin", len(body), hashlib.sha256(body).hexdigest(),
                        url="https://x.test/model.bin")  # fmt: skip
    hand = speech.Pinned("wakeword/vesper.onnx", 3, "0" * 64)  # placed by hand: never fetched
    monkeypatch.setattr(installer, "voice_pins", lambda: (pin, hand))

    def fetch(pins):
        for p in pins:
            if p.url:
                target = tmp_path / "tools" / "models" / p.relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)

    monkeypatch.setattr(installer, "_fetch_voice", fetch)
    voice = components.by_name("voice")
    assert installer.state_of(voice, tmp_path) == "missing"
    assert installer.install([voice], home=tmp_path, client=served({})) == ["voice"]
    assert installer.state_of(voice, tmp_path) == "installed"
    assert installer.verify([voice], tmp_path) == {"voice": "verified"}
    (tmp_path / "tools" / "models" / "stt" / "model.bin").write_bytes(b"voice weightz")
    assert installer.verify([voice], tmp_path) == {"voice": "changed since it was installed"}
