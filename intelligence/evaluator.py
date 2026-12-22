"""
Background self-evaluation engine computing 100% REAL statistics directly from
SQLite interaction, episode, correction, reward, and policy tables.
Zero fabricated metrics.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from storage.database import IntelligenceDB


class EvaluationEngine:
    """Computes live intelligence metrics and improvement recommendations."""

    def __init__(self, db: IntelligenceDB) -> None:
        self.db = db
        self._timer: threading.Timer | None = None
        self._last_report: dict[str, Any] = {}
        self._running = False

    def compute_report(self, user_id: str = "default") -> dict[str, Any]:
        inter = self.db.query_one(
            "SELECT COUNT(*) AS n, COALESCE(AVG(latency_ms), 0.0) AS avg_ms "
            "FROM interactions WHERE user_id = ?",
            (user_id,),
        ) or {"n": 0, "avg_ms": 0.0}

        eps = self.db.query_one(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN status IN ('succeeded', 'accepted') THEN 1 ELSE 0 END), 0) AS ok, "
            "COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed "
            "FROM episodes WHERE user_id = ?",
            (user_id,),
        ) or {"total": 0, "ok": 0, "failed": 0}

        corr = self.db.query_one(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN recurrence_count > 1 THEN recurrence_count - 1 ELSE 0 END), 0) AS repeated, "
            "COALESCE(SUM(CASE WHEN status = 'resolved' THEN 1 ELSE 0 END), 0) AS resolved "
            "FROM corrections WHERE user_id = ?",
            (user_id,),
        ) or {"total": 0, "repeated": 0, "resolved": 0}

        rew = self.db.query_one(
            "SELECT COUNT(*) AS n, COALESCE(AVG(raw_value), 0.0) AS avg_raw, "
            "COALESCE(SUM(CASE WHEN raw_value > 0 THEN 1 ELSE 0 END), 0) AS pos "
            "FROM rewards WHERE user_id = ? AND reversed = 0",
            (user_id,),
        ) or {"n": 0, "avg_raw": 0.0, "pos": 0}

        mems = self.db.query_one(
            "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN usage_count > 0 THEN 1 ELSE 0 END), 0) AS used "
            "FROM memories WHERE user_id = ? AND superseded_by IS NULL",
            (user_id,),
        ) or {"n": 0, "used": 0}

        pol = self.db.query_one(
            "SELECT version_id, created_at FROM policy_versions WHERE is_active = 1 LIMIT 1"
        ) or {"version_id": "v1", "created_at": 0.0}

        total_eps = int(eps["total"])
        ok_eps = int(eps["ok"])
        total_corr = int(corr["total"])
        rep_corr = int(corr["repeated"])
        total_rew = int(rew["n"])

        task_success_rate = (ok_eps / total_eps * 100.0) if total_eps > 0 else None
        repeated_error_rate = (rep_corr / (total_corr + rep_corr) * 100.0) if (total_corr + rep_corr) > 0 else None
        mem_usefulness = (int(mems["used"]) / int(mems["n"]) * 100.0) if int(mems["n"]) > 0 else None

        recs: list[str] = []
        if rep_corr >= 2:
            recs.append(f"Repeated corrections detected ({rep_corr}); review active correction rules.")
        if total_eps >= 3 and (ok_eps / total_eps) < 0.7:
            recs.append("Task success rate is below 70%; inspect recent failed episodes.")
        if total_rew >= 4 and float(rew["avg_raw"]) < 0:
            recs.append("Recent feedback score is negative; consider rolling back to a prior policy version.")
        if not recs:
            recs.append("Operating cleanly. Continue providing feedback to sharpen policy selection.")

        report = {
            "total_interactions": int(inter["n"]),
            "avg_latency_ms": round(float(inter["avg_ms"]), 1),
            "episodes_total": total_eps,
            "episodes_succeeded": ok_eps,
            "episodes_failed": int(eps["failed"]),
            "task_success_rate": round(task_success_rate, 1) if task_success_rate is not None else None,
            "total_memories": int(mems["n"]),
            "memory_usefulness_pct": round(mem_usefulness, 1) if mem_usefulness is not None else None,
            "corrections_total": total_corr,
            "corrections_repeated": rep_corr,
            "repeated_error_rate": round(repeated_error_rate, 1) if repeated_error_rate is not None else None,
            "feedback_count": total_rew,
            "feedback_score": round(float(rew["avg_raw"]), 2) if total_rew > 0 else None,
            "feedback_positive": int(rew["pos"]),
            "policy_version": pol["version_id"],
            "last_update_ts": float(pol["created_at"] or 0.0),
            "recommendations": recs,
            "evaluated_at": time.time(),
        }
        self._last_report = report
        return report

    def start_background(self, interval_sec: float = 300.0) -> None:
        if self._running:
            return
        self._running = True

        def _tick():
            if not self._running:
                return
            try:
                self.compute_report()
            except Exception:
                pass
            if self._running:
                self._timer = threading.Timer(interval_sec, _tick)
                self._timer.daemon = True
                self._timer.start()

        self._timer = threading.Timer(interval_sec, _tick)
        self._timer.daemon = True
        self._timer.start()

    def stop(self) -> None:
        self._running = False
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
