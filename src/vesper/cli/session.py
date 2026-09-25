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
        registry = Registry.load(embedder=embedder, cache=default_cache())
    except RegistryError as error:
        raise SessionError(str(error)) from error

    try:
        with (
            TraceWriter(redactor=gate.redactor) as writer,
            TraceStore(writer.db_path) as store,
            UndoJournal() as journal,
        ):
            yield Session(
                registry, embedder, Executor(), writer, store, gate, journal, vault, entry_point
            )
    except StoreLockedError as error:
        raise SessionError(str(error)) from error
