"""
Guaranteed local conversation persistence for ALFRED.

Stores EVERY full conversation session and every turn immediately in a local,
crash-safe SQLite database (`storage/alfred_conversations.db`, WAL mode) so
conversations survive window close, tray quit, Ctrl+C, disconnects, and offline
runs — without depending on Gemini API calls or minimum turn counts.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def default_conversations_db_path() -> Path:
    return _get_base_dir() / "storage" / "alfred_conversations.db"


class ConversationStore:
    """Thread-safe local SQLite archive for full ALFRED conversation transcripts."""

    def __init__(self, db_path: Path | None = None, privacy: Any = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_conversations_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._session_id: str | None = None
        self._seq: int = 0
        self._privacy = privacy
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute("PRAGMA busy_timeout=15000;")
            self._conn.execute("PRAGMA wal_autocheckpoint=200;")
            self._init_schema()

    def set_privacy_manager(self, privacy: Any) -> None:
        self._privacy = privacy

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id   TEXT PRIMARY KEY,
                started_at   REAL NOT NULL,
                ended_at     REAL,
                turn_count   INTEGER NOT NULL DEFAULT 0,
                summary      TEXT NOT NULL DEFAULT '',
                language     TEXT NOT NULL DEFAULT 'English',
                assistant    TEXT NOT NULL DEFAULT 'Alfred'
            );

            CREATE TABLE IF NOT EXISTS turns (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id   TEXT NOT NULL,
                seq          INTEGER NOT NULL,
                role         TEXT NOT NULL,
                content      TEXT NOT NULL,
                created_at   REAL NOT NULL,
                strategy     TEXT NOT NULL DEFAULT '',
                intent       TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );

            CREATE INDEX IF NOT EXISTS idx_turns_session_seq
                ON turns(session_id, seq);
            """
        )
        self._conn.commit()

    def ensure_session(self, assistant_name: str = "Alfred", language: str = "English") -> str:
        """Start a new session if none is active; return active session_id."""
        with self._lock:
            if self._session_id is not None:
                return self._session_id
            sid = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
            self._conn.execute(
                "INSERT INTO sessions(session_id, started_at, turn_count, language, assistant) "
                "VALUES (?, ?, 0, ?, ?)",
                (sid, time.time(), language, assistant_name),
            )
            self._conn.commit()
            self._session_id = sid
            self._seq = 0
            return sid

    def append_turn(self, role: str, content: str,
                    strategy: str = "", intent: str = "",
                    assistant_name: str = "Alfred") -> str:
        """Immediately persist a single conversation turn locally on disk."""
        text = (content or "").strip()
        if not text:
            with self._lock:
                return self._session_id or ""
        # Respect Private Mode and redact obvious secrets if PrivacyManager is attached
        if self._privacy is not None:
            try:
                if getattr(self._privacy, "private_mode", False):
                    with self._lock:
                        return self._session_id or ""
                if hasattr(self._privacy, "detect_secret"):
                    secret = self._privacy.detect_secret(text)
                    if secret:
                        text = f"[REDACTED {secret}]"
            except Exception:
                pass
        with self._lock:
            if self._session_id is None:
                sid = f"{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
                self._conn.execute(
                    "INSERT INTO sessions(session_id, started_at, turn_count, assistant) "
                    "VALUES (?, ?, 0, ?)",
                    (sid, time.time(), assistant_name),
                )
                self._session_id = sid
                self._seq = 0
            self._seq += 1
            self._conn.execute(
                "INSERT INTO turns(session_id, seq, role, content, created_at, strategy, intent) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (self._session_id, self._seq, role, text, time.time(), strategy, intent),
            )
            self._conn.execute(
                "UPDATE sessions SET turn_count = ?, ended_at = ? WHERE session_id = ?",
                (self._seq, time.time(), self._session_id),
            )
            self._conn.commit()
            return self._session_id

    def flush_and_close_session(self, summary: str = "", language: str = "") -> str | None:
        """Idempotently seal the active session (even 1-turn chats!) and checkpoint WAL."""
        with self._lock:
            sid = self._session_id
            if sid is None:
                return None
            if summary:
                if language:
                    self._conn.execute(
                        "UPDATE sessions SET ended_at=?, summary=?, language=? WHERE session_id=?",
                        (time.time(), summary.strip(), language, sid),
                    )
                else:
                    self._conn.execute(
                        "UPDATE sessions SET ended_at=?, summary=? WHERE session_id=?",
                        (time.time(), summary.strip(), sid),
                    )
            else:
                self._conn.execute(
                    "UPDATE sessions SET ended_at=? WHERE session_id=?",
                    (time.time(), sid),
                )
            self._conn.commit()
            try:
                self._conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            except Exception:
                pass
            self._session_id = None
            self._seq = 0
            return sid

    def set_session_summary(self, session_id: str, summary: str, language: str = "") -> None:
        if not session_id or not summary:
            return
        with self._lock:
            if language:
                self._conn.execute(
                    "UPDATE sessions SET summary=?, language=? WHERE session_id=?",
                    (summary.strip(), language, session_id),
                )
            else:
                self._conn.execute(
                    "UPDATE sessions SET summary=? WHERE session_id=?",
                    (summary.strip(), session_id),
                )
            self._conn.commit()

    def get_recent_sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT session_id, started_at, ended_at, turn_count, summary, language, assistant "
                "FROM sessions ORDER BY started_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_session_turns(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, role, content, created_at, strategy, intent "
                "FROM turns WHERE session_id=? ORDER BY seq ASC",
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def load_last_session_turns(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT session_id FROM sessions WHERE turn_count > 0 "
                "ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if not row:
                return []
            sid = row["session_id"]
            rows = self._conn.execute(
                "SELECT seq, role, content, created_at, strategy, intent "
                "FROM turns WHERE session_id=? ORDER BY seq DESC LIMIT ?",
                (sid, max(1, int(limit))),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def search_conversations(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        raw = (query or "").strip()
        escaped = raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        q = f"%{escaped}%"
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.session_id, t.seq, t.role, t.content, t.created_at, s.summary "
                "FROM turns t JOIN sessions s ON t.session_id = s.session_id "
                "WHERE t.content LIKE ? ESCAPE '\\' ORDER BY t.created_at DESC LIMIT ?",
                (q, max(1, int(limit))),
            ).fetchall()
            return [dict(r) for r in rows]

    def export_all_json(self, out_path: Path) -> Path:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            sessions = [dict(r) for r in self._conn.execute(
                "SELECT session_id, started_at, ended_at, turn_count, summary, language, assistant "
                "FROM sessions ORDER BY started_at DESC LIMIT 5000"
            ).fetchall()]
            turns_by_sid: dict[str, list[dict[str, Any]]] = {}
            for r in self._conn.execute(
                "SELECT session_id, seq, role, content, created_at, strategy, intent "
                "FROM turns ORDER BY session_id, seq ASC"
            ).fetchall():
                d = dict(r)
                sid = d.pop("session_id")
                turns_by_sid.setdefault(sid, []).append(d)
            payload = []
            for s in sessions:
                s["turns"] = turns_by_sid.get(s["session_id"], [])
                payload.append(s)
        tmp = out_path.with_suffix(out_path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(out_path)
        return out_path

    def close(self) -> None:
        self.flush_and_close_session()
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
            try:
                self._conn.close()
            except Exception:
                pass
