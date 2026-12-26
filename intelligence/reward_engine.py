"""
Reinforcement learning reward processing with explicit signals, conservative
implicit feedback detection, deduplication, normalization, feedback reversal,
and reward-integrity safeguards.
"""

from __future__ import annotations

import re
import time
import uuid
from typing import Any

from intelligence.privacy import PrivacyManager
from storage.database import IntelligenceDB


DEFAULT_EXPLICIT_REWARDS: dict[str, float] = {
    "excellent":              10.0,
    "explicit_approve":        8.0,
    "task_verified":           7.0,
    "accepted_solution":       6.0,
    "confirmed_correction":    5.0,
    "repeat_similar_style":    5.0,
    "thumbs_up":               4.0,
    "useful_memory":           3.0,
    # Negative rewards
    "minor_formatting":       -2.0,
    "unnecessary_repetition": -3.0,
    "regenerate":             -4.0,
    "incorrect_tool":         -5.0,
    "incorrect_intent":       -6.0,
    "incorrect_fact":         -7.0,
    "explicit_reject":        -8.0,
    "thumbs_down":            -8.0,
    "false_completion":       -9.0,
    "repeated_mistake":       -9.0,
    "serious_wrong_action":  -10.0,
}

# Implicit signals are strictly weaker evidence than explicit ratings.
DEFAULT_IMPLICIT_REWARDS: dict[str, float] = {
    "workflow_reused":         1.5,
    "style_corrected_again":  -1.5,
    "repeated_clarification": -1.0,
    "consecutive_regenerate": -1.5,
    "accepted_alt_approach":  -0.5,
}

_POSITIVE_CHAT_RE = re.compile(
    r"(?i)\b(perfect|excellent|awesome|great\s+job|exactly\s+what\s+i\s+wanted|"
    r"good\s+job|bahut\s+badhiya|shabash|like\s+this\s+next\s+time)\b"
)
_NEGATIVE_CHAT_RE = re.compile(
    r"(?i)\b(wrong|terrible|bad\s+answer|reject|not\s+good|regenerate|try\s+again|"
    r"you\s+lied|not\s+completed|still\s+broken)\b"
)


class RewardEngine:
    """Computes normalized, deduplicated, auditable reward updates."""

    def __init__(self, db: IntelligenceDB, privacy: PrivacyManager,
                 explicit_table: dict[str, float] | None = None,
                 implicit_table: dict[str, float] | None = None) -> None:
        self.db = db
        self.privacy = privacy
        self.explicit_rewards = dict(DEFAULT_EXPLICIT_REWARDS)
        if explicit_table:
            self.explicit_rewards.update(explicit_table)
        self.implicit_rewards = dict(DEFAULT_IMPLICIT_REWARDS)
        if implicit_table:
            self.implicit_rewards.update(implicit_table)

    @staticmethod
    def normalize_reward(raw: float, clip: float = 10.0) -> float:
        """Clamp outliers and map raw reward [-10, +10] → [-1.0, +1.0]."""
        r = max(-clip, min(clip, float(raw)))
        return r / clip

    def record_reward(
        self,
        interaction_id: str,
        event_name: str,
        strategy: str,
        intent: str,
        signal_type: str = "explicit",
        user_id: str = "default",
        custom_value: float | None = None,
        source_key: str = "",
    ) -> dict[str, Any]:
        """Store a reward exactly once per `(interaction_id, event_name, source_key)`."""
        if not self.privacy.can_learn():
            return {"recorded": False, "reason": "learning_disabled_or_private"}

        table = self.explicit_rewards if signal_type == "explicit" else self.implicit_rewards
        raw = float(custom_value) if custom_value is not None else float(table.get(event_name, 0.0))
        norm = self.normalize_reward(raw)
        dedup_key = source_key or f"{interaction_id}:{signal_type}:{event_name}"

        # Prevent duplicate reward updates
        existing = self.db.query_one(
            "SELECT reward_id FROM rewards WHERE source_key = ?", (dedup_key,)
        )
        if existing is not None:
            return {"recorded": False, "reason": "duplicate_reward", "reward_id": existing["reward_id"]}

        rid = uuid.uuid4().hex[:14]
        self.db.execute(
            "INSERT INTO rewards(reward_id, interaction_id, user_id, signal_type, "
            "event_name, raw_value, normalized, strategy, intent, source_key, reversed, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
            (rid, interaction_id, user_id, signal_type, event_name, raw, norm,
             strategy, intent, dedup_key, time.time()),
        )
        return {
            "recorded": True,
            "reward_id": rid,
            "event_name": event_name,
            "raw_value": raw,
            "normalized": norm,
            "strategy": strategy,
            "intent": intent,
            "signal_type": signal_type,
        }

    def reverse_reward(self, reward_id: str) -> dict[str, Any] | None:
        """Undo/reverse a previously recorded reward (returns negative delta)."""
        row = self.db.query_one(
            "SELECT * FROM rewards WHERE reward_id = ? AND reversed = 0", (reward_id,)
        )
        if row is None:
            return None
        self.db.execute("UPDATE rewards SET reversed = 1 WHERE reward_id = ?", (reward_id,))
        return {
            "reversed": True,
            "reward_id": reward_id,
            "strategy": row["strategy"],
            "intent": row["intent"],
            "undo_normalized": -float(row["normalized"]),
        }

    def detect_chat_feedback(self, text: str) -> str | None:
        """Conservatively detect explicit praise/rejection in natural user text.
        Never interprets questions, topic changes, silence, or task prompts as feedback."""
        t = (text or "").strip()
        if not t or t.endswith("?"):
            return None
        words = t.split()
        # Allow short 1-word explicit ratings ("perfect", "wrong", "awesome") while
        # rejecting long task/content prompts that merely contain words like "reject" or "perfect".
        low = t.casefold()
        if len(words) > 10:
            return None
        if re.search(r"^(?:draft|write|send|search|find|open|explain|create|build|make|what|why|how|which)\b", low):
            return None
        # Check negative FIRST so "not excellent, that was wrong" is never praised.
        if _NEGATIVE_CHAT_RE.search(t):
            if "lied" in low or "not completed" in low:
                return "false_completion"
            if "regenerate" in low or "try again" in low:
                return "regenerate"
            return "explicit_reject"
        if _POSITIVE_CHAT_RE.search(t):
            if "excellent" in low or "perfect" in low:
                return "excellent"
            if "next time" in low:
                return "repeat_similar_style"
            return "explicit_approve"
        return None

    def stats(self, user_id: str = "default") -> dict[str, Any]:
        row = self.db.query_one(
            "SELECT COUNT(*) AS count, COALESCE(AVG(raw_value), 0.0) AS avg_raw, "
            "COALESCE(SUM(CASE WHEN raw_value > 0 THEN 1 ELSE 0 END), 0) AS pos, "
            "COALESCE(SUM(CASE WHEN raw_value < 0 THEN 1 ELSE 0 END), 0) AS neg "
            "FROM rewards WHERE user_id = ? AND reversed = 0",
            (user_id,),
        )
        if not row:
            return {"count": 0, "avg_raw": 0.0, "positive": 0, "negative": 0}
        return {
            "count": int(row["count"]),
            "avg_raw": round(float(row["avg_raw"]), 2),
            "positive": int(row["pos"]),
            "negative": int(row["neg"]),
        }
