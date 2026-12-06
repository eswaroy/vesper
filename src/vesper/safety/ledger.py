"""The tamper-evident record (signature capability S1): every trace row and journal row,
committed to a hash chain whose head is signed by a key that never leaves the machine.

**What is committed.** Each time vesper writes a row of a ledgered table (``traces`` in the
trace store; ``undo_journal``, ``remote_changes`` and ``operations`` in the undo journal), the
row as stored is committed: ``commitment = SHA-256(salt || the row's canonical JSON)``, with a
fresh 16-byte salt kept beside it. Each entry's ``link`` is the SHA-256 of the entry before it
and of this one (sequence, kind, table, commitment, time), so removing, inserting or reordering
an entry breaks every link after it. The ledger holds no content: a commitment says nothing
without its salt and the row.

**How vesper's own writes are told from anyone else's.** SQLite triggers on each ledgered table
queue the row ids written in ``ledger_dirty``. Vesper's own writes run inside ``recorded``
(the trace store) or through ``LedgeredConnection`` (the journal): in the same transaction,
the ids its statement queued are committed and the head is signed again. A row changed from
outside vesper (another program, a hand edit) is never committed, so ``verify`` finds it
altered, removed or unrecorded.

**Forgetting still works.** A row vesper deletes (``vesper forget``, ``vesper purge``, the
journal's own forget) leaves its entries as tombstones: the salt and the row id are destroyed,
the commitment stays (it now says nothing), and a ``forget`` entry naming the tombstones' places
is appended, so the chain stays whole. A salt erased by anyone else is a tombstone no
``forget`` entry names, and ``verify`` says so.

**The signed head.** With a signing key (``vesper ledger key new``: Ed25519, the private key in
the vault as ``ledger_signing_key``), every write signs the chain's newest (sequence, link).
Rewriting the chain then needs the key. The limit, stated: a program running as the owner can
read the vault too, and the newest entries removed together with their head are noticed only
against a head held elsewhere (a receipt someone has; ``vesper ledger head``).

**Receipts** (``export_receipt``): what ``vesper trace ID --receipt`` shows, the commitments of
the request's rows, the chains' heads and the public key, signed. ``python -m
vesper.safety.receipts FILE`` verifies one with nothing but the file.
"""

import base64
import contextlib
import hashlib
import json
import os
import struct
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.memory import sqlite as db


@dataclass(frozen=True, slots=True)
class Chain:
    name: str
    tables: tuple[str, ...]
    integer_ids: bool  # the journal's ids are integers; a trace's are text


TRACES = Chain("traces", ("traces",), integer_ids=False)
JOURNAL = Chain("journal", ("undo_journal", "remote_changes", "operations"), integer_ids=True)
KEY_NAME = "ledger_signing_key"
GENESIS = bytes(32)
_SALT_BYTES = 16


class LedgerError(RuntimeError):
    """The ledger cannot do what was asked (no signing key for a receipt, a missing trace)."""


# ------------------------------------------------------------------ schema
def schema(chain: Chain) -> list[str]:
    statements = [
        "CREATE TABLE IF NOT EXISTS ledger ("
        " seq INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('row', 'seal', 'forget')),"
        " tbl TEXT, ref TEXT, salt BLOB, commitment BLOB NOT NULL, covers TEXT,"
        " at REAL NOT NULL, link BLOB NOT NULL)",
        "CREATE INDEX IF NOT EXISTS ledger_by_ref ON ledger(tbl, ref)",
        "CREATE TABLE IF NOT EXISTS ledger_head ("
        " chain TEXT PRIMARY KEY, seq INTEGER NOT NULL, link BLOB NOT NULL, key_id TEXT,"
        " signature BLOB, at REAL NOT NULL)",
        "CREATE TABLE IF NOT EXISTS ledger_dirty ("
        " n INTEGER PRIMARY KEY, tbl TEXT NOT NULL, ref TEXT NOT NULL, op TEXT NOT NULL)",
        # The ledger is append-only: only a tombstone's salt and row id may be erased.
        "CREATE TRIGGER IF NOT EXISTS ledger_append_only BEFORE UPDATE ON ledger WHEN"
        " NEW.seq IS NOT OLD.seq OR NEW.kind IS NOT OLD.kind OR NEW.tbl IS NOT OLD.tbl"
        " OR NEW.commitment IS NOT OLD.commitment OR NEW.covers IS NOT OLD.covers"
        " OR NEW.at IS NOT OLD.at OR NEW.link IS NOT OLD.link"
        " OR (NEW.salt IS NOT NULL AND NEW.salt IS NOT OLD.salt)"
        " OR (NEW.ref IS NOT NULL AND NEW.ref IS NOT OLD.ref)"
        " BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END",
        "CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON ledger"
        " BEGIN SELECT RAISE(ABORT, 'the ledger is append-only'); END",
    ]
    for table in chain.tables:
        for event, op, row in (("INSERT", "w", "NEW"), ("UPDATE", "w", "NEW"),
                               ("DELETE", "d", "OLD")):  # fmt: skip
            statements.append(
                f"CREATE TRIGGER IF NOT EXISTS ledger_{table}_{event.lower()} AFTER {event} ON"  # noqa: S608 - fixed table names
                f" {table} BEGIN INSERT INTO ledger_dirty (tbl, ref, op) VALUES ('{table}',"
                f" CAST({row}.id AS TEXT), '{op}'); END"
            )
    return statements


def present(conn: Any) -> bool:
    """Whether this database has a ledger (a snapshot from before S1 has none)."""
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'ledger_dirty'"
        ).fetchone()
        is not None
    )


# ------------------------------------------------------------------ the arithmetic
def canonical(columns: Sequence[str], values: Sequence[Any]) -> bytes:
    """A row as bytes: its non-NULL columns by name (a column a later migration adds, NULL in
    older rows, changes nothing), sorted, in compact JSON; a blob as its hex."""
    row = {}
    for name, value in zip(columns, values, strict=True):
        if value is None:
            continue
        row[name] = {"hex": bytes(value).hex()} if isinstance(value, bytes | memoryview) else value
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def commitment(table: str, salt: bytes, row: bytes) -> bytes:
    return hashlib.sha256(b"vesper-ledger-row-v1\0" + salt + table.encode() + b"\0" + row).digest()


def link(previous: bytes, seq: int, kind: str, table: str | None, committed: bytes, at: float,
         covers: str | None) -> bytes:  # fmt: skip
    return hashlib.sha256(
        b"vesper-ledger-link-v1\0" + previous + struct.pack(">Q", seq) + kind.encode() + b"\0"
        + (table or "").encode() + b"\0" + committed + struct.pack(">d", at)
        + (covers or "").encode()
    ).digest()  # fmt: skip


def head_message(chain: str, seq: int, linked: bytes) -> bytes:
    return b"vesper-ledger-head-v1\0" + chain.encode() + b"\0" + struct.pack(">Q", seq) + linked


def _row(conn: Any, chain: Chain, table: str, ref: str) -> tuple[list[str], tuple] | None:
    key: Any = int(ref) if chain.integer_ids else ref
    cursor = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (key,))  # noqa: S608 - fixed names
    found = cursor.fetchone()
    if found is None:
        return None
    return [d[0] for d in cursor.description], tuple(found)


def _last(conn: Any) -> tuple[int, bytes]:
    found = conn.execute("SELECT seq, link FROM ledger ORDER BY seq DESC LIMIT 1").fetchone()
    return (int(found[0]), bytes(found[1])) if found else (0, GENESIS)


def _append(conn: Any, kind: str, table: str | None, ref: str | None, salt: bytes | None,
            committed: bytes, covers: str | None = None) -> int:  # fmt: skip
    seq, previous = _last(conn)
    seq += 1
    at = time.time()
    conn.execute(
        "INSERT INTO ledger (seq, kind, tbl, ref, salt, commitment, covers, at, link)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (seq, kind, table, ref, salt, committed, covers, at,
         link(previous, seq, kind, table, committed, at, covers)),
    )  # fmt: skip
    return seq


def _commit_row(conn: Any, chain: Chain, table: str, ref: str, kind: str = "row") -> bool:
    found = _row(conn, chain, table, ref)
    if found is None:
        return False
    salt = os.urandom(_SALT_BYTES)
    _append(conn, kind, table, ref, salt, commitment(table, salt, canonical(*found)))
    return True


def _tombstone(conn: Any, pairs: Iterable[tuple[str, str]]) -> None:
    seqs: list[int] = []
    for table, ref in pairs:
        seqs += [int(r[0]) for r in conn.execute(
            "SELECT seq FROM ledger WHERE tbl = ? AND ref = ?", (table, ref))]  # fmt: skip
        conn.execute("UPDATE ledger SET salt = NULL, ref = NULL WHERE tbl = ? AND ref = ?",
                     (table, ref))  # fmt: skip
    if seqs:
        covers = json.dumps(sorted(seqs), separators=(",", ":"))
        _append(conn, "forget", None, None, None, hashlib.sha256(covers.encode()).digest(), covers)


# ------------------------------------------------------------------ vesper's own writes
def marker(conn: Any) -> int:
    return int(conn.execute("SELECT COALESCE(MAX(n), 0) FROM ledger_dirty").fetchone()[0])


def settle(conn: Any, chain: Chain, after: int) -> None:
    """Inside the writer's transaction: commit the rows its statements queued (after ``after``),
    tombstone the ones it deleted, sign the head again."""
    queued = conn.execute(
        "SELECT tbl, ref, op FROM ledger_dirty WHERE n > ? ORDER BY n", (after,)
    ).fetchall()
    if not queued:
        return
    last: dict[tuple[str, str], str] = {}
    for table, ref, op in queued:
        if str(table) in chain.tables:  # only the chain's own fixed tables are ever read
            last[(str(table), str(ref))] = str(op)
    deleted = [pair for pair, op in last.items() if op == "d"]
    _tombstone(conn, deleted)
    for (table, ref), op in last.items():
        if op == "w":
            _commit_row(conn, chain, table, ref)
    conn.execute("DELETE FROM ledger_dirty WHERE n > ?", (after,))
    sign_head(conn, chain)


@contextlib.contextmanager
def recorded(conn: Any, chain: Chain) -> Iterator[None]:
    """Wrap a write inside an open transaction: what it changed is committed with it."""
    if not present(conn):
        yield
        return
    mark = marker(conn)
    yield
    settle(conn, chain, mark)


_WRITES = ("INSERT", "UPDATE", "DELETE", "REPLACE")


def _is_write(sql: str) -> bool:
    return sql.lstrip().split(None, 1)[0].upper() in _WRITES if sql.strip() else False


class LedgeredConnection(db.Connection):
    """The undo journal's connection (autocommit): each write runs in its own transaction with
    the ledger entries for the rows it changed. Every write to the journal is vesper's own."""

    chain: Chain = JOURNAL
    _settling = False

    def _ledgered(self, run: Any) -> Any:
        if self._settling or not present(self):
            return run()
        opened = not self.in_transaction
        if opened:
            super().execute("BEGIN IMMEDIATE")
        try:
            mark = marker(self)
            cursor = run()
            self._settling = True
            try:
                settle(self, self.chain, mark)
            finally:
                self._settling = False
        except BaseException:
            if opened:
                super().execute("ROLLBACK")
            raise
        if opened:
            super().execute("COMMIT")
        return cursor

    def execute(self, sql: str, parameters: Any = (), /) -> Any:
        if not _is_write(sql):
            return super().execute(sql, parameters)
        return self._ledgered(lambda: super(LedgeredConnection, self).execute(sql, parameters))

    def executemany(self, sql: str, parameters: Any, /) -> Any:
        if not _is_write(sql):
            return super().executemany(sql, parameters)
        return self._ledgered(lambda: super(LedgeredConnection, self).executemany(sql, parameters))


def _raw(conn: Any, statement: str) -> Any:
    """Run ``statement`` past ``LedgeredConnection``'s own bookkeeping: it is the ledger writing.
    The driver's method is called directly, so the journal can be plaintext or SQLCipher's."""
    if isinstance(conn, LedgeredConnection):
        return db.Connection.execute(conn, statement)
    return conn.execute(statement)


def seal(conn: Any, chain: Chain) -> int:
    """Commit every row that has no entry yet, as ``seal``: rows that existed before the ledger.
    Called once, when the ledger is first made; never again (a later unrecorded row is a
    finding, not something to bless)."""
    sealed = 0
    for table in chain.tables:
        ids = [str(r[0]) for r in conn.execute(f"SELECT id FROM {table}")]  # noqa: S608
        for ref in ids:
            sealed += _commit_row(conn, chain, table, ref, kind="seal")
    conn.execute("DELETE FROM ledger_dirty")
    if sealed:  # an empty store gets its head with its first row
        sign_head(conn, chain)
    return sealed


def ensure(conn: Any, chain: Chain) -> None:
    """For a database without migrations (the undo journal): make the ledger, and seal the rows
    already there, only the first time (``PRAGMA user_version`` 0 -> 1). A ledger dropped later
    is made again empty, never sealed: its rows are then findings."""
    if int(conn.execute("PRAGMA user_version").fetchone()[0]) >= 1:
        for statement in schema(chain):
            _raw(conn, statement)
        return
    _raw(conn, "BEGIN IMMEDIATE")
    try:
        for statement in schema(chain):
            _raw(conn, statement)
        seal(conn, chain)
        _raw(conn, "PRAGMA user_version = 1")
    except BaseException:
        _raw(conn, "ROLLBACK")
        raise
    _raw(conn, "COMMIT")


# ------------------------------------------------------------------ the signing key
_SIGNER: dict[str, Any] = {}


def _vault() -> Any:
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


# Where the signing key is read from; conftest hands every test an in-memory vault.
vault_factory = _vault


def forget_signer() -> None:
    _SIGNER.clear()


def _private_key() -> Any:
    """The Ed25519 key from the vault, read once a process; None when there is none."""
    if "key" in _SIGNER:
        return _SIGNER["key"]
    key = None
    with contextlib.suppress(Exception):  # no vault, no key: the chain is kept, unsigned
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        value = vault_factory().require([KEY_NAME])[KEY_NAME]
        key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(value.reveal()))
    _SIGNER["key"] = key
    return key


def _public_bytes(private: Any) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def fingerprint(public: bytes) -> str:
    from vesper.safety.receipts import fingerprint as printed

    return printed(public)


def new_key(vault: Any, *, replace: bool = False) -> bytes:
    """Make the signing key (the owner's command); returns the public key."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import (
        Encoding,
        NoEncryption,
        PrivateFormat,
    )

    if not replace and vault.has(KEY_NAME):
        raise LedgerError("a signing key exists already; replacing it needs --replace")
    private = Ed25519PrivateKey.generate()
    raw = private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    vault.set(KEY_NAME, base64.b64encode(raw).decode())
    forget_signer()
    return _public_bytes(private)


def public_key() -> bytes | None:
    private = _private_key()
    return None if private is None else _public_bytes(private)


def sign_head(conn: Any, chain: Chain) -> None:
    seq, linked = _last(conn)
    private = _private_key()
    signature = key_id = None
    if private is not None:
        signature = private.sign(head_message(chain.name, seq, linked))
        key_id = fingerprint(_public_bytes(private))
    conn.execute(
        "INSERT INTO ledger_head (chain, seq, link, key_id, signature, at)"
        " VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(chain) DO UPDATE SET seq = excluded.seq, link = excluded.link,"
        " key_id = excluded.key_id, signature = excluded.signature, at = excluded.at",
        (chain.name, seq, linked, key_id, signature, time.time()),
    )


def resign(conn: Any, chain: Chain) -> None:
    """Sign the head now, in a transaction of its own (the owner's new key)."""
    _raw(conn, "BEGIN IMMEDIATE")
    try:
        sign_head(conn, chain)
    except BaseException:
        _raw(conn, "ROLLBACK")
        raise
    _raw(conn, "COMMIT")


# ------------------------------------------------------------------ verifying
@dataclass(slots=True)
class Report:
    chain: str
    problems: list[str] = field(default_factory=list)
    entries: int = 0
    live: int = 0
    sealed: int = 0
    tombstones: int = 0
    signed: bool | None = None  # True: the head's signature verifies; None: nothing to check it by
    head: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems


def verify(conn: Any, chain: Chain, *, public: bytes | None = None) -> Report:
    """Walk the chain, check every live commitment against its row, every row against the
    ledger, every tombstone against a forget entry, and the head's signature."""
    report = Report(chain.name)
    if not present(conn):
        report.problems.append("this store has no ledger")
        return report
    previous, expected = GENESIS, 1
    latest: dict[tuple[str, str], tuple[int, bytes, bytes, str]] = {}
    tombstoned: set[int] = set()
    covered: set[int] = set()
    for seq, kind, table, ref, salt, committed, covers, at, linked in conn.execute(
        "SELECT seq, kind, tbl, ref, salt, commitment, covers, at, link FROM ledger ORDER BY seq"
    ):
        report.entries += 1
        committed = bytes(committed)
        if seq != expected or link(previous, seq, kind, table, committed, at, covers) != bytes(
            linked
        ):
            report.problems.append(f"the chain breaks at entry {seq}")
            previous, expected = bytes(linked), seq + 1
            continue
        previous, expected = bytes(linked), seq + 1
        if kind == "forget":
            try:
                covered.update(int(s) for s in json.loads(covers or "[]"))
            except ValueError:
                report.problems.append(f"forget entry {seq} cannot be read")
            continue
        if salt is None:
            tombstoned.add(seq)
            continue
        latest[(str(table), str(ref))] = (seq, bytes(salt), committed, kind)
    report.head = expected - 1
    for seq in sorted(tombstoned - covered):
        report.problems.append(
            f"entry {seq} is a tombstone no forget names (a salt erased outside forget)"
        )
    report.tombstones = len(tombstoned)
    for table in chain.tables:
        ids = {str(r[0]) for r in conn.execute(f"SELECT id FROM {table}")}  # noqa: S608
        for (where, ref), (seq, salt, committed, kind) in latest.items():
            if where != table:
                continue
            found = _row(conn, chain, table, ref)
            if found is None:
                report.problems.append(
                    f"{table} row {ref[:8]} was removed outside forget or purge (entry {seq})"
                )
                continue
            if commitment(table, salt, canonical(*found)) != committed:
                report.problems.append(
                    f"{table} row {ref[:8]} was altered after it was recorded (entry {seq})"
                )
            report.live += 1
            report.sealed += kind == "seal"
        recorded_ids = {ref for (where, ref) in latest if where == table}
        for ref in sorted(ids - recorded_ids):
            report.problems.append(f"{table} row {ref[:8]} is not in the ledger")
    _check_head(conn, chain, report, previous, public)
    return report


def _check_head(conn: Any, chain: Chain, report: Report, last_link: bytes,
                public: bytes | None) -> None:  # fmt: skip
    head = conn.execute(
        "SELECT seq, link, signature FROM ledger_head WHERE chain = ?", (chain.name,)
    ).fetchone()
    public = public if public is not None else public_key()
    if head is None:
        if report.entries:
            report.problems.append("the chain has no head")
        return
    seq, linked, signature = int(head[0]), bytes(head[1]), head[2]
    if seq != report.head or linked != last_link:
        report.problems.append(f"the head names entry {seq}; the chain ends at {report.head}")
    if public is None:
        report.signed = None
        return
    if signature is None:
        report.problems.append("the head is not signed although a signing key exists")
        report.signed = False
        return
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(public).verify(
            bytes(signature), head_message(chain.name, seq, linked)
        )
        report.signed = True
    except InvalidSignature:
        report.signed = False
        report.problems.append("the head's signature does not verify")


def row_is_recorded(conn: Any, chain: Chain, table: str, ref: str) -> bool:
    """Is this one row exactly as vesper wrote it: its newest live entry's commitment matches the
    row as stored now? (S4 counts only evidence that passes this.)"""
    if not present(conn):
        return False
    entry = conn.execute(
        "SELECT salt, commitment FROM ledger WHERE tbl = ? AND ref = ? AND salt IS NOT NULL"
        " ORDER BY seq DESC LIMIT 1", (table, ref),
    ).fetchone()  # fmt: skip
    found = _row(conn, chain, table, ref)
    if entry is None or found is None:
        return False
    return commitment(table, bytes(entry[0]), canonical(*found)) == bytes(entry[1])


def against_receipt(conn: Any, chain: Chain, body: dict[str, Any]) -> list[str]:
    """On the owner's machine: does this chain still hold what a receipt (an anchor someone
    else keeps) says it held? A chain cut back to an older signed head looks whole on its own;
    against a later receipt it does not. Kinds of finding only."""
    head = (body.get("heads") or {}).get(chain.name)
    if not isinstance(head, dict) or not present(conn):
        return []
    found: list[str] = []
    seq, _ = _last(conn)
    at = conn.execute("SELECT link FROM ledger WHERE seq = ?", (int(head["entry"]),)).fetchone()
    if at is None:
        found.append(f"the {chain.name} record was rolled back: the receipt names entry "
                     f"{head['entry']}, the chain now ends at {seq}")  # fmt: skip
    elif bytes(at[0]).hex() != head.get("link"):
        found.append(f"the {chain.name} record was rewritten: entry {head['entry']} is not the "
                     "one the receipt names")  # fmt: skip
    for row in body.get("rows") or ():
        if row.get("chain") != chain.name:
            continue
        held = conn.execute(
            "SELECT commitment FROM ledger WHERE seq = ?", (int(row["entry"]),)
        ).fetchone()
        if held is None or bytes(held[0]).hex() != row.get("commitment"):
            found.append(f"entry {row['entry']} ({row.get('table')}) is not the one the receipt "
                         "names")  # fmt: skip
    return found


# ------------------------------------------------------------------ receipts
def _receipt_rows(conn: Any, chain: Chain, pairs: Iterable[tuple[str, str]]) -> list[dict]:
    rows = []
    for table, ref in pairs:
        found = conn.execute(
            "SELECT seq, commitment FROM ledger WHERE tbl = ? AND ref = ? AND salt IS NOT NULL"
            " ORDER BY seq DESC LIMIT 1", (table, ref),
        ).fetchone()  # fmt: skip
        if found is not None:
            rows.append({"chain": chain.name, "table": table, "ref": ref, "entry": int(found[0]),
                         "commitment": bytes(found[1]).hex()})  # fmt: skip
    return rows


def _head(conn: Any, chain: Chain) -> dict[str, Any]:
    seq, linked = _last(conn)
    return {"entry": seq, "link": linked.hex()}


def receipt_body(trace_conn: Any, journal_conn: Any | None, trace_id: str,
                 lines: Sequence[str]) -> dict[str, Any]:  # fmt: skip
    """The receipt before it is signed: what ``--receipt`` shows and the rows' commitments."""
    ids = [str(r[0]) for r in trace_conn.execute(
        "WITH RECURSIVE tree(id) AS (SELECT id FROM traces WHERE id = ?"
        " UNION ALL SELECT t.id FROM traces t JOIN tree ON t.parent_id = tree.id)"
        " SELECT id FROM tree", (trace_id,))]  # fmt: skip
    if not ids:
        raise LedgerError(f"no request {trace_id[:8]} in the trace store")
    rows = _receipt_rows(trace_conn, TRACES, [("traces", i) for i in ids])
    heads = {TRACES.name: _head(trace_conn, TRACES)}
    if journal_conn is not None and present(journal_conn):
        pairs = []
        for table in JOURNAL.tables:
            marks = ", ".join("?" for _ in ids)
            sql = f"SELECT id FROM {table} WHERE trace_id IN ({marks})"  # noqa: S608 - fixed names
            pairs += [(table, str(r[0])) for r in journal_conn.execute(sql, ids)]
        rows += _receipt_rows(journal_conn, JOURNAL, pairs)
        heads[JOURNAL.name] = _head(journal_conn, JOURNAL)
    return {"format": "vesper-receipt/1", "trace": trace_id,
            "made": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "lines": list(lines), "rows": rows,
            "heads": heads}  # fmt: skip


def signed_receipt(body: dict[str, Any]) -> dict[str, Any]:
    private = _private_key()
    if private is None:
        raise LedgerError("no signing key: `vesper ledger key new` makes one")
    from vesper.safety.receipts import canonical_bytes

    public = _public_bytes(private)
    body = {**body, "public_key": base64.b64encode(public).decode(),
            "fingerprint": fingerprint(public)}  # fmt: skip
    body["signature"] = base64.b64encode(private.sign(canonical_bytes(body))).decode()
    return body


def export_receipt(trace_path: Path, journal_path: Path | None, trace_id: str, *,
                   lines: Sequence[str], destination: Path, key: Any = None,
                   journal: Any = None, journal_trace: str | None = None) -> Path:  # fmt: skip
    """Write a signed receipt to ``destination`` (new; never over a file): through the undo
    ``journal`` when given (``vesper undo`` takes it back), else created exclusively."""
    from vesper.memory import sqlite as db

    trace_conn = db.connect(trace_path, key if db.is_encrypted(trace_path) else None,
                            read_only=True)  # fmt: skip
    journal_conn = None
    try:
        if journal_path is not None and journal_path.is_file():
            from vesper.safety.undo import open_read_only

            journal_conn = open_read_only(journal_path)
        body = signed_receipt(receipt_body(trace_conn, journal_conn, trace_id, lines))
    finally:
        trace_conn.close()
        if journal_conn is not None:
            journal_conn.close()
    data = (json.dumps(body, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    if journal is not None:
        journal.create_file(journal_trace or trace_id, destination, lambda h: h.write(data))
    else:
        with destination.open("xb") as handle:
            handle.write(data)
    return destination
