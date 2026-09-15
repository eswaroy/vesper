"""Embedding model: verified before use; the real model behaves like an embedding model."""

import hashlib

import httpx
import pytest

from vesper.triage import embed

REAL_MODEL = pytest.mark.skipif(not embed.is_installed(), reason="embedding model not downloaded")


def blob_sha1(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()


def test_verify_accepts_matching_sha256_and_blob(tmp_path):
    data = b"model bytes"
    path = tmp_path / "f"
    path.write_bytes(data)
    embed.ModelFile("f", len(data), sha256=hashlib.sha256(data).hexdigest()).verify(path)
    embed.ModelFile("f", len(data), git_blob_sha1=blob_sha1(data)).verify(path)


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (lambda d: embed.ModelFile("f", len(d) + 1), "size"),
        (lambda d: embed.ModelFile("f", len(d), sha256="0" * 64), "SHA-256"),
        (lambda d: embed.ModelFile("f", len(d), git_blob_sha1="0" * 40), "blob"),
    ],
)
def test_verify_rejects_tampered_files(tmp_path, spec, message):
    data = b"model bytes"
    path = tmp_path / "f"
    path.write_bytes(data)
    with pytest.raises(embed.ModelIntegrityError, match=message):
        spec(data).verify(path)


@pytest.fixture
def tiny_model(monkeypatch):
    files = {"onnx/model.onnx": b"fake onnx weights", "tokenizer.json": b'{"fake": true}'}
    monkeypatch.setattr(
        embed,
        "FILES",
        (
            embed.ModelFile("onnx/model.onnx", len(files["onnx/model.onnx"]),
                            sha256=hashlib.sha256(files["onnx/model.onnx"]).hexdigest()),
            embed.ModelFile("tokenizer.json", len(files["tokenizer.json"]),
                            git_blob_sha1=blob_sha1(files["tokenizer.json"])),
        ),
    )  # fmt: skip
    return files


def test_download_verifies_and_installs(tmp_path, tiny_model):
    def serve(request):
        name = request.url.path.split(f"{embed.REVISION}/", 1)[1]
        assert request.url.path.startswith(f"/{embed.REPO}/resolve/{embed.REVISION}/")
        return httpx.Response(200, content=tiny_model[name])

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        directory = embed.download(directory=tmp_path, client=client)
    assert embed.is_installed(directory)
    assert (directory / "onnx" / "model.onnx").read_bytes() == tiny_model["onnx/model.onnx"]
    assert not list(directory.rglob("*.part"))


def test_corrupt_download_is_rejected_and_removed(tmp_path, tiny_model):
    def serve_garbage(request):
        return httpx.Response(200, content=b"tampered!!!!!!!!!")  # right size, wrong bytes

    with (
        httpx.Client(transport=httpx.MockTransport(serve_garbage)) as client,
        pytest.raises(embed.ModelIntegrityError),
    ):
        embed.download(directory=tmp_path, client=client)
    assert not embed.is_installed(tmp_path)
    assert not list(tmp_path.rglob("*.part"))
    assert not (tmp_path / "onnx" / "model.onnx").exists()


def test_embedder_refuses_a_missing_model(tmp_path):
    with pytest.raises(embed.ModelNotInstalledError):
        embed.BgeSmallEmbedder(tmp_path)


@pytest.fixture(scope="module")
def model():
    return embed.BgeSmallEmbedder()


@REAL_MODEL
def test_vectors_are_unit_length_and_384_wide(model):
    vectors = model.embed(["hello world", "convert a pdf"])
    assert len(vectors) == 2 and all(len(v) == 384 for v in vectors)
    assert all(abs(sum(x * x for x in v) - 1.0) < 1e-4 for v in vectors)


@REAL_MODEL
def test_paraphrases_are_closer_than_unrelated_text(model):
    a, b, c = model.embed(
        ["convert this pdf to a word document", "turn report.pdf into docx", "capital of Japan"]
    )

    def dot(x, y):
        return sum(p * q for p, q in zip(x, y, strict=True))

    assert dot(a, b) > dot(a, c) + 0.2


@REAL_MODEL
def test_batching_preserves_order_and_values(model):
    texts = ["short", "a much longer sentence about database indexes and b-trees " * 5, "mid size"]
    together = model.embed(texts)
    alone = [model.embed([t])[0] for t in texts]
    for x, y in zip(together, alone, strict=True):
        assert max(abs(p - q) for p, q in zip(x, y, strict=True)) < 1e-3


@REAL_MODEL
def test_empty_input(model):
    assert model.embed([]) == []
