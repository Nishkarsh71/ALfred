"""
Project-aware IDE & Multi-Stack Developer Environment Engine.

Supports:
- Python (venv, Conda, uv, Poetry, VS Code project-local interpreter fix)
- Java / Kotlin (per-project JDK isolation via gradle.properties)
- Android (SDK discovery, local.properties, ANDROID_HOME vs ANDROID_SDK_ROOT
  conflict check, AGP/Gradle compatibility, gradlew.bat debug build + fresh APK check)
- JavaScript / TypeScript (Node, lockfiles, packageManager)
- .NET / C / C++ (vswhere, .sln/.csproj, CMake)
- Flutter / Dart, Go, Rust, PHP, Ruby, Docker
- Windows <-> WSL path conversion (distinct tool paths!)
- Unicode & space-safe paths on any drive!
- Workspace trust guard (never auto-trusts unfamiliar repos!)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from storage.database import IntelligenceDB
from windows_skills.db import ensure_schema
from windows_skills.desktop_control import verify_fresh_output
from windows_skills.env_diagnostics import check_android_env_conflicts
from windows_skills.models import StackReport

_WIN_HIDE = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def windows_to_wsl_path(win_path: str | Path) -> str:
    """Convert 'D:\\My Folder\\App' -> '/mnt/d/My Folder/App' cleanly."""
    s = str(win_path).replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", s)
    if m:
        return f"/mnt/{m.group(1).lower()}/{m.group(2)}"
    return s


def wsl_to_windows_path(wsl_path: str) -> str:
    """Convert '/mnt/d/My Folder/App' -> 'D:\\My Folder\\App' cleanly."""
    m = re.match(r"^/mnt/([a-zA-Z])/(.*)$", str(wsl_path))
    if m:
        rest = m.group(2).replace("/", "\\")
        return f"{m.group(1).upper()}:\\{rest}"
    return wsl_path


def detect_git_branch(project_root: Path) -> str:
    head = project_root / ".git" / "HEAD"
    if not head.is_file():
        return ""
    try:
        txt = head.read_text(encoding="utf-8").strip()
        if txt.startswith("ref: refs/heads/"):
            return txt.removeprefix("ref: refs/heads/")
        return txt[:8]
    except Exception:
        return ""


def detect_stack(project_root: Path) -> str:
    if (project_root / "settings.gradle").is_file() or (project_root / "settings.gradle.kts").is_file():
        if (project_root / "app" / "build.gradle").is_file() or (project_root / "app" / "build.gradle.kts").is_file():
            return "android"
        return "java_kotlin"
    if (project_root / "pubspec.yaml").is_file():
        return "flutter_dart"
    if (project_root / "pyproject.toml").is_file() or (project_root / "requirements.txt").is_file():
        return "python"
    if (project_root / "package.json").is_file():
        return "js_ts"
    if any(project_root.glob("*.sln")) or any(project_root.glob("*.slnx")) or any(project_root.glob("*.csproj")):
        return "dotnet"
    if (project_root / "CMakeLists.txt").is_file():
        return "cpp"
    if (project_root / "Cargo.toml").is_file():
        return "rust"
    if (project_root / "go.mod").is_file():
        return "go"
    if (project_root / "composer.json").is_file():
        return "php"
    if (project_root / "Gemfile").is_file():
        return "ruby"
    if (project_root / "pom.xml").is_file():
        return "java_kotlin"
    return "unknown"


class DevStackManager:
    """Inspects, configures (project-locally!), and verifies developer stacks."""

    def __init__(self, db: IntelligenceDB) -> None:
        self.db = db
        ensure_schema(db)

    # ── Project Registry & Disambiguation ───────────────────────────────────

    def register_project(self, project_root: str | Path, preferred_ide: str = "",
                         trusted: bool = False) -> dict[str, Any]:
        p = Path(project_root).expanduser().resolve()
        stack = detect_stack(p)
        branch = detect_git_branch(p)
        self.db.execute(
            "INSERT INTO ws_project_profiles(project_root, project_name, stack, branch, "
            "preferred_ide, trusted, config_json, updated_at) VALUES(?, ?, ?, ?, ?, ?, '{}', ?) "
            "ON CONFLICT(project_root) DO UPDATE SET stack=excluded.stack, branch=excluded.branch, "
            "preferred_ide=COALESCE(NULLIF(excluded.preferred_ide,''), preferred_ide), "
            "trusted=excluded.trusted, updated_at=excluded.updated_at",
            (str(p), p.name, stack, branch, preferred_ide, int(trusted), time.time()),
        )
        return {"project_root": str(p), "name": p.name, "stack": stack, "branch": branch, "trusted": trusted}

    def find_projects(self, name_query: str) -> dict[str, Any]:
        """Resolve project name across registered checkouts; disambiguates same-name
        repos using full path & active Git branch."""
        q = (name_query or "").strip().casefold()
        rows = self.db.query_all("SELECT * FROM ws_project_profiles")
        hits = [r for r in rows if q in r["project_name"].casefold() or q in r["project_root"].casefold()]
        if not hits:
            return {"status": "not_found", "project": None, "choices": []}
        if len(hits) == 1:
            return {"status": "resolved", "project": hits[0], "choices": []}
        return {"status": "ambiguous", "project": None, "choices": hits}

    def is_trusted(self, project_root: str | Path) -> bool:
        p = str(Path(project_root).expanduser().resolve())
        row = self.db.query_one("SELECT trusted FROM ws_project_profiles WHERE project_root = ?", (p,))
        return bool(row and row["trusted"])

    # ── Stack Inspection ────────────────────────────────────────────────────

    def inspect_project(self, project_root: str | Path) -> StackReport:
        p = Path(project_root).expanduser().resolve()
        if not p.is_dir():
            return StackReport(
                project_root=str(p), stack="unknown",
                issues=[f"Project folder does not exist: {p}"],
            )
        stack = detect_stack(p)
        branch = detect_git_branch(p)
        trusted = self.is_trusted(p)
        rep = StackReport(project_root=str(p), stack=stack, branch=branch, trusted=trusted)

        if stack == "python":
            self._inspect_python(p, rep)
        elif stack == "android":
            self._inspect_android(p, rep)
        elif stack == "java_kotlin":
            self._inspect_java(p, rep)
        elif stack == "js_ts":
            self._inspect_js(p, rep)
        elif stack == "flutter_dart":
            rep.selected_tool = shutil.which("flutter") or ""
            rep.details["dart"] = shutil.which("dart") or ""
            rep.verified = bool(rep.selected_tool)
        elif stack == "dotnet":
            rep.selected_tool = shutil.which("dotnet") or ""
            rep.verified = bool(rep.selected_tool)
        else:
            rep.details["wsl_path"] = windows_to_wsl_path(p)

        rep.details["wsl_path"] = windows_to_wsl_path(p)
        return rep

    def _inspect_python(self, root: Path, rep: StackReport) -> None:
        venvs: list[str] = []
        for vn in (".venv", "venv", "env"):
            py = root / vn / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
            if py.is_file():
                venvs.append(str(py))
        sys_py = shutil.which("python") or ""
        if sys_py and sys_py not in venvs:
            venvs.append(sys_py)
        rep.interpreters = venvs
        rep.selected_tool = venvs[0] if venvs else ""

        # Check VS Code project-local interpreter setting
        vsc = root / ".vscode" / "settings.json"
        if vsc.is_file():
            try:
                cfg = json.loads(vsc.read_text(encoding="utf-8"))
                ide_py = str(cfg.get("python.defaultInterpreterPath", ""))
                rep.details["vscode_interpreter"] = ide_py
                if ide_py and rep.selected_tool and os.path.normcase(ide_py) != os.path.normcase(rep.selected_tool):
                    rep.issues.append(
                        f"VS Code interpreter mismatch: '{ide_py}' vs project venv '{rep.selected_tool}'."
                    )
                    rep.recommendations.append("Fix .vscode/settings.json project-locally without modifying global PATH.")
            except Exception as e:
                rep.issues.append(f"Could not parse .vscode/settings.json: {e}")
        rep.verified = bool(rep.selected_tool) and not rep.issues

    def _inspect_android(self, root: Path, rep: StackReport) -> None:
        rep.issues.extend(check_android_env_conflicts())
        # Check local.properties sdk.dir
        lp = root / "local.properties"
        sdk_dir = ""
        if lp.is_file():
            for ln in lp.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ln.strip().startswith("sdk.dir="):
                    sdk_dir = ln.split("=", 1)[1].strip().replace("\\:", ":").replace("\\\\", "\\")
                    break
        if not sdk_dir:
            sdk_dir = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
        rep.sdk_root = sdk_dir
        if not sdk_dir or not Path(sdk_dir).is_dir():
            rep.issues.append(f"Android SDK directory missing or invalid: '{sdk_dir or '<unset>'}'.")
            rep.recommendations.append("Set valid sdk.dir in local.properties (keep local absolute paths out of git).")
        else:
            rep.details["has_platforms"] = (Path(sdk_dir) / "platforms").is_dir()
            rep.details["has_build_tools"] = (Path(sdk_dir) / "build-tools").is_dir()
            rep.details["has_platform_tools"] = (Path(sdk_dir) / "platform-tools").is_dir()

        gw = root / ("gradlew.bat" if os.name == "nt" else "gradlew")
        rep.details["has_gradlew"] = gw.is_file()
        self._inspect_java(root, rep)
        rep.verified = bool(sdk_dir and Path(sdk_dir).is_dir() and gw.is_file() and not rep.issues)

    def _inspect_java(self, root: Path, rep: StackReport) -> None:
        gp = root / "gradle.properties"
        proj_jdk = ""
        if gp.is_file():
            for ln in gp.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ln.strip().startswith("org.gradle.java.home="):
                    proj_jdk = ln.split("=", 1)[1].strip()
                    break
        rep.details["project_gradle_java_home"] = proj_jdk
        rep.details["env_java_home"] = os.environ.get("JAVA_HOME", "")
        rep.selected_tool = proj_jdk or shutil.which("javac") or shutil.which("java") or ""

    def _inspect_js(self, root: Path, rep: StackReport) -> None:
        rep.selected_tool = shutil.which("node") or ""
        pm = "npm"
        if (root / "pnpm-lock.yaml").is_file():
            pm = "pnpm"
        elif (root / "yarn.lock").is_file():
            pm = "yarn"
        elif (root / "bun.lockb").is_file() or (root / "bun.lock").is_file():
            pm = "bun"
        rep.details["package_manager"] = pm
        rep.verified = bool(rep.selected_tool)

    # ── Safe Project-Local Fixes (NEVER modifies global PATH or system JDK!) ─

    def fix_vscode_python_interpreter(self, project_root: str | Path,
                                      interpreter_path: str | Path) -> dict[str, Any]:
        """Update ONLY `.vscode/settings.json` inside the project root to match
        the intended Python interpreter. Preserves unrelated settings & global PATH."""
        root = Path(project_root).expanduser().resolve()
        interp = Path(interpreter_path).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "reason": "missing_project_root"}
        if not interp.is_file():
            return {"ok": False, "reason": f"interpreter_not_found: {interp}"}

        vsc_dir = root / ".vscode"
        vsc_dir.mkdir(parents=True, exist_ok=True)
        cfg_file = vsc_dir / "settings.json"
        data: dict[str, Any] = {}
        old_val = None
        if cfg_file.is_file():
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            old_val = data.get("python.defaultInterpreterPath")
        data["python.defaultInterpreterPath"] = str(interp)
        cfg_file.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
        return {
            "ok": True,
            "file": str(cfg_file),
            "old_value": old_val,
            "new_value": str(interp),
            "global_path_changed": False,
        }

    def configure_project_jdk(self, project_root: str | Path,
                              jdk_home: str | Path) -> dict[str, Any]:
        """Pin JDK strictly per-project via `gradle.properties` (never touches global JAVA_HOME)."""
        root = Path(project_root).expanduser().resolve()
        jdk = Path(jdk_home).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "reason": "missing_project_root"}
        if not jdk.is_dir():
            return {"ok": False, "reason": f"jdk_dir_missing: {jdk}"}

        gp = root / "gradle.properties"
        escaped = str(jdk).replace("\\", "/")
        lines = gp.read_text(encoding="utf-8").splitlines() if gp.is_file() else []
        updated = False
        new_lines = []
        for ln in lines:
            if ln.strip().startswith("org.gradle.java.home="):
                new_lines.append(f"org.gradle.java.home={escaped}")
                updated = True
            else:
                new_lines.append(ln)
        if not updated:
            new_lines.append(f"org.gradle.java.home={escaped}")
        gp.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        return {
            "ok": True,
            "gradle_properties": str(gp),
            "org_gradle_java_home": escaped,
            "global_java_home_changed": False,
        }

    def configure_android_local_sdk(self, project_root: str | Path,
                                    sdk_root: str | Path) -> dict[str, Any]:
        """Write `sdk.dir` to project-local `local.properties`."""
        root = Path(project_root).expanduser().resolve()
        sdk = Path(sdk_root).expanduser().resolve()
        if not root.is_dir() or not sdk.is_dir():
            return {"ok": False, "reason": "invalid_project_or_sdk_dir"}
        lp = root / "local.properties"
        esc = str(sdk).replace("\\", "\\\\").replace(":", "\\:")
        lines = lp.read_text(encoding="utf-8").splitlines() if lp.is_file() else []
        out_lines = [ln for ln in lines if not ln.strip().startswith("sdk.dir=")]
        out_lines.append(f"sdk.dir={esc}")
        lp.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
        return {"ok": True, "local_properties": str(lp), "sdk_dir": str(sdk)}

    def run_android_debug_build(
        self,
        project_root: str | Path,
        apk_rel_path: str = "app/build/outputs/apk/debug/app-debug.apk",
        timeout_sec: float = 180.0,
        require_trusted: bool = True,
    ) -> dict[str, Any]:
        """Run gradlew.bat assembleDebug (ONLY on trusted project unless caller overrides
        for an isolated test fixture) and verify a genuinely FRESH debug APK exists."""
        root = Path(project_root).expanduser().resolve()
        if require_trusted and not self.is_trusted(root):
            return {
                "ok": False, "status": "blocked",
                "message": "Project is not marked trusted; refusing to execute gradle wrapper.",
            }
        gw = root / ("gradlew.bat" if os.name == "nt" else "gradlew")
        if not gw.is_file():
            return {"ok": False, "status": "unavailable", "message": f"Gradle wrapper missing: {gw}"}

        t_start = time.time()
        try:
            r = subprocess.run(
                [str(gw), "assembleDebug"],
                cwd=str(root), capture_output=True, text=True,
                timeout=timeout_sec, **_WIN_HIDE,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "status": "failed", "message": "Gradle build timed out."}
        if r.returncode != 0:
            return {
                "ok": False, "status": "failed",
                "message": (r.stderr or r.stdout or f"exit {r.returncode}")[-500:],
            }
        apk = root / apk_rel_path
        ver = verify_fresh_output(apk, not_before_ts=t_start, min_bytes=1, expected_ext=".apk")
        if not ver["ok"]:
            return {
                "ok": False, "status": "failed",
                "message": f"Build exited 0 but fresh APK check failed ({ver.get('reason')}).",
                "verification": ver,
            }
        return {
            "ok": True, "status": "succeeded",
            "apk_path": ver["path"],
            "apk_size": ver["size"],
            "verification": ver,
        }

    def open_in_vscode(self, path: str | Path, line: int | None = None,
                       column: int | None = None) -> dict[str, Any]:
        """Open a Unicode/space-safe folder or file:line in VS Code."""
        exe = shutil.which("code") or str(
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"
        )
        if not exe or not Path(exe).exists():
            return {"ok": False, "status": "unavailable", "message": "VS Code not found."}
        p = Path(path).expanduser().resolve()
        if not p.exists():
            return {"ok": False, "status": "unavailable", "message": f"Path not found: {p}"}
        args = [exe, "--reuse-window"]
        if p.is_file():
            args.extend(["--goto", f"{p}:{max(1, line or 1)}:{max(1, column or 1)}"])
        else:
            args.append(str(p))
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_WIN_HIDE)
        return {"ok": True, "status": "succeeded", "opened": str(p)}
