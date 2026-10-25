"""Reading a request for a Windows setting, a system switch or an app's own search, by rules
(2026-10-24, stage 1 of the task runner; documents/task-runner.md). No model, no disk.

- **a settings page** (``settings_page``): "open bluetooth settings", "show me the display
  settings", "take me to windows update", "open settings" -> an ``ms-settings:`` page;
- **a system switch** (``control``): Bluetooth or Wi-Fi on or off, the volume (up, down, a
  level, mute), the screen's brightness, media play/pause/next/previous, dark or light mode;
- **an app's own search** (``app_search``): "search spotify for lofi", "play lofi on spotify"
  (Spotify's search opens; pressing play is a step in the app), "search the microsoft store
  for vlc".

A switch must be said with its setting and what to do with it: "turn it up" alone names nothing
(the conversation's follow-ups belong to a model), and a number must be a level ("set the volume
to 30" is 30%).
"""

import re
from dataclasses import dataclass

_POLITE = (
    r"^\s*(?:(?:hey\s+)?vesper[,\s]+)?(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:please\s+)?"
)

# ------------------------------------------------------------------ settings pages
# Windows' own settings pages, by the names a person uses (ms-settings URIs, Windows 10/11).
SETTINGS: dict[str, str] = {
    "": "ms-settings:",
    "bluetooth": "ms-settings:bluetooth",
    "bluetooth and devices": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "wi fi": "ms-settings:network-wifi",
    "wireless": "ms-settings:network-wifi",
    "network": "ms-settings:network-status",
    "internet": "ms-settings:network-status",
    "network and internet": "ms-settings:network-status",
    "airplane mode": "ms-settings:network-airplanemode",
    "flight mode": "ms-settings:network-airplanemode",
    "vpn": "ms-settings:network-vpn",
    "proxy": "ms-settings:network-proxy",
    "mobile hotspot": "ms-settings:network-mobilehotspot",
    "hotspot": "ms-settings:network-mobilehotspot",
    "ethernet": "ms-settings:network-ethernet",
    "data usage": "ms-settings:datausage",
    "display": "ms-settings:display",
    "screen": "ms-settings:display",
    "resolution": "ms-settings:display",
    "screen resolution": "ms-settings:display",
    "brightness": "ms-settings:display",
    "night light": "ms-settings:nightlight",
    "sound": "ms-settings:sound",
    "audio": "ms-settings:sound",
    "notifications": "ms-settings:notifications",
    "notification": "ms-settings:notifications",
    "focus": "ms-settings:quiethours",
    "focus assist": "ms-settings:quiethours",
    "do not disturb": "ms-settings:quiethours",
    "power": "ms-settings:powersleep",
    "power and sleep": "ms-settings:powersleep",
    "sleep": "ms-settings:powersleep",
    "battery": "ms-settings:batterysaver",
    "battery saver": "ms-settings:batterysaver",
    "storage": "ms-settings:storagesense",
    "multitasking": "ms-settings:multitasking",
    "clipboard": "ms-settings:clipboard",
    "about": "ms-settings:about",
    "system": "ms-settings:about",
    "personalization": "ms-settings:personalization",
    "personalisation": "ms-settings:personalization",
    "background": "ms-settings:personalization-background",
    "wallpaper": "ms-settings:personalization-background",
    "desktop background": "ms-settings:personalization-background",
    "colors": "ms-settings:personalization-colors",
    "colours": "ms-settings:personalization-colors",
    "dark mode": "ms-settings:personalization-colors",
    "theme": "ms-settings:themes",
    "themes": "ms-settings:themes",
    "lock screen": "ms-settings:lockscreen",
    "taskbar": "ms-settings:taskbar",
    "start menu": "ms-settings:personalization-start",
    "start": "ms-settings:personalization-start",
    "privacy": "ms-settings:privacy",
    "location": "ms-settings:privacy-location",
    "camera": "ms-settings:privacy-webcam",
    "webcam": "ms-settings:privacy-webcam",
    "microphone": "ms-settings:privacy-microphone",
    "mic": "ms-settings:privacy-microphone",
    "windows update": "ms-settings:windowsupdate",
    "update": "ms-settings:windowsupdate",
    "updates": "ms-settings:windowsupdate",
    "apps": "ms-settings:appsfeatures",
    "installed apps": "ms-settings:appsfeatures",
    "apps and features": "ms-settings:appsfeatures",
    "default apps": "ms-settings:defaultapps",
    "startup apps": "ms-settings:startupapps",
    "startup": "ms-settings:startupapps",
    "account": "ms-settings:yourinfo",
    "accounts": "ms-settings:yourinfo",
    "sign in options": "ms-settings:signinoptions",
    "sign in": "ms-settings:signinoptions",
    "email accounts": "ms-settings:emailandaccounts",
    "date and time": "ms-settings:dateandtime",
    "time": "ms-settings:dateandtime",
    "date": "ms-settings:dateandtime",
    "language": "ms-settings:regionlanguage",
    "region": "ms-settings:regionlanguage",
    "keyboard": "ms-settings:typing",
    "typing": "ms-settings:typing",
    "mouse": "ms-settings:mousetouchpad",
    "touchpad": "ms-settings:devices-touchpad",
    "printers": "ms-settings:printers",
    "printer": "ms-settings:printers",
    "printers and scanners": "ms-settings:printers",
    "devices": "ms-settings:connecteddevices",
    "usb": "ms-settings:usb",
    "game mode": "ms-settings:gaming-gamemode",
    "gaming": "ms-settings:gaming-gamemode",
    "accessibility": "ms-settings:easeofaccess",
    "ease of access": "ms-settings:easeofaccess",
    "narrator": "ms-settings:easeofaccess-narrator",
    "magnifier": "ms-settings:easeofaccess-magnifier",
    "recovery": "ms-settings:recovery",
    "activation": "ms-settings:activation",
    "remote desktop": "ms-settings:remotedesktop",
    "troubleshoot": "ms-settings:troubleshoot",
}
_OPEN = r"(?:open(?:\s+up)?|show(?:\s+me)?|go\s+to|take\s+me\s+to|pull\s+up|bring\s+up|launch)"
_SETTINGS_WORDS = (
    re.compile(_POLITE + _OPEN + r"\s+(?:the\s+|my\s+)?(?:windows\s+)?(?P<page>[a-z][a-z \-&]*?)"
               r"\s+settings?(?:\s+(?:page|app|panel))?\s*[.!?]*\s*$", re.IGNORECASE),
    re.compile(_POLITE + _OPEN + r"\s+(?:the\s+|my\s+)?(?:windows\s+)?settings?(?:\s+(?:app|page))?"
               r"(?:\s+(?:for|on)\s+(?:the\s+|my\s+)?(?P<page>[a-z][a-z \-&]*?))?\s*[.!?]*\s*$",
               re.IGNORECASE),
    re.compile(_POLITE + _OPEN + r"\s+(?P<page>windows\s+update|night\s+light|airplane\s+mode)"
               r"\s*[.!?]*\s*$", re.IGNORECASE),
)  # fmt: skip


def _fold(words: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", words.lower()).split())


@dataclass(frozen=True, slots=True)
class SettingsPage:
    name: str  # as said, folded ("" for Settings itself)
    uri: str  # ms-settings:...


def settings_page(text: str) -> SettingsPage | None:
    """The Windows settings page the words ask to open, or None."""
    for pattern in _SETTINGS_WORDS:
        found = pattern.match(text)
        if found is None:
            continue
        name = _fold(found.group("page") or "")
        name = name.replace("windows ", "", 1) if name.startswith("windows ") and \
            name != "windows update" else name  # fmt: skip
        if name in SETTINGS:
            return SettingsPage(name, SETTINGS[name])
    return None


# ------------------------------------------------------------------ system switches
@dataclass(frozen=True, slots=True)
class Control:
    kind: str  # bluetooth | wifi | volume | brightness | media | theme
    value: str  # on | off | up | down | set | mute | unmute | play_pause | next | previous |
    #             dark | light
    level: int | None = None  # 0-100 for "set"

    def describe(self) -> str:
        what = {"bluetooth": "Bluetooth", "wifi": "Wi-Fi", "volume": "the volume",
                "brightness": "the screen's brightness", "media": "what is playing",
                "theme": "Windows"}[self.kind]  # fmt: skip
        if self.value in ("on", "off"):
            return f"turn {what} {self.value}"
        if self.value == "set":
            return f"set {what} to {self.level}%"
        if self.value in ("up", "down"):
            return f"turn {what} {self.value}"
        if self.value in ("mute", "unmute"):
            return f"{self.value} the sound"
        if self.kind == "media":
            return {"play_pause": "play or pause what is playing", "next": "skip to the next "
                    "track", "previous": "go back to the previous track",
                    "stop": "stop what is playing"}[self.value]  # fmt: skip
        return f"switch Windows to {self.value} mode"


_ON = r"(?:turn\s+on|switch\s+on|enable|activate|start)"
_OFF = r"(?:turn\s+off|switch\s+off|disable|deactivate|stop|kill)"
_RADIO = {"bluetooth": r"blue\s*tooth", "wifi": r"wi[\s-]?fi|wireless|wifi"}
_LEVEL = r"(?P<level>\d{1,3})\s*(?:%|percent|per\s*cent)?"
_VOLUME = r"(?:the\s+)?(?:volume|sound|audio)"
_BRIGHT = r"(?:the\s+)?(?:screen\s+)?(?:brightness|screen)"
_MEDIA = r"(?:the\s+)?(?:music|song|track|video|playback|media|audio|spotify|podcast)"
_CONTROLS: tuple[tuple[re.Pattern[str], str, str], ...] = tuple(
    (re.compile(_POLITE + pattern + r"\s*[.!?]*\s*$", re.IGNORECASE), kind, value)
    for pattern, kind, value in (
        *(p for name, radio in _RADIO.items() for p in (
            (_ON + r"\s+(?:the\s+|my\s+)?(?:" + radio + r")", name, "on"),
            (_OFF + r"\s+(?:the\s+|my\s+)?(?:" + radio + r")", name, "off"),
            (r"(?:turn|switch|put)\s+(?:the\s+|my\s+)?(?:" + radio + r")\s+on", name, "on"),
            (r"(?:turn|switch|put)\s+(?:the\s+|my\s+)?(?:" + radio + r")\s+off", name, "off"),
            (r"(?:" + radio + r")\s+on", name, "on"),
            (r"(?:" + radio + r")\s+off", name, "off"),
        )),
        (r"(?:set|change|put|make)\s+" + _VOLUME + r"\s+(?:to|at)\s+" + _LEVEL, "volume", "set"),
        (_VOLUME + r"\s+(?:to|at)\s+" + _LEVEL, "volume", "set"),
        (r"(?:turn|crank|bump)\s+(?:up\s+" + _VOLUME + r"|" + _VOLUME + r"\s+up)", "volume", "up"),
        (r"(?:turn|bring)\s+(?:down\s+" + _VOLUME + r"|" + _VOLUME + r"\s+down)", "volume",
         "down"),
        (r"(?:increase|raise|boost)\s+" + _VOLUME, "volume", "up"),
        (r"(?:decrease|lower|reduce)\s+" + _VOLUME, "volume", "down"),
        (_VOLUME + r"\s+up", "volume", "up"),
        (_VOLUME + r"\s+down", "volume", "down"),
        (r"(?:max(?:imum)?\s+volume|" + _VOLUME + r"\s+(?:to\s+)?(?:max|maximum|full))", "volume",
         "max"),
        (r"(?:mute|silence)(?:\s+(?:the\s+)?(?:volume|sound|audio|speakers?|laptop|computer|pc))?",
         "volume", "mute"),
        (r"unmute(?:\s+(?:the\s+)?(?:volume|sound|audio|speakers?|laptop|computer|pc))?", "volume",
         "unmute"),
        (r"(?:set|change|put|make)\s+" + _BRIGHT + r"\s+(?:to|at)\s+" + _LEVEL, "brightness",
         "set"),
        (_BRIGHT + r"\s+(?:to|at)\s+" + _LEVEL, "brightness", "set"),
        (r"(?:increase|raise|turn\s+up|boost)\s+" + _BRIGHT, "brightness", "up"),
        (r"(?:decrease|lower|reduce|turn\s+down|dim)\s+" + _BRIGHT, "brightness", "down"),
        (r"(?:make\s+)?(?:the\s+)?screen\s+brighter", "brightness", "up"),
        (r"(?:make\s+)?(?:the\s+)?screen\s+(?:dimmer|darker)", "brightness", "down"),
        (_BRIGHT + r"\s+up", "brightness", "up"),
        (_BRIGHT + r"\s+down", "brightness", "down"),
        (r"(?:pause|resume|play|unpause)\s+" + _MEDIA, "media", "play_pause"),
        (r"stop\s+" + _MEDIA, "media", "stop"),
        (r"play\s*/?\s*pause", "media", "play_pause"),
        (r"(?:next|skip(?:\s+(?:this|the))?)\s+(?:song|track)|skip\s+(?:this|the)\s+(?:song|track)",
         "media", "next"),
        (r"(?:play\s+)?(?:the\s+)?(?:previous|last)\s+(?:song|track)|go\s+back\s+(?:a|one)\s+"
         r"(?:song|track)", "media", "previous"),
        (r"(?:turn\s+on|switch\s+(?:on|to)|enable|use|go\s+to|change\s+to)\s+(?:the\s+)?dark\s+"
         r"(?:mode|theme)", "theme", "dark"),
        (r"(?:turn\s+on|switch\s+(?:on|to)|enable|use|go\s+to|change\s+to)\s+(?:the\s+)?light\s+"
         r"(?:mode|theme)", "theme", "light"),
        (r"(?:turn|switch)\s+off\s+(?:the\s+)?dark\s+(?:mode|theme)|disable\s+dark\s+(?:mode|theme)",
         "theme", "light"),
        (r"(?:turn|switch)\s+off\s+(?:the\s+)?light\s+(?:mode|theme)", "theme", "dark"),
    )
)  # fmt: skip


def control(text: str) -> Control | None:
    """The system switch the words ask for, or None. A level outside 0-100 is not one."""
    for pattern, kind, value in _CONTROLS:
        found = pattern.match(text)
        if found is None:
            continue
        if value == "max":
            return Control(kind, "set", 100)
        if value == "set":
            level = int(found.group("level"))
            return Control(kind, "set", level) if 0 <= level <= 100 else None
        return Control(kind, value)
    return None


# ------------------------------------------------------------------ an app's own search
# Apps whose own search opens from a link (their registered scheme): checked registered before
# anything is planned (capabilities/actions/system.py).
APP_SEARCHES = {
    "spotify": ("Spotify", "spotify:search:{}"),
    "microsoft store": ("the Microsoft Store", "ms-windows-store://search/?query={}"),
}
_APP_NAMES = {"spotify": "spotify", "microsoft store": "microsoft store",
              "windows store": "microsoft store", "ms store": "microsoft store",
              "store": "microsoft store"}  # fmt: skip
_APP_NAME = r"(?:the\s+)?(?P<app>spotify|microsoft\s+store|windows\s+store|ms\s+store|store)"
_APP_SEARCHES = (
    re.compile(_POLITE + r"(?:search|look\s+up|find)\s+(?:on\s+|in\s+)?" + _APP_NAME
               + r"\s+for\s+(?P<q>.+?)\s*[.!?]*\s*$", re.IGNORECASE),
    re.compile(_POLITE + r"(?:search(?:\s+for)?|look\s+up|find|look\s+for)\s+(?P<q>.+?)\s+"
               r"(?:on|in)\s+" + _APP_NAME + r"(?:\s+app)?\s*[.!?]*\s*$", re.IGNORECASE),
    re.compile(_POLITE + r"(?:play|put\s+on)\s+(?P<q>.+?)\s+(?:on|in|from)\s+(?P<app>spotify)"
               r"\s*[.!?]*\s*$", re.IGNORECASE),
    # "open spotify and search for X" (2026-10-25): as "search spotify for X", the app's search
    re.compile(_POLITE + r"(?:open|launch|start)\s+" + _APP_NAME
               + r"\s*(?:,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+(?:then\s+)?|\s+then\s+)"
               r"(?:search(?:\s+for)?|look\s+(?:up|for)|find)\s+(?P<q>.+?)\s*[.!?]*\s*$",
               re.IGNORECASE),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class AppSearch:
    app: str  # a key of APP_SEARCHES
    query: str
    play: bool  # "play X on spotify": the search opens; pressing play is the app's next step

    def link(self) -> str:
        from urllib.parse import quote

        return APP_SEARCHES[self.app][1].format(quote(self.query))


def app_search(text: str) -> AppSearch | None:
    """An app's own search the words ask for, or None."""
    for number, pattern in enumerate(_APP_SEARCHES):
        found = pattern.match(text)
        if found is None:
            continue
        app = _APP_NAMES[" ".join(found.group("app").lower().split())]
        query = " ".join(found.group("q").strip(" .,;:!?\"'“”‘’").split())
        if query:
            return AppSearch(app, query[:200], play=number == 2)
    return None


__all__ = ["APP_SEARCHES", "SETTINGS", "AppSearch", "Control", "SettingsPage", "app_search",
           "control", "settings_page"]  # fmt: skip
