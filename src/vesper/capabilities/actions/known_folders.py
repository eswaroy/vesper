"""Windows known folders: where "my downloads" actually is on this machine.

"Organise my downloads" names a folder without writing its path. Assuming
``~/Downloads`` would be a guess — the folder can be redirected (OneDrive, another
drive) — so the location is read from Windows itself (``SHGetKnownFolderPath``), which
is what Explorer uses. Anywhere that API does not exist, the answer is None and the
request comes back as a question.

Only folder *words* a person uses are recognised, and each one only in a form that
names the folder rather than a verb: "my downloads", "downloads folder", "desktop" —
never "download the dataset".
"""

import ctypes
import re
import sys
import uuid
from pathlib import Path

# FOLDERID values from KnownFolders.h.
_FOLDER_IDS = {
    "Downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "Pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "Music": "4BD8D571-6D19-48D3-BE97-422220080E43",
    "Videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
    # No words name it in a request (not in _WORDS); a trigger's config says known:Screenshots.
    "Screenshots": "B7BEDE81-DF94-4682-A7D8-57A52620B86F",
}

_WORDS = {
    "Downloads": r"\b(?:my |the )?downloads(?: folder)?\b|\bdownload folder\b",
    "Desktop": r"\b(?:my |the )?desktop(?: folder)?\b",
    "Documents": r"\b(?:my|the) documents(?: folder)?\b|\bdocuments folder\b",
    "Pictures": r"\b(?:my|the) (?:pictures|photos)(?: folder)?\b|\bpictures folder\b",
    "Music": r"\b(?:my|the) music(?: folder)?\b|\bmusic folder\b",
    "Videos": r"\b(?:my|the) videos(?: folder)?\b|\bvideos folder\b",
}
_PATTERNS = {name: re.compile(pattern, re.IGNORECASE) for name, pattern in _WORDS.items()}


def named_in(text: str) -> list[str]:
    """Known folders the request names, in the order they appear."""
    found = [
        (m.start(), name) for name, pattern in _PATTERNS.items() if (m := pattern.search(text))
    ]
    return [name for _, name in sorted(found)]


def location(name: str) -> Path | None:
    """Where Windows says the known folder ``name`` is; None when it cannot say."""
    if sys.platform != "win32" or name not in _FOLDER_IDS:
        return None
    folder_id = _GUID.from_uuid(uuid.UUID(_FOLDER_IDS[name]))
    result = ctypes.c_wchar_p()
    shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]  (Windows only, checked above)
    ole32 = ctypes.windll.ole32  # type: ignore[attr-defined]
    try:
        if shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(result)):
            return None  # a failure HRESULT: no such folder on this machine
        path = Path(result.value) if result.value else None
    finally:
        ole32.CoTaskMemFree(result)
    return path if path is not None and path.is_dir() else None


class _GUID(ctypes.Structure):
    _fields_ = [  # noqa: RUF012  ctypes reads this class attribute by design
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_uuid(cls, value: uuid.UUID) -> "_GUID":
        fields = value.fields
        data4 = (ctypes.c_ubyte * 8)(*value.bytes[8:])
        return cls(fields[0], fields[1], fields[2], data4)
