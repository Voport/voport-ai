"""Unit tests for unified 6-language desktop i18n loader (host/i18n.py)."""
from __future__ import annotations

import unittest

import i18n


class TestDesktopI18n(unittest.TestCase):
    def test_normalize_locale_and_english_fallback(self) -> None:
        self.assertEqual(i18n.normalize_locale("en-US"), "en")
        self.assertEqual(i18n.normalize_locale("zh_CN.UTF-8"), "zh-CN")
        self.assertEqual(i18n.normalize_locale("zh-Hans-CN"), "zh-CN")
        self.assertEqual(i18n.normalize_locale("zh-Hant-TW"), "zh-TW")
        self.assertEqual(i18n.normalize_locale("zh_HK"), "zh-TW")
        self.assertEqual(i18n.normalize_locale("ja-JP"), "ja")
        self.assertEqual(i18n.normalize_locale("ko_KR"), "ko")
        self.assertEqual(i18n.normalize_locale("es-MX"), "es")
        # Unsupported languages must fall back to English
        self.assertEqual(i18n.normalize_locale("fr-FR"), "en")
        self.assertEqual(i18n.normalize_locale("de-DE"), "en")
        self.assertEqual(i18n.normalize_locale("ar-SA"), "en")
        self.assertEqual(i18n.normalize_locale(""), "en")

    def test_pack_completeness_and_interpolation(self) -> None:
        pack = i18n.load_pack()
        self.assertEqual(pack.get("default_locale"), "en")
        msgs = pack.get("messages") or {}
        self.assertGreaterEqual(len(msgs), 40)
        for key, entry in msgs.items():
            for loc in i18n.SUPPORTED_LOCALES:
                self.assertTrue(
                    isinstance(entry.get(loc), str) and entry.get(loc).strip(),
                    f"Missing translation for {key} [{loc}]",
                )
        self.assertEqual(i18n.t("host.tray.status_running", lang="en", port=8768), "Service Running (:8768)")
        self.assertEqual(i18n.t("host.tray.status_running", lang="ja", port=8768), "サーバー稼働中 (:8768)")
        self.assertEqual(i18n.t("host.tray.quit", lang="fr-FR"), "Quit VoPort")


if __name__ == "__main__":
    unittest.main()
