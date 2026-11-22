"""Vesper starting when the owner signs in (W13, their answer of 2026-11-07: yes, off until they
switch it on). A building block of ``vesper remote startup``, never a capability: no request can
reach it, and no trigger, spoken word or phone can turn it on.

One value in the owner's own ``Run`` key (per user, no admin), removed exactly by ``off``. It starts
``vesper ui --background``: no browser, no pill, nothing on screen, the page answering 127.0.0.1.
"""

import sys
from pathlib import Path
from typing import Any

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "vesper"
CORE_NAME = "vesper-core"  # vesper core at sign-in (2026-11-22): its own value, off until typed


class Registry:
    """One value of the one key this touches, so the tests hold a dictionary in its place."""

    def __init__(self, name: str = NAME) -> None:
        self.name = name

    def get(self) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
                value, _ = winreg.QueryValueEx(key, self.name)
        except OSError:
            return None
        return value if isinstance(value, str) else None

    def set(self, command: str) -> None:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            winreg.SetValueEx(key, self.name, 0, winreg.REG_SZ, command)

    def delete(self) -> None:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, self.name)


registry: Any = Registry()
core_registry: Any = Registry(CORE_NAME)


def command() -> str:
    """The program with no console (pythonw, beside this interpreter), vesper, in the background."""
    program = Path(sys.executable).with_name("pythonw.exe")
    if not program.is_file():
        raise FileNotFoundError(f"{program} is not there: vesper cannot start with no console")
    return f'"{program}" -m vesper.cli.main ui --background'


def registered() -> str | None:
    return registry.get()


def register() -> str:
    made = command()
    registry.set(made)
    if registry.get() != made:
        raise OSError("Windows did not keep the sign-in entry")
    return made


def unregister() -> bool:
    """Removed; False when there was nothing to remove."""
    if registry.get() is None:
        return False
    registry.delete()
    return True


# ------------------------------------------------------------------ vesper core (2026-11-22)
def core_command() -> str:
    """vesper core, with no console: the alarms, triggers, standing orders and channels."""
    program = Path(sys.executable).with_name("pythonw.exe")
    if not program.is_file():
        raise FileNotFoundError(f"{program} is not there: vesper cannot start with no console")
    return f'"{program}" -m vesper.cli.main core run'


def core_registered() -> str | None:
    return core_registry.get()


def register_core() -> str:
    made = core_command()
    core_registry.set(made)
    if core_registry.get() != made:
        raise OSError("Windows did not keep the sign-in entry")
    return made


def unregister_core() -> bool:
    if core_registry.get() is None:
        return False
    core_registry.delete()
    return True
