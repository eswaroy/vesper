"""``vesper vscode serve``: the VS Code extension's channel to vesper (2026-11-27,
documents/github-expert.md section 5).

The extension starts this as its own child process and talks over its stdin and stdout, one JSON
message a line (nothing else is ever written to stdout: the request path's own prints go to
stderr while it serves). Requests are the owner's words, as typed in VS Code, with the workspace
folder: entry point ``vscode`` (``safety/confirm.EDITOR``), so the folder is the folder in front
(``core/workfolder``) and every git and GitHub request means that repository.

Everything runs on vesper's own request path (``cli/request.run_in_session``): the rules, the
gate, the undo journal, the trace. **The extension only shows**: a question the gate asks is sent
to it (``question``) and its answer comes back (``answer``); vesper never acts on the extension's
say-so for anything else. A question unanswered for ``ANSWER_TIMEOUT_S`` is declined.

    in:  {"type": "hello"}                                   -> ready (version, phrases)
         {"type": "ask", "id": "r1", "text": "...", "folder": "D:\\code\\app"}
         {"type": "answer", "qid": "q1", "value": true | false | 0..2 | null}
         {"type": "status", "id": "s1", "folder": "..."}      -> the repository's state, read only
         {"type": "bye"}
    out: {"type": "text" | "progress" | "question" | "result" | "status" | "error", "id": ...}
"""

import itertools
import json
import queue
import sys
import threading
from pathlib import Path
from typing import Any

VERSION = "0.1.0"
ANSWER_TIMEOUT_S = 600
MAX_LINE = 200_000


class Channel:
    """Writes one JSON message a line to the extension; safe from any thread."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream
        self._lock = threading.Lock()

    def send(self, message: dict[str, Any]) -> None:
        from vesper.api.present import jsonable

        line = json.dumps(jsonable(message), ensure_ascii=False) + "\n"
        with self._lock:
            self._stream.write(line.encode("utf-8"))
            self._stream.flush()


class Questions:
    """The gate's questions out to the extension, and its answers back, by question id."""

    def __init__(self, channel: Channel) -> None:
        self.channel = channel
        self._ids = itertools.count(1)
        self._waiting: dict[str, queue.Queue] = {}
        self._lock = threading.Lock()

    def ask(self, message: dict[str, Any]) -> Any:
        qid = f"q{next(self._ids)}"
        box: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            self._waiting[qid] = box
        self.channel.send({**message, "type": "question", "qid": qid})
        try:
            return box.get(timeout=ANSWER_TIMEOUT_S)
        except queue.Empty:
            return None  # nobody answered: declined, as a question nobody answers is
        finally:
            with self._lock:
                self._waiting.pop(qid, None)

    def answer(self, qid: str, value: Any) -> bool:
        with self._lock:
            box = self._waiting.get(qid)
        if box is None:
            return False
        box.put(value)
        return True


def confirm_question(gate: Any) -> dict[str, Any]:
    """The gate's question as the page shows it: the card's title and answers, its rows, every
    detail, and whether it cannot be taken back (the extension then asks for a typed yes)."""
    from vesper.api.present import approval, approval_rows, gate_view

    title, yes, no = approval(gate)
    return {"kind": "confirm", "title": title, "yes": yes, "no": no,
            "rows": approval_rows(gate), "detail": gate_view(gate),
            "always": bool(getattr(gate, "always", False)),
            "reasons": list(getattr(gate, "reasons", ()) or ())}  # fmt: skip


class EditorConfirm:
    """The confirmation gate's question, asked in VS Code."""

    def __init__(self, questions: Questions, request_id: str) -> None:
        self.questions, self.request_id = questions, request_id

    def __call__(self, gate: Any) -> bool | None:
        value = self.questions.ask({"id": self.request_id, **confirm_question(gate)})
        return None if value is None else value is True


class EditorChooser:
    """A close call, put to the owner in VS Code (the top three, as at the terminal)."""

    def __init__(self, questions: Questions, request_id: str) -> None:
        from vesper.core.enums import ResolutionPath

        self.path = ResolutionPath.CLARIFY
        self.questions, self.request_id = questions, request_id

    def choose(self, text: str, candidates: Any) -> Any:
        shortlist = list(candidates[:3])
        options = [{"label": m.spec.intent.description, "id": m.spec.id} for m in shortlist]
        value = self.questions.ask({"id": self.request_id, "kind": "choose",
                                    "title": "That could mean more than one thing",
                                    "options": options})  # fmt: skip
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return shortlist[value] if 0 <= value < len(shortlist) else None


def repository_state(folder: str) -> dict[str, Any]:
    """The status bar's line: the branch, ahead and behind, how much is changed. Read only, on
    this machine (git.status's own reading); nothing is traced, as a view's reading is not."""
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.tools import gitlocal

    try:
        found = gitlocal.status(folder=folder)
    except (PreconditionError, OSError):
        return {"repository": False}
    changed = len(set(found["staged"]) | set(found["unstaged"]) | set(found["untracked"]))
    return {"repository": True, "branch": found["branch"], "upstream": found["upstream"],
            "ahead": found["ahead"], "behind": found["behind"], "changed": changed,
            "github": found["github"], "said": found["said"]}  # fmt: skip


class Server:
    """Reads the extension's messages and serves them. ``runner(text, folder, request_id)``
    runs one request and returns its outcome (the session's, on the session thread)."""

    def __init__(self, channel: Channel, runner: Any) -> None:
        self.channel = channel
        self.questions = Questions(channel)
        self.runner = runner
        self.work: queue.Queue = queue.Queue()

    def handle(self, message: dict[str, Any]) -> bool:
        """One message; False when the extension said goodbye."""
        kind = message.get("type")
        if kind == "hello":
            from vesper.core.gitwords import PHRASES

            self.channel.send({"type": "ready", "version": VERSION,
                               "phrases": [[g, list(p)] for g, p in PHRASES]})  # fmt: skip
        elif kind == "ask":
            text = str(message.get("text") or "").strip()
            if not text or len(text) > 20_000:
                self.channel.send(
                    {
                        "type": "error",
                        "id": message.get("id"),
                        "message": "say what to do (at most 20,000 characters)",
                    }
                )
            else:
                self.work.put(
                    (str(message.get("id") or ""), text, str(message.get("folder") or ""))
                )
        elif kind == "answer":
            if not self.questions.answer(str(message.get("qid") or ""), message.get("value")):
                self.channel.send({"type": "error", "message": "no question is waiting by that id"})
        elif kind == "status":
            self.channel.send({"type": "status", "id": message.get("id"),
                               **repository_state(str(message.get("folder") or ""))})  # fmt: skip
        elif kind == "bye":
            return False
        else:
            self.channel.send({"type": "error", "message": f"unknown message {kind!r}"})
        return True

    def worker(self) -> None:
        """The session thread: one request at a time, in order."""
        while True:
            item = self.work.get()
            if item is None:
                return
            request_id, text, folder = item
            try:
                outcome = self.runner(text, folder, request_id)
                self.channel.send({"type": "result", "id": request_id, **result_view(outcome)})
            except Exception as error:  # noqa: BLE001 - said to the extension, never a crash
                self.channel.send(
                    {
                        "type": "error",
                        "id": request_id,
                        "message": f"{type(error).__name__}: {error}"[:500],
                    }
                )

    def serve(self, lines: Any) -> None:
        thread = threading.Thread(target=self.worker, name="vesper-vscode-session", daemon=True)
        thread.start()
        for raw in lines:
            if len(raw) > MAX_LINE:
                self.channel.send({"type": "error", "message": "a message over 200 KB"})
                continue
            try:
                message = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                self.channel.send({"type": "error", "message": "a line that is not JSON"})
                continue
            if not isinstance(message, dict):
                self.channel.send({"type": "error", "message": "a message must be an object"})
                continue
            if not self.handle(message):
                break
        self.work.put(None)
        thread.join(timeout=5)


def result_view(outcome: Any) -> dict[str, Any]:
    """The page's own view of the outcome (``api/present.present``), plus one line to show."""
    from vesper.api.present import present

    view = present(outcome)
    # a capability's own sentence (its paragraph field), else the headline or a reply's words
    said = next((str(f.get("value") or "") for f in view.get("fields") or []
                 if isinstance(f, dict) and f.get("display") == "paragraph" and f.get("value")),
                "")  # fmt: skip
    said = said or str(view.get("text") or view.get("headline") or outcome.reason or "")
    return {"status": outcome.status, "trace": outcome.trace_id, "view": view,
            "said": said or str(outcome.status)}  # fmt: skip


def session_runner(session: Any, server: "Server") -> Any:
    """Runs a request in the session as typed in VS Code: the folder is the folder in front."""
    from vesper.cli.request import run_in_session
    from vesper.cli.session import model_answerer

    def run(text: str, folder: str, request_id: str) -> Any:
        def piece(chunk: str) -> None:
            server.channel.send({"type": "text", "id": request_id, "piece": chunk})

        def progress(event: Any) -> None:
            from vesper.cli.request import describe_progress

            server.channel.send({"type": "progress", "id": request_id,
                                 "line": describe_progress(event)})  # fmt: skip

        place = Path(folder) if folder and Path(folder).is_dir() else None
        return run_in_session(
            session, text, entry_point="vscode", cwd=place,
            confirm=EditorConfirm(server.questions, request_id),
            disambiguator=EditorChooser(server.questions, request_id),
            answerer=model_answerer(session, piece), progress=progress,
        )  # fmt: skip

    return run


def main() -> int:
    """Serve on this process's stdin and stdout until the extension says goodbye or goes."""
    from vesper.cli.session import open_session

    out = sys.stdout.buffer
    sys.stdout = sys.stderr  # nothing the request path prints may reach the channel
    channel = Channel(out)
    with open_session("vscode") as session:
        server = Server(channel, None)
        server.runner = session_runner(session, server)
        stream = (line.decode("utf-8", "replace") for line in sys.stdin.buffer)
        server.serve(stream)
    return 0
