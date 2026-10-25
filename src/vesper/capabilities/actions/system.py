"""Windows settings pages, an app's own search, and the system's switches (2026-10-24, stage 1
of the task runner; documents/task-runner.md): ``settings.open``, ``app.search``,
``system.control``.

Tier 1 throughout, the lowest that works (action-safety section 1): a settings page and an
app's search open through the shell's own handler for their registered link (``ms-settings:``,
``spotify:``, ``ms-windows-store:``); Bluetooth and Wi-Fi through Windows' own radio API
(``Windows.Devices.Radios``, by a fixed PowerShell script with the choice in an environment
variable, as the OCR and notifications run); the volume through Core Audio (``comtypes``,
initialised per thread); the brightness through WMI; play/pause/next/previous through the media
keys Windows itself listens for; dark or light mode through the two registry values Windows'
own Settings writes, announced so open apps follow. Nothing is clicked, nothing is typed.

Each switch reads its current state when planned, so the gate shows "turn Bluetooth on (off
now)" and a change already made is said, not made twice; after it is applied the state is read
again (``setting_took_effect``). APP_STATE, CONFIRM, and not journalled: the gate says how to put
it back (the opposite words), never ``vesper undo``. Everything Windows-specific sits behind
``backend``: tests replace it and never touch a radio, a speaker, a screen or the registry.
"""

import os
import subprocess
from dataclasses import dataclass, field
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError
from vesper.core import systemwords

VK_MEDIA = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
STEP = 10  # volume and brightness "up" or "down" move this many points


@dataclass(frozen=True, slots=True)
class SystemChange:
    """What the gate shows: ``open`` (a page or an app's search opens) or ``set`` (a switch)."""

    operation: str
    text: str

    def describe(self) -> str:
        return self.text

    def as_dict(self) -> dict[str, str]:
        return {"operation": self.operation, "target": self.text}


@dataclass(slots=True)
class SystemPlan:
    changes: list[SystemChange] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"system": dict(self.detail)}


# ------------------------------------------------------------------ Windows
_RADIOS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    $task.Result
}
[Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioState, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
$kind = $env:VESPER_RADIO_KIND
$want = $env:VESPER_RADIO_STATE
if ($want) {
    Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
}
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$radio = $radios | Where-Object { $_.Kind -eq $kind } | Select-Object -First 1
if (-not $radio) { 'none'; exit 0 }
if ($want) {
    $status = Await ($radio.SetStateAsync($want)) ([Windows.Devices.Radios.RadioAccessStatus])
    if ("$status" -ne 'Allowed') { "refused:$status"; exit 0 }
}
"$($radio.State)"
"""  # noqa: E501 - a PowerShell script, kept whole as Windows' examples write it
_BRIGHTNESS = r"""
$ErrorActionPreference = 'Stop'
$want = $env:VESPER_BRIGHTNESS
if ($want) {
    $methods = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Select-Object -First 1
    Invoke-CimMethod -InputObject $methods -MethodName WmiSetBrightness -Arguments @{Timeout = 1; Brightness = [byte]$want} | Out-Null
    Start-Sleep -Milliseconds 300
}
(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Select-Object -First 1).CurrentBrightness
"""  # noqa: E501 - a PowerShell script, kept whole


class WindowsSystem:
    """The real switches. Each call is one Windows API; nothing is clicked."""

    def _powershell(self, script: str, env: dict[str, str], timeout_s: float = 20.0) -> str:
        from vesper.core.binaries import resolve_binary

        program = resolve_binary("powershell")
        environment = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
                       "WINDIR": os.environ.get("WINDIR", ""), **env}  # fmt: skip
        done = subprocess.run(  # noqa: S603 - a fixed program and script; the choice is data in env
            [str(program), "-NoProfile", "-NonInteractive", "-Command", script],
            env=environment, capture_output=True, text=True, timeout=timeout_s, check=False,
        )  # fmt: skip
        lines = [line.strip() for line in done.stdout.splitlines() if line.strip()]
        if done.returncode != 0 or not lines:
            raise PlanError("Windows did not answer the request for that setting")
        return lines[-1]

    def radio(self, kind: str, state: str = "") -> str:
        """``on``, ``off`` or ``none`` (no such radio); ``state`` sets it first."""
        name = {"bluetooth": "Bluetooth", "wifi": "WiFi"}[kind]
        answer = self._powershell(_RADIOS, {"VESPER_RADIO_KIND": name,
                                            "VESPER_RADIO_STATE": state.title()})  # fmt: skip
        if answer.startswith("refused:"):
            raise PlanError(f"Windows refused to change it ({answer.split(':', 1)[1]})")
        return {"On": "on", "Off": "off"}.get(answer, "none" if answer == "none" else "off")

    def _endpoint(self):
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL, CoCreateInstance

        from vesper.capabilities.actions import coreaudio

        enumerator = CoCreateInstance(coreaudio.CLSID_ENUMERATOR, coreaudio.IMMDeviceEnumerator,
                                      CLSCTX_ALL)  # fmt: skip
        device = enumerator.GetDefaultAudioEndpoint(0, 1)  # render, multimedia
        return cast(device.Activate(coreaudio.IAudioEndpointVolume._iid_, CLSCTX_ALL, None),
                    POINTER(coreaudio.IAudioEndpointVolume))  # fmt: skip

    def volume(self, level: int | None = None, mute: bool | None = None) -> tuple[int, bool]:
        """The speakers' level (0-100) and whether muted; set first when asked."""
        import comtypes

        comtypes.CoInitialize()
        try:
            endpoint = self._endpoint()
            if level is not None:
                endpoint.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100.0, None)
            if mute is not None:
                endpoint.SetMute(bool(mute), None)
            return round(endpoint.GetMasterVolumeLevelScalar() * 100), bool(endpoint.GetMute())
        except OSError as error:
            raise PlanError(f"the sound could not be read ({type(error).__name__})") from None
        finally:
            comtypes.CoUninitialize()

    def brightness(self, level: int | None = None) -> int:
        env = {"VESPER_BRIGHTNESS": str(max(0, min(100, level)))} if level is not None else {}
        answer = self._powershell(_BRIGHTNESS, env)
        if not answer.isdigit():
            raise PlanError("this screen's brightness cannot be set from Windows (an external "
                            "monitor sets its own)")  # fmt: skip
        return int(answer)

    def media(self, key: str) -> None:
        import ctypes

        code = VK_MEDIA[key]
        user32 = ctypes.windll.user32
        user32.keybd_event(code, 0, 0, 0)
        user32.keybd_event(code, 0, 2, 0)  # KEYEVENTF_KEYUP

    _THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"

    def theme(self, mode: str = "") -> str:
        import winreg

        if mode:
            value = 1 if mode == "light" else 0
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._THEME_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:  # fmt: skip
                winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, value)
                winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, value)
            self._announce_theme()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._THEME_KEY) as key:
            light = winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
        return "light" if light else "dark"

    def _announce_theme(self) -> None:
        """WM_SETTINGCHANGE "ImmersiveColorSet", as Settings sends: open windows follow."""
        import ctypes

        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002,
                                                 2000, ctypes.byref(result))  # fmt: skip

    def open_link(self, link: str) -> None:
        os.startfile(link)  # noqa: S606 - a checked ms-settings:/spotify:/ms-windows-store: link

    def registered(self, scheme: str) -> bool:
        """Whether an app has registered ``scheme`` as its link (HKCR\\<scheme>, URL Protocol)."""
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, scheme) as key:
                winreg.QueryValueEx(key, "URL Protocol")
            return True
        except OSError:
            return False


backend: Any = None  # tests replace it; None means the real WindowsSystem


def _backend() -> Any:
    return backend if backend is not None else WindowsSystem()


# ------------------------------------------------------------------ settings.open
def plan_settings(uri: str = "") -> SystemPlan:
    uri = str(uri or "")
    names = [name for name, page in systemwords.SETTINGS.items() if page == uri]
    if not names:
        raise PlanError(f"{uri or 'that'} is not a settings page vesper opens")
    label = "Settings" if uri == "ms-settings:" else f"{names[0].title()} settings"
    plan = SystemPlan(params={"uri": uri}, detail={"opens": uri})
    plan.changes.append(SystemChange("open", f"{label} in Windows Settings ({uri})"))
    return plan


# ------------------------------------------------------------------ app.search
def _check_words(query: str, destination: str) -> None:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

    try:
        EgressGate(Redactor()).check(query, destination=destination, ceiling=Sensitivity.NORMAL)
    except EgressBlockedError:
        raise PlanError("the words look personal, so vesper does not send them to the app's "
                        "search; search for them yourself if you want to") from None  # fmt: skip


def plan_app_search(app: str = "", query: str = "", play: bool = False) -> SystemPlan:
    query = " ".join(str(query or "").split())
    if app not in systemwords.APP_SEARCHES:
        raise PlanError(f"{app or 'that app'} has no search vesper opens: Spotify or the "
                        "Microsoft Store")  # fmt: skip
    if not query:
        raise PlanError("say what to search for")
    label, template = systemwords.APP_SEARCHES[app]
    scheme = template.split(":", 1)[0]
    if not _backend().registered(scheme):
        raise PlanError(f"{label} is not installed here (Windows has no {scheme}: link)")
    _check_words(query, f"{label}'s search")
    found = systemwords.AppSearch(app, query, bool(play))
    then = "; pressing play is the next step in Spotify" if play else ""
    plan = SystemPlan(params={"app": app, "query": query, "play": bool(play)},
                      detail={"opens": scheme, "app": app})  # fmt: skip
    plan.changes.append(SystemChange("open", f'{label}\'s search for "{query}"{then}'))
    plan.detail["link"] = found.link()
    return plan


# ------------------------------------------------------------------ system.control
def _state(kind: str) -> Any:
    system = _backend()
    if kind in ("bluetooth", "wifi"):
        return system.radio(kind)
    if kind == "volume":
        return system.volume()
    if kind == "brightness":
        return system.brightness()
    if kind == "theme":
        return system.theme()
    return None


def _said(kind: str, state: Any) -> str:
    if kind in ("bluetooth", "wifi"):
        return state
    if kind == "volume":
        level, muted = state
        return f"{level}%{', muted' if muted else ''}"
    if kind == "brightness":
        return f"{state}%"
    return str(state)


def _target(kind: str, value: str, level: int | None, state: Any) -> Any:
    """What the setting should read once applied (None: not readable back, the media keys)."""
    if kind in ("bluetooth", "wifi"):
        return value
    if kind == "volume":
        current, muted = state
        if value == "mute":
            return (current, True)
        if value == "unmute":
            return (current, False)
        new = level if value == "set" else current + (STEP if value == "up" else -STEP)
        return (max(0, min(100, new)), False if value in ("set", "up") else muted)
    if kind == "brightness":
        new = level if value == "set" else state + (STEP if value == "up" else -STEP)
        return max(0, min(100, new))
    if kind == "theme":
        return value
    return None


def plan_control(setting: str = "", action: str = "", level: int = -1) -> SystemPlan:
    kinds = {"bluetooth", "wifi", "volume", "brightness", "media", "theme"}
    if setting not in kinds:
        raise PlanError(f"{setting or 'that'} is not a switch vesper sets")
    wanted = systemwords.Control(setting, action, level if level >= 0 else None)
    state = _state(setting)
    if setting in ("bluetooth", "wifi") and state == "none":
        raise PlanError(f"this machine has no {wanted.describe().split()[1]} radio")
    target = _target(setting, action, wanted.level, state)
    if target is not None and target == state:
        raise PlanError(f"nothing to do: it is already {_said(setting, state)}")
    now = f" ({_said(setting, state)} now)" if state is not None else ""
    plan = SystemPlan(params={"setting": setting, "action": action, "level": level},
                      detail={"setting": setting, "action": action})  # fmt: skip
    plan.changes.append(SystemChange("set", f"{wanted.describe()}{now}"))
    plan.detail["before"] = _said(setting, state) if state is not None else None
    plan.detail["after"] = _said(setting, target) if target is not None else None
    return plan


def _apply_control(setting: str, action: str, level: int) -> Any:
    system = _backend()
    state = _state(setting)
    target = _target(setting, action, level if level >= 0 else None, state)
    if setting in ("bluetooth", "wifi"):
        return system.radio(setting, target)
    if setting == "volume":
        current, muted = target
        if action in ("mute", "unmute"):
            return system.volume(mute=action == "mute")
        return system.volume(level=current, mute=muted)
    if setting == "brightness":
        return system.brightness(target)
    if setting == "theme":
        return system.theme(target)
    system.media(action)
    return None


# ------------------------------------------------------------------ the handlers
class _SystemAction:
    """An ACTION handler: calling it plans; ``apply`` makes exactly that plan."""

    def __call__(self, **params: Any) -> SystemPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> SystemPlan:
        raise NotImplementedError


class SettingsAction(_SystemAction):
    def plan(self, **params: Any) -> SystemPlan:
        return plan_settings(**params)

    def apply(self, plan: SystemPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        change = plan.changes[0].as_dict()
        try:
            _backend().open_link(plan.params["uri"])
        except (OSError, PlanError) as error:
            return {"planned": 1, "opened": [], "skipped": [{**change, "reason": str(error)}]}
        return {"planned": 1, "opened": [{"target": change["target"], "via": "Settings",
                                          "link": plan.params["uri"]}], "skipped": []}  # fmt: skip


class AppSearchAction(_SystemAction):
    def plan(self, **params: Any) -> SystemPlan:
        return plan_app_search(**params)

    def apply(self, plan: SystemPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        change = plan.changes[0].as_dict()
        try:
            again = plan_app_search(**plan.params)  # the app may have gone since the yes
            _backend().open_link(again.detail["link"])
        except (OSError, PlanError) as error:
            return {"planned": 1, "opened": [], "skipped": [{**change, "reason": str(error)}]}
        label = systemwords.APP_SEARCHES[plan.params["app"]][0]
        opened = {"target": change["target"], "via": label, "link": again.detail["link"]}
        return {"planned": 1, "opened": [opened], "skipped": []}


class ControlAction(_SystemAction):
    def plan(self, **params: Any) -> SystemPlan:
        return plan_control(**params)

    def apply(self, plan: SystemPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        change = plan.changes[0].as_dict()
        setting, action = plan.params["setting"], plan.params["action"]
        try:
            after = _apply_control(setting, action, int(plan.params.get("level", -1)))
        except (OSError, PlanError, subprocess.TimeoutExpired) as error:
            return {"planned": 1, "changed": [], "said": f"Not changed: {error}",
                    "skipped": [{**change, "reason": str(error)}]}  # fmt: skip
        now = _said(setting, after) if after is not None else None
        before = plan.detail.get("before")
        said = (f"Done: {change['target'].split(' (')[0]}" + (f"; it is {now} now" if now else "")
                + (f" (it was {before})" if before else "") + ".")  # fmt: skip
        return {"planned": 1, "changed": [{"setting": setting, "action": action, "before": before,
                                           "after": now, "expected": plan.detail.get("after")}],
                "said": said, "skipped": []}  # fmt: skip


open_settings = SettingsAction()
search_app = AppSearchAction()
control = ControlAction()


def app_search_egress(app: str = "", query: str = "", **_: object) -> list[tuple[str, str]]:
    label = systemwords.APP_SEARCHES.get(app, ("the app", ""))[0]
    return [(f'the search words "{query}", searched by {label}', f"{label}'s own service")]
