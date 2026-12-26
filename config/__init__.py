# config/__init__.py
import json
import platform
import sys
import threading
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_CONFIG_PATH = _base_dir() / "config" / "api_keys.json"
_CACHE_LOCK = threading.Lock()
_CACHE_KEY: tuple[int, int] | None = None
_CACHE_DATA: dict = {}


def _platform_os() -> str:
    """Auto-detect OS when config file is absent."""
    return {"Windows": "windows", "Darwin": "mac", "Linux": "linux"}.get(
        platform.system(), "linux"
    )


def get_config() -> dict:
    global _CACHE_KEY, _CACHE_DATA
    try:
        st = _CONFIG_PATH.stat()
        key = (st.st_mtime_ns, st.st_size)
        with _CACHE_LOCK:
            if _CACHE_KEY == key:
                return dict(_CACHE_DATA)
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            parsed = json.load(f)
        if not isinstance(parsed, dict):
            return {}
        with _CACHE_LOCK:
            _CACHE_KEY = key
            _CACHE_DATA = parsed
        return dict(parsed)
    except Exception:
        return {}


def get_os() -> str:
    """Returns: 'windows' | 'mac' | 'linux'"""
    raw = get_config().get("os_system")
    val = str(raw).strip().lower() if isinstance(raw, str) and raw.strip() else _platform_os()
    return val if val in ("windows", "mac", "linux") else _platform_os()


def is_windows() -> bool: return get_os() == "windows"
def is_mac()     -> bool: return get_os() == "mac"
def is_linux()   -> bool: return get_os() == "linux"
