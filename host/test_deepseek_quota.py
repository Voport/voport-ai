import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import deepseek_quota as dq


class TestDeepSeekQuota(unittest.TestCase):
    def test_parse_balance_payload_prefers_cny(self):
        payload = {
            "is_available": True,
            "balance_infos": [
                {"currency": "USD", "total_balance": "5.00", "granted_balance": "1.00", "topped_up_balance": "4.00"},
                {"currency": "CNY", "total_balance": "48.06", "granted_balance": "0.00", "topped_up_balance": "48.06"},
            ],
        }
        out = dq.parse_deepseek_balance_payload(payload, source="DeepSeek API")
        self.assertTrue(out["ok"])
        self.assertEqual(out["credits"], 48.06)
        self.assertEqual(out["currency"], "CNY")
        self.assertEqual(out["currency_symbol"], "¥")
        self.assertEqual(out["topped_up_balance"], 48.06)
        self.assertEqual(out["remaining_pct"], 100.0)

    def test_discover_key_from_cc_switch_db(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            cc_dir = home / ".cc-switch"
            cc_dir.mkdir(parents=True)
            db = cc_dir / "cc-switch.db"
            conn = sqlite3.connect(str(db))
            conn.execute(
                "CREATE TABLE providers (id TEXT, name TEXT, settings_config TEXT, is_current INTEGER, created_at INTEGER)"
            )
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?)",
                (
                    "p1",
                    "DeepSeek",
                    json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic", "ANTHROPIC_AUTH_TOKEN": "sk-test1234567890abcdef"}}),
                    1,
                    100,
                ),
            )
            conn.commit()
            conn.close()

            key, src = dq.discover_deepseek_api_key(home=home)
            self.assertEqual(key, "sk-test1234567890abcdef")
            self.assertIn("CC Switch", src)


if __name__ == "__main__":
    unittest.main()
