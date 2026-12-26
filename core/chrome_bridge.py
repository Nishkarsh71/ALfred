"""
Restricted Local Companion Bridge between ALFRED and the Chrome MV3 extension.

Security model:
  - Binds strictly to 127.0.0.1 on an ephemeral localhost port (zero LAN exposure).
  - Writes a per-user secret token + port descriptor to
    %LOCALAPPDATA%\\DIMISI\\ALFRED\\bridge_info.json (or ~/.alfred/bridge_info.json).
  - Every message from the Native Messaging host must present the exact session token.
  - Exposes ONLY narrow, typed tab/session/Meet-audio actions — NEVER shell commands
    or arbitrary JS execution.
  - Does NOT persist tab titles or URLs to disk or logs.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Any, Callable


def get_bridge_info_path() -> Path:
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "DIMISI" / "ALFRED" / "bridge_info.json"
    return Path.home() / ".alfred" / "bridge_info.json"


_ALLOWED_CMDS = {
    "previous_tab", "previous_tab_left", "focus_tab", "new_tab",
    "reopen_closed_tab", "restore_session", "list_tabs",
    "request_meet_capture", "stop_meet_capture",
}


class ChromeBridgeServer:
    """Thread-safe localhost NDJSON bridge used by core/native_host.py."""

    def __init__(self, on_meet_pcm: Callable[[bytes, dict[str, Any]], None] | None = None) -> None:
        self._lock = threading.RLock()
        self._on_meet_pcm = on_meet_pcm
        self._token = secrets.token_hex(24)
        self._srv: socket.socket | None = None
        self._port: int = 0
        self._running = False
        self._client_sock: socket.socket | None = None
        self._client_connected = False
        self._last_heartbeat = 0.0
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}
        self._profiles: dict[str, dict[str, Any]] = {}
        self._active_meet_meta: dict[str, Any] = {}
        self._seq_seen: int = -1

    def start(self) -> int:
        if self._running:
            return self._port
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        srv.settimeout(0.5)
        self._srv = srv
        self._port = int(srv.getsockname()[1])
        self._running = True

        info_path = get_bridge_info_path()
        info_path.parent.mkdir(parents=True, exist_ok=True)
        info_path.write_text(
            json.dumps({"host": "127.0.0.1", "port": self._port, "token": self._token}),
            encoding="utf-8",
        )
        threading.Thread(target=self._accept_loop, daemon=True, name="AlfredChromeBridge").start()
        return self._port

    def stop(self) -> None:
        self._running = False
        with self._lock:
            self._client_connected = False
            self._active_meet_meta.clear()
            if self._client_sock:
                try:
                    self._client_sock.close()
                except Exception:
                    pass
                self._client_sock = None
        if self._srv:
            try:
                self._srv.close()
            except Exception:
                pass
            self._srv = None
        try:
            get_bridge_info_path().unlink(missing_ok=True)
        except Exception:
            pass

    def is_connected(self) -> bool:
        with self._lock:
            return self._client_connected and (time.monotonic() - self._last_heartbeat) < 20.0

    def get_active_meet_meta(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._active_meet_meta)

    def set_meet_pcm_callback(self, cb: Callable[[bytes, dict[str, Any]], None] | None) -> None:
        with self._lock:
            self._on_meet_pcm = cb

    def _accept_loop(self) -> None:
        while self._running and self._srv is not None:
            try:
                conn, _addr = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

    def _handle_client(self, conn: socket.socket) -> None:
        buf = b""
        authed = False
        _max_buf = 2 * 1024 * 1024  # 2 MB cap prevents local OOM DoS
        self._send_lock = getattr(self, "_send_lock", threading.Lock())
        try:
            conn.settimeout(1.0)
            while self._running:
                try:
                    chunk = conn.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                buf += chunk
                if len(buf) > _max_buf:
                    return
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line:
                        continue
                    try:
                        msg = json.loads(line.decode("utf-8"))
                    except Exception:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    if not authed:
                        tok = msg.get("token")
                        if not isinstance(tok, str) or not secrets.compare_digest(tok, self._token):
                            return
                        authed = True
                        prev_sock = None
                        with self._lock:
                            prev_sock = self._client_sock
                            self._client_sock = conn
                            self._client_connected = True
                            self._last_heartbeat = time.monotonic()
                        if prev_sock is not None and prev_sock is not conn:
                            try:
                                prev_sock.close()
                            except Exception:
                                pass
                        continue
                    self._dispatch_incoming(msg)
        finally:
            try:
                conn.close()
            except Exception:
                pass
            with self._lock:
                if self._client_sock is conn:
                    self._client_sock = None
                    self._client_connected = False
                    self._active_meet_meta.clear()

    def _dispatch_incoming(self, msg: dict[str, Any]) -> None:
        mtype = str(msg.get("type") or "")
        with self._lock:
            self._last_heartbeat = time.monotonic()

        if mtype == "ping":
            return
        if mtype == "profile_state":
            pid = str(msg.get("profile_id") or "default")
            with self._lock:
                self._profiles[pid] = {
                    "tabs": list(msg.get("tabs") or []),
                    "mru": list(msg.get("mru") or []),
                    "updated": time.monotonic(),
                }
            return
        if mtype == "meet_capture_state":
            with self._lock:
                if msg.get("active"):
                    self._active_meet_meta = {
                        "tab_id": msg.get("tab_id"),
                        "profile_id": msg.get("profile_id", "default"),
                        "origin": msg.get("origin", ""),
                        "meeting_code": msg.get("meeting_code", ""),
                        "started_ts": time.monotonic(),
                    }
                    self._seq_seen = -1
                else:
                    self._active_meet_meta.clear()
            return
        if mtype == "meet_pcm":
            try:
                seq = int(msg.get("seq", -1))
            except (TypeError, ValueError):
                seq = -1
            with self._lock:
                if seq >= 0 and seq <= self._seq_seen:
                    return  # Drop duplicate/out-of-order frame
                self._seq_seen = seq
                cb = self._on_meet_pcm
                meta = dict(self._active_meet_meta)
            if cb and msg.get("pcm_b64"):
                try:
                    raw = base64.b64decode(msg["pcm_b64"])
                    cb(raw, meta)
                except Exception:
                    pass
            return
        if mtype == "reply":
            cid = str(msg.get("id") or "")
            with self._lock:
                pair = self._pending.pop(cid, None)
            if pair:
                ev, box = pair
                box.update(msg.get("payload") or {})
                ev.set()

    def send_command(
        self,
        action: str,
        query: str = "",
        profile_hint: str = "",
        timeout_sec: float = 3.5,
    ) -> dict[str, Any]:
        if action not in _ALLOWED_CMDS:
            return {"ok": False, "status": "UNAVAILABLE", "message": f"Unsupported browser command: {action}"}
        if not self.is_connected():
            return {"ok": False, "status": "CONNECTOR_REQUIRED", "message": "Chrome companion extension not connected."}

        cid = secrets.token_hex(6)
        ev = threading.Event()
        box: dict[str, Any] = {}
        payload = {
            "type": "command",
            "id": cid,
            "action": action,
            "query": query,
            "profile_hint": profile_hint,
        }
        with self._lock:
            sock = self._client_sock
            if sock is None:
                return {"ok": False, "status": "CONNECTOR_REQUIRED", "message": "Companion disconnected."}
            self._pending[cid] = (ev, box)
        if not hasattr(self, "_send_lock"):
            self._send_lock = threading.Lock()
        try:
            data = (json.dumps(payload) + "\n").encode("utf-8")
            with self._send_lock:
                sock.sendall(data)
        except OSError as e:
            with self._lock:
                self._pending.pop(cid, None)
            return {"ok": False, "status": "CONNECTOR_REQUIRED", "message": f"Bridge send failed: {e}"}

        if not ev.wait(timeout=timeout_sec):
            with self._lock:
                self._pending.pop(cid, None)
            return {"ok": False, "status": "UNAVAILABLE", "message": "Chrome companion timed out."}
        return box


_GLOBAL_BRIDGE: ChromeBridgeServer | None = None


def get_chrome_bridge() -> ChromeBridgeServer:
    global _GLOBAL_BRIDGE
    if _GLOBAL_BRIDGE is None:
        _GLOBAL_BRIDGE = ChromeBridgeServer()
    return _GLOBAL_BRIDGE
