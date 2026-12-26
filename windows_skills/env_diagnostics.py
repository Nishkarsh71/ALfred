"""
Environment, PATH & "Why is this tool failing?" Diagnostics Engine.

Safety rules:
- Reads ONLY the requested variables (never dumps the full environment).
- Never uses `setx` for PATH rewrites (preserves >1,024 chars & REG_EXPAND_SZ).
- Never copies merged Process PATH back into User PATH.
- Re-reads target immediately before write; aborts cleanly on concurrent edits.
- Supports a SimulatedEnvStore so tests exercise >1,024-char PATH, expandable
  vars, duplicates, concurrent edits, idempotency, and undo WITHOUT touching
  the owner's real PC registry.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from storage.database import IntelligenceDB
from windows_skills.db import ensure_schema
from windows_skills.models import EnvDiagRow

_WIN_HIDE = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def resolve_known_folders() -> dict[str, str]:
    """Resolve Windows Known Folders dynamically (OneDrive, redirected, custom drives)."""
    out: dict[str, str] = {}
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        for name, csidl in (
            ("desktop", 0x0010),
            ("documents", 0x0005),
            ("downloads", 0x0005),  # refined below via Registry
            ("appdata", 0x001A),
            ("local_appdata", 0x001C),
            ("program_files", 0x0026),
            ("program_files_x86", 0x002A),
            ("program_data", 0x0023),
        ):
            try:
                if ctypes.windll.shell32.SHGetFolderPathW(0, csidl, 0, 0, buf) == 0:
                    out[name] = buf.value
            except Exception:
                pass
        # Downloads via User Shell Folders registry GUID
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as k:
                val, _ = winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")
                out["downloads"] = os.path.expandvars(str(val))
        except Exception:
            pass
    for env_k in ("USERPROFILE", "OneDrive", "OneDriveConsumer", "ANDROID_HOME", "ANDROID_SDK_ROOT", "JAVA_HOME"):
        v = os.environ.get(env_k)
        if v:
            out[env_k.lower()] = v
    return out


def read_scoped_var(var_name: str, scope: str = "process") -> tuple[str | None, str]:
    """Read a single named env var from Process, User, or Machine scope."""
    if scope == "process":
        return os.environ.get(var_name), "PROCESS"
    if os.name != "nt":
        return None, "UNAVAILABLE"
    import winreg
    if scope == "user":
        hive, path = winreg.HKEY_CURRENT_USER, r"Environment"
    elif scope == "machine":
        hive, path = winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
    else:
        raise ValueError(f"Unknown scope: {scope}")
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_READ) as k:
            val, rtype = winreg.QueryValueEx(k, var_name)
            tname = "REG_EXPAND_SZ" if rtype == winreg.REG_EXPAND_SZ else "REG_SZ"
            return str(val), tname
    except OSError:
        return None, "MISSING"


def diagnose_tool(tool_name: str, expected_version: str = "",
                  ide_exe: str = "") -> EnvDiagRow:
    """Inspect how Windows resolves `tool_name` across Process, where.exe,
    App Execution Aliases, and optional IDE override."""
    matches: list[str] = []
    if os.name == "nt":
        try:
            r = subprocess.run(
                ["where.exe", tool_name], capture_output=True, text=True, timeout=5, **_WIN_HIDE
            )
            if r.returncode == 0:
                matches = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
        except Exception:
            pass
    if not matches:
        w = shutil.which(tool_name)
        if w:
            matches = [w]

    if not matches and not ide_exe:
        return EnvDiagRow(
            tool=tool_name,
            expected_version=expected_version,
            resolved_executable="",
            source="missing",
            affected_scope="process",
            status="missing",
            recommended_fix=f"Locate '{tool_name}' and add only its verified bin directory (or configure project-local setting).",
        )

    resolved = matches[0] if matches else ide_exe
    low = resolved.casefold()
    source = "process"
    status = "ok"
    fix = ""

    if "windowsapps" in low:
        source = "alias"
        status = "shadowed"
        fix = "Windows Store App Execution Alias may shadow the real tool installation."
    elif ".venv" in low or "\\venv\\" in low or "/venv/" in low:
        source = "venv"
    else:
        distinct_dirs = {str(Path(m).parent).casefold() for m in matches if "windowsapps" not in m.casefold()}
        if len(distinct_dirs) > 1:
            status = "shadowed"
            fix = f"Multiple install directories found ({len(distinct_dirs)}). First resolved: {resolved}"

    if ide_exe and str(Path(ide_exe)).casefold() != str(Path(resolved)).casefold():
        status = "mismatch"
        source = "ide"
        fix = f"IDE uses '{ide_exe}' while terminal uses '{resolved}'. Update project-local IDE setting instead of global PATH."

    return EnvDiagRow(
        tool=tool_name,
        expected_version=expected_version,
        resolved_executable=resolved,
        source=source,
        affected_scope="project" if ide_exe else "process",
        status=status,
        recommended_fix=fix,
    )


def check_android_env_conflicts(process_env: dict[str, str] | None = None) -> list[str]:
    """Flag conflicts between ANDROID_HOME and legacy ANDROID_SDK_ROOT."""
    env = process_env if process_env is not None else os.environ
    ah = (env.get("ANDROID_HOME") or "").strip()
    asr = (env.get("ANDROID_SDK_ROOT") or "").strip()
    issues: list[str] = []
    if ah and asr and os.path.normcase(ah) != os.path.normcase(asr):
        issues.append(f"Conflict: ANDROID_HOME ({ah}) differs from legacy ANDROID_SDK_ROOT ({asr}). Prefer ANDROID_HOME.")
    if asr and not ah:
        issues.append(f"Legacy ANDROID_SDK_ROOT ({asr}) is set without ANDROID_HOME; prefer ANDROID_HOME for new configs.")
    return issues


# ── Safe PATH Storage Backend (Real Registry or Simulated Store) ───────────

class EnvStoreProtocol(Protocol):
    def read(self, var_name: str) -> tuple[str, str]: ...
    def write(self, var_name: str, value: str, value_type: str) -> None: ...


class SimulatedEnvStore:
    """In-memory backend for safe automated testing (>1,024-char PATH, concurrency, undo)."""

    def __init__(self, initial: dict[str, tuple[str, str]] | None = None) -> None:
        self._data: dict[str, tuple[str, str]] = dict(initial or {"Path": ("", "REG_EXPAND_SZ")})

    def read(self, var_name: str) -> tuple[str, str]:
        return self._data.get(var_name, ("", "REG_EXPAND_SZ"))

    def write(self, var_name: str, value: str, value_type: str) -> None:
        self._data[var_name] = (value, value_type)


class WindowsUserEnvStore:
    """Reads/writes HKCU\\Environment directly preserving REG_EXPAND_SZ & >1,024 chars."""

    def read(self, var_name: str) -> tuple[str, str]:
        val, rtype = read_scoped_var(var_name, scope="user")
        return (val or ""), (rtype if rtype in ("REG_EXPAND_SZ", "REG_SZ") else "REG_EXPAND_SZ")

    def write(self, var_name: str, value: str, value_type: str) -> None:
        import winreg
        rtype = winreg.REG_EXPAND_SZ if value_type == "REG_EXPAND_SZ" else winreg.REG_SZ
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment", 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, var_name, 0, rtype, value)
        # Broadcast WM_SETTINGCHANGE so new shells pick up the change
        try:
            import ctypes
            ctypes.windll.user32.SendMessageTimeoutW(
                0xFFFF, 0x001A, 0, "Environment", 0x0002, 2000, None
            )
        except Exception:
            pass


_FORBIDDEN_PATH_DIRS = {"downloads", "desktop", "temp", "tmp"}


@dataclass
class PathPlan:
    var_name: str
    scope: str
    old_value: str
    old_type: str
    new_value: str
    added_dir: str
    already_present: bool
    duplicate_count: int
    diff_summary: str


class SafePathManager:
    """Idempotent, concurrency-safe, reversible PATH updater preserving
    expandable references (%VARS%), entry order, and >1,024-char values."""

    def __init__(self, db: IntelligenceDB, store: EnvStoreProtocol | None = None,
                 scope: str = "user") -> None:
        self.db = db
        self.store: EnvStoreProtocol = store or WindowsUserEnvStore()
        self.scope = scope
        ensure_schema(db)

    @staticmethod
    def _split_entries(path_str: str) -> list[str]:
        return [e for e in (path_str or "").split(";") if e != ""]

    @staticmethod
    def _norm(entry: str) -> str:
        # Compare case-insensitively without expanding %VARS% in the stored string!
        return entry.strip().rstrip("\\/").casefold()

    def plan_add_dir(self, directory: str, var_name: str = "Path") -> PathPlan:
        d = str(directory or "").strip()
        if not d:
            raise ValueError("Directory cannot be empty.")
        # Never allow adding Downloads/Desktop/root as a blanket PATH fallback
        if Path(d).name.casefold() in _FORBIDDEN_PATH_DIRS:
            raise ValueError(f"Refusing to add general user folder '{d}' to PATH.")

        old_val, old_type = self.store.read(var_name)
        entries = self._split_entries(old_val)
        norms = [self._norm(e) for e in entries]
        target_norm = self._norm(d)
        # Count existing duplicates (preserve them untouched, only detect)
        dups = len(norms) - len(set(norms))
        already = target_norm in norms

        if already:
            new_val = old_val
            diff = f"No change: '{d}' is already in {self.scope} {var_name}."
        else:
            new_entries = list(entries) + [d]
            new_val = ";".join(new_entries)
            diff = f"Append '{d}' to {self.scope} {var_name} ({len(old_val)} -> {len(new_val)} chars)."

        return PathPlan(
            var_name=var_name, scope=self.scope,
            old_value=old_val, old_type=old_type,
            new_value=new_val, added_dir=d,
            already_present=already, duplicate_count=dups,
            diff_summary=diff,
        )

    def apply_plan(self, plan: PathPlan) -> dict[str, Any]:
        """Re-read target immediately before writing. Abort if another tool edited it."""
        if plan.already_present:
            return {"applied": False, "reason": "already_present", "change_id": ""}

        live_val, live_type = self.store.read(plan.var_name)
        if live_val != plan.old_value:
            return {
                "applied": False,
                "reason": "concurrent_modification_aborted",
                "message": "Target PATH changed externally before write; aborted safely. Re-plan required.",
            }

        self.store.write(plan.var_name, plan.new_value, plan.old_type)
        cid = uuid.uuid4().hex[:14]
        self.db.execute(
            "INSERT INTO ws_env_changes(change_id, scope, var_name, old_value, old_type, "
            "new_value, added_dir, undone, created_at) VALUES(?, ?, ?, ?, ?, ?, ?, 0, ?)",
            (cid, plan.scope, plan.var_name, plan.old_value, plan.old_type,
             plan.new_value, plan.added_dir, time.time()),
        )
        return {
            "applied": True,
            "change_id": cid,
            "var_name": plan.var_name,
            "added_dir": plan.added_dir,
            "preserved_type": plan.old_type,
            "length": len(plan.new_value),
        }

    def undo(self, change_id: str) -> dict[str, Any]:
        """Restore exact prior value & type if no intervening external edit broke it."""
        row = self.db.query_one(
            "SELECT * FROM ws_env_changes WHERE change_id = ? AND undone = 0", (change_id,)
        )
        if not row:
            return {"undone": False, "reason": "change_not_found_or_already_undone"}
        live_val, _ = self.store.read(row["var_name"])
        if live_val != row["new_value"]:
            return {
                "undone": False,
                "reason": "intervening_edit_detected",
                "message": "PATH was modified again after this change; refusing blind overwrite.",
            }
        self.store.write(row["var_name"], row["old_value"] or "", row["old_type"])
        self.db.execute("UPDATE ws_env_changes SET undone = 1 WHERE change_id = ?", (change_id,))
        return {"undone": True, "change_id": change_id, "restored_type": row["old_type"]}
