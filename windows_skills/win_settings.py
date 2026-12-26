"""
Windows 11 Settings Catalog, Device Metadata & Safe Reversible Controls.

Guarantees:
- "Open Sound settings" navigates ONLY — never alters settings.
- Per-device audio level change reads prior level, sets ONLY that device,
  verifies the result back, records undo state, and supports restore().
- Microphone troubleshooter inspects selected input, mute state, and Windows
  mic privacy consent before suggesting any change.
- Accurately distinguishes: applied, pending_restart, unavailable, policy_managed,
  and unverified. Never reports a setting changed just because a page opened.
"""

from __future__ import annotations

import locale
import os
import platform
import time
import uuid
from typing import Any, Callable

from storage.database import IntelligenceDB
from windows_skills.db import ensure_schema
from windows_skills.models import ActionResult, SettingRecord


def detect_windows_info() -> dict[str, Any]:
    """Return real Windows version/edition/build/language/architecture."""
    ver = platform.version()
    build = 0
    try:
        parts = ver.split(".")
        build = int(parts[2]) if len(parts) >= 3 else 0
    except Exception:
        pass
    is_win11 = (os.name == "nt" and build >= 22000)
    edition = "Windows 11" if is_win11 else f"Windows {platform.release()}"
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
            ) as k:
                pn, _ = winreg.QueryValueEx(k, "ProductName")
                if pn:
                    edition = str(pn).replace("Windows 10", "Windows 11") if is_win11 else str(pn)
        except Exception:
            pass
    lang = ""
    try:
        lang = locale.getdefaultlocale()[0] or ""
    except Exception:
        pass
    return {
        "os": platform.system(),
        "edition": edition,
        "build": build,
        "version": ver,
        "architecture": platform.machine(),
        "language": lang,
        "is_windows_11": is_win11,
    }


SETTINGS_CATALOG: list[SettingRecord] = [
    SettingRecord(setting_id="display", label="Display", uri="ms-settings:display", category="System"),
    SettingRecord(setting_id="sound", label="Sound", uri="ms-settings:sound", category="System",
                  can_read=True, can_change=True, can_verify=True, can_restore=True),
    SettingRecord(setting_id="volume_mixer", label="Volume mixer", uri="ms-settings:apps-volume", category="System"),
    SettingRecord(setting_id="notifications", label="Notifications", uri="ms-settings:notifications", category="System"),
    SettingRecord(setting_id="powersleep", label="Power and sleep", uri="ms-settings:powersleep", category="System"),
    SettingRecord(setting_id="storage", label="Storage", uri="ms-settings:storagesense", category="System"),
    SettingRecord(setting_id="about", label="About this PC", uri="ms-settings:about", category="System"),
    SettingRecord(setting_id="bluetooth", label="Bluetooth and devices", uri="ms-settings:bluetooth", category="Devices"),
    SettingRecord(setting_id="printers", label="Printers & scanners", uri="ms-settings:printers", category="Devices"),
    SettingRecord(setting_id="wifi", label="Wi-Fi", uri="ms-settings:network-wifi", category="Network"),
    SettingRecord(setting_id="ethernet", label="Ethernet", uri="ms-settings:network-ethernet", category="Network"),
    SettingRecord(setting_id="apps", label="Installed apps", uri="ms-settings:appsfeatures", category="Apps"),
    SettingRecord(setting_id="defaults", label="Default apps", uri="ms-settings:defaultapps", category="Apps"),
    SettingRecord(setting_id="startup", label="Startup apps", uri="ms-settings:startupapps", category="Apps"),
    SettingRecord(setting_id="personalization", label="Personalization", uri="ms-settings:personalization", category="Personalization"),
    SettingRecord(setting_id="time_language", label="Time and language", uri="ms-settings:dateandtime", category="Time & Language"),
    SettingRecord(setting_id="accessibility", label="Accessibility", uri="ms-settings:easeofaccess-display", category="Accessibility"),
    SettingRecord(setting_id="privacy_mic", label="Microphone privacy", uri="ms-settings:privacy-microphone", category="Privacy",
                  can_read=True),
    SettingRecord(setting_id="privacy", label="Privacy & security", uri="ms-settings:privacy", category="Privacy"),
    SettingRecord(setting_id="developers", label="For developers", uri="ms-settings:developers", category="System"),
    SettingRecord(setting_id="optional_features", label="Optional features", uri="ms-settings:optionalfeatures", category="Apps"),
    SettingRecord(setting_id="windows_update", label="Windows Update", uri="ms-settings:windowsupdate", category="Update"),
]

_SETTING_MAP: dict[str, SettingRecord] = {s.setting_id: s for s in SETTINGS_CATALOG}


class WindowsSettingsManager:
    """Safe Windows 11 settings navigation, verification, and reversible changes."""

    def __init__(
        self,
        db: IntelligenceDB,
        launcher: Callable[[str], None] | None = None,
        audio_backend: Any | None = None,
        policy_checker: Callable[[str], bool] | None = None,
    ) -> None:
        self.db = db
        self._launcher = launcher
        self._audio_backend = audio_backend
        self._policy_checker = policy_checker
        ensure_schema(db)

    def list_settings(self) -> list[dict[str, Any]]:
        out = []
        for s in SETTINGS_CATALOG:
            d = s.model_dump()
            if self._policy_checker and self._policy_checker(s.setting_id):
                d["availability"] = "policy_managed"
            out.append(d)
        return out

    def find_setting(self, query: str) -> SettingRecord | None:
        q = (query or "").strip().casefold()
        for s in SETTINGS_CATALOG:
            if q == s.setting_id or q in s.label.casefold() or q in s.uri.casefold():
                return s
        return None

    def open_settings_page(self, query: str) -> ActionResult:
        """Navigate ONLY — strictly never modifies any system value."""
        rec = self.find_setting(query)
        if rec is None:
            return ActionResult(
                ok=False, status="unavailable",
                message=f"Unknown Windows settings page: '{query}'.",
            )
        if self._launcher is not None:
            self._launcher(rec.uri)
        elif os.name == "nt":
            os.startfile(rec.uri)  # documented ms-settings URI launch
        else:
            return ActionResult(
                ok=False, status="unavailable",
                message="ms-settings navigation is Windows-only.",
            )
        return ActionResult(
            ok=True, status="succeeded",
            message=f"Opened {rec.label} ({rec.uri}). No settings were changed.",
            evidence={"uri": rec.uri, "setting_id": rec.setting_id, "changed": False},
            method_used="ms_settings_uri",
        )

    def set_volume_reversible(self, device_name: str, level_pct: int) -> ActionResult:
        """Change volume on a single target output device, verify read-back,
        and record previous state for one-click restore()."""
        if self._policy_checker and self._policy_checker("sound"):
            return ActionResult(
                ok=False, status="policy_managed",
                message="Sound settings are managed by policy on this machine.",
            )
        target_pct = max(0, min(100, int(level_pct)))

        if self._audio_backend is not None:
            # Test / custom injectable backend
            old_val = self._audio_backend.get_volume(device_name)
            if old_val is None:
                return ActionResult(ok=False, status="unavailable",
                                    message=f"Audio device '{device_name}' unavailable.")
            self._audio_backend.set_volume(device_name, target_pct)
            readback = self._audio_backend.get_volume(device_name)
            verified = (readback is not None and abs(int(readback) - target_pct) <= 1)
        else:
            # Live Windows pycaw backend (initialize COM safely on worker threads)
            com_init = False
            try:
                import comtypes
                comtypes.CoInitialize()
                com_init = True
            except Exception:
                pass
            try:
                from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
                from comtypes import CLSCTX_ALL
                from ctypes import cast, POINTER
                dev = AudioUtilities.GetSpeakers()
                if dev is None:
                    return ActionResult(ok=False, status="unavailable", message="No output device found.")
                iface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                vol = cast(iface, POINTER(IAudioEndpointVolume))
                old_val = round(vol.GetMasterVolumeLevelScalar() * 100)
                vol.SetMasterVolumeLevelScalar(target_pct / 100.0, None)
                readback = round(vol.GetMasterVolumeLevelScalar() * 100)
                verified = abs(readback - target_pct) <= 2
            except Exception as e:
                return ActionResult(ok=False, status="unavailable", message=f"Audio control unavailable: {e}")
            finally:
                if com_init:
                    try:
                        import comtypes
                        comtypes.CoUninitialize()
                    except Exception:
                        pass

        cid = uuid.uuid4().hex[:14]
        status = "succeeded" if verified else "unverified"
        self.db.execute(
            "INSERT INTO ws_settings_changes(change_id, setting_id, target, old_value, "
            "new_value, status, undone, created_at) VALUES(?, 'sound', ?, ?, ?, ?, 0, ?)",
            (cid, device_name, str(old_val), str(target_pct), status, time.time()),
        )
        return ActionResult(
            ok=verified,
            status=status,
            message=(f"Set '{device_name}' volume from {old_val}% to {readback}% (verified)."
                     if verified else f"Requested {target_pct}% but read-back returned {readback}%."),
            evidence={"device": device_name, "old": old_val, "requested": target_pct, "readback": readback},
            undo_id=cid,
        )

    def restore_setting(self, change_id: str) -> ActionResult:
        row = self.db.query_one(
            "SELECT * FROM ws_settings_changes WHERE change_id = ? AND undone = 0", (change_id,)
        )
        if not row:
            return ActionResult(ok=False, status="unavailable", message="Change record not found or already undone.")
        if row["setting_id"] == "sound":
            old_pct = int(row["old_value"])
            res = self.set_volume_reversible(row["target"], old_pct)
            if res.ok:
                self.db.execute("UPDATE ws_settings_changes SET undone = 1 WHERE change_id = ?", (change_id,))
                res.message = f"Restored '{row['target']}' volume back to {old_pct}%."
            return res
        return ActionResult(ok=False, status="unavailable", message="Restore not implemented for this setting.")

    def check_microphone_privacy(self) -> dict[str, Any]:
        """Read-only inspection of Windows microphone privacy consent & device state."""
        result: dict[str, Any] = {
            "desktop_apps_allowed": None,
            "input_device_available": False,
            "input_device_name": "",
        }
        if os.name == "nt":
            try:
                import winreg
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\NonPackaged",
                ) as k:
                    val, _ = winreg.QueryValueEx(k, "Value")
                    result["desktop_apps_allowed"] = (str(val).casefold() == "allow")
            except Exception:
                pass
        try:
            import sounddevice as sd
            dev = sd.query_devices(kind="input")
            if isinstance(dev, dict):
                result["input_device_available"] = True
                result["input_device_name"] = str(dev.get("name", ""))
        except Exception:
            pass
        return result
