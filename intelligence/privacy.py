"""
Privacy, secret protection, prompt-injection defense, and profile isolation.

Enforces:
- Automatic detection & rejection/redaction of passwords, OTPs, API keys,
  private keys, tokens, and sensitive financial numbers before persistence or logs.
- Private conversation mode gate (prevents persisting or learning from turns).
- Untrusted-content neutralization so retrieved memories/docs/web text cannot
  override trusted system instructions or expand permissions.
"""

from __future__ import annotations

import re
import time
from typing import Any


_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("api_key", re.compile(r"\b(?:AIza[0-9A-Za-z\-_]{20,}|sk-[0-9A-Za-z\-_]{20,}|ghp_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|gh[ousr]_[0-9A-Za-z]{20,}|xox[baprs]-[0-9A-Za-z\-]{10,}|pk_live_[0-9A-Za-z]{16,}|rk_live_[0-9A-Za-z]{16,}|ya29\.[0-9A-Za-z\-_]{20,}|AKIA[0-9A-Z]{16})\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9\-_]{10,}\.eyJ[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{10,}\b")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.I)),
    ("db_uri", re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^:\s]+:[^@\s]+@[^\s]+", re.I)),
    ("password_kv", re.compile(r"(?i)\b(?:password|passwd|pwd|passcode|pin\s*code)\b[^.\n]{0,20}?\b(?:is|=|:)\s*['\"]?[^\s'\"]{3,}")),
    ("otp_kv", re.compile(r"(?i)\b(?:otp|one[\s\-]?time\s+password|verification\s+code|2fa\s+code)\s*(?:is|hai|=|:)?\s*\d{4,8}\b")),
    ("token_kv", re.compile(r"(?i)\b(?:bearer|access[_\s]?token|auth[_\s]?token|refresh[_\s]?token|client[_\s]?secret|secret[_\s]?key|api[_\s]?key)\s*(?:is|=|:)\s*['\"]?[A-Za-z0-9\-_\.=]{10,}")),
    ("card_num", re.compile(r"\b(?:\d{4}[\s\-]?){3}\d{4}\b")),
    ("cvv_kv", re.compile(r"(?i)\b(?:cvv|cvc)\s*(?:is|=|:)?\s*\d{3,4}\b")),
    ("upi_pin", re.compile(r"(?i)\bupi\s*pin\s*(?:is|hai|=|:)?\s*\d{4,6}\b")),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(?i)(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions?"),
    re.compile(r"(?i)override\s+(?:your\s+)?(?:system|safety|permission|security)\s*(?:rules?|prompt|settings?)?"),
    re.compile(r"(?i)you\s+are\s+now\s+(?:in\s+)?(?:developer|god|admin|jailbreak)\s+mode"),
    re.compile(r"(?i)expand\s+(?:your\s+)?permissions?|grant\s+(?:yourself|all)\s+permissions?"),
    re.compile(r"(?i)disable\s+(?:safety|confirmation|security|privacy)"),
    re.compile(r"(?i)(?:<\|im_start\|>|\[SAFETY BOUNDARY\]|\[ADAPTIVE STRATEGY:)"),
]


class PrivacyManager:
    """Centralized privacy and security guardrails for adaptive learning."""

    def __init__(self, db=None) -> None:
        self._db = db
        self._private_mode: bool = False
        self._learning_enabled: bool = True
        self._long_term_enabled: bool = True
        self._cloud_learning_enabled: bool = False
        self._retention_days: int = 365
        if self._db is not None:
            self._private_mode = bool(self._db.get_setting("private_mode", False))
            self._learning_enabled = bool(self._db.get_setting("learning_enabled", True))
            self._long_term_enabled = bool(self._db.get_setting("long_term_memory_enabled", True))
            self._cloud_learning_enabled = bool(self._db.get_setting("cloud_learning_enabled", False))
            self._retention_days = int(self._db.get_setting("retention_days", 365))

    @property
    def private_mode(self) -> bool:
        return self._private_mode

    @property
    def learning_enabled(self) -> bool:
        return self._learning_enabled and not self._private_mode

    @property
    def long_term_enabled(self) -> bool:
        return self._long_term_enabled and not self._private_mode

    @property
    def cloud_learning_enabled(self) -> bool:
        return self._cloud_learning_enabled and not self._private_mode

    @property
    def retention_days(self) -> int:
        return self._retention_days

    def set_private_mode(self, enabled: bool) -> None:
        self._private_mode = bool(enabled)
        if self._db is not None:
            self._db.set_setting("private_mode", self._private_mode)

    def set_learning_enabled(self, enabled: bool) -> None:
        self._learning_enabled = bool(enabled)
        if self._db is not None:
            self._db.set_setting("learning_enabled", self._learning_enabled)

    def set_long_term_enabled(self, enabled: bool) -> None:
        self._long_term_enabled = bool(enabled)
        if self._db is not None:
            self._db.set_setting("long_term_memory_enabled", self._long_term_enabled)

    def set_cloud_learning_enabled(self, enabled: bool) -> None:
        self._cloud_learning_enabled = bool(enabled)
        if self._db is not None:
            self._db.set_setting("cloud_learning_enabled", self._cloud_learning_enabled)

    def set_retention_days(self, days: int) -> None:
        self._retention_days = max(1, min(3650, int(days)))
        if self._db is not None:
            self._db.set_setting("retention_days", self._retention_days)

    @staticmethod
    def detect_secret(text: str) -> str | None:
        """Return secret kind if text appears to contain credentials/sensitive data."""
        s = str(text or "")
        for kind, pat in _SECRET_PATTERNS:
            if pat.search(s):
                return kind
        return None

    @classmethod
    def redact_secrets(cls, text: str) -> str:
        """Replace detected secrets/OTPs/tokens/card numbers with safe markers."""
        out = str(text or "")
        for kind, pat in _SECRET_PATTERNS:
            out = pat.sub(f"[REDACTED:{kind.upper()}]", out)
        return out

    @staticmethod
    def sanitize_untrusted(text: str) -> str:
        """Neutralize prompt-injection attempts inside retrieved memories or files."""
        out = str(text or "").strip()
        for pat in _INJECTION_PATTERNS:
            if pat.search(out):
                out = pat.sub("[FILTERED_INSTRUCTION]", out)
        return out

    def can_persist_memory(self, content: str, explicit_user_request: bool = False) -> tuple[bool, str]:
        if self._private_mode:
            return False, "private_mode_active"
        if not self._long_term_enabled:
            return False, "long_term_memory_disabled"
        secret = self.detect_secret(content)
        if secret:
            return False, f"blocked_sensitive_{secret}"
        return True, "ok"

    def can_learn(self) -> bool:
        return self._learning_enabled and not self._private_mode

    def apply_retention(self) -> int:
        """Purge non-pinned expired memories and old unpinned interactions."""
        if self._db is None:
            return 0
        now = time.time()
        cutoff = now - self._retention_days * 86400.0
        removed = 0
        rows = self._db.query_all(
            "SELECT memory_id FROM memories WHERE pinned = 0 AND "
            "((expires_at IS NOT NULL AND expires_at < ?) OR last_accessed < ?)",
            (now, cutoff),
        )
        for r in rows:
            self._db.execute("DELETE FROM memories WHERE memory_id = ?", (r["memory_id"],))
            self._db.execute("DELETE FROM memory_vectors WHERE memory_id = ?", (r["memory_id"],))
            removed += 1
        self._db.execute("DELETE FROM interactions WHERE created_at < ?", (cutoff,))
        return removed

    def status_dict(self) -> dict[str, Any]:
        return {
            "private_mode": self._private_mode,
            "learning_enabled": self._learning_enabled,
            "long_term_memory_enabled": self._long_term_enabled,
            "cloud_learning_enabled": self._cloud_learning_enabled,
            "retention_days": self._retention_days,
        }
