"""Regression tests for critical bugs & security fixes from the Alfred audit."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class AuditRegressionTests(unittest.TestCase):
    def test_desktop_lifecycle_refuses_corrupt_config_wipe(self) -> None:
        from core.desktop_lifecycle import save_launch_wake_config
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "api_keys.json"
            p.write_text("{corrupt json content", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                save_launch_wake_config(p, {"wake_enabled": True})
            self.assertEqual(p.read_text(encoding="utf-8"), "{corrupt json content")

    def test_confirm_nonce_rejects_stale_click(self) -> None:
        from core import confirm
        ran = []
        shown = []
        confirm.bind(lambda t, d: shown.append(t), lambda: None, lambda m: None)
        try:
            confirm.request("a", "Action A", "detail A", lambda: (ran.append("A") or "ok"))
            tok_a = confirm.current_token()
            confirm.request("b", "Action B", "detail B", lambda: (ran.append("B") or "ok"))
            tok_b = confirm.current_token()
            self.assertNotEqual(tok_a, tok_b)
            # Stale click from banner A must NOT run Action B!
            confirm.resolve(True, token=tok_a)
            self.assertEqual(ran, [])
            self.assertEqual(confirm.pending_title(), "Action B")
            # Valid cancel clears it
            confirm.resolve(False, token=tok_b)
            self.assertEqual(confirm.pending_title(), "")
        finally:
            confirm.bind(None, None, None)

    def test_gemini_as_json_array_of_objects(self) -> None:
        from core import gemini
        sample = 'Here you go:\n[{"a": 1}, {"b": 2}]'
        with mock.patch.object(gemini, "text", return_value=sample):
            out = gemini.as_json("prompt")
        self.assertEqual(out, [{"a": 1}, {"b": 2}])

    def test_send_message_signal_not_routed_to_instagram(self) -> None:
        from actions import send_message as sm
        self.assertIs(sm._resolve_platform("signal"), sm._send_signal)
        self.assertIs(sm._resolve_platform("instagram"), sm._send_instagram)
        self.assertIs(sm._resolve_platform("ig"), sm._send_instagram)

    def test_desktop_exec_disabled_and_wallpaper_ssrf_blocked(self) -> None:
        from actions import desktop
        res = desktop.desktop_control({"action": "task", "task": "print(123)"})
        self.assertIn("disabled", res.lower())
        res2 = desktop.set_wallpaper_from_url("file:///C:/Windows/System32/drivers/etc/hosts")
        self.assertIn("http", res2.lower())

    def test_file_controller_blocks_rename_traversal_and_config_dir(self) -> None:
        from actions import file_controller as fc
        cfg_file = ROOT / "config" / "api_keys.json"
        self.assertFalse(fc._is_safe_path(cfg_file))
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "a.txt"
            f.write_text("hi", encoding="utf-8")
            with mock.patch.object(fc, "_SAFE_ROOTS", [Path(td)]):
                out = fc.rename_file(td, "a.txt", "../../../../outside_evil.txt")
            self.assertIn("denied", out.lower())
            self.assertTrue(f.exists())

    def test_youtube_url_validation(self) -> None:
        from actions import youtube_video as yt
        self.assertTrue(yt._is_valid_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertTrue(yt._is_valid_youtube_url("https://youtu.be/dQw4w9WgXcQ"))
        self.assertFalse(yt._is_valid_youtube_url("https://evil.com/?youtube.com"))

    def test_env_diagnostics_accepts_ide_exe_without_crash(self) -> None:
        from windows_skills.env_diagnostics import diagnose_tool
        row = diagnose_tool("python", ide_exe=sys.executable)
        self.assertEqual(row.tool, "python")

    def test_orchestrator_brightness_not_volume_and_resets_cancel(self) -> None:
        from windows_skills.orchestrator import WindowsSkillsManager
        from intelligence.engine import AdaptiveIntelligence
        with tempfile.TemporaryDirectory() as td:
            intel = AdaptiveIntelligence(db_path=Path(td) / "t.db", migrate_legacy=False)
            try:
                ws = WindowsSkillsManager(intel=intel)
                ws.cancel_active()
                self.assertTrue(ws.cancel_token.cancelled)
                ws.handle_command("check my mic", source="user_text")
                self.assertFalse(ws.cancel_token.cancelled)
                # Brightness command must NOT call set_volume_reversible
                with mock.patch.object(ws.settings, "set_volume_reversible") as mv:
                    ws.handle_command("set my screen brightness to 50%", source="user_text")
                    mv.assert_not_called()
            finally:
                intel.close()

    def test_decision_engine_negation_and_verify_tool_result(self) -> None:
        from intelligence.decision_engine import detect_explicit_style_override, ActionSelector
        self.assertEqual(
            detect_explicit_style_override("don't make it detailed, keep it short"),
            "concise",
        )
        # Valid web/doc text mentioning 'exception' or 'not found' is NOT a tool failure
        long_doc = "In Python, KeyError is an exception raised when a key is not found in a dictionary. " * 3
        self.assertTrue(ActionSelector.verify_tool_result("web_search", long_doc)["ok"])
        self.assertFalse(ActionSelector.verify_tool_result("web_search", "Error: network down")["ok"])
        self.assertFalse(ActionSelector.verify_tool_result("web_search", "")["ok"])

    def test_reward_engine_avoids_false_positives_and_allows_single_word(self) -> None:
        from intelligence.reward_engine import RewardEngine
        from storage.database import IntelligenceDB
        from intelligence.privacy import PrivacyManager
        with tempfile.TemporaryDirectory() as td:
            db = IntelligenceDB(Path(td) / "r.db")
            try:
                re_eng = RewardEngine(db, PrivacyManager(db))
                self.assertIsNone(re_eng.detect_chat_feedback("what went wrong with my code?"))
                self.assertIsNone(re_eng.detect_chat_feedback("draft an email to reject this offer"))
                self.assertEqual(re_eng.detect_chat_feedback("you're not excellent, that was wrong"), "explicit_reject")
                self.assertEqual(re_eng.detect_chat_feedback("Perfect!"), "excellent")
            finally:
                db.close()

    def test_privacy_extended_secret_detection(self) -> None:
        from intelligence.privacy import PrivacyManager
        pm = PrivacyManager()
        self.assertIsNotNone(pm.detect_secret("github_pat_11ABCDEFG_0123456789abcdef"))
        self.assertIsNotNone(pm.detect_secret("postgres://admin:supersecret@db.local:5432/app"))
        self.assertIsNotNone(pm.detect_secret("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"))

    def test_memory_irrelevant_recall_filtered_and_half_life(self) -> None:
        import math, time
        from intelligence.memory_system import MemoryRanker, MemorySystem
        from intelligence.privacy import PrivacyManager
        from storage.database import IntelligenceDB
        ranker = MemoryRanker()
        now = time.time()
        # At 30 days with semantic=0, imp=0, conf=0, usage=0 -> recency must be ~0.5
        s30 = ranker.score(0.0, 0.0, now - 30 * 86400, 0.0, 0, now=now)
        self.assertAlmostEqual(s30 / ranker.weights["recency"], 0.5, places=3)

        with tempfile.TemporaryDirectory() as td:
            db = IntelligenceDB(Path(td) / "m.db")
            try:
                ms = MemorySystem(db, PrivacyManager(db))
                ms.save_memory("notes", "pizza_pref", "User loves pepperoni pizza on Fridays", importance=0.9, confidence=0.95)
                # Completely unrelated query should NOT return pizza_pref
                hits = ms.retrieve("quantum chromodynamics gluon lattice spacing")
                self.assertEqual(hits, [])
                # Relevant query MUST return it
                hits2 = ms.retrieve("What pizza does the user love?")
                self.assertTrue(len(hits2) >= 1)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
