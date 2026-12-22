"""
Windows 11 Application Catalog with multi-source discovery, alias resolution,
portable app support, separate-installation preservation, and per-action
verification state tracking.

Never indexes private documents and never launches arbitrary executables on
filename guess alone.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from storage.database import IntelligenceDB
from windows_skills.db import ensure_schema
from windows_skills.models import AppRecord, SkillState

_WIN_HIDE = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def _make_app_id(display_name: str, executable: str, version: str = "") -> str:
    """Stable ID tied to installation location so distinct versions/editions stay separate."""
    norm_exe = str(executable or "").strip().casefold()
    norm_name = str(display_name or "").strip().casefold()
    basis = f"{norm_exe}|{norm_name}|{version.strip().casefold()}" if norm_exe else f"{norm_name}|{version}"
    return "app_" + hashlib.blake2b(basis.encode("utf-8"), digest_size=8).hexdigest()


def _known_folder_paths() -> dict[str, Path]:
    """Resolve Windows Known Folders dynamically (handles OneDrive & custom drives)."""
    out: dict[str, Path] = {}
    if os.name == "nt":
        for key, env in (
            ("program_files", "ProgramFiles"),
            ("program_files_x86", "ProgramFiles(x86)"),
            ("program_data", "ProgramData"),
            ("local_appdata", "LOCALAPPDATA"),
            ("appdata", "APPDATA"),
            ("user_profile", "USERPROFILE"),
            ("system_root", "SystemRoot"),
        ):
            val = os.environ.get(env)
            if val:
                out[key] = Path(val)
        # Dynamic shell Start Menu folders via SHGetFolderPathW where available
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            for name, csidl in (
                ("start_menu_user", 0x000B),    # CSIDL_STARTMENU
                ("start_menu_common", 0x0016),  # CSIDL_COMMON_STARTMENU
            ):
                if ctypes.windll.shell32.SHGetFolderPathW(0, csidl, 0, 0, buf) == 0:
                    out[name] = Path(buf.value)
        except Exception:
            pass
    return out


_KNOWN_ALIASES: dict[str, list[str]] = {
    "visual studio code": ["code", "vs code", "vscode", "visual studio code"],
    "cursor": ["cursor", "cursor ide"],
    "visual studio": ["visual studio", "vs", "devenv", "msvc"],
    "android studio": ["android studio", "studio", "as"],
    "intellij idea": ["intellij", "idea"],
    "pycharm": ["pycharm"],
    "webstorm": ["webstorm"],
    "rider": ["rider"],
    "eclipse": ["eclipse"],
    "windows terminal": ["terminal", "wt", "windows terminal"],
    "powershell": ["powershell", "pwsh"],
    "git bash": ["git bash", "bash"],
    "docker desktop": ["docker", "docker desktop"],
    "microsoft edge": ["edge", "msedge"],
    "google chrome": ["chrome", "google chrome"],
    "mozilla firefox": ["firefox", "ff"],
    "notepad": ["notepad", "text editor"],
    "file explorer": ["explorer", "file explorer", "files"],
    "microsoft word": ["word", "winword"],
    "microsoft excel": ["excel"],
    "microsoft powerpoint": ["powerpoint", "ppt"],
    "libreoffice": ["libreoffice", "soffice"],
    "microsoft outlook": ["outlook", "mail"],
    "microsoft teams": ["teams", "ms teams"],
    "adobe photoshop": ["photoshop", "ps"],
    "adobe premiere pro": ["premiere", "premiere pro"],
    "davinci resolve": ["resolve", "davinci", "davinci resolve"],
    "blender": ["blender"],
    "obs studio": ["obs", "obs studio"],
}


def _auto_aliases(display_name: str, exe: str = "") -> list[str]:
    low = display_name.casefold()
    aliases: set[str] = {display_name.strip()}
    for key, vals in _KNOWN_ALIASES.items():
        if key in low:
            # Guard: do NOT tag "Visual Studio Code" with "visual studio" alias
            if key == "visual studio" and "code" in low:
                continue
            aliases.update(vals)
    if exe:
        stem = Path(exe).stem
        if stem and len(stem) >= 2:
            aliases.add(stem)
    return sorted(aliases, key=lambda s: s.casefold())


class AppCatalog:
    """Multi-source Windows 11 application catalog backed by SQLite."""

    def __init__(self, db: IntelligenceDB) -> None:
        self.db = db
        ensure_schema(db)

    # ── Discovery Entry Point ───────────────────────────────────────────────

    def discover(
        self,
        portable_dirs: list[str | Path] | None = None,
        include_winget: bool = False,
        include_packaged: bool = True,
        refresh_stale: bool = True,
    ) -> dict[str, Any]:
        """Run safe read-only discovery across available Windows sources."""
        found: list[AppRecord] = []
        counts: dict[str, int] = {}

        if os.name == "nt":
            for name, fn in (
                ("registry", self._scan_registry),
                ("locators", self._scan_dev_locators),
                ("start_menu", self._scan_start_menu),
                ("running", self._scan_running_windows),
            ):
                try:
                    items = fn()
                    found.extend(items)
                    counts[name] = len(items)
                except Exception:
                    counts[name] = 0

            if include_packaged:
                try:
                    pk = self._scan_packaged_apps()
                    found.extend(pk)
                    counts["packaged"] = len(pk)
                except Exception:
                    counts["packaged"] = 0

            if include_winget and shutil.which("winget"):
                try:
                    wg = self._scan_winget()
                    found.extend(wg)
                    counts["winget"] = len(wg)
                except Exception:
                    counts["winget"] = 0

        if portable_dirs:
            port = self.scan_portable_dirs(portable_dirs)
            found.extend(port)
            counts["portable"] = len(port)

        merged = self._merge_and_save(found)
        stale_removed = self._prune_missing() if refresh_stale else 0
        return {
            "discovered": len(found),
            "saved": merged,
            "stale_removed": stale_removed,
            "sources": counts,
        }

    # ── Source Scanners (read-only) ─────────────────────────────────────────

    def _scan_registry(self) -> list[AppRecord]:
        import winreg
        records: list[AppRecord] = []
        roots = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for hive, subkey in roots:
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    num = winreg.QueryInfoKey(key)[0]
                    for i in range(num):
                        try:
                            sname = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, sname) as item:
                                name = self._reg_str(item, "DisplayName")
                                if not name or len(name) < 2:
                                    continue
                                ver = self._reg_str(item, "DisplayVersion")
                                pub = self._reg_str(item, "Publisher")
                                loc = self._reg_str(item, "InstallLocation").strip('"')
                                icon = self._reg_str(item, "DisplayIcon").split(",")[0].strip('"')
                                exe = icon if icon.lower().endswith(".exe") and Path(icon).is_file() else ""
                                arch = "x86" if "WOW6432Node" in subkey else platform.machine()
                                records.append(AppRecord(
                                    app_id=_make_app_id(name, exe or loc, ver),
                                    display_name=name,
                                    aliases=_auto_aliases(name, exe),
                                    publisher=pub,
                                    executable=exe,
                                    install_dir=loc,
                                    version=ver,
                                    architecture=arch,
                                    discovery_source="registry",
                                    supported_actions={"launch": SkillState.DISCOVERED.value} if exe else {},
                                ))
                        except OSError:
                            continue
            except OSError:
                continue
        return records

    @staticmethod
    def _reg_str(key, value_name: str) -> str:
        import winreg
        try:
            val, _ = winreg.QueryValueEx(key, value_name)
            return str(val or "").strip()
        except OSError:
            return ""

    def _scan_dev_locators(self) -> list[AppRecord]:
        """Explicitly locate developer tools across standard & custom paths."""
        out: list[AppRecord] = []
        kf = _known_folder_paths()
        pf = kf.get("program_files", Path(r"C:\Program Files"))
        pf86 = kf.get("program_files_x86", Path(r"C:\Program Files (x86)"))
        local = kf.get("local_appdata", Path())
        user = kf.get("user_profile", Path())

        # VS Code (distinct from Visual Studio!)
        for cand in (
            local / "Programs" / "Microsoft VS Code" / "Code.exe",
            pf / "Microsoft VS Code" / "Code.exe",
            pf86 / "Microsoft VS Code" / "Code.exe",
        ):
            if cand.is_file():
                out.append(AppRecord(
                    app_id=_make_app_id("Visual Studio Code", str(cand)),
                    display_name="Visual Studio Code",
                    aliases=["code", "vs code", "vscode", "visual studio code"],
                    publisher="Microsoft",
                    executable=str(cand),
                    install_dir=str(cand.parent),
                    architecture=platform.machine(),
                    discovery_source="locator",
                    supported_actions={
                        "launch": SkillState.DISCOVERED.value,
                        "open_project": SkillState.DISCOVERED.value,
                        "open_file_line": SkillState.DISCOVERED.value,
                    },
                ))

        # Cursor IDE
        cursor_exe = local / "Programs" / "cursor" / "Cursor.exe"
        if cursor_exe.is_file():
            out.append(AppRecord(
                app_id=_make_app_id("Cursor", str(cursor_exe)),
                display_name="Cursor",
                aliases=["cursor", "cursor ide"],
                publisher="Anysphere",
                executable=str(cursor_exe),
                install_dir=str(cursor_exe.parent),
                discovery_source="locator",
                supported_actions={"launch": SkillState.DISCOVERED.value},
            ))

        # Visual Studio instances via vswhere.exe
        vswhere = pf86 / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        if vswhere.is_file():
            try:
                r = subprocess.run(
                    [str(vswhere), "-all", "-format", "json", "-utf8"],
                    capture_output=True, text=True, timeout=8, **_WIN_HIDE,
                )
                if r.returncode == 0 and r.stdout.strip():
                    for inst in json.loads(r.stdout):
                        dname = inst.get("displayName", "Visual Studio")
                        pp = inst.get("productPath", "")
                        ver = inst.get("installationVersion", "")
                        out.append(AppRecord(
                            app_id=_make_app_id(dname, pp, ver),
                            display_name=dname,
                            aliases=["visual studio", "vs", "devenv", dname.lower()],
                            publisher="Microsoft",
                            executable=pp,
                            install_dir=inst.get("installationPath", ""),
                            version=ver,
                            discovery_source="locator",
                            supported_actions={"launch": SkillState.DISCOVERED.value},
                        ))
            except Exception:
                pass

        # Android Studio
        for cand in (
            pf / "Android" / "Android Studio" / "bin" / "studio64.exe",
            local / "Programs" / "Android Studio" / "bin" / "studio64.exe",
        ):
            if cand.is_file():
                out.append(AppRecord(
                    app_id=_make_app_id("Android Studio", str(cand)),
                    display_name="Android Studio",
                    aliases=["android studio", "studio", "studio64"],
                    publisher="Google",
                    executable=str(cand),
                    install_dir=str(cand.parent.parent),
                    discovery_source="locator",
                    supported_actions={
                        "launch": SkillState.DISCOVERED.value,
                        "open_project": SkillState.DISCOVERED.value,
                    },
                ))

        # JetBrains IDEs (Toolbox / standard Program Files)
        jb_root = pf / "JetBrains"
        if jb_root.is_dir():
            for exe_pat, nice in (
                ("idea64.exe", "IntelliJ IDEA"),
                ("pycharm64.exe", "PyCharm"),
                ("webstorm64.exe", "WebStorm"),
                ("rider64.exe", "Rider"),
            ):
                for found_exe in jb_root.rglob(exe_pat):
                    out.append(AppRecord(
                        app_id=_make_app_id(nice, str(found_exe)),
                        display_name=nice,
                        aliases=_auto_aliases(nice, str(found_exe)),
                        publisher="JetBrains",
                        executable=str(found_exe),
                        install_dir=str(found_exe.parent.parent),
                        discovery_source="locator",
                        supported_actions={"launch": SkillState.DISCOVERED.value},
                    ))

        # CLI developer tools on PATH (read-only lookup)
        for cmd, label, pub in (
            ("git", "Git", "Git SCM"),
            ("node", "Node.js", "OpenJS Foundation"),
            ("java", "Java Runtime", "Oracle / OpenJDK"),
            ("python", "Python", "Python Software Foundation"),
            ("flutter", "Flutter SDK", "Google"),
            ("dart", "Dart SDK", "Google"),
            ("dotnet", ".NET SDK", "Microsoft"),
            ("docker", "Docker CLI", "Docker"),
            ("wsl", "Windows Subsystem for Linux", "Microsoft"),
            ("wt", "Windows Terminal", "Microsoft"),
        ):
            p = shutil.which(cmd)
            if p:
                out.append(AppRecord(
                    app_id=_make_app_id(label, p),
                    display_name=label,
                    aliases=_auto_aliases(label, p),
                    publisher=pub,
                    executable=p,
                    install_dir=str(Path(p).parent),
                    discovery_source="locator",
                    supported_actions={"inspect": SkillState.DISCOVERED.value},
                ))
        return out

    def _scan_start_menu(self) -> list[AppRecord]:
        """Collect Start Menu .lnk shortcuts without reading private user files."""
        out: list[AppRecord] = []
        kf = _known_folder_paths()
        for key in ("start_menu_user", "start_menu_common"):
            root = kf.get(key)
            if not root or not root.is_dir():
                continue
            programs = root / "Programs"
            scan_dir = programs if programs.is_dir() else root
            for lnk in scan_dir.rglob("*.lnk"):
                name = lnk.stem
                if not name or any(bad in name.lower() for bad in ("uninstall", "readme", "help")):
                    continue
                out.append(AppRecord(
                    app_id=_make_app_id(name, str(lnk)),
                    display_name=name,
                    aliases=_auto_aliases(name),
                    executable=str(lnk),
                    install_dir=str(lnk.parent),
                    discovery_source="start_menu",
                    supported_actions={"launch": SkillState.DISCOVERED.value},
                ))
        return out

    def _scan_running_windows(self) -> list[AppRecord]:
        """Discover currently open top-level windows with titles."""
        out: list[AppRecord] = []
        try:
            import win32gui
            import win32process
            import psutil

            def _cb(hwnd, _):
                if not win32gui.IsWindowVisible(hwnd):
                    return
                title = win32gui.GetWindowText(hwnd).strip()
                if not title or len(title) < 2:
                    return
                try:
                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    proc = psutil.Process(pid)
                    exe = proc.exe()
                    name = proc.name().removesuffix(".exe")
                    out.append(AppRecord(
                        app_id=_make_app_id(name, exe),
                        display_name=name,
                        aliases=_auto_aliases(name, exe),
                        executable=exe,
                        install_dir=str(Path(exe).parent),
                        discovery_source="running",
                        supported_actions={"focus": SkillState.DISCOVERED.value},
                    ))
                except Exception:
                    pass

            win32gui.EnumWindows(_cb, None)
        except Exception:
            pass
        return out

    def _scan_packaged_apps(self) -> list[AppRecord]:
        """Discover AppUserModelIDs of packaged Windows Store apps via Get-StartApps."""
        out: list[AppRecord] = []
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=10, **_WIN_HIDE,
        )
        if r.returncode != 0 or not r.stdout.strip():
            return out
        data = json.loads(r.stdout)
        if isinstance(data, dict):
            data = [data]
        for row in data:
            name = str(row.get("Name", "")).strip()
            aumid = str(row.get("AppID", "")).strip()
            if not name or not aumid:
                continue
            is_pkg = "!" in aumid
            out.append(AppRecord(
                app_id=_make_app_id(name, aumid),
                display_name=name,
                aliases=_auto_aliases(name),
                executable=aumid,
                discovery_source="appx" if is_pkg else "start_menu",
                is_packaged=is_pkg,
                supported_actions={"launch": SkillState.DISCOVERED.value},
            ))
        return out

    def _scan_winget(self) -> list[AppRecord]:
        out: list[AppRecord] = []
        r = subprocess.run(
            ["winget", "list", "--accept-source-agreements"],
            capture_output=True, text=True, timeout=15, **_WIN_HIDE,
        )
        if r.returncode != 0:
            return out
        # Parse fixed-width table lines conservatively (ignore header separators)
        lines = r.stdout.splitlines()
        sep_idx = next((i for i, ln in enumerate(lines) if ln.startswith("---")), -1)
        if sep_idx < 0:
            return out
        for ln in lines[sep_idx + 1:]:
            parts = [p for p in ln.split("  ") if p.strip()]
            if len(parts) < 2:
                continue
            name = parts[0].strip()
            pkg_id = parts[1].strip()
            ver = parts[2].strip() if len(parts) >= 3 else ""
            out.append(AppRecord(
                app_id=_make_app_id(name, pkg_id, ver),
                display_name=name,
                aliases=_auto_aliases(name),
                version=ver,
                discovery_source="winget",
                supported_actions={"inspect": SkillState.DISCOVERED.value},
            ))
        return out

    def scan_portable_dirs(self, dirs: list[str | Path]) -> list[AppRecord]:
        """Discover portable executables inside explicitly user-selected folders,
        including renamed portable apps (no assumption about filename)."""
        out: list[AppRecord] = []
        for raw in dirs:
            d = Path(raw).expanduser()
            if not d.is_dir():
                continue
            for exe in d.rglob("*.exe"):
                if any(bad in exe.name.lower() for bad in ("unins", "setup", "update", "crash")):
                    continue
                display = exe.stem.replace("_", " ").replace("-", " ").strip() or exe.name
                out.append(AppRecord(
                    app_id=_make_app_id(display, str(exe)),
                    display_name=display,
                    aliases=_auto_aliases(display, str(exe)),
                    executable=str(exe.resolve()),
                    install_dir=str(exe.parent.resolve()),
                    discovery_source="portable",
                    is_portable=True,
                    supported_actions={"launch": SkillState.DISCOVERED.value},
                ))
        self._merge_and_save(out)
        return out

    # ── Persistence, Merging & Pruning ──────────────────────────────────────

    def _merge_and_save(self, records: list[AppRecord]) -> int:
        now = time.time()
        saved = 0
        for rec in records:
            existing = self.db.query_one(
                "SELECT * FROM ws_app_catalog WHERE app_id = ?", (rec.app_id,)
            )
            if existing is None:
                self.db.execute(
                    "INSERT INTO ws_app_catalog(app_id, display_name, aliases_json, publisher, "
                    "executable, install_dir, version, architecture, discovery_source, is_packaged, "
                    "is_portable, supported_actions, required_permissions, last_verified_at, updated_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (rec.app_id, rec.display_name, json.dumps(rec.aliases), rec.publisher,
                     rec.executable, rec.install_dir, rec.version, rec.architecture,
                     rec.discovery_source, int(rec.is_packaged), int(rec.is_portable),
                     json.dumps(rec.supported_actions), json.dumps(rec.required_permissions),
                     rec.last_verified_at, now),
                )
                saved += 1
            else:
                old_aliases = set(json.loads(existing["aliases_json"] or "[]"))
                merged_aliases = sorted(old_aliases | set(rec.aliases), key=lambda s: s.casefold())
                old_acts = json.loads(existing["supported_actions"] or "{}")
                for k, v in rec.supported_actions.items():
                    old_acts.setdefault(k, v)
                self.db.execute(
                    "UPDATE ws_app_catalog SET display_name=?, aliases_json=?, publisher=COALESCE(NULLIF(?,''), publisher), "
                    "version=COALESCE(NULLIF(?,''), version), supported_actions=?, updated_at=? WHERE app_id=?",
                    (rec.display_name, json.dumps(merged_aliases), rec.publisher,
                     rec.version, json.dumps(old_acts), now, rec.app_id),
                )
        return saved

    def _prune_missing(self) -> int:
        """Remove stale filesystem-backed entries whose executable no longer exists."""
        rows = self.db.query_all(
            "SELECT app_id, executable, is_packaged, discovery_source FROM ws_app_catalog"
        )
        removed = 0
        for r in rows:
            exe = r["executable"]
            if r["is_packaged"] or r["discovery_source"] in ("winget", "appx") or not exe:
                continue
            if os.path.isabs(exe) and not Path(exe).exists():
                self.db.execute("DELETE FROM ws_app_catalog WHERE app_id = ?", (r["app_id"],))
                removed += 1
        return removed

    # ── Smart Disambiguation & State Tracking ───────────────────────────────

    def resolve_app(
        self,
        query: str,
        project_hint: str = "",
        preferred_app_id: str = "",
    ) -> dict[str, Any]:
        """Resolve an app phrase like 'Code', 'VS Code', 'Visual Studio', 'Studio',
        or 'Android Studio'. Returns `choices` if ambiguous rather than guessing."""
        q = (query or "").strip().casefold()
        if not q:
            return {"status": "not_found", "app": None, "choices": []}

        if preferred_app_id:
            row = self.db.query_one("SELECT * FROM ws_app_catalog WHERE app_id = ?", (preferred_app_id,))
            if row:
                return {"status": "resolved", "app": self._row_to_dict(row), "choices": []}

        rows = [self._row_to_dict(r) for r in self.db.query_all("SELECT * FROM ws_app_catalog")]
        exact: list[dict[str, Any]] = []
        partial: list[dict[str, Any]] = []

        for app in rows:
            dn = app["display_name"].casefold()
            aliases = [a.casefold() for a in app["aliases"]]
            if q == dn or q in aliases:
                exact.append(app)
            elif q in dn or any(q in a for a in aliases):
                partial.append(app)

        candidates = exact if exact else partial
        if not candidates:
            return {"status": "not_found", "app": None, "choices": []}

        # Special disambiguation: 'code' / 'vs code' strictly prefers VS Code over Visual Studio
        if q in ("code", "vs code", "vscode"):
            vs_code = [c for c in candidates if "visual studio code" in c["display_name"].casefold()]
            if vs_code:
                candidates = vs_code
        if q == "visual studio":
            vs_ide = [
                c for c in candidates
                if "visual studio" in c["display_name"].casefold()
                and "code" not in c["display_name"].casefold()
                and not any(bad in c["display_name"].casefold() for bad in (
                    "installer", "setup configuration", "wmi provider", "build tools",
                ))
            ]
            if vs_ide:
                candidates = vs_ide

        # Context-aware tie-breaking for generic "studio"
        if len(candidates) > 1 and project_hint:
            hint_l = project_hint.casefold()
            if any(k in hint_l for k in ("android", "kotlin", "gradle", "apk", "kalesh")):
                android_hits = [c for c in candidates if "android studio" in c["display_name"].casefold()]
                if android_hits:
                    candidates = android_hits

        # Collapse multi-source records of the SAME display_name when an authoritative
        # locator .exe is present (keeps genuinely distinct .exe paths/versions separate!).
        _src_rank = {"locator": 0, "portable": 1, "running": 2, "registry": 3, "start_menu": 4, "appx": 5, "winget": 6}
        by_name: dict[str, list[dict[str, Any]]] = {}
        for c in candidates:
            by_name.setdefault(c["display_name"].casefold(), []).append(c)

        collapsed: list[dict[str, Any]] = []
        for grp in by_name.values():
            grp.sort(key=lambda x: (_src_rank.get(x["discovery_source"], 9), 0 if x["executable"].lower().endswith(".exe") else 1))
            distinct_exes = {
                x["executable"].casefold() for x in grp
                if x["executable"].lower().endswith(".exe") and Path(x["executable"]).exists()
            }
            if len(distinct_exes) <= 1:
                collapsed.append(grp[0])
            else:
                # Multiple genuine installations with the same display name — preserve all!
                seen_e: set[str] = set()
                for x in grp:
                    ek = x["executable"].casefold()
                    if ek in distinct_exes and ek not in seen_e:
                        collapsed.append(x)
                        seen_e.add(ek)

        candidates = collapsed
        if len(candidates) == 1:
            return {"status": "resolved", "app": candidates[0], "choices": []}
        return {"status": "ambiguous", "app": None, "choices": candidates[:8]}

    def update_action_state(self, app_id: str, action: str, state: SkillState) -> bool:
        row = self.db.query_one("SELECT supported_actions FROM ws_app_catalog WHERE app_id = ?", (app_id,))
        if not row:
            return False
        acts = json.loads(row["supported_actions"] or "{}")
        acts[action] = state.value
        now = time.time()
        self.db.execute(
            "UPDATE ws_app_catalog SET supported_actions=?, last_verified_at=?, updated_at=? WHERE app_id=?",
            (json.dumps(acts), now, now, app_id),
        )
        return True

    def list_apps(self, limit: int = 250) -> list[dict[str, Any]]:
        rows = self.db.query_all(
            "SELECT * FROM ws_app_catalog ORDER BY "
            "CASE discovery_source WHEN 'locator' THEN 0 WHEN 'portable' THEN 1 "
            "WHEN 'running' THEN 2 ELSE 3 END, display_name ASC LIMIT ?",
            (limit,),
        )
        return [self._row_to_dict(r) for r in rows]

    @staticmethod
    def _row_to_dict(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "app_id": r["app_id"],
            "display_name": r["display_name"],
            "aliases": json.loads(r["aliases_json"] or "[]"),
            "publisher": r["publisher"],
            "executable": r["executable"],
            "install_dir": r["install_dir"],
            "version": r["version"],
            "architecture": r["architecture"],
            "discovery_source": r["discovery_source"],
            "is_packaged": bool(r["is_packaged"]),
            "is_portable": bool(r["is_portable"]),
            "supported_actions": json.loads(r["supported_actions"] or "{}"),
            "required_permissions": json.loads(r["required_permissions"] or "[]"),
            "last_verified_at": float(r["last_verified_at"] or 0.0),
        }
