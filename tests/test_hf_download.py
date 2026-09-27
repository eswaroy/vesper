"""hf.download: safetensors only, hash-pinned, exact commit, through the gate. No network."""

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import downloads, web
from vesper.verify.checks.downloads import verify_download

FIXTURE = Path(__file__).parent / "fixtures" / "lookup" / "hf_revision.json"
FILES = {
    "README.md": b"# demo model\n",
    "config.json": b'{"hidden_size": 8}\n',
    "model.safetensors": b"SAFETENSORS-DEMO-WEIGHTS",
}
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def public(host, port):
    return ["93.184.216.34"]


class Hub:
    """The Hub's revision API, a file endpoint, and a CDN redirect for the weights."""

    def __init__(self, files=FILES, listing=None):
        self.files = dict(files)
        self.listing = listing or json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.requests: list[str] = []

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if "/api/models/" in url:
            return httpx.Response(200, json=self.listing)
        if url.endswith("/model.safetensors") and "cdn" not in url:
            return httpx.Response(
                302, headers={"location": "https://cdn-lfs.example-hf.co/x/model.safetensors"}
            )
        name = url.rsplit("/", 1)[-1]
        if name in self.files:
            return httpx.Response(200, content=self.files[name])
        return httpx.Response(404)


@pytest.fixture
def here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the sandbox runs a handler in its attempt folder
    return tmp_path


def run(hub, **params):
    with hub.client() as client:
        return downloads.hf_download(**({"model": "example-org/demo-small"} | params),
                                     client=client, resolve=public)  # fmt: skip


# ------------------------------------------------------------------ what is chosen
def test_only_safetensors_and_data_files_are_chosen():
    listing = json.loads(FIXTURE.read_text(encoding="utf-8"))
    wanted, skipped = downloads.select(listing["siblings"])
    assert [f["name"] for f in wanted] == ["README.md", "config.json", "model.safetensors"]
    reasons = {s["name"]: s["reason"] for s in skipped}
    assert "pickle" in reasons["pytorch_model.bin"]
    assert "not safetensors" in reasons["onnx/model.onnx"]
    assert "code is never downloaded" in reasons["modeling_demo.py"]
    assert ".gitattributes" in reasons
    assert "sha256" in wanted[2] and "git_sha1" in wanted[0]


def test_unsafe_names_and_unhashed_files_are_never_chosen():
    wanted, skipped = downloads.select([
        {"rfilename": "../evil.json", "blobId": "a" * 40, "size": 1},
        {"rfilename": "C:/x.json", "blobId": "a" * 40, "size": 1},
        {"rfilename": "config.json", "size": 1},
    ])  # fmt: skip
    assert wanted == [] and len(skipped) == 3


# ------------------------------------------------------------------ the download
def test_a_model_downloads_at_its_exact_commit_and_verifies(here):
    hub = Hub()
    result = run(hub)
    assert result["commit"] == COMMIT and result["files"] == 3
    assert all(f"/resolve/{COMMIT}/" in url for url in hub.requests if "/resolve/" in url)
    assert any("cdn-lfs" in url for url in hub.requests)  # the redirect was a checked hop
    folder = Path(result["folder"])
    assert (folder / "model.safetensors").read_bytes() == FILES["model.safetensors"]
    assert (
        not (folder / "pytorch_model.bin").exists() and not (folder / "modeling_demo.py").exists()
    )
    manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
    assert verify_download(folder, manifest) is None
    assert manifest["license"] == "mit" and len(manifest["skipped"]) == 4
    assert json.loads((here / "progress.json").read_text())["pct"] == 100.0


def test_a_file_that_does_not_match_its_hash_is_removed_and_fails(here):
    tampered = dict(FILES) | {"model.safetensors": b"SOMETHING-ELSE-ENTIRELY!"}
    with pytest.raises(CapabilityError, match="does not match the hash"):
        run(Hub(files=tampered))
    assert not list(here.rglob("model.safetensors"))


def test_refusals(here):
    listing = json.loads(FIXTURE.read_text(encoding="utf-8"))
    kept = [s for s in listing["siblings"] if not s["rfilename"].endswith(".safetensors")]
    no_weights = dict(listing, siblings=kept)
    with pytest.raises(PreconditionError, match="no safetensors"):
        run(Hub(listing=no_weights))
    with pytest.raises(PreconditionError, match="gated"):
        run(Hub(listing=dict(listing, gated="auto")))
    with pytest.raises(PreconditionError, match="GB"):
        run(Hub(), max_gb=0.00000001)
    with pytest.raises(PreconditionError, match="owner/name"):
        run(Hub(), model="not a model id")
    with pytest.raises(CapabilityError, match="commit"):
        run(Hub(listing=dict(listing, sha="main")))


def test_a_private_address_is_never_fetched(here):
    with Hub().client() as client, pytest.raises(PreconditionError, match="not a public address"):
        downloads.hf_download("example-org/demo-small", client=client,
                              resolve=lambda host, port: ["10.0.0.5"])  # fmt: skip


# ------------------------------------------------------------------ web.download itself
def serve(body: bytes):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)),
                        follow_redirects=False)  # fmt: skip


def test_download_streams_hashes_and_caps(tmp_path):
    body = b"x" * 5000
    with serve(body) as client:
        got = web.download(client, "https://files.example.org/a", tmp_path / "a", max_bytes=10_000,
                           resolve=public)  # fmt: skip
    assert got.size == 5000 and got.sha256 == hashlib.sha256(body).hexdigest()
    with serve(body) as client, pytest.raises(PreconditionError):
        web.download(client, "https://files.example.org/b", tmp_path / "b", max_bytes=100,
                     resolve=public)  # fmt: skip
    assert not (tmp_path / "b").exists()  # the partial file is removed


def test_download_never_overwrites_and_never_removes_what_was_there(tmp_path):
    existing = tmp_path / "taken"
    existing.write_bytes(b"someone's file")
    with serve(b"new") as client, pytest.raises(FileExistsError):
        web.download(client, "https://files.example.org/c", existing, max_bytes=100,
                     resolve=public)  # fmt: skip
    assert existing.read_bytes() == b"someone's file"


def test_download_stops_on_request(tmp_path):
    with serve(b"y" * 1000) as client, pytest.raises(CapabilityError, match="stopped"):
        web.download(client, "https://files.example.org/d", tmp_path / "d", max_bytes=10_000,
                     resolve=public, should_stop=lambda: True)  # fmt: skip
    assert not (tmp_path / "d").exists()


def test_the_address_passes_the_egress_gate(tmp_path):
    with serve(b"z") as client, pytest.raises(PreconditionError):
        web.download(client, "https://files.example.org/?token=abc&email=me@example.com",
                     tmp_path / "e", max_bytes=100, resolve=public)  # fmt: skip


# ------------------------------------------------------------------ install
def test_install_checks_again_and_places_a_copy(tmp_path, monkeypatch, capsys):
    from vesper.cli.main import main
    from vesper.memory.traces import TraceRecord, TraceWriter, default_db_path

    monkeypatch.setenv("VESPER_HOME", str(tmp_path / "home"))
    work = tmp_path / "run"
    work.mkdir()
    monkeypatch.chdir(work)
    result = run(Hub())
    with TraceWriter(default_db_path()) as writer:
        record = TraceRecord(entry_point="cli", executed="hf.download@1.0.0", outcome="executed",
                             output_text=json.dumps(result))  # fmt: skip
        writer.submit(record)
        writer.flush()
    assert main(["models", "install", record.id[:8]]) == 0
    target = tmp_path / "home" / "tools" / "models" / "hf" / "example-org__demo-small" / COMMIT
    assert (target / "model.safetensors").is_file() and (target / "vesper-manifest.json").is_file()
    assert Path(result["folder"]).is_dir()  # a copy: the run folder is untouched
    assert main(["models", "install", record.id[:8]]) == 0
    assert "Already installed" in capsys.readouterr().out
    (Path(result["folder"]) / "config.json").write_bytes(b"changed since")
    other = tmp_path / "home" / "tools" / "models" / "hf" / "example-org__demo-small"
    for child in other.iterdir():  # a fresh place, so the re-check is what refuses
        child.rename(child.with_name("moved-aside"))
    assert main(["models", "install", record.id[:8]]) == 1
    assert "does not match" in capsys.readouterr().out


# ------------------------------------------------------------------ the owner's gate exception
def redirecting(first_host: str, location: str, body: bytes = b"weights"):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == first_host:
            return httpx.Response(302, headers={"location": location})
        return httpx.Response(200, content=body)

    return httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False)


SIGNED = "https://us.aws.cdn.hf.co/xet/abc?Expires=1790000000&Signature=Zm9vYmFy&Key-Pair-Id=K1"


def test_a_signed_cdn_redirect_from_the_hub_is_allowed(tmp_path):
    with redirecting("huggingface.co", SIGNED) as client:
        got = web.download(client, "https://huggingface.co/o/n/resolve/abc/model.safetensors",
                           tmp_path / "w", max_bytes=100, resolve=public,
                           signed_redirects=downloads.SIGNED_REDIRECTS)  # fmt: skip
    assert got.size == len(b"weights")


@pytest.mark.parametrize(
    ("issuer", "location"),
    [
        ("files.example.org", SIGNED),  # not issued by the Hub
        ("huggingface.co", "https://cdn.hf.co.evil.example/x?Signature=abc"),  # a lookalike
        ("huggingface.co", "https://us.aws.cdn.hf.co/x?Signature=abc&to=me@example.com"),
    ],
)
def test_every_other_signed_redirect_is_still_refused(tmp_path, issuer, location):
    with redirecting(issuer, location) as client, pytest.raises(PreconditionError):
        web.download(client, f"https://{issuer}/o/n/resolve/abc/model.safetensors",
                     tmp_path / "w", max_bytes=100, resolve=public,
                     signed_redirects=downloads.SIGNED_REDIRECTS)  # fmt: skip
    assert not (tmp_path / "w").exists()


def test_without_the_allowance_the_signed_redirect_is_refused(tmp_path):
    with redirecting("huggingface.co", SIGNED) as client, pytest.raises(PreconditionError):
        web.download(client, "https://huggingface.co/o/n/resolve/abc/model.safetensors",
                     tmp_path / "w", max_bytes=100, resolve=public)  # fmt: skip
