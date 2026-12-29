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
        # 1M total tokens with gpt-5/gpt-6/codex official pricing (1.25, 0.125, 10.00)
        # 375k * 1.25 + 375k * 0.125 + 250k * 10.00 = 0.46875 + 0.046875 + 2.5 = 3.015625
        usd = battle_record.estimate_token_cost_usd("gpt-5-codex", total_tokens=1_000_000)
        self.assertAlmostEqual(usd, 3.015625, places=5)
        # Cached-heavy Codex session: 100M cached + 1M uncached input + 100k output
        # = 1 * 1.25 + 100 * 0.125 + 0.1 * 10.00 = 1.25 + 12.50 + 1.00 = $14.75
        usd_cached = battle_record.estimate_token_cost_usd(
            "gpt-6.2-sol",
            agent_id="codex",
            input_tokens=101_000_000,
            cached_tokens=100_000_000,
            output_tokens=100_000,
        )
        self.assertAlmostEqual(usd_cached, 14.75, places=4)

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

    def test_cross_day_cumulative_session_only_counts_delta(self) -> None:
        """A long cumulative session spanning multiple days must never double-count prior tokens/USD."""
        with tempfile.TemporaryDirectory() as td:
            store = battle_record.BattleRecordStore(db_path=Path(td) / "voport.db")
            now = datetime.now()
            day1 = (now - timedelta(days=2)).timestamp()
            day2 = (now - timedelta(days=1)).timestamp()
            day3 = now.timestamp()

            # Day 1: session starts at 10M cached + 1M uncached + 100k output ($3.50)
            store.sync_from_sessions(
                [
                    {
                        "id": "codex-long-thread-1",
                        "agent": "codex",
                        "model": "gpt-6.2-sol",
                        "updated_at_epoch": day1,
                        "turn_count": 5,
                        "token_usage": {
                            "input": 11_000_000,
                            "cached": 10_000_000,
                            "output": 100_000,
                            "total": 1_100_000,
                        },
                    }
                ],
                host_name="Studio-Mac",
                account_fingerprints={"codex": "u***@example.com"},
            )
            # Day 2: SAME session grows cumulatively to 20M cached + 2M uncached + 200k output ($7.00 total)
            store.sync_from_sessions(
                [
                    {
                        "id": "codex-long-thread-1",
                        "agent": "codex",
                        "model": "gpt-6.2-sol",
                        "updated_at_epoch": day2,
                        "turn_count": 10,
                        "token_usage": {
                            "input": 22_000_000,
                            "cached": 20_000_000,
                            "output": 200_000,
                            "total": 2_200_000,
                        },
                    }
                ],
                host_name="Studio-Mac",
                account_fingerprints={"codex": "u***@example.com"},
            )
            # Day 3: SAME session untouched on Day 3 -> delta is 0, no new cost added
            store.sync_from_sessions(
                [
                    {
                        "id": "codex-long-thread-1",
                        "agent": "codex",
                        "model": "gpt-6.2-sol",
                        "updated_at_epoch": day3,
                        "turn_count": 10,
                        "token_usage": {
                            "input": 22_000_000,
                            "cached": 20_000_000,
                            "output": 200_000,
                            "total": 2_200_000,
                        },
                    }
                ],
                host_name="Studio-Mac",
                account_fingerprints={"codex": "u***@example.com"},
            )

            rec = store.build_battle_record(days=30, host_name="Studio-Mac")
            acct = next(a for a in rec["accounts"] if a["account_key"] == "codex:u***@example.com")
            # Total across all 3 days MUST equal the session's true cumulative total ($7.00, 2.2M, 10 turns),
            # NOT $3.50 + $7.00 + $7.00 = $17.50!
            self.assertEqual(acct["turns_30d"], 10)
            self.assertEqual(acct["tokens_30d"], 2_200_000)
            self.assertAlmostEqual(acct["value_30d"], 7.0, places=2)

    def test_legacy_schema_v1_auto_migrates_preserving_balances(self) -> None:
        """Upgrading from a legacy v1 DB clears inflated daily_usage_stats while preserving daily_balance_snapshots."""
        import sqlite3

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "voport.db"
            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE daily_usage_stats (
                    date_str TEXT NOT NULL, account_key TEXT NOT NULL, agent_id TEXT NOT NULL,
                    account_label TEXT NOT NULL DEFAULT '', model_hint TEXT NOT NULL DEFAULT '',
                    turns INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER NOT NULL DEFAULT 0,
                    cached_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0, est_value_cny REAL NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL DEFAULT 0, PRIMARY KEY (date_str, account_key)
                );
                CREATE TABLE daily_balance_snapshots (
                    date_str TEXT NOT NULL, account_key TEXT NOT NULL, agent_id TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '', currency TEXT NOT NULL DEFAULT '',
                    currency_symbol TEXT NOT NULL DEFAULT '', balance REAL NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL DEFAULT 0, PRIMARY KEY (date_str, account_key)
                );
                INSERT INTO daily_usage_stats VALUES
                    ('2026-12-28', 'codex:u***@x.com', 'codex', 'u***@x.com', 'gpt-6.2-sol',
                     1, 33000000000, 32000000000, 70000000, 400000000, 163000.0, 1.0);
                INSERT INTO daily_balance_snapshots VALUES
                    ('2026-12-28', 'dsh@Mac', 'dsh', 'DeepSeek', 'CNY', '¥', 88.5, 1.0);
                """
            )
            conn.commit()
            conn.close()

            store = battle_record.BattleRecordStore(db_path=db_path)
            rec = store.build_battle_record(days=30, host_name="Mac")
            # Active table clears inflated legacy row; balance snapshot is preserved
            self.assertFalse(any(a["agent_id"] == "codex" for a in rec["accounts"]))
            dsh = next(a for a in rec["accounts"] if a["account_key"] == "dsh@Mac")
            self.assertEqual(dsh["balance"], 88.5)
            # Legacy 180-day usage rows are archived (never permanently destroyed)
            check_conn = sqlite3.connect(str(db_path))
            try:
                archived = check_conn.execute("SELECT COUNT(*) FROM daily_usage_stats_v1_backup").fetchone()[0]
            finally:
                check_conn.close()
            self.assertEqual(archived, 1)


if __name__ == "__main__":
    unittest.main()
