"""Auto-discovered Gemini Live tool wrapping ALFRED's Windows 11 Skills system."""

from __future__ import annotations

import json
from windows_skills.orchestrator import get_windows_skills
from windows_skills.env_diagnostics import diagnose_tool


def windows_skills_handler(parameters: dict, player=None, speak=None,
                           response=None, session_memory=None) -> str:
    params = parameters or {}
    ws = get_windows_skills()
    action = str(params.get("action") or "command").strip().lower()
    target = str(params.get("target") or "").strip()

    try:
        if action == "discover_apps":
            res = ws.catalog.discover(include_packaged=True, include_winget=False)
            return json.dumps(res, ensure_ascii=False)
        if action == "resolve_app":
            return json.dumps(ws.catalog.resolve_app(target), ensure_ascii=False)
        if action == "inspect_project":
            rep = ws.stacks.inspect_project(target)
            return rep.model_dump_json()
        if action == "diagnose_tool":
            row = diagnose_tool(target or "python")
            return row.model_dump_json()
        if action == "open_settings":
            return ws.settings.open_settings_page(target).model_dump_json()
        if action == "check_mic":
            return json.dumps(ws.settings.check_microphone_privacy(), ensure_ascii=False)
        if action == "cancel":
            return ws.cancel_active().model_dump_json()
        if action == "report":
            rep = ws.capability_report()
            # Keep report structurally valid JSON instead of slicing mid-string.
            if isinstance(rep, dict) and isinstance(rep.get("apps"), list) and len(rep["apps"]) > 25:
                rep = dict(rep, apps=rep["apps"][:25], apps_truncated=len(rep["apps"]))
            return json.dumps(rep, ensure_ascii=False, default=str)
        if action == "command":
            return json.dumps(ws.handle_command(target, source="user_voice"), ensure_ascii=False, default=str)
        return f"Unknown windows_skills action: {action}"
    except Exception as e:
        return json.dumps({"ok": False, "status": "error", "message": str(e)}, ensure_ascii=False)


TOOL = {
    "name": "windows_skills",
    "description": (
        "Operate Windows 11 applications, discover installed/portable software, "
        "inspect developer project stacks (Python/Java/Android/JS/.NET/Flutter/WSL), "
        "diagnose PATH/environment tool failures, navigate ms-settings pages, check "
        "microphone privacy, recall/run taught workflows, or stop active workflows. "
        "Supports English, Hindi, and Hinglish commands."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "One of: command, discover_apps, resolve_app, inspect_project, "
                    "diagnose_tool, open_settings, check_mic, cancel, report."
                ),
            },
            "target": {
                "type": "STRING",
                "description": "App name, project folder path, tool name, settings page, or natural command.",
            },
        },
        "required": ["action"],
    },
    "handler": windows_skills_handler,
}
