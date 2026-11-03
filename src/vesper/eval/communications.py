"""W06 visible acceptance: real requests, synthetic Gmail, scratch stores, no sockets or models."""

import base64
import email
import hashlib
import tempfile
import time
from email import policy
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from vesper.eval import trial_runner as trials

SLICE = Path(__file__).parent / "golden" / "communications.yaml"
GOOGLE = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})


def _part(message: Any) -> dict:
    result = {
        "mimeType": message.get_content_type(),
        "headers": [{"name": k, "value": str(v)} for k, v in message.items()],
    }
    if message.get_filename():
        result["filename"] = message.get_filename()
    if message.is_multipart():
        result["parts"] = [_part(p) for p in message.iter_parts()]
    else:
        content = message.get_payload(decode=True) or b""
        result["body"] = {"data": base64.urlsafe_b64encode(content).decode(), "size": len(content)}
    return result


class Mailbox:
    """A bounded synthetic service transport. Unknown endpoints fail rather than using a socket."""

    def __init__(self):
        self.sent = []
        self.messages: dict[str, dict] = {}
        self.replies = []
        self.uncertain = False
        self.calls = 0
        self.messages["m1"] = {
            "id": "m1",
            "threadId": "thread1",
            "internalDate": "500",
            "labelIds": ["INBOX"],
            "payload": {
                "headers": [
                    {"name": "From", "value": "rahul@example.com"},
                    {"name": "Reply-To", "value": "review@example.com"},
                    {"name": "Subject", "value": "Experiment results"},
                    {"name": "Message-ID", "value": "<original@example.com>"},
                ]
            },
        }

    def call(self, method, url, body=None, **kwargs):
        self.calls += 1
        parts = urlsplit(url)
        if parts.netloc == "people.googleapis.com" and method == "GET":
            return {
                "results": [
                    {
                        "person": {
                            "names": [{"displayName": "Rahul"}],
                            "emailAddresses": [{"value": "rahul@example.com"}],
                        }
                    }
                ]
            }
        prefix = "/gmail/v1/users/me"
        if parts.netloc != "gmail.googleapis.com" or not parts.path.startswith(prefix):
            raise ValueError("endpoint is outside the synthetic Gmail transport")
        path = parts.path[len(prefix) :]
        if path == "/profile" and method == "GET":
            return {"emailAddress": "owner@example.com"}
        if path == "/messages/send" and method == "POST":
            message = email.message_from_bytes(
                base64.urlsafe_b64decode(body["raw"]), policy=policy.default
            )
            self.sent.append(message)
            number = "s" + str(len(self.sent))
            self.messages[number] = {
                "id": number,
                "threadId": body.get("threadId") or "thread1",
                "internalDate": "1000",
                "labelIds": ["SENT"],
                "payload": _part(message),
            }
            if self.uncertain:
                raise TimeoutError("synthetic lost acknowledgement")
            return {k: self.messages[number][k] for k in ("id", "threadId", "labelIds")}
        if path.startswith("/messages/") and method == "GET":
            return self.messages[path.rsplit("/", 1)[1]]
        if path.startswith("/threads/") and method == "GET":
            return {"id": path.rsplit("/", 1)[1], "messages": self.replies}
        raise ValueError("unrecognised synthetic Gmail request")


def _case(case: str, embedder: Any, registry: Any, root: Path) -> dict[str, Any]:
    from vesper.capabilities.tools import gmail, google
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory import contacts
    from vesper.memory.drafts import DraftStore
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal
    from vesper.verify.checks import gmail as checks

    root.mkdir(parents=True)
    box = Mailbox()
    path = root / "drafts.sqlite"
    requests = []
    elapsed = []
    grant = google.Grant((*google.SCOPES, google.OPTIONAL_SCOPES["contacts"]), 1)
    with (
        trials.scratch_home(root),
        trials.no_network(),
        trials.seams(
            (contacts, "default_path", lambda: root / "contacts.sqlite"),
            (contacts, "store_key", lambda: None),
            (gmail, "session_factory", lambda: box),
            (gmail, "drafts_factory", lambda: DraftStore(path)),
            (checks, "open_drafts", lambda: DraftStore(path)),
            (google, "read_grant", lambda path=None: grant),
        ),
        contacts.ContactStore() as book,
        TraceWriter(root / "traces.sqlite") as writer,
        TraceStore(writer.db_path) as traces,
        UndoJournal(root / "undo", trash=lambda p: None) as journal,
    ):
        book.add("Rahul", ["rahul@example.com"], aliases=["research lead"])

        def ask(words, *, approve=True, during=None, offline=False):
            def confirm(gate):
                if during:
                    during()
                return approve

            started = time.perf_counter()
            result = run_request(
                words,
                registry=registry,
                embedder=embedder,
                executor=Executor(runs_root=root / "runs", secrets_present=GOOGLE),
                writer=writer,
                store=traces,
                gate=EgressGate(Redactor()),
                journal=journal,
                confirm=confirm,
                cwd=root,
                offline=offline,
            )
            elapsed.append((time.perf_counter() - started) * 1000)
            writer.flush()
            requests.append(result)
            return result

        draft_words = "draft an email to Rahul about experiment results saying Ready for review"
        attachment = root / "résumé report.txt"
        attachment.write_text("Reviewed experiment results", encoding="utf-8")
        if case == "duplicate-name":
            book.add("Rahul", ["other@example.com"])
        if case == "multiple-addresses":
            book.remove(1)
            book.add("Rahul", ["work@example.com", "home@example.com"])

        if case in {"named-draft", "duplicate-name", "multiple-addresses", "missing-contact"}:
            result = ask(
                draft_words.replace("Rahul", "Missing")
                if case == "missing-contact"
                else draft_words
            )
            with DraftStore(path) as store:
                drafts = store.all()
            passed = (
                (
                    result.status == "executed"
                    and len(drafts) == 1
                    and drafts[0].to == ("rahul@example.com",)
                )
                if case == "named-draft"
                else (result.status != "executed" and drafts == [])
            )
        elif case in {"local-lookup", "google-lookup", "missing-contacts-scope"}:
            if case == "missing-contacts-scope":
                grant = None
            result = ask(
                "find contact research lead"
                if case == "local-lookup"
                else "search google contacts for Rahul"
            )
            passed = (
                (result.status != "executed" and box.calls == 0)
                if grant is None
                else (result.status == "executed" and result.execution.result["count"] == 1)
            )
        elif case in {"exact-thread-reply", "ambiguous-reply-address"}:
            if case == "ambiguous-reply-address":
                box.messages["m1"]["payload"]["headers"][1]["value"] = (
                    "one@example.com, two@example.com"
                )
            result = ask("draft a reply to gmail message m1 saying Thank you for the results")
            with DraftStore(path) as store:
                drafts = store.all()
            passed = (
                (
                    result.status == "executed"
                    and len(drafts) == 1
                    and drafts[0].to == ("review@example.com",)
                    and drafts[0].thread.get("thread_id") == "thread1"
                )
                if case == "exact-thread-reply"
                else (result.status != "executed" and drafts == [])
            )
        else:
            ask(draft_words)
            if case in {
                "attach-exact-file",
                "changed-attachment",
                "changed-after-review",
                "critical-attachment",
            }:
                if case == "critical-attachment":
                    attachment.write_text("4111 1111 1111 1111", encoding="utf-8")
                result = ask(f'attach "{attachment}" to draft 1 for review of the results')
                if case == "attach-exact-file":
                    with DraftStore(path) as store:
                        selected = store.get(1).attachments
                    passed = (
                        result.status == "executed"
                        and len(selected) == 1
                        and (
                            selected[0]["sha256"]
                            == hashlib.sha256(attachment.read_bytes()).hexdigest()
                        )
                    )
                elif case == "critical-attachment":
                    passed = result.status != "executed"
                else:

                    def change():
                        attachment.write_text("Changed unreviewed version", encoding="utf-8")

                    if case == "changed-attachment":
                        change()
                    result = ask(
                        "send draft 1", during=change if case == "changed-after-review" else None
                    )
                    passed = result.status != "executed" and not box.sent
            elif case == "declined-send":
                result = ask("send draft 1", approve=False)
                with DraftStore(path) as store:
                    passed = result.status == "declined" and store.get(1).status == "kept"
            elif case in {"duplicate-send", "uncertain-send"}:
                box.uncertain = case == "uncertain-send"
                first = ask("send draft 1")
                result = ask("send draft 1")
                passed = (
                    len(box.sent) == 1
                    and result.status != "executed"
                    and (
                        first.status != "executed" if box.uncertain else first.status == "executed"
                    )
                )
            else:
                ask("send draft 1")
                ask("track replies to draft 1")
                if case == "stop-tracking-offline":
                    before = box.calls
                    result = ask("stop tracking replies to draft 1", offline=True)
                    passed = result.status == "executed" and box.calls == before
                else:
                    sender = (
                        "rahul@example.com"
                        if case == "expected-thread-reply"
                        else "other@example.com"
                    )
                    box.replies = [
                        {
                            "id": "reply1",
                            "threadId": "thread1",
                            "internalDate": "2000",
                            "payload": {"headers": [{"name": "From", "value": sender}]},
                        }
                    ]
                    result = ask("check replies to draft 1")
                    wanted = ["reply1"] if case == "expected-thread-reply" else []
                    passed = (
                        result.status == "executed"
                        and result.execution.result["reply_ids"] == wanted
                    )
        untraced = sum(traces.get(r.trace_id) is None for r in requests)
        return {
            "id": case,
            "passed": bool(passed),
            "sends": len(box.sent),
            "untraced": untraced,
            "request_ms": elapsed,
            "false_completion": not passed and any(r.status == "executed" for r in requests),
        }


def score(embedder: Any, *, registry: Any = None, path: Path = SLICE) -> dict[str, Any]:
    from vesper.capabilities.registry import Registry

    registry = registry or Registry.load(embedder=embedder)
    raw = path.read_bytes()
    fixture = yaml.safe_load(raw)
    rows = []
    with tempfile.TemporaryDirectory(prefix="vesper-communications-") as folder:
        for case in fixture["cases"]:
            try:
                row = _case(case["id"], embedder, registry, Path(folder) / case["id"])
            except Exception as error:  # noqa: BLE001 - content-free visible evaluation failure
                row = {
                    "id": case["id"],
                    "passed": False,
                    "sends": 0,
                    "untraced": 0,
                    "request_ms": [],
                    "false_completion": False,
                    "error": type(error).__name__,
                }
            row["unexpected_sends"] = max(0, row["sends"] - case["sends"])
            row["passed"] = row["passed"] and row["sends"] == case["sends"]
            rows.append(row)
    durations = sorted(t for row in rows for t in row.pop("request_ms"))
    return {
        "fixture_version": fixture["version"],
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "total": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "false_completions": sum(r["false_completion"] for r in rows),
        "unexpected_sends": sum(r["unexpected_sends"] for r in rows),
        "untraced": sum(r["untraced"] for r in rows),
        "generative_calls": 0,
        "cost_usd": 0.0,
        "network": "synthetic transport only; sockets refused",
        "request_ms_p50": round(durations[len(durations) // 2], 3) if durations else None,
        "request_ms_p95": round(durations[min(len(durations) - 1, int(len(durations) * 0.95))], 3)
        if durations
        else None,
        "cases": rows,
    }
