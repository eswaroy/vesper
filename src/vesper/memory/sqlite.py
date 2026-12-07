"""SQLite connections for vesper's local stores (traces now; cache and jobs later).

**One driver for the trace store: SQLCipher** (``sqlcipher3``, a prebuilt wheel). Opened
without a key it is ordinary SQLite, so a plaintext store works unchanged; opened with a
key it reads and writes an encrypted file (Phase 2 step 7). sqlite-vec and FTS5 were
verified to load under this build before anything was built on it.

Code that touches the trace store imports ``Connection``, ``Row`` and the exception
classes from here, never from ``sqlite3``: SQLCipher's exceptions are not ``sqlite3``'s,
so an ``except sqlite3.Error`` would silently miss them.

The key is a random 256-bit value used raw (``x'…'``): 0.4 ms to open, where a
passphrase runs SQLCipher's key stretching on every open (142 ms measured). It lives in
Windows Credential Manager as ``trace_store_key`` and is revealed only here, at the
boundary that uses it.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import sqlite_vec
from sqlcipher3 import dbapi2 as _driver

Connection = _driver.Connection
Row = _driver.Row
Error = _driver.Error
DatabaseError = _driver.DatabaseError
IntegrityError = _driver.IntegrityError
OperationalError = _driver.OperationalError

KEY_NAME = "trace_store_key"
_PLAIN_HEADER = b"SQLite format 3\x00"


class StoreLockedError(RuntimeError):
    """The store is encrypted and the key given (or found) does not open it."""


def is_encrypted(path: Path | str) -> bool:
    """True when ``path`` exists and is not a plaintext SQLite file (it is SQLCipher's)."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return False
    with path.open("rb") as handle:
        return handle.read(16) != _PLAIN_HEADER


def connect(path: Path | str, key: Any = None, *, read_only: bool = False,
            factory: type[Connection] | None = None) -> Connection:  # fmt: skip
    """Open a connection with sqlite-vec loaded and WAL mode enabled.

    ``key`` is the store's raw key: a ``SecretValue`` (revealed here and nowhere else),
    or 64 hex characters in tests. Without one, an encrypted store is opened with the key
    from Credential Manager; a plaintext store needs none. ``read_only`` opens it for
    reading only (no WAL switch, no writes). ``factory`` is a ``Connection`` subclass (the
    undo journal's ``ledger.LedgeredConnection``).

    Connections are not shared between threads: each thread opens its own.
    Autocommit mode; use ``transaction()`` for atomic writes.
    """
    if key is None and is_encrypted(path):
        key = stored_key()
    target = f"file:{Path(path).as_posix()}?mode=ro" if read_only else str(path)
    conn = _driver.connect(target, timeout=30, isolation_level=None, uri=read_only,
                           factory=factory or Connection)  # fmt: skip
    if key is not None:
        hex_key = key.reveal() if hasattr(key, "reveal") else str(key)
        conn.execute("PRAGMA cipher_log_level = NONE")  # a wrong key is our error, not stderr's
        conn.execute(f"PRAGMA key = \"x'{_checked(hex_key)}'\"")
        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except DatabaseError:
            conn.close()
            raise StoreLockedError(
                f"{Path(path).name} is encrypted and this key does not open it"
            ) from None
    conn.row_factory = Row
    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)  # nothing else may load native code
    if read_only:
        return conn
    conn.execute("PRAGMA journal_mode=WAL")  # the writer thread and readers work concurrently
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def stored_key() -> Any:
    """The trace store's key from Credential Manager, as a ``SecretValue``."""
    from vesper.safety.secrets import MissingSecretsError, SecretsVault

    try:
        return SecretsVault().require([KEY_NAME])[KEY_NAME]
    except MissingSecretsError:
        raise StoreLockedError(
            f"the trace store is encrypted and {KEY_NAME} is not in Credential Manager; "
            "restore it from your key export (vesper store key import)"
        ) from None


def _checked(hex_key: str) -> str:
    if len(hex_key) != 64 or any(char not in "0123456789abcdefABCDEF" for char in hex_key):
        raise StoreLockedError("a trace store key is 64 hexadecimal characters")
    return hex_key


@contextmanager
def transaction(conn: Connection) -> Iterator[Connection]:
    """Run a block atomically; roll back on any exception."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
