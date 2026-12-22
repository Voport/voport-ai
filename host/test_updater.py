import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HOST_DIR = Path(__file__).resolve().parent
if str(HOST_DIR) not in sys.path:
    sys.path.insert(0, str(HOST_DIR))

import updater  # noqa: E402


class UpdaterTests(unittest.TestCase):
    def test_semver_comparison(self) -> None:
        self.assertEqual(updater.parse_semver("v1.4.0"), (1, 4, 0))
        self.assertEqual(updater.parse_semver("1.3.50"), (1, 3, 50))
        self.assertTrue(updater.is_newer_version("v1.4.0", "1.3.92"))
        self.assertTrue(updater.is_newer_version("1.4.1", "1.4.0"))
        self.assertFalse(updater.is_newer_version("v1.4.0", "1.4.0"))
        self.assertFalse(updater.is_newer_version("1.3.99", "1.4.0"))

    def test_parse_sha256sums(self) -> None:
        h1 = "a" * 64
        h2 = "B" * 64
        sample = f"{h1}  VoPort-macOS.dmg\n{h2} *dist/VoPort-Android.apk\ninvalid line\n"
        parsed = updater.parse_sha256sums(sample)
        self.assertEqual(parsed["VoPort-macOS.dmg"], h1)
        self.assertEqual(parsed["VoPort-Android.apk"], "b" * 64)
        self.assertEqual(len(parsed), 2)

    def test_check_for_updates_detects_newer_release_without_api_limit(self) -> None:
        with mock.patch.object(
            updater,
            "_resolve_latest_tag",
            return_value=("v1.5.0", "https://github.com/Voport/voport-ai/releases/tag/v1.5.0"),
        ), mock.patch.object(
            updater,
            "_fetch_release_notes",
            return_value=("Release notes body", "2026-12-22T12:00:00Z"),
        ), mock.patch.object(
            updater,
            "_fetch_sha256sums",
            return_value={"VoPort-Android.apk": "c" * 64},
        ):
            res = updater.check_for_updates(force=True, current_version="1.4.0")
            self.assertTrue(res["ok"])
            self.assertTrue(res["has_update"])
            self.assertEqual(res["latest_tag"], "v1.5.0")
            self.assertEqual(res["latest_version"], "1.5.0")
            self.assertEqual(res["assets"]["VoPort-Android.apk"]["sha256"], "c" * 64)

    def test_download_verified_asset_checks_sha256(self) -> None:
        payload = b"VoPort-APK-Test-Payload-" * 100
        good_sha = hashlib.sha256(payload).hexdigest()
        bad_sha = "0" * 64

        class _FakeResp(io.BytesIO):
            headers = {"Content-Length": str(len(payload))}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with mock.patch("urllib.request.urlopen", return_value=_FakeResp(payload)):
                p = updater.download_verified_asset(
                    "v1.4.0",
                    "VoPort-Android.apk",
                    expected_sha256=good_sha,
                    dest_dir=dest,
                )
                self.assertTrue(p.is_file())
                self.assertEqual(updater.sha256_file(p), good_sha)

            # Tampered checksum must fail and not leave a corrupted file behind
            dest2 = Path(tmp) / "bad"
            with mock.patch("urllib.request.urlopen", return_value=_FakeResp(payload)):
                with self.assertRaises(ValueError):
                    updater.download_verified_asset(
                        "v1.4.0",
                        "VoPort-Android.apk",
                        expected_sha256=bad_sha,
                        dest_dir=dest2,
                    )
                self.assertFalse((dest2 / "VoPort-Android.apk").exists())


if __name__ == "__main__":
    unittest.main()
