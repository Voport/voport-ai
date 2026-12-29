import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cli_discovery
import version


class CliDiscoveryAndVersionTests(unittest.TestCase):
    def test_strip_reg_path_variants(self):
        self.assertEqual(
            cli_discovery._strip_reg_path(r'"D:\Apps\Antigravity\Antigravity.exe",0'),
            r"D:\Apps\Antigravity\Antigravity.exe",
        )
        self.assertEqual(
            cli_discovery._strip_reg_path(r"E:\Tools\WorkBuddy\WorkBuddy.exe,0"),
            r"E:\Tools\WorkBuddy\WorkBuddy.exe",
        )
        self.assertEqual(
            cli_discovery._strip_reg_path(r'"C:\Program Files\Codex\Codex.exe" --uninstall'),
            r"C:\Program Files\Codex\Codex.exe",
        )

    def test_resolve_binary_respects_env_override(self):
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / "agy"
            fake.write_text("#!/bin/sh\n", encoding="utf-8")
            fake.chmod(0o755)
            with mock.patch.dict(os.environ, {"AGY_BIN": str(fake)}):
                self.assertEqual(cli_discovery.resolve_binary("agy", env_var="AGY_BIN"), str(fake))

    def test_read_app_version_matches_root_version_file(self):
        root_ver = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(version.read_app_version(), root_ver)
        self.assertEqual(version.APP_VERSION, root_ver)

    def test_build_enriched_path_env_preserves_and_extends_minimal_path(self):
        with tempfile.TemporaryDirectory() as td:
            fake_bin = Path(td) / ".local" / "bin"
            fake_bin.mkdir(parents=True)
            minimal_path = os.pathsep.join(["/usr/bin", "/bin"])
            with mock.patch("cli_discovery.Path.home", return_value=Path(td)):
                env = cli_discovery.build_enriched_path_env({"PATH": minimal_path})
            parts = env["PATH"].split(os.pathsep)
            self.assertEqual(parts[0], "/usr/bin")
            self.assertIn(str(fake_bin), parts)

    def test_codex_error_classification(self):
        import mobile_server as ms

        self.assertEqual(
            ms.MobileCompanionState._classify_codex_error(FileNotFoundError("codex CLI not found"))[0],
            "codex_cli_missing",
        )
        self.assertEqual(
            ms.MobileCompanionState._classify_codex_error(RuntimeError("env: node: No such file or directory"))[0],
            "codex_node_missing",
        )
        self.assertEqual(
            ms.MobileCompanionState._classify_codex_error(RuntimeError("401 Unauthorized - please sign in"))[0],
            "codex_not_signed_in",
        )


if __name__ == "__main__":
    unittest.main()
