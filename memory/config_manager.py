import json
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR    = get_base_dir()
CONFIG_DIR  = BASE_DIR / "config"
CONFIG_FILE = CONFIG_DIR / "api_keys.json"

AVAILABLE_VOICES = ["Charon", "Puck", "Kore", "Fenrir", "Aoede"]
DEFAULT_VOICE    = "Charon"
DEFAULT_OWNER    = "DIMISI TECHNOLOGIES PVT LTD"
HUD_STYLES       = ("face", "core")
MEDIA_RESOLUTIONS = ("default", "low", "medium", "high")
_VALID_SENSITIVITIES = ("default", "low", "high")

_CONFIG_LOCK = threading.RLock()
_CACHE_KEY: tuple[int, int] | None = None
_CACHE_DATA: dict = {}


def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)


def config_exists() -> bool:
    return CONFIG_FILE.exists()


def _atomic_write_json(path: Path, data: dict, indent: int = 2) -> None:
    """Write JSON atomically via temp file + fsync + os.replace with a .bak copy."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=indent, ensure_ascii=False)
    bak_path = path.with_suffix(path.suffix + ".bak")
    if path.exists():
        try:
            if path.stat().st_size > 2:
                shutil.copy2(path, bak_path)
        except OSError:
            pass
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.stem}_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_config_unlocked(for_write: bool = False) -> dict:
    """Read CONFIG_FILE. When for_write=True, refuse to wipe a corrupt non-empty file."""
    global _CACHE_KEY, _CACHE_DATA
    if not CONFIG_FILE.exists():
        return {}
    try:
        st = CONFIG_FILE.stat()
        key = (st.st_mtime_ns, st.st_size)
        if not for_write and _CACHE_KEY == key:
            return dict(_CACHE_DATA)
        raw = CONFIG_FILE.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("api_keys.json root is not a JSON object")
        _CACHE_KEY = key
        _CACHE_DATA = parsed
        return dict(parsed)
    except Exception as e:
        bak = CONFIG_FILE.with_suffix(CONFIG_FILE.suffix + ".bak")
        if bak.exists():
            try:
                restored = json.loads(bak.read_text(encoding="utf-8"))
                if isinstance(restored, dict):
                    print(f"[Config] Restored from backup after read error: {e}")
                    return restored
            except Exception:
                pass
        if for_write:
            try:
                if CONFIG_FILE.exists() and CONFIG_FILE.stat().st_size > 2:
                    raise RuntimeError(
                        f"Refusing to overwrite unreadable {CONFIG_FILE.name}: {e}"
                    ) from e
            except OSError:
                raise
        print(f"[Config] Failed to load api_keys.json: {e}")
        return {}


def _invalidate_gemini_key_cache() -> None:
    try:
        from core import gemini as _gem
        if hasattr(_gem, "api_key"):
            _gem.api_key(refresh=True)
    except Exception:
        pass


def update_config(mutator) -> dict:
    """Thread-safe atomic read-modify-write helper for api_keys.json."""
    global _CACHE_KEY, _CACHE_DATA
    with _CONFIG_LOCK:
        ensure_config_dir()
        data = _read_config_unlocked(for_write=True)
        mutator(data)
        _atomic_write_json(CONFIG_FILE, data, indent=2)
        try:
            st = CONFIG_FILE.stat()
            _CACHE_KEY = (st.st_mtime_ns, st.st_size)
            _CACHE_DATA = dict(data)
        except OSError:
            _CACHE_KEY = None
        return dict(data)


def _patch_config(**fields) -> None:
    """Read-modify-write one or more keys in api_keys.json atomically."""
    update_config(lambda data: data.update(fields))


def save_api_keys(gemini_api_key: str) -> None:
    _patch_config(gemini_api_key=(gemini_api_key or "").strip())
    _invalidate_gemini_key_cache()


def load_api_keys() -> dict:
    with _CONFIG_LOCK:
        return _read_config_unlocked(for_write=False)


def get_gemini_key() -> str | None:
    val = load_api_keys().get("gemini_api_key")
    return val if isinstance(val, str) else None


def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key.strip()) > 15)


def get_assistant_name() -> str:
    """Return the configured assistant name, or 'Alfred' if not set."""
    return str(load_api_keys().get("assistant_name") or "Alfred").strip() or "Alfred"


def get_owner_name() -> str:
    """Return the configured owner name, defaulting to DIMISI TECHNOLOGIES PVT LTD."""
    return str(load_api_keys().get("owner_name") or DEFAULT_OWNER).strip() or DEFAULT_OWNER


def save_owner_name(owner_name: str) -> None:
    """Persist the owner name to config."""
    _patch_config(owner_name=(owner_name or "").strip() or DEFAULT_OWNER)


def get_user_name() -> str:
    """Return the configured user name for addressing."""
    return str(load_api_keys().get("user_name") or "")


def save_assistant_config(assistant_name: str, user_name: str) -> None:
    """Persist assistant name and user name to config."""
    _patch_config(
        assistant_name=(assistant_name or "").strip() or "Alfred",
        user_name=(user_name or "").strip(),
    )


def get_voice() -> str:
    v = load_api_keys().get("voice_name", DEFAULT_VOICE) or DEFAULT_VOICE
    return v if v in AVAILABLE_VOICES else DEFAULT_VOICE


def save_voice(voice_name: str) -> None:
    v = (voice_name or "").strip()
    _patch_config(voice_name=v if v in AVAILABLE_VOICES else DEFAULT_VOICE)


def get_wake_word_enabled() -> bool:
    return bool(load_api_keys().get("wake_word_enabled", False))


def save_wake_word_enabled(enabled: bool) -> None:
    _patch_config(wake_word_enabled=bool(enabled))


def get_push_to_talk_enabled() -> bool:
    return bool(load_api_keys().get("push_to_talk_enabled", False))


def save_push_to_talk_enabled(enabled: bool) -> None:
    _save_flag("push_to_talk_enabled", bool(enabled))


def get_hud_style() -> str:
    v = str(load_api_keys().get("hud_style", "face")).strip().lower()
    return v if v in HUD_STYLES else "face"


def save_hud_style(style: str) -> None:
    s = str(style or "").strip().lower()
    _save_flag("hud_style", s if s in HUD_STYLES else "face")


def get_reduced_effects() -> bool:
    return bool(load_api_keys().get("reduced_effects", False))


def save_reduced_effects(enabled: bool) -> None:
    _save_flag("reduced_effects", bool(enabled))


def get_thinking_enabled() -> bool:
    return bool(load_api_keys().get("thinking_enabled", False))


def save_thinking_enabled(enabled: bool) -> None:
    _save_flag("thinking_enabled", bool(enabled))


def get_turn_tuning() -> dict:
    cfg = load_api_keys().get("turn_tuning")
    cfg = cfg if isinstance(cfg, dict) else {}

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    end_s = str(cfg.get("end_sensitivity", "high")).strip().lower()
    start_s = str(cfg.get("start_sensitivity", "default")).strip().lower()
    return {
        "enabled":    bool(cfg.get("enabled", False)),
        "silence_ms": _int("silence_ms", 550, 200, 3000),
        "prefix_ms":  _int("prefix_ms", 150, 0, 1000),
        "end_sensitivity":   end_s if end_s in _VALID_SENSITIVITIES else "high",
        "start_sensitivity": start_s if start_s in _VALID_SENSITIVITIES else "default",
    }


def save_turn_tuning(values: dict) -> None:
    def _mut(data: dict) -> None:
        cur = data.get("turn_tuning")
        cur = dict(cur) if isinstance(cur, dict) else {}
        cur.update(values or {})
        data["turn_tuning"] = cur
    update_config(_mut)


def get_proactive_audio_enabled() -> bool:
    return bool(load_api_keys().get("proactive_audio", True))


def save_proactive_audio_enabled(enabled: bool) -> None:
    _save_flag("proactive_audio", bool(enabled))


def get_media_resolution() -> str:
    v = str(load_api_keys().get("media_resolution", "medium")).strip().lower()
    return v if v in MEDIA_RESOLUTIONS else "medium"


def save_media_resolution(value: str) -> None:
    v = str(value or "").strip().lower()
    _save_flag("media_resolution", v if v in MEDIA_RESOLUTIONS else "medium")


def _save_flag(key: str, value) -> None:
    _patch_config(**{key: bool(value) if isinstance(value, bool) else value})


def get_brief_enabled() -> bool:
    return bool(load_api_keys().get("morning_brief_enabled", True))


def save_brief_enabled(enabled: bool) -> None:
    _patch_config(morning_brief_enabled=bool(enabled))


def get_passive_observation_only() -> bool:
    """Whether ambient mic speech without wake/address is kept silent."""
    return bool(load_api_keys().get("passive_observation_only", False))


def save_passive_observation_only(enabled: bool) -> None:
    _patch_config(passive_observation_only=bool(enabled))


def get_input_device() -> str:
    return str(load_api_keys().get("input_device") or "").strip()


def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())


def get_output_device() -> str:
    return str(load_api_keys().get("output_device") or "").strip()


def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())


def get_plugin_enabled(plugin_name: str) -> bool:
    cfg = load_api_keys().get("plugins_enabled")
    if not isinstance(cfg, dict):
        return True
    return bool(cfg.get(plugin_name, True))


def get_plugin_config(namespace: str) -> dict:
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_plugin_setting(namespace: str, key: str, default=None):
    return get_plugin_config(namespace).get(key, default)


def save_plugin_config(namespace: str, values: dict) -> None:
    def _mut(data: dict) -> None:
        pc = data.get("plugin_config")
        if not isinstance(pc, dict):
            pc = {}
        cur = pc.get(namespace)
        if not isinstance(cur, dict):
            cur = {}
        cur.update(values or {})
        pc[namespace] = cur
        data["plugin_config"] = pc
    update_config(_mut)


def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    def _mut(data: dict) -> None:
        plugins_cfg = data.get("plugins_enabled")
        if not isinstance(plugins_cfg, dict):
            plugins_cfg = {}
        plugins_cfg[plugin_name] = bool(enabled)
        data["plugins_enabled"] = plugins_cfg
    update_config(_mut)
