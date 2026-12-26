#!/usr/bin/env python3
"""Unit tests for VoPort AI Battle Record (战绩可查) analytics & balance runway engine."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import battle_record  # noqa: E402


class TestBattleRecordPricing(unittest.TestCase):
    def test_claude_opus_and_cached_deduction(self) -> None:
        # 1M total input where 600k is cached => 400k uncached ($15/M) + 600k cached ($1.5/M) + 200k out ($75/M)
        # = $6.0 + $0.9 + $15.0 = $21.9
        usd = battle_record.estimate_token_cost_usd(
            "claude-opus-4-6",
            input_tokens=1_000_000,
            cached_tokens=600_000,
            output_tokens=200_000,
        )
        self.assertAlmostEqual(usd, 21.9, places=4)

    def test_codex_total_tokens_fallback(self) -> None:
        # 1M total tokens with gpt-5/codex pricing (2.50, 0.625, 10.00)
        # 375k * 2.50 + 375k * 0.625 + 250k * 10.00 = 0.9375 + 0.234375 + 2.5 = 3.671875
        usd = battle_record.estimate_token_cost_usd("gpt-5-codex", total_tokens=1_000_000)
        self.assertAlmostEqual(usd, 3.671875, places=5)

    def test_mask_email(self) -> None:
        self.assertEqual(battle_record.mask_email("Alice.Work@Example.com"), "a***@example.com")
        self.assertEqual(battle_record.mask_email("not-an-email"), "")


class TestBalanceRunway(unittest.TestCase):
    def test_sampling_when_fewer_than_two_days(self) -> None:
        rw = battle_record.compute_balance_runway([("2026-12-26", 120.0)])
        self.assertEqual(rw["status"], "sampling")
        self.assertIsNone(rw["runway_days"])
        self.assertEqual(rw["balance"], 120.0)

    def test_topup_days_excluded_and_normal_runway(self) -> None:
        # Day 1: 100 -> Day 2: 90 (burn 10) -> Day 3: 190 (top-up +100, drop=0) -> Day 4: 180 (burn 10) -> Day 5: 170 (burn 10)
        series = [
            ("2026-12-20", 100.0),
            ("2026-12-21", 90.0),
            ("2026-12-22", 190.0),
            ("2026-12-23", 180.0),
            ("2026-12-24", 170.0),
        ]
        rw = battle_record.compute_balance_runway(series)
        self.assertEqual(rw["status"], "ok")
        self.assertAlmostEqual(rw["daily_burn"], 7.5, places=3)  # (10 + 0 + 10 + 10) / 4
        self.assertEqual(rw["runway_days"], 22)  # floor(170 / 7.5)
        self.assertEqual(rw["spend_7d"], 30.0)

    def test_warn_status_when_low_runway(self) -> None:
        series = [
            ("2026-12-22", 60.0),
            ("2026-12-23", 45.0),
            ("2026-12-24", 30.0),
        ]
        rw = battle_record.compute_balance_runway(series)
        self.assertEqual(rw["status"], "warn")
        self.assertEqual(rw["runway_days"], 2)

    def test_over_90_and_idle(self) -> None:
        rw_over = battle_record.compute_balance_runway([
            ("2026-12-23", 5000.0),
            ("2026-12-24", 4990.0),
        ])
        self.assertEqual(rw_over["status"], "over_90")
        self.assertGreater(rw_over["runway_days"], 90)

        rw_idle = battle_record.compute_balance_runway([
            ("2026-12-23", 50.0),
            ("2026-12-24", 50.0),
        ])
        self.assertEqual(rw_idle["status"], "idle")
        self.assertIsNone(rw_idle["runway_days"])


class TestBattleRecordStore(unittest.TestCase):
    def test_sync_and_build_battle_record(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = battle_record.BattleRecordStore(db_path=Path(td) / "voport.db")
            now = datetime.now()
            ep_today = now.timestamp()
            ep_yest = (now - timedelta(days=1)).timestamp()

            sessions = [
                {
                    "agent": "codex",
                    "model": "gpt-5-codex",
                    "updated_at_epoch": ep_today,
                    "turn_count": 12,
                    "token_usage": {"input": 400_000, "cached": 200_000, "output": 100_000, "total": 500_000},
                },
                {
                    "agent": "antigravity",
                    "model": "gemini-3-pro",
                    "updated_at_epoch": ep_yest,
                    "turn_count": 8,
                    "token_usage": {"total": 300_000},
                },
            ]
            n = store.sync_from_sessions(
                sessions,
                host_name="Studio-Mac",
                account_fingerprints={"codex": "a***@work.com"},
            )
            self.assertEqual(n, 2)
            # Idempotent re-sync should not double-count
            store.sync_from_sessions(
                sessions,
                host_name="Studio-Mac",
                account_fingerprints={"codex": "a***@work.com"},
            )
            store.record_balance_snapshots(
                {
                    "dsh": {"ok": True, "credits": 42.5, "currency": "CNY", "currency_symbol": "¥"},
                    "workbuddy": {"ok": True, "credits": 400.0, "currency": "CREDITS", "currency_symbol": ""},
                },
                host_name="Studio-Mac",
            )

            rec = store.build_battle_record(days=30, host_name="Studio-Mac")
            self.assertTrue(rec["ok"])
            self.assertEqual(len(rec["daily"]), 30)
            acct_keys = {a["account_key"] for a in rec["accounts"]}
            self.assertIn("codex:a***@work.com", acct_keys)
            self.assertIn("antigravity@Studio-Mac", acct_keys)
            self.assertIn("dsh@Studio-Mac", acct_keys)
            self.assertIn("workbuddy@Studio-Mac", acct_keys)

            codex_acct = next(a for a in rec["accounts"] if a["account_key"] == "codex:a***@work.com")
            self.assertEqual(codex_acct["tokens_30d"], 500_000)
            self.assertEqual(codex_acct["turns_30d"], 12)
            self.assertGreater(codex_acct["value_30d"], 0.0)

            dsh_acct = next(a for a in rec["accounts"] if a["account_key"] == "dsh@Studio-Mac")
            self.assertEqual(dsh_acct["kind"], "api")
            self.assertEqual(dsh_acct["balance"], 42.5)
            self.assertEqual(dsh_acct["runway_status"], "sampling")


if __name__ == "__main__":
    unittest.main()
