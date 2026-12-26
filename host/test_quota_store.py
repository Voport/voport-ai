import tempfile
import unittest
from pathlib import Path
from unittest import mock

import quota_store as qs


class TestQuotaStore(unittest.TestCase):
    def test_sqlite_crud_and_secret_masking(self):
        with tempfile.TemporaryDirectory() as td:
            store = qs.QuotaStore(db_path=Path(td) / "voport.db")
            saved = store.upsert_provider({
                "name": "我的 DeepSeek",
                "template": "deepseek",
                "api_key": "sk-1234567890abcdef",
            })
            self.assertEqual(saved["name"], "我的 DeepSeek")
            self.assertEqual(saved["template"], "deepseek")
            self.assertEqual(saved["agent_id"], "dsh")
            self.assertNotIn("api_key", saved)
            self.assertEqual(saved["api_key_masked"], "sk-1…cdef")

            # Editing without re-entering api_key preserves stored secret
            updated = store.upsert_provider({
                "id": saved["id"],
                "name": "DeepSeek 主账号",
                "template": "deepseek",
                "api_key": "",
            })
            self.assertEqual(updated["name"], "DeepSeek 主账号")
            full = store.get_provider(saved["id"], include_secret=True)
            self.assertEqual(full["api_key"], "sk-1234567890abcdef")

            # Snapshot round-trip
            store.save_snapshot(saved["id"], {"ok": True, "credits": 48.06, "currency": "CNY"})
            snap = store.latest_snapshot(saved["id"])
            self.assertIsNotNone(snap)
            self.assertEqual(snap["credits"], 48.06)

            self.assertTrue(store.delete_provider(saved["id"]))
            self.assertEqual(store.list_providers(), [])

    def test_query_templates_openrouter_and_custom_json_path(self):
        with mock.patch.object(qs, "_http_get_json", return_value={"data": {"total_credits": 25.0, "total_usage": 6.5}}):
            res = qs.query_provider_balance({
                "id": "p_or",
                "name": "OpenRouter",
                "template": "openrouter",
                "api_key": "sk-or-v1-test",
            })
            self.assertTrue(res["ok"])
            self.assertEqual(res["credits"], 18.5)
            self.assertEqual(res["credits_total"], 25.0)
            self.assertEqual(res["currency_symbol"], "$")

        with mock.patch.object(qs, "_http_get_json", return_value={"data": {"wallet": {"remain": "99.5"}}}):
            res = qs.query_provider_balance({
                "id": "p_custom",
                "name": "自建 API 网关",
                "template": "custom",
                "base_url": "https://api.example.com/balance",
                "api_key": "tok-123",
                "extra": {"json_path": "data.wallet.remain", "currency": "CNY"},
            })
            self.assertTrue(res["ok"])
            self.assertEqual(res["credits"], 99.5)
            self.assertEqual(res["currency_symbol"], "¥")

    def test_upload_hash_dedup_and_stale_cleanup(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = qs.QuotaStore(db_path=root / "voport.db")
            img = root / "sample.jpg"
            img.write_bytes(b"fake-image-payload")
            sha = "a" * 64
            store.record_upload_hash(sha, str(img), "sample.jpg", 18, "image/jpeg")
            hit = store.lookup_upload_hash(sha)
            self.assertIsNotNone(hit)
            self.assertEqual(hit["path"], str(img))

            # If file was deleted from disk, lookup auto-prunes the stale DB entry
            img.unlink()
            self.assertIsNone(store.lookup_upload_hash(sha))

            # Explicit prune_upload_hashes removes both deleted and listed paths
            img2 = root / "sample2.jpg"
            img2.write_bytes(b"another-image")
            sha2 = "b" * 64
            store.record_upload_hash(sha2, str(img2), "sample2.jpg", 13, "image/jpeg")
            pruned = store.prune_upload_hashes([str(img2)])
            self.assertEqual(pruned, 1)
            self.assertIsNone(store.lookup_upload_hash(sha2))

    def test_upsert_provider_validates_sort_order_and_base_url(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = qs.QuotaStore(db_path=Path(td) / "voport.db")
            with self.assertRaises(ValueError) as ctx1:
                store.upsert_provider({"name": "Bad Sort", "template": "custom", "sort_order": "abc"})
            self.assertIn("sort_order", str(ctx1.exception))
            with self.assertRaises(ValueError) as ctx2:
                store.upsert_provider({"name": "Bad URL", "template": "custom", "base_url": "not a url"})
            self.assertIn("base_url", str(ctx2.exception))

    def test_codex_multi_account_passive_switch_and_custom_profile(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = qs.QuotaStore(db_path=root / "voport.db")
            self.assertEqual(qs.mask_email("alice@example.com"), "al***@example.com")

            # Layer 1: active account A, then user switches to account B -> both remembered, only B active
            store.upsert_codex_account_snapshot(
                "acc-work",
                email="alice@work.com",
                plan_type="pro",
                is_active=True,
                snapshot={"ok": True, "plan_type": "PRO", "windows": [{"id": "weekly", "remaining_pct": 88.0}]},
            )
            store.upsert_codex_account_snapshot(
                "acc-personal",
                email="bob@gmail.com",
                plan_type="prolite",
                is_active=True,
                snapshot={"ok": True, "plan_type": "PROLITE", "windows": [{"id": "weekly", "remaining_pct": 95.0}]},
            )

            # Layer 2: register custom CODEX_HOME directory profile
            prof_dir = root / "codex-team"
            prof_dir.mkdir()
            prof = store.add_codex_profile("Team Account", str(prof_dir))
            store.upsert_codex_account_snapshot(
                prof["account_key"],
                email="team@corp.io",
                plan_type="team",
                codex_home=str(prof_dir.resolve()),
                label="Team Account",
                is_active=False,
                snapshot={"ok": True, "plan_type": "TEAM", "windows": [{"id": "5h", "remaining_pct": 72.0}]},
            )

            accounts = store.list_codex_accounts()
            self.assertEqual(len(accounts), 3)
            self.assertEqual(accounts[0]["account_key"], "acc-personal")
            self.assertTrue(accounts[0]["is_active"])
            self.assertEqual(accounts[0]["email_masked"], "b***@gmail.com")
            self.assertTrue(any(a["has_codex_home"] and a["label"] == "Team Account" for a in accounts))
            self.assertTrue(any(a["account_key"] == "acc-work" and not a["is_active"] for a in accounts))

            # Delete works cleanly
            self.assertTrue(store.delete_codex_account(prof["id"]))
            self.assertEqual(len(store.list_codex_accounts()), 2)


if __name__ == "__main__":
    unittest.main()
