# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for ALFRED Personal AI Assistant (DIMISI TECHNOLOGIES PVT LTD).
Produces a windowed (--noconsole) onedir Windows build at dist/Alfred/Jerry.exe.
"""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve()

# Collect Vosk native DLLs/binaries cleanly if installed
vosk_datas, vosk_bins, vosk_hidden = [], [], []
try:
    vosk_datas, vosk_bins, vosk_hidden = collect_all("vosk")
except Exception:
    pass

datas = [
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "config" / "jerry.ico"), "config"),
    (str(ROOT / "core" / "face_model.obj"), "core"),
    (str(ROOT / "core" / "prompt.txt"), "core"),
    (str(ROOT / "actions"), "actions"),
    (str(ROOT / "plugins"), "plugins"),
    (str(ROOT / "dashboard" / "static"), "dashboard/static"),
    (str(ROOT / "extensions"), "extensions"),
] + vosk_datas

hiddenimports = list(set(
    [
        "ui", "ui_theme", "ui_widgets", "ui_alfred", "ui_intelligence",
        "ui_windows_skills", "ui_wake_settings", "ui_audio_intelligence",
        "core.desktop_lifecycle", "core.custom_wake",
        "core.smart_switcher", "core.chrome_bridge", "core.native_host",
        "core.audio_intelligence", "pyaudiowpatch",
        "core.action_loader", "core.plugin_loader",
        "core.audio_devices", "core.avatar", "core.avatar_mesh", "core.alfred_animator",
        "core.confirm", "core.echo", "core.gemini", "core.hotkey",
        "core.installer", "core.llm_client", "core.local_nlp",
        "core.stt", "core.tts", "core.undo", "core.viseme", "core.wake_word",
        "memory.config_manager", "memory.memory_manager", "memory.conversation_store",
        "win32com", "win32com.client", "pythoncom", "pywintypes",
        "pycaw", "comtypes", "pywinauto", "wmi", "sounddevice",
        "psutil", "PIL", "PIL.Image", "cv2", "google.genai",
    ]
    + collect_submodules("intelligence")
    + collect_submodules("storage")
    + collect_submodules("windows_skills")
    + collect_submodules("actions")
    + vosk_hidden
))

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=vosk_bins,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Alfred",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "config" / "jerry.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Alfred",
)
