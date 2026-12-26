"""
Thread-safe SQLite storage backend for ALFRED's Adaptive Intelligence system.

Uses WAL journal mode, foreign-key enforcement, and a process-local RLock so
background evaluation, audio/tool threads, and the Qt UI thread can safely
read/write concurrently without blocking or corrupting data.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _default_db_path() -> Path:
    return _get_base_dir() / "storage" / "jerry_intelligence.db"


_SCHEMA_VERSION = 2

_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=15000;
PRAGMA wal_autocheckpoint=200;

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    memory_id      TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL DEFAULT 'default',
    project_id     TEXT NOT NULL DEFAULT 'global',
    category       TEXT NOT NULL,
    memory_key     TEXT NOT NULL DEFAULT '',
    content        TEXT NOT NULL,
    source         TEXT NOT NULL DEFAULT 'conversation',
    created_at     REAL NOT NULL,
    last_accessed  REAL NOT NULL,
    importance     REAL NOT NULL DEFAULT 0.5,
    confidence     REAL NOT NULL DEFAULT 0.7,
    relevance_hint REAL NOT NULL DEFAULT 0.5,
    usage_count    INTEGER NOT NULL DEFAULT 0,
    expires_at     REAL,
    confirmed      INTEGER NOT NULL DEFAULT 0,
    pinned         INTEGER NOT NULL DEFAULT 0,
    superseded_by  TEXT,
    history_json   TEXT NOT NULL DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_memories_user_proj ON memories(user_id, project_id);
CREATE INDEX IF NOT EXISTS idx_memories_cat ON memories(category);

CREATE TABLE IF NOT EXISTS memory_vectors (
    memory_id   TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL DEFAULT 'default',
    project_id  TEXT NOT NULL DEFAULT 'global',
    dim         INTEGER NOT NULL,
    vector_blob BLOB NOT NULL,
    model_name  TEXT NOT NULL,
    updated_at  REAL NOT NULL,
    FOREIGN KEY (memory_id) REFERENCES memories(memory_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS episodes (
    episode_id   TEXT PRIMARY KEY,
    user_id      TEXT NOT NULL DEFAULT 'default',
    project_id   TEXT NOT NULL DEFAULT 'global',
    task_type    TEXT NOT NULL,
    summary      TEXT NOT NULL,
    attempted    TEXT NOT NULL DEFAULT '',
    outcome      TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL, -- 'succeeded' | 'failed' | 'rejected' | 'accepted'
    tools_json   TEXT NOT NULL DEFAULT '[]',
    error_text   TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_episodes_user ON episodes(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS corrections (
    correction_id    TEXT PRIMARY KEY,
    user_id          TEXT NOT NULL DEFAULT 'default',
    project_id       TEXT NOT NULL DEFAULT 'global',
    original_request TEXT NOT NULL,
    original_output  TEXT NOT NULL,
    user_feedback    TEXT NOT NULL,
    error_category   TEXT NOT NULL,
    root_cause       TEXT NOT NULL DEFAULT '',
    corrected_output TEXT NOT NULL DEFAULT '',
    scope            TEXT NOT NULL DEFAULT 'task', -- 'task' | 'project' | 'global'
    confidence       REAL NOT NULL DEFAULT 0.7,
    recurrence_count INTEGER NOT NULL DEFAULT 1,
    status           TEXT NOT NULL DEFAULT 'active', -- 'active' | 'resolved' | 'pending_clarification'
    created_at       REAL NOT NULL,
    updated_at       REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_corr_user_cat ON corrections(user_id, error_category);

CREATE TABLE IF NOT EXISTS interactions (
    interaction_id  TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL DEFAULT 'default',
    project_id      TEXT NOT NULL DEFAULT 'global',
    user_text       TEXT NOT NULL,
    assistant_text  TEXT NOT NULL DEFAULT '',
    intent          TEXT NOT NULL DEFAULT 'general',
    strategy        TEXT NOT NULL DEFAULT 'concise',
    language        TEXT NOT NULL DEFAULT 'en',
    template_id     TEXT NOT NULL DEFAULT 'v1',
    context_vec     BLOB,
    tools_json      TEXT NOT NULL DEFAULT '[]',
    tool_ok         INTEGER,
    latency_ms      REAL,
    private_flag    INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_inter_user_ts ON interactions(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS rewards (
    reward_id       TEXT PRIMARY KEY,
    interaction_id  TEXT NOT NULL,
    user_id         TEXT NOT NULL DEFAULT 'default',
    signal_type     TEXT NOT NULL, -- 'explicit' | 'implicit'
    event_name      TEXT NOT NULL,
    raw_value       REAL NOT NULL,
    normalized      REAL NOT NULL,
    strategy        TEXT NOT NULL,
    intent          TEXT NOT NULL,
    source_key      TEXT NOT NULL UNIQUE, -- prevents duplicate reward updates
    reversed        INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rewards_inter ON rewards(interaction_id);

CREATE TABLE IF NOT EXISTS user_profiles (
    user_id       TEXT PRIMARY KEY,
    profile_json  TEXT NOT NULL DEFAULT '{}',
    updated_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS policy_versions (
    version_id    TEXT PRIMARY KEY,
    algorithm     TEXT NOT NULL,
    state_json    TEXT NOT NULL,
    metrics_json  TEXT NOT NULL DEFAULT '{}',
    is_active     INTEGER NOT NULL DEFAULT 0,
    note          TEXT NOT NULL DEFAULT '',
    created_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS prompt_templates (
    template_id   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    template_text TEXT NOT NULL,
    metrics_json  TEXT NOT NULL DEFAULT '{}',
    is_active     INTEGER NOT NULL DEFAULT 0,
    created_at    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS autonomy_audit (
    audit_id       TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL DEFAULT 'default',
    action_name    TEXT NOT NULL,
    risk_level     TEXT NOT NULL, -- 'low' | 'medium' | 'high'
    autonomy_level INTEGER NOT NULL,
    decision       TEXT NOT NULL, -- 'allow' | 'require_confirmation' | 'deny'
    reason         TEXT NOT NULL,
    created_at     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS action_stats (
    action_name    TEXT NOT NULL,
    intent         TEXT NOT NULL,
    attempts       INTEGER NOT NULL DEFAULT 0,
    successes      INTEGER NOT NULL DEFAULT 0,
    failures       INTEGER NOT NULL DEFAULT 0,
    avg_latency_ms REAL NOT NULL DEFAULT 0.0,
    updated_at     REAL NOT NULL,
    PRIMARY KEY (action_name, intent)
);
"""


class IntelligenceDB:
    """Thread-safe wrapper around SQLite for all persistent learning data."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.path = Path(db_path) if db_path is not None else _default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=15000;")
            self._conn.execute("PRAGMA wal_autocheckpoint=200;")
            self._run_migrations()
            self._conn.commit()

    def _run_migrations(self) -> None:
        row = self._conn.execute("PRAGMA user_version;").fetchone()
        ver = int(row[0]) if row else 0
        if ver < 2:
            self._conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_memories_lookup
                    ON memories(user_id, project_id, category, memory_key);
                CREATE INDEX IF NOT EXISTS idx_memories_active
                    ON memories(user_id, superseded_by, expires_at);
                CREATE INDEX IF NOT EXISTS idx_rewards_stats
                    ON rewards(user_id, reversed, created_at);
                CREATE INDEX IF NOT EXISTS idx_corr_active
                    ON corrections(user_id, status, scope);
                CREATE INDEX IF NOT EXISTS idx_policy_active
                    ON policy_versions(is_active, created_at);
                CREATE INDEX IF NOT EXISTS idx_autonomy_ts
                    ON autonomy_audit(created_at);
                """
            )
            self._conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION};")

    def run_in_lock(self, fn):
        """Execute a callable receiving the sqlite3.Connection under the DB lock."""
        with self._lock:
            try:
                res = fn(self._conn)
                self._conn.commit()
                return res
            except Exception:
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                raise

    def execute(self, sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
        with self._lock:
            try:
                cur = self._conn.execute(sql, params)
                self._conn.commit()
                return cur
            except Exception:
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                raise

    def executemany(self, sql: str, seq: list[tuple]) -> None:
        with self._lock:
            try:
                self._conn.executemany(sql, seq)
                self._conn.commit()
            except Exception:
                try:
                    self._conn.rollback()
                except Exception:
                    pass
                raise

    def query_all(self, sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def query_one(self, sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row is not None else None

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.query_one("SELECT value FROM settings WHERE key = ?", (key,))
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except Exception:
            return row["value"]

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, json.dumps(value, ensure_ascii=False), time.time()),
        )

    def clear_table(self, table: str, user_id: str | None = None) -> None:
        allowed = {
            "memories", "memory_vectors", "episodes", "corrections",
            "interactions", "rewards", "policy_versions", "autonomy_audit",
            "action_stats",
        }
        if table not in allowed:
            raise ValueError(f"Unsupported table: {table}")
        if table == "memories":
            if user_id:
                self.execute("DELETE FROM memory_vectors WHERE user_id = ?", (user_id,))
            else:
                self.execute("DELETE FROM memory_vectors")
        if user_id and table not in ("policy_versions", "action_stats"):
            self.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        else:
            self.execute(f"DELETE FROM {table}")

    def checkpoint(self) -> None:
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.execute("PRAGMA optimize;")
            except Exception:
                pass
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except Exception:
                pass
            try:
                self._conn.close()
            except Exception:
                pass
