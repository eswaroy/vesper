"""W06's explicit, bounded address book. No inferred relationships or fuzzy recipients."""

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError
from vesper.memory import sqlite as db

MAX_CONTACTS = 500


def default_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "mail" / "contacts.sqlite"


def store_key() -> Any:
    from vesper.memory.drafts import store_key as draft_key

    return draft_key()


@dataclass(frozen=True, slots=True)
class Contact:
    id: int
    name: str = field(repr=False)
    addresses: tuple[str, ...] = field(repr=False)
    aliases: tuple[str, ...] = field(repr=False)
    source_trace_id: str | None = field(default=None, repr=False)


def checked_text(value: str, *, limit: int = 120) -> str:
    from vesper.capabilities.tools.memory import _gate
    from vesper.safety.sensitivity import Sensitivity

    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise PreconditionError(f"use 1 to {limit} characters")
    if any(ord(c) < 32 for c in value):
        raise PreconditionError("contact fields cannot contain control characters")
    if _gate().classify(value).level is Sensitivity.CRITICAL:
        raise PreconditionError("CRITICAL content is never kept in contacts")
    return " ".join(value.split())


def address(value: str) -> str:
    from vesper.core.eventwords import EMAIL

    value = checked_text(value, limit=254).lower()
    if not EMAIL.fullmatch(value):
        raise PreconditionError("not an email address; choose an exact contact or written address")
    return value


class ContactStore:
    def __init__(self, path: Path | str | None = None, *, key: Any = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path, key)
        self.conn.execute("PRAGMA secure_delete = ON")
        with db.transaction(self.conn):
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS contacts (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " name TEXT NOT NULL, addresses TEXT NOT NULL, aliases TEXT NOT NULL,"
                " created_at REAL NOT NULL, source_trace_id TEXT)"
            )

    def __enter__(self) -> "ContactStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.conn.close()

    def add(self, name: str, addresses: Iterable[str], *, aliases: Iterable[str] = (),
            source_trace_id: str | None = None) -> int:  # fmt: skip
        name = checked_text(name)
        people = list(dict.fromkeys(address(p) for p in addresses))
        names = list(dict.fromkeys(checked_text(n) for n in aliases))
        if not 1 <= len(people) <= 20 or len(names) > 20:
            raise PreconditionError(
                "a contact needs 1 to 20 explicit addresses and up to 20 aliases"
            )
        with db.transaction(self.conn):
            if self.conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0] >= MAX_CONTACTS:
                raise PreconditionError("the address book is full; remove an old entry first")
            cursor = self.conn.execute(
                "INSERT INTO contacts(name, addresses, aliases, created_at, source_trace_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (name, json.dumps(people), json.dumps(names), time.time(), source_trace_id),
            )
        return int(cursor.lastrowid)

    def all(self) -> list[Contact]:
        return [_contact(row) for row in self.conn.execute("SELECT * FROM contacts ORDER BY id")]

    def get(self, number: int) -> Contact | None:
        row = self.conn.execute("SELECT * FROM contacts WHERE id = ?", (number,)).fetchone()
        return _contact(row) if row is not None else None

    def matches(self, query: str) -> list[Contact]:
        key = checked_text(query).casefold()
        return [
            c
            for c in self.all()
            if key in {c.name.casefold(), *(a.casefold() for a in c.aliases), *c.addresses}
        ]

    def resolve(self, query: str) -> str:
        from vesper.core.eventwords import EMAIL

        if EMAIL.fullmatch(query.strip()):
            return address(query)
        found = self.matches(query)
        if not found:
            raise PreconditionError(
                "no exact contact; this is not an email address. Add it with `vesper contacts "
                "add NAME ADDRESS`, or write the exact address; groups need explicit addresses"
            )
        people = list(dict.fromkeys(a for c in found for a in c.addresses))
        if len(found) != 1 or len(people) != 1:
            raise PreconditionError(f"Which address do you mean: {' or '.join(people)}?")
        return people[0]

    def remove(self, number: int) -> bool:
        with db.transaction(self.conn):
            changed = self.conn.execute("DELETE FROM contacts WHERE id = ?", (number,)).rowcount
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return bool(changed)

    def remove_traces(self, trace_ids: Iterable[str]) -> int:
        wanted = set(trace_ids)
        ids = [
            r["id"]
            for r in self.conn.execute("SELECT id, source_trace_id FROM contacts")
            if r["source_trace_id"] in wanted
        ]
        return sum(self.remove(number) for number in ids)


def _contact(row: Any) -> Contact:
    return Contact(
        row["id"],
        row["name"],
        tuple(json.loads(row["addresses"])),
        tuple(json.loads(row["aliases"])),
        row["source_trace_id"],
    )


def resolve_recipients(people: Iterable[str]) -> list[str]:
    return bind_recipients(people)[0]


def bind_recipients(people: Iterable[str]) -> tuple[list[str], list[str]]:
    """Resolve only explicit contact tokens; arbitrary strings never become recipients."""
    resolved = []
    sources = []
    for person in people:
        if person.startswith("contact:"):
            if not default_path().is_file():
                raise PreconditionError("no local contacts; add one with `vesper contacts add`")
            with ContactStore(key=store_key()) as store:
                query = person[len("contact:") :]
                with db.transaction(store.conn):
                    sources.extend(
                        c.source_trace_id for c in store.matches(query) if c.source_trace_id
                    )
                    try:
                        person = store.resolve(query)
                    except PreconditionError as error:
                        error.source_trace_ids = tuple(dict.fromkeys(sources))
                        raise
        resolved.append(person)
    return list(dict.fromkeys(resolved)), list(dict.fromkeys(sources))
