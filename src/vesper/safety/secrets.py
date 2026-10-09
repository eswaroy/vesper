"""Secrets vault: credentials live in the OS credential store and nowhere else.

On Windows the store is Credential Manager, reached through ``keyring``. Every
secret is filed under the service name ``vesper``. Credential stores cannot list
their entries portably, so a small index entry holds names and update times —
never values.

Rules (privacy-egress skill):

- Values never appear in logs, exceptions, reprs, traces, specs, manifests or git.
- Nothing prints a value. Values leave the vault only through ``require()``, wrapped
  in ``SecretValue`` so an accidental print, log line or JSON dump shows a mask.
- The store must be a real OS credential store. Plaintext backends are refused.
"""

import hmac
import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, NoReturn, Protocol

from vesper.safety.redaction import Redactor

logger = logging.getLogger(__name__)

SERVICE = "vesper"
MAX_SECRET_CHARS = 1000  # Credential Manager holds at most 2,560 bytes, stored as UTF-16
_INDEX_KEY = "__vesper_index__"  # cannot collide: names must start with a letter
_NAME = re.compile(r"[a-z][a-z0-9_]{1,63}")
_MASK = "********"

_SECURE_BACKEND_MODULES = frozenset(
    {
        "keyring.backends.Windows",  # Windows Credential Manager
        "keyring.backends.macOS",  # macOS Keychain
        "keyring.backends.SecretService",  # GNOME Keyring / KeePassXC
        "keyring.backends.libsecret",
        "keyring.backends.kwallet",
    }
)


class Backend(Protocol):
    """The subset of the ``keyring`` backend interface the vault uses."""

    def get_password(self, service: str, username: str) -> str | None: ...
    def set_password(self, service: str, username: str, password: str) -> None: ...
    def delete_password(self, service: str, username: str) -> None: ...


class VaultError(RuntimeError):
    """A vault operation failed. Messages never contain secret values."""


class SecretNotFoundError(VaultError):
    pass


class InsecureBackendError(VaultError):
    pass


# A secret nobody types: written by a sign-in the owner runs (2026-10-09, the Google client).
_WRITTEN_BY = {"google_refresh_token": "sign in with `vesper google auth` at a terminal"}


def how_to_add(name: str) -> str:
    """The command that stores ``name``, as a clause: "add it with `vesper secrets set x`"."""
    return _WRITTEN_BY.get(name, f"add it with `vesper secrets set {name}`")


class MissingSecretsError(VaultError):
    """One or more secrets a caller requires are not stored."""

    def __init__(self, names: Iterable[str]) -> None:
        self.names = tuple(names)
        commands = "; ".join(f"vesper secrets set {name}" for name in self.names)
        super().__init__(f"missing secret(s): {', '.join(self.names)}. Store with: {commands}")


class SecretValue:
    """A secret that refuses to reveal itself by accident.

    ``str``, ``repr``, f-strings, logging and ``json.dumps(default=str)`` all show a
    mask. Pickling is refused, so secrets cannot slip into caches or job rows.
    Call ``reveal()`` only at the boundary that needs the raw value, such as an
    HTTP client's authorization header.
    """

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return f"SecretValue('{_MASK}')"

    __str__ = __repr__

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SecretValue):
            return NotImplemented
        return hmac.compare_digest(self._value.encode(), other._value.encode())

    __hash__ = None  # type: ignore[assignment]  # unhashable: never a dict key or set member

    def __reduce__(self) -> NoReturn:
        raise TypeError("SecretValue cannot be pickled")


@dataclass(frozen=True, slots=True)
class SecretInfo:
    name: str
    updated_at: str  # ISO 8601, UTC
    present: bool = True  # False if deleted outside vesper, e.g. in Credential Manager


def validate_name(name: str) -> str:
    if not _NAME.fullmatch(name):
        raise VaultError(
            f"invalid secret name {name!r}: use 2-64 lowercase letters, digits or underscores, "
            "starting with a letter (e.g. gemini_api_key)"
        )
    return name


def check_backend_is_secure(backend: object) -> None:
    """Raise InsecureBackendError unless ``backend`` is an OS credential store."""
    module = type(backend).__module__
    if module == "keyring.backends.chainer":
        inner = list(getattr(backend, "backends", []))
        if inner and all(type(item).__module__ in _SECURE_BACKEND_MODULES for item in inner):
            return
    elif module in _SECURE_BACKEND_MODULES:
        return
    raise InsecureBackendError(
        f"credential backend {module}.{type(backend).__name__} is not an OS credential store; "
        "refusing to store secrets"
    )


def default_backend() -> Backend:
    """The OS credential store, verified secure."""
    import keyring  # lazy: ~100 ms to import, paid only by commands that use secrets

    backend = keyring.get_keyring()
    check_backend_is_secure(backend)
    return backend


class SecretsVault:
    """Store, list, remove and hand out secrets."""

    def __init__(self, backend: Backend | None = None, *, service: str = SERVICE) -> None:
        """``backend`` is a test seam. Production code passes nothing and gets the
        verified OS credential store."""
        self._backend = backend if backend is not None else default_backend()
        self._service = service

    def __repr__(self) -> str:
        return f"SecretsVault(service={self._service!r}, backend={type(self._backend).__name__})"

    @property
    def store_name(self) -> str:
        if type(self._backend).__module__ == "keyring.backends.Windows":
            return "Windows Credential Manager"
        return type(self._backend).__name__

    def set(self, name: str, value: str) -> SecretInfo:
        """Store or replace a secret. Surrounding whitespace (a pasted newline) is removed."""
        validate_name(name)
        value = value.strip()
        if not value:
            raise VaultError(f"value for {name} is empty; nothing stored")
        if any(char in value for char in "\r\n\x00"):
            raise VaultError(f"value for {name} spans multiple lines; nothing stored")
        if len(value) > MAX_SECRET_CHARS:
            raise VaultError(
                f"value for {name} is {len(value)} characters; the credential store holds at "
                f"most {MAX_SECRET_CHARS}. Nothing stored"
            )
        self._call("store", name, self._backend.set_password, self._service, name, value)
        index = self._read_index()
        index[name] = datetime.now(UTC).isoformat(timespec="seconds")
        self._write_index(index)
        return SecretInfo(name=name, updated_at=index[name])

    def has(self, name: str) -> bool:
        validate_name(name)
        return self._get(name) is not None

    def names(self) -> list[SecretInfo]:
        """Stored secret names, sorted. Never values."""
        return [
            SecretInfo(name=name, updated_at=updated_at, present=self._get(name) is not None)
            for name, updated_at in sorted(self._read_index().items())
        ]

    def remove(self, name: str) -> None:
        """Permanently delete a secret."""
        validate_name(name)
        if self._get(name) is None:
            raise SecretNotFoundError(f"no secret named {name}")
        self._call("delete", name, self._backend.delete_password, self._service, name)
        index = self._read_index()
        if index.pop(name, None) is not None:
            self._write_index(index)

    def require(self, names: Iterable[str]) -> dict[str, SecretValue]:
        """Values for a handler's ``requires_secrets``. Reports every missing name at once."""
        wanted = [validate_name(name) for name in names]
        values: dict[str, SecretValue] = {}
        missing: list[str] = []
        for name in wanted:
            raw = self._get(name)
            if raw is None:
                missing.append(name)
            else:
                values[name] = SecretValue(raw)
        if missing:
            raise MissingSecretsError(missing)
        return values

    def redactor(self) -> Redactor:
        """A Redactor that also removes every stored value, exactly.

        It is a snapshot: a long-running process must rebuild it after secrets change.
        Pattern redaction still catches rotated keys of known formats in the meantime.
        """
        known = {}
        for name in self._read_index():
            raw = self._get(name)
            if raw is not None:
                known[name] = raw
        return Redactor(known)

    # ---------------------------------------------------------------- internals
    def _get(self, name: str) -> str | None:
        return self._call("read", name, self._backend.get_password, self._service, name)

    def _call(self, action: str, name: str, func: Any, *args: Any) -> Any:
        try:
            return func(*args)
        except Exception as exc:
            # The keyring error type is informative; its message is not included.
            raise VaultError(
                f"credential store could not {action} secret {name} ({type(exc).__name__})"
            ) from None

    def _read_index(self) -> dict[str, str]:
        raw = self._call("read", "index", self._backend.get_password, self._service, _INDEX_KEY)
        if raw is None:
            return {}
        try:
            index = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("secrets index is unreadable; it will be rebuilt on the next set")
            return {}
        if not isinstance(index, dict):
            logger.warning("secrets index has an unexpected shape; it will be rebuilt")
            return {}
        return {str(key): str(value) for key, value in index.items() if _NAME.fullmatch(str(key))}

    def _write_index(self, index: dict[str, str]) -> None:
        encoded = json.dumps(index, sort_keys=True)
        self._call("store", "index", self._backend.set_password, self._service, _INDEX_KEY, encoded)
