"""Test doubles shared across test modules."""

import hashlib
import math

from vesper.memory.schema import EMBEDDING_DIM


class FakeEmbedder:
    """Deterministic stand-in for bge-small: identical texts get identical vectors."""

    model_name = "fake-embedder-v1"
    dim = EMBEDDING_DIM

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        vectors = []
        for text in texts:
            seed = hashlib.sha256(text.encode("utf-8")).digest()
            raw = [seed[i % len(seed)] - 127.5 + i * 0.01 for i in range(self.dim)]
            norm = math.sqrt(sum(value * value for value in raw))
            vectors.append([value / norm for value in raw])
        return vectors


class BrokenEmbedder(FakeEmbedder):
    def embed(self, texts):
        raise RuntimeError("model crashed")


class InMemoryBackend:
    """Stands in for Windows Credential Manager. Never touches the real store."""

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.entries.get((service, username))

    def set_password(self, service, username, password):
        self.entries[(service, username)] = password

    def delete_password(self, service, username):
        del self.entries[(service, username)]


class FailingBackend(InMemoryBackend):
    """A credential store that rejects writes, echoing the value in its own error."""

    def set_password(self, service, username, password):
        raise OSError(f"access denied while writing {password}")


# ------------------------------------------------------------ HTTP providers
def sse(*events, done=True):
    """Build an OpenAI-style server-sent-events body."""
    import json as _json

    lines = [f"data: {_json.dumps(event)}\n\n" for event in events]
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def text_events(*pieces, usage=None, x_groq_usage=None):
    """Events streaming ``pieces`` as answer text, then optional usage."""
    events = [{"choices": [{"delta": {"role": "assistant"}}]}]
    events += [{"choices": [{"delta": {"content": piece}}]} for piece in pieces]
    events.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    if usage is not None:
        events.append({"choices": [], "usage": usage})
    if x_groq_usage is not None:
        events.append({"choices": [], "x_groq": {"usage": x_groq_usage}})
    return events


class Recorder:
    """httpx MockTransport handler that routes by host and records every request."""

    def __init__(self, routes):
        self.routes = routes  # host -> callable(request) -> httpx.Response
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.routes[request.url.host](request)

    def hosts(self):
        return [request.url.host for request in self.requests]

    def client(self):
        import httpx

        return httpx.Client(transport=httpx.MockTransport(self))


GEMINI_HOST = "generativelanguage.googleapis.com"
GROQ_HOST = "api.groq.com"


def ok(*pieces, usage=None):
    import httpx

    body = sse(*text_events(*pieces, usage=usage or {"prompt_tokens": 5, "total_tokens": 12}))
    return lambda request: httpx.Response(
        200, content=body, headers={"content-type": "text/event-stream"}
    )


def status(code, body=b'{"error": {"message": "rate limit exceeded"}}'):
    import httpx

    return lambda request: httpx.Response(code, content=body)


def vault_with_keys():
    from vesper.safety.secrets import SecretsVault

    vault = SecretsVault(InMemoryBackend())
    vault.set("gemini_api_key", "fake-gemini-key-000111")
    vault.set("groq_api_key", "fake-groq-key-000222")
    return vault


_CHILD_SITE = '''"""A test's child: every vault is an empty one in memory (tests/fakes.py)."""
import sys

sys.path.insert(0, {tests!r})
from fakes import InMemoryBackend  # noqa: E402
from vesper.safety import secrets  # noqa: E402

_backend = InMemoryBackend()
secrets.default_backend = lambda: _backend
'''


def children_get_an_empty_vault(monkeypatch, tmp_path):
    """A child process has no conftest, so it would read the owner's Credential Manager.
    Python imports ``sitecustomize`` from PYTHONPATH as it starts: this one gives every vault
    the child makes an empty in-memory backend. For tests that start vesper in a child."""
    import os
    from pathlib import Path

    site = tmp_path / "child-site"
    site.mkdir()
    tests = str(Path(__file__).resolve().parent)
    (site / "sitecustomize.py").write_text(_CHILD_SITE.format(tests=tests), encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(site), tests]))
