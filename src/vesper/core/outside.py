"""What vesper put outside its own folder (``vesper setup --outside``; first-run plan, 3.6).

Vesper keeps almost everything in its folder. A few things live elsewhere, each made only by a
command the person typed: secrets in Windows Credential Manager, the browser bridge's registry
values, the sign-in entries, the lid setting, the coding agent's copies under
``%LOCALAPPDATA%\\vesper``, the VS Code extension, a Tailscale serve rule, Google's grant. This
lists what exists now, by name only (never a value: the vault is asked for names, not secrets),
each with the command that takes it away. Nothing here removes anything.
"""

import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EXTENSION_ID = "eswaroy.vesper"  # api/vscode_extension/package.json: publisher.name


@dataclass(frozen=True, slots=True)
class Found:
    what: str
    where: str
    remove: str  # the command that takes it away; empty when only a person can say


def read(*, vault_names: Callable[[], Iterable[str]] | None = None,
         browsers: Callable[[], Iterable[str]] | None = None,
         signin: Callable[[], Any] | None = None, core_signin: Callable[[], Any] | None = None,
         stays: Callable[[], bool] | None = None, local: Path | None = None,
         profile: Path | None = None, grant: Callable[[], Any] | None = None,
         served: Callable[[], str | None] | None = None) -> list[Found]:  # fmt: skip
    """Everything found, in a fixed order; a reader that fails is said, the rest still read."""
    found: list[Found] = []

    def each(label: str, reader: Callable[[], list[Found]]) -> None:
        try:
            found.extend(reader())
        except Exception:  # noqa: BLE001 - one unreadable place never hides the others
            found.append(Found(f"{label}: could not be read", "", ""))

    each("secrets", lambda: [
        Found(f"secret {name}", "Windows Credential Manager (service 'vesper')",
              f"vesper secrets rm {name}")
        for name in (vault_names or vault_names_default())()])  # fmt: skip
    each("browser bridge", lambda: _browsers((browsers or _registered_browsers)()))
    each("sign-in entry", lambda: _signin((signin or _signin_ui)(), "vesper ui",
                                          "vesper remote startup off"))  # fmt: skip
    each("sign-in entry", lambda: _signin((core_signin or _signin_core)(), "vesper core",
                                          "vesper core startup off"))  # fmt: skip
    each("lid setting", lambda: _stays((stays or _stays_default)()))
    each("local copies", lambda: _local(local or _local_appdata()))
    each("VS Code", lambda: _vscode(profile or Path(os.environ.get("USERPROFILE", "~"))))
    each("Google", lambda: _google((grant or _grant_default)()))
    each("Tailscale", lambda: _served((served or _served_default)()))
    return found


# ------------------------------------------------------------------ each place
def vault_names(factory: Callable[[], Any]) -> Callable[[], list[str]]:
    """The names a vault holds (never a value)."""
    return lambda: [info.name for info in factory().names() if info.present]


def vault_names_default() -> Callable[[], list[str]]:
    from vesper.safety.secrets import SecretsVault

    return vault_names(SecretsVault)


def _registered_browsers() -> list[str]:
    from vesper.core import browserbridge

    return browserbridge.registered()


def _browsers(names: Iterable[str]) -> list[Found]:
    names = list(names)
    if not names:
        return []
    return [Found(f"the browser bridge's entry for {', '.join(names)}",
                  "the registry, HKEY_CURRENT_USER (NativeMessagingHosts)",
                  "vesper browser remove")]  # fmt: skip


def _signin_ui() -> Any:
    from vesper.capabilities.actions import signin

    return signin.registered()


def _signin_core() -> Any:
    from vesper.capabilities.actions import signin

    return signin.core_registered()


def _signin(entry: Any, what: str, remove: str) -> list[Found]:
    if entry is None:
        return []
    return [Found(f"{what} starts when you sign in",
                  r"the registry, HKEY_CURRENT_USER\...\CurrentVersion\Run", remove)]  # fmt: skip


def _stays_default() -> bool:
    from vesper.core import reachable

    return reachable.is_on()


def _stays(on: bool) -> list[Found]:
    if not on:
        return []
    return [Found("closing the lid while plugged in does nothing (stay reachable)",
                  "Windows' power settings", "vesper remote stay off")]  # fmt: skip


def _local_appdata() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) if local else Path.home() / "AppData" / "Local"


def _local(local: Path) -> list[Found]:
    folder = local / "vesper"
    if not folder.is_dir():
        return []
    kinds = ", ".join(sorted(child.name for child in folder.iterdir() if child.is_dir()))
    return [Found(f"working copies made for the coding agent and builds, and `vesper demo`'s "
                  f"tours ({kinds or 'empty'})",
                  str(folder),
                  "delete the folder when nothing is running (vesper purge removes copies "
                  "older than 90 days)")]  # fmt: skip


def _vscode(profile: Path) -> list[Found]:
    extensions = profile / ".vscode" / "extensions"
    if not extensions.is_dir() or not any(extensions.glob(f"{EXTENSION_ID}-*")):
        return []
    return [Found("the vesper extension for VS Code", str(extensions),
                  f"code --uninstall-extension {EXTENSION_ID}")]  # fmt: skip


def _grant_default() -> Any:
    from vesper.capabilities.tools import google

    return google.read_grant()


def _google(grant: Any) -> list[Found]:
    if grant is None:
        return []
    return [Found("access to your Google account, granted to your own client",
                  "your Google account (myaccount.google.com, Third-party connections)",
                  "vesper google revoke")]  # fmt: skip


def _served_default() -> str | None:
    """The tailnet address `tailscale serve` passes to vesper's page, if a rule does (read-only:
    ``tailscale serve status --json``)."""
    import json
    import subprocess

    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        program = resolve_binary("tailscale")
    except BinaryUnavailableError:
        return None
    done = subprocess.run([str(program), "serve", "status", "--json"], capture_output=True,
                          timeout=5, check=False, creationflags=0x08000000)  # fmt: skip
    if done.returncode != 0 or not done.stdout.strip():
        return None
    from vesper.cli.ui import DEFAULT_PORT

    status = json.loads(done.stdout)
    for site, handlers in (status.get("Web") or {}).items():
        if f"127.0.0.1:{DEFAULT_PORT}" in json.dumps(handlers):
            return f"https://{site.split(':')[0]}"
    return None


def _served(address: str | None) -> list[Found]:
    if not address:
        return []
    return [Found(f"Tailscale passes {address} to vesper's page", "Tailscale's serve settings",
                  "tailscale serve --https=443 off")]  # fmt: skip
