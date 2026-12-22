"""
Read-only live Windows 11 integration check harness.
Safely inspects the host environment WITHOUT modifying any project, PATH,
registry key, app, or setting.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence.engine import AdaptiveIntelligence
from windows_skills.env_diagnostics import check_android_env_conflicts, diagnose_tool, resolve_known_folders
from windows_skills.orchestrator import WindowsSkillsManager
from windows_skills.win_settings import detect_windows_info


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        intel = AdaptiveIntelligence(db_path=Path(tmp) / "probe.db", migrate_legacy=False)
        ws = WindowsSkillsManager(intel=intel)
        win = detect_windows_info()
        disc = ws.catalog.discover(include_packaged=True, include_winget=False)
        diags = [diagnose_tool(t).model_dump() for t in ("python", "node", "java", "javac", "git", "flutter", "dart", "wsl", "wt", "adb")]
        mic = ws.settings.check_microphone_privacy()
        known = resolve_known_folders()
        android_conflicts = check_android_env_conflicts()
        report = {
            "windows": win,
            "discovery": disc,
            "sample_tools": {
                "code": ws.catalog.resolve_app("Code")["status"],
                "vs_code": ws.catalog.resolve_app("VS Code")["status"],
                "visual_studio": ws.catalog.resolve_app("Visual Studio")["status"],
                "android_studio": ws.catalog.resolve_app("Android Studio")["status"],
            },
            "known_folders_keys": sorted(known.keys()),
            "tool_diagnostics": diags,
            "android_conflicts": android_conflicts,
            "microphone": mic,
            "settings_catalog_count": len(ws.settings.list_settings()),
        }
        print(json.dumps(report, indent=2))
        intel.close()


if __name__ == "__main__":
    main()
