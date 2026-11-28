"""vesper in VS Code (documents/github-expert.md section 5): the channel (api/vscodeserve.py),
the extension's package (cli/vscode.py) and the extension's own code, read as text.

Nothing starts VS Code or installs anything: the channel runs on in-memory streams, a request
runs on the real request path with scratch stores and a real git repository."""

import io
import json
import re
import threading
import time
import zipfile
from pathlib import Path

import pytest

from vesper.api import vscodeserve
from vesper.cli import vscode as vscode_cli
from vesper.core import gitrun

EXTENSION = vscode_cli.extension_dir()


def messages(stream: io.BytesIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().decode("utf-8").splitlines()]


def server() -> tuple[vscodeserve.Server, io.BytesIO]:
    out = io.BytesIO()
    return vscodeserve.Server(vscodeserve.Channel(out), None), out


# ------------------------------------------------------------------ the channel
def test_hello_answers_ready_with_every_phrase():
    found, out = server()
    assert found.handle({"type": "hello"})
    ready = messages(out)[0]
    assert ready["type"] == "ready" and ready["version"] == vscodeserve.VERSION
    assert any("push my branch" in phrases for _, phrases in ready["phrases"])


def test_a_question_goes_out_and_its_answer_comes_back():
    found, out = server()
    answers: list = []
    thread = threading.Thread(target=lambda: answers.append(
        found.questions.ask({"id": "r1", "kind": "confirm", "title": "Push?"})))  # fmt: skip
    thread.start()
    for _ in range(100):
        if out.getvalue():
            break
        time.sleep(0.01)
    question = messages(out)[0]
    assert question["type"] == "question" and question["qid"] == "q1"
    found.handle({"type": "answer", "qid": "q1", "value": True})
    thread.join(2)
    assert answers == [True]


def test_a_question_nobody_answers_is_declined(monkeypatch):
    monkeypatch.setattr(vscodeserve, "ANSWER_TIMEOUT_S", 0.05)
    found, _ = server()
    assert found.questions.ask({"id": "r1", "kind": "confirm"}) is None
    assert vscodeserve.EditorConfirm(found.questions, "r1")(_Gate()) is None


def test_an_answer_to_no_question_is_refused():
    found, out = server()
    found.handle({"type": "answer", "qid": "q9", "value": True})
    assert messages(out)[0]["type"] == "error"


def test_a_line_that_is_not_json_and_an_unknown_message_are_said_not_obeyed():
    found, out = server()
    found.serve(["not json", json.dumps(["a", "list"]), json.dumps({"type": "launch"}),
                 json.dumps({"type": "bye"})])  # fmt: skip
    kinds = [m["type"] for m in messages(out)]
    assert kinds == ["error", "error", "error"]


def test_the_status_line_reads_the_repository(tmp_path):
    repo = tmp_path / "app"
    repo.mkdir()
    gitrun.run(repo, "init", "-q", "-b", "main", write=True)
    (repo / "a.txt").write_text("a\n", encoding="utf-8")
    state = vscodeserve.repository_state(str(repo))
    assert state["repository"] and state["branch"] == "main" and state["changed"] == 1
    assert vscodeserve.repository_state(str(tmp_path / "nowhere"))["repository"] is False


class _Gate:
    capability = "git.push"
    always = True
    reasons = ("it cannot be taken back",)
    reads = writes = sends = opens = acts = ()
    level = declared = None
    required = True
    reversible = False
    undo = "cannot be taken back"
    cost = "about 2 s"
    chosen_by = "rules"
    reversal = "irreversible"


def test_a_whole_commit_through_the_channel_on_the_request_path(tmp_path):
    """The owner says it in VS Code; vesper asks there; a yes commits, as vesper's own path does."""
    from test_git_requests import ask as run_request_like
    from test_git_requests import world as _world  # noqa: F401 - the fixture's own setup

    repo = tmp_path / "app"
    repo.mkdir()
    gitrun.run(repo, "init", "-q", "-b", "main", write=True)
    (repo / "readme.md").write_text("one\n", encoding="utf-8")
    gitrun.run(repo, "add", "-A", write=True)
    gitrun.run(repo, "commit", "-q", "-m", "first", write=True)
    (repo / "readme.md").write_text("two\n", encoding="utf-8")
    found, out = server()
    finished = threading.Event()

    def answer_yes():
        # Watch until the request itself is over, never for a fixed time: under the full suite's
        # load the request took longer than 10 s to reach the gate, this helper had given up, and
        # the unanswered question was declined (2026-11-28, reproduced by a helper that gives up
        # early: the same "no terminal to ask in").
        while not finished.is_set():
            asked = (
                [m for m in messages(out) if m.get("type") == "question"] if out.getvalue() else []
            )
            if asked:
                found.handle({"type": "answer", "qid": asked[0]["qid"], "value": True})
                return
            time.sleep(0.02)

    helper = threading.Thread(target=answer_yes, daemon=True)
    helper.start()
    world = type("W", (), {"root": tmp_path, "repo": repo})
    try:
        outcome, _, _ = run_request_like(
            _registry(), world, "commit my changes as 'Second'", entry_point="vscode",
            confirm=vscodeserve.EditorConfirm(found.questions, "r1"),
        )  # fmt: skip
    finally:
        finished.set()
    helper.join(5)
    assert outcome.status == "executed", outcome.reason
    question = [m for m in messages(out) if m["type"] == "question"][0]
    assert question["kind"] == "confirm" and question["always"] is False
    assert any("Second" in str(row) for row in question["rows"])
    assert gitrun.run(repo, "log", "-1", "--format=%s").strip() == "Second"
    view = vscodeserve.result_view(outcome)
    assert view["status"] == "executed" and "Committed 1 file(s)" in view["said"]


_REGISTRY = []


def _registry():
    if not _REGISTRY:
        from test_request_path import RealisticEmbedder
        from vesper.capabilities.registry import Registry

        _REGISTRY.append(Registry.load(embedder=RealisticEmbedder()))
    return _REGISTRY[0]


def test_vs_code_is_a_surface_that_may_confirm_what_always_asks():
    from vesper.safety import confirm

    surface = confirm.surface_for("vscode")
    assert surface.name == "editor" and surface.can_ask and surface.may_confirm_always
    assert "typed yes" in surface.how


# ------------------------------------------------------------------ the package
def test_the_vsix_holds_the_extension_and_this_vespers_launcher(tmp_path):
    made = vscode_cli.build(tmp_path, python=Path("C:/x/python.exe"), home=Path("C:/x"))
    with zipfile.ZipFile(made) as archive:
        names = set(archive.namelist())
        assert {"extension.vsixmanifest", "[Content_Types].xml", "extension/package.json",
                "extension/extension.js", "extension/README.md",
                "extension/launcher.json"} <= names  # fmt: skip
        launcher = json.loads(archive.read("extension/launcher.json"))
        manifest = archive.read("extension.vsixmanifest").decode()
    assert launcher == {"python": str(Path("C:/x/python.exe")), "cwd": str(Path("C:/x"))}
    assert f'Version="{vscode_cli.version()}"' in manifest and 'Publisher="eswaroy"' in manifest


def test_every_command_the_extension_declares_is_registered_in_its_code():
    package = json.loads((EXTENSION / "package.json").read_text(encoding="utf-8"))
    code = (EXTENSION / "extension.js").read_text(encoding="utf-8")
    declared = {c["command"] for c in package["contributes"]["commands"]}
    registered = set(re.findall(r'"(vesper\.[A-Za-z]+)":', code))
    assert declared <= registered, declared - registered


def test_the_extension_reaches_nothing_and_runs_only_vesper():
    """It sends nothing over the network, runs no shell, and starts only vesper's own Python
    with fixed arguments."""
    code = (EXTENSION / "extension.js").read_text(encoding="utf-8")
    for banned in ('require("http")', 'require("https")', 'require("net")', "fetch(",
                   "XMLHttpRequest", "WebSocket", "execSync", ".exec(", "shell: true",
                   "eval("):  # fmt: skip
        assert banned not in code, banned
    assert code.count("spawn(") == 1
    assert '["-m", "vesper.cli.main", "vscode", "serve"]' in code and "shell: false" in code


def test_what_cannot_be_taken_back_needs_a_typed_yes_in_the_extension():
    code = (EXTENSION / "extension.js").read_text(encoding="utf-8")
    assert "if (question.always)" in code and '=== "yes"' in code
    assert "modal: true" in code


def test_every_request_the_extension_builds_is_read_by_the_grammar():
    from vesper.core import gitwords

    for words in ("commit my changes", 'commit my changes as "Fix it"',
                  'commit and push my changes with message "Fix it"',
                  'commit my changes as "Fix it" and push and open a pull request titled "T"',
                  "commit and push and open a pull request", "push my branch",
                  "pull the latest changes", 'open a pull request titled "T"', "show my open prs",
                  "what's waiting for my review", "summarize pr 12", "merge pr 12",
                  "squash and merge pr 12", "rebase and merge pr 12", "check ci",
                  "show the ci logs", "my issues", "what's happening on github",
                  "git status"):  # fmt: skip
        assert gitwords.capability(words), words


@pytest.mark.parametrize("name", vscode_cli.FILES)
def test_the_extensions_files_hold_no_users_path(name):
    text = (EXTENSION / name).read_text(encoding="utf-8")
    assert not re.search(r"[A-Za-z]:\\\\Users\\\\", text)


def test_the_extension_itself_under_node():
    """The extension's own code, run by Node with a stand-in VS Code and vesper (skipped where
    Node is not installed): what it sends, and that what always asks needs a typed yes."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed here")
    harness = Path(__file__).parent / "extension" / "vscode_harness.js"
    done = subprocess.run([node, str(harness)], capture_output=True, text=True, timeout=60,
                          check=False)  # fmt: skip
    found = json.loads(done.stdout.strip().splitlines()[-1])
    assert "crashed" not in found, found.get("crashed")
    assert found["ask"] == {"type": "ask", "id": "r1", "text": "push my branch",
                            "folder": "D:\\code\\app"}  # fmt: skip
    assert found["pushAnswer"]["value"] is True  # the modal's yes and a typed yes
    assert found["typedNo"]["value"] is False  # the modal's yes, but "ok" typed: declined
    assert found["escaped"]["value"] is False
    assert found["chose"]["value"] == 1
    assert found["commitWords"] == "commit my changes as 'fix the \"parser\"'"
    assert all(w["modal"] for w in found["warnings"][:3])
