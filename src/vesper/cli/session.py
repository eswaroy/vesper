"""One loaded vesper, shared by every way of talking to it (plan Revision 4, section 0.6).

A typed one-shot command, the interactive shell and (Phase 4) a voice or hotkey front end all
do the same thing: hand a request to ``run_request`` and show what comes back. What differs is
only *where the request came from* (``entry_point``) and *how a question is put to the
person* (a confirmation prompt, a spoken read-back). This module owns the part they share:
loading the embedding model, the registry, the trace writer and the undo journal once.

Loading costs about 0.5 s (the embedding model is most of it). A one-shot command pays it every
time; the shell pays it once and answers every later request warm, which is why the shell
exists (documents/startup-latency.md).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any


class SessionError(RuntimeError):
    """vesper could not start. The message says why, in words a person can act on."""


@dataclass(slots=True)
class Session:
    registry: Any
    embedder: Any
    executor: Any
    writer: Any  # vesper.memory.traces.TraceWriter
    store: Any  # vesper.memory.traces.TraceStore
    gate: Any  # vesper.safety.sensitivity.EgressGate
    journal: Any  # vesper.safety.undo.UndoJournal
    vault: Any = None  # the secrets vault, or None when it is locked (local work still runs)
    entry_point: str = "cli"
    http: Any = None  # one HTTP client for model answers, made on the first one
    shadow: Any = None  # one shadow runner (core/shadow.py), drained before the writer closes
    cache: Any = None  # one answer cache (memory/cache.py): its semantic index loads once
    triage: Any = None  # the installed triage heads (triage/heads.py), or None: none trained
    jobs: Any = None  # the job queue (jobs/queue.JobStore): long work waits there (Phase 4)
    library: Any = None  # the owner's books and papers (core/knowledge_answer.Library)
    corpus: Any = None  # the owner's indexed files (core/grounded.Corpus), or None (Phase 5)
    facts: Any = None  # what the owner said to remember (memory/facts.FactStore) (Phase 5)
    conversations: Any = None  # the owner's past conversations (core/past.Conversations)
    # W03: what a stopped vesper left mid-way, settled when this session opened (recovery.Found)
    recovered: Any = ()
    memory_error: str | None = None  # unavailable memory must not revive old derived context

    def close_models(self) -> None:
        """Finish shadow runs, then close the HTTP client. Before the trace writer closes."""
        if self.shadow is not None:
            self.shadow.drain()
            self.shadow = None
        if self.http is not None:
            self.http.close()
            self.http = None


def model_answerer(session: Session, on_text: Any, begins: Any = None) -> Any:
    """What the router needs to send a request to a model; None when the vault is locked.

    Built once per session and reused: the ladder from the model registry, the exploring
    policy, and the session's client and shadow runner (plan Revision 4: one front door, the
    same model path for the one-shot command and the prompt).
    """
    if session.vault is None:
        return None
    from vesper.cli import ask as ask_cli
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer

    if session.http is None:
        session.http = ask_cli.http_client_factory()
    if session.shadow is None:
        session.shadow = ask_cli.shadow_runner(
            vault=session.vault, gate=session.gate, client=session.http,
            writer=session.writer, store=session.store,
        )  # fmt: skip
    return ModelAnswerer(
        ladder(), session.vault, session.http, on_text, ask_cli.policy_factory(), session.shadow,
        begins=begins,
    )  # fmt: skip


def _secret_names(vault: Any) -> frozenset[str]:
    """Which secrets exist (names only, never values), so a capability that needs one is
    refused with the command that adds it rather than failing mid-run (Phase 4: the first such
    capability is social.post_bluesky). A locked vault means none."""
    if vault is None:
        return frozenset()
    try:
        return frozenset(info.name for info in vault.names() if info.present)
    except Exception:  # noqa: BLE001 - an unreadable vault is a vault with nothing in it
        return frozenset()


@contextmanager
def open_session(entry_point: str = "cli") -> Iterator[Session]:
    """Load everything a request needs and close it all again on exit."""
    from vesper.capabilities.registry import Registry, RegistryError, default_cache
    from vesper.cli import secrets as secrets_cli
    from vesper.cli.capabilities import embedder_factory
    from vesper.core.executor import Executor
    from vesper.memory.sqlite import StoreLockedError
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.secrets import VaultError
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.undo import UndoJournal

    vault: Any = None
    try:
        # The vault only supplies known secret *values* to redact. Without it, patterns
        # still mask keys; a locked vault must not stop local work.
        vault = secrets_cli.vault_factory()
        gate = EgressGate(vault.redactor())
    except VaultError:
        vault, gate = None, EgressGate(Redactor())

    embedder = embedder_factory()
    try:
        from vesper.capabilities.health import HealthState

        # What this machine has set aside (Phase 6, `vesper health`): offered as unavailable.
        registry = Registry.load(
            embedder=embedder, cache=default_cache(), health=HealthState.open()
        )
    except RegistryError as error:
        raise SessionError(str(error)) from error

    try:
        with (
            TraceWriter(redactor=gate.redactor) as writer,
            TraceStore(writer.db_path) as store,
            UndoJournal() as journal,
        ):
            session = Session(
                registry, embedder, Executor(secrets_present=_secret_names(vault)), writer,
                store, gate, journal, vault, entry_point,
            )  # fmt: skip
            session.triage = _installed_heads()
            from vesper.jobs.queue import JobStore

            session.jobs = JobStore()
            session.recovered = _recover(journal, writer, store, session.jobs)
            session.corpus = _open_corpus(embedder)
            session.library = _open_library(embedder)
            try:
                session.facts = _open_facts()
            except Exception as error:  # noqa: BLE001 - continue without stale memory, trace type only
                session.memory_error = type(error).__name__
            session.conversations = _open_conversations(embedder)
            try:
                yield session
            finally:
                session.close_models()
                if session.corpus is not None:
                    session.corpus.close()
                if session.library is not None:
                    session.library.close()
                if session.facts is not None:
                    session.facts.close()
                if session.conversations is not None:
                    session.conversations.close()
    except StoreLockedError as error:
        raise SessionError(str(error)) from error


def _recover(journal: Any, writer: Any, store: Any, jobs: Any) -> list[Any]:
    """W03: what a vesper that stopped (a crash, a kill, the machine going down) left mid-way,
    read back and settled: its trace rows written, what was made confirmed, what is unclear
    said. A queued job's is left to the job; an operation another running vesper holds is left
    alone. A failure here is tried again at the next opening and at the retry: never fatal."""
    from vesper.core import recovery

    try:
        return recovery.check_all(journal, writer, store, jobs=jobs)
    except Exception:  # noqa: BLE001 - recovery is retried at the retry and the next opening
        return []


def _open_corpus(embedder: Any) -> Any:
    """The owner's indexed files, opened with the trace store's key; None when there is no
    index (nothing added yet) or it cannot be opened. A corpus problem never stops vesper."""
    from vesper.cli.store import store_key
    from vesper.core.grounded import Corpus
    from vesper.memory.traces import default_db_path

    try:
        return Corpus.open(embedder, key=store_key(default_db_path()))
    except Exception:  # noqa: BLE001 - answers without the files are still answers
        return None


def _open_library(embedder: Any) -> Any:
    """The knowledge library; None when nothing has been added or it cannot be opened."""
    from vesper.core.knowledge_answer import Library
    from vesper.memory.knowledge import store as knowledge

    try:
        return Library.open(embedder, key=knowledge.store_key())
    except Exception:  # noqa: BLE001 - answers without the library are still answers
        return None


def _open_conversations(embedder: Any) -> Any:
    """The past-conversations index, opened with the trace store's key; None when it was never
    built (`vesper conversations index`) or cannot be opened. Never stops vesper."""
    from vesper.cli.store import store_key
    from vesper.core.past import Conversations
    from vesper.memory.traces import default_db_path

    try:
        return Conversations.open(embedder, key=store_key(default_db_path()))
    except Exception:  # noqa: BLE001 - answers without the past are still answers
        return None


def _open_facts() -> Any:
    """The facts store with the trace store's key, created empty on first use. The session
    retains an opening error's type so every request can suppress stale derived context."""
    from vesper.cli.store import store_key
    from vesper.memory.facts import FactStore
    from vesper.memory.traces import default_db_path

    return FactStore(key=store_key(default_db_path()))


def _installed_heads() -> Any:
    """The heads `vesper triage train --install` saved, or None. A bad file never stops vesper."""
    from vesper.cli.triage import bundle_path

    path = bundle_path()
    if not path.is_file():
        return None
    from vesper.triage.heads import Bundle

    try:
        return Bundle.load(path)
    except (OSError, ValueError, KeyError):
        return None
