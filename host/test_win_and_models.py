"""Cross-platform unit tests for host/win_injector.py and host/model_downloader.py."""
from __future__ import annotations

import ctypes
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest import mock
import urllib.error

from chat_injector import (
    ChatInjectionError,
    InjectionResult,
    TargetAppNotRunningError,
)
import model_downloader as md
import win_injector as wi
from wire import AGENT_ANTIGRAVITY, AGENT_CODEX


class FakeWin32Backend:
    """In-memory Win32 backend double for cross-platform unit testing."""

    def __init__(
        self,
        windows: list[wi.WindowInfo] | None = None,
        clipboard: str | None = "original clipboard",
        focus_ok: bool = True,
        send_ok: bool = True,
        set_clip_ok: bool = True,
    ) -> None:
        self.windows = list(windows or [])
        self.clipboard = clipboard
        self.focus_ok = focus_ok
        self.send_ok = send_ok
        self.set_clip_ok = set_clip_ok
        self.focused_hwnds: list[int] = []
        self.sent_combos: list[tuple[int, ...]] = []
        self.clipboard_history: list[str] = []

    def enum_windows(self) -> list[wi.WindowInfo]:
        return list(self.windows)

    def focus_window(self, hwnd: int) -> bool:
        self.focused_hwnds.append(hwnd)
        return self.focus_ok

    def get_clipboard_text(self) -> str | None:
        return self.clipboard

    def set_clipboard_text(self, text: str) -> bool:
        if not self.set_clip_ok:
            return False
        self.clipboard = text
        self.clipboard_history.append(text)
        return True

    def send_key_combo(self, vk_codes) -> bool:
        self.sent_combos.append(tuple(vk_codes))
        return self.send_ok


class FakeHTTPResponse:
    """Minimal context-manager HTTP response stub for urllib.request.urlopen mocks."""

    def __init__(self, data: bytes, content_length: int | None = None) -> None:
        self._buf = io.BytesIO(data)
        self.headers = {}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)
        else:
            self.headers["Content-Length"] = str(len(data))

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> FakeHTTPResponse:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._buf.close()


def _make_tar_bz2_bytes(files: dict[str, bytes]) -> bytes:
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode="w:bz2") as tf:
        for name, content in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return bio.getvalue()


class TestWindowsChatInjector(unittest.TestCase):
    def test_check_permission_returns_tuple(self):
        backend = FakeWin32Backend()
        inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)
        self.assertEqual(inj.check_permission(), (True, None))
        self.assertEqual(inj.check_permission(prompt=True), (True, None))

        # Without a mock backend on non-Windows, reports platform unavailable cleanly.
        with mock.patch.object(wi.sys, "platform", "darwin"):
            bare = wi.WindowsChatInjector()
            ok, msg = bare.check_permission()
            self.assertFalse(ok)
            self.assertIsInstance(msg, str)

        # On win32, returns (True, None) without instantiating Win32 DLLs.
        with mock.patch.object(wi.sys, "platform", "win32"):
            bare = wi.WindowsChatInjector()
            self.assertEqual(bare.check_permission(), (True, None))

    def test_all_18_cc_switch_agents_match_expected_windows(self):
        # All 18 CC Switch agents from mobile_server.DEFAULT_AGENT_CATALOG
        cases = [
            ("com.openai.codex", "Codex", wi.WindowInfo(1, 100, "Codex.exe", "Codex"), "ctrl+v"),
            (
                "com.google.antigravity",
                "Antigravity",
                wi.WindowInfo(2, 101, "Antigravity.exe", "Antigravity — Workspace"),
                "ctrl+v",
            ),
            (
                "com.apple.Terminal",
                "Claude Code",
                wi.WindowInfo(3, 102, "WindowsTerminal.exe", "claude — AI-Passport"),
                "ctrl+shift+v",
            ),
            (
                "com.anthropic.claudefordesktop",
                "Claude Desktop",
                wi.WindowInfo(4, 103, "Claude.exe", "Claude"),
                "ctrl+v",
            ),
            (
                "com.apple.Terminal",
                "Gemini CLI",
                wi.WindowInfo(5, 104, "pwsh.exe", "gemini — PowerShell 7"),
                "ctrl+shift+v",
            ),
            (
                "com.apple.Terminal",
                "Grok Build",
                wi.WindowInfo(6, 105, "powershell.exe", "Windows PowerShell - grok"),
                "ctrl+shift+v",
            ),
            (
                "com.apple.Terminal",
                "OpenCode",
                wi.WindowInfo(7, 106, "OpenCode.exe", "OpenCode"),
                "ctrl+v",
            ),
            (
                "com.apple.Terminal",
                "OpenClaw",
                wi.WindowInfo(8, 107, "OpenClaw.exe", "OpenClaw"),
                "ctrl+v",
            ),
            (
                "com.nousresearch.hermes",
                "Hermes",
                wi.WindowInfo(9, 108, "Hermes.exe", "Hermes"),
                "ctrl+v",
            ),
            (
                "com.apple.Terminal",
                "Pi",
                wi.WindowInfo(10, 109, "wezterm-gui.exe", "pi — repo"),
                "ctrl+shift+v",
            ),
            (
                "com.apple.Terminal",
                "MiniMax Code",
                wi.WindowInfo(11, 110, "alacritty.exe", "mcode - project"),
                "ctrl+shift+v",
            ),
            (
                "com.apple.Terminal",
                "Kimi Code",
                wi.WindowInfo(12, 111, "cmd.exe", "Command Prompt - kimi"),
                "ctrl+shift+v",
            ),
            (
                "com.apple.Terminal",
                "DeepSeek Harness",
                wi.WindowInfo(13, 112, "WindowsTerminal.exe", "dsh — workspace"),
                "ctrl+shift+v",
            ),
            (
                "com.apple.Terminal",
                "Oh My Pi",
                wi.WindowInfo(14, 113, "WindowsTerminal.exe", "omp session"),
                "ctrl+shift+v",
            ),
            (
                "com.apple.Terminal",
                "Copilot CLI",
                wi.WindowInfo(15, 114, "WindowsTerminal.exe", "GitHub Copilot CLI"),
                "ctrl+shift+v",
            ),
            (
                "com.tencent.workbuddy",
                "WorkBuddy",
                wi.WindowInfo(16, 115, "WorkBuddy.exe", "WorkBuddy"),
                "ctrl+v",
            ),
            (
                "com.tencent.codebuddy",
                "CodeBuddy",
                wi.WindowInfo(17, 116, "CodeBuddy CN.exe", "CodeBuddy CN"),
                "ctrl+v",
            ),
            (
                "com.apple.Terminal",
                "ZCode",
                wi.WindowInfo(18, 117, "ZCode.exe", "ZCode"),
                "ctrl+v",
            ),
        ]
        self.assertEqual(len(cases), 18)

        noise = wi.WindowInfo(999, 999, "notepad.exe", "notes.txt - Notepad")
        for bundle_id, agent_name, win, expected_shortcut in cases:
            with self.subTest(agent=agent_name):
                backend = FakeWin32Backend(windows=[noise, win], clipboard="prev")
                inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)
                res = inj.inject_target(bundle_id, agent_name, "你好世界", auto_send=False)
                self.assertIsInstance(res, InjectionResult)
                self.assertEqual(res.agent_name, agent_name)
                self.assertEqual(res.app_name, win.process_name)
                self.assertTrue(res.paste_verified)
                self.assertIn(expected_shortcut, res.focus_strategy)
                self.assertEqual(backend.focused_hwnds, [win.hwnd])
                if expected_shortcut == "ctrl+shift+v":
                    self.assertEqual(backend.sent_combos, [(wi.VK_CONTROL, wi.VK_SHIFT, wi.VK_V)])
                    self.assertEqual(res.focused_role, "terminal")
                else:
                    self.assertEqual(backend.sent_combos, [(wi.VK_CONTROL, wi.VK_V)])
                    self.assertEqual(res.focused_role, "window")
                # Clipboard restored after paste
                self.assertEqual(backend.clipboard, "prev")

    def test_terminal_fallback_and_paste_shortcut_override(self):
        # Generic PowerShell window (no agent name in title) works as fallback for CLI agents
        for term_proc in (
            "WindowsTerminal.exe",
            "pwsh.exe",
            "powershell.exe",
            "cmd.exe",
            "wezterm-gui.exe",
            "alacritty.exe",
        ):
            with self.subTest(terminal=term_proc):
                win = wi.WindowInfo(50, 500, term_proc, "C:\\Users\\dev")
                backend = FakeWin32Backend(windows=[win])
                inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)
                res = inj.inject_target("com.apple.Terminal", "Claude Code", "check git status")
                self.assertEqual(res.focus_strategy, "win32_terminal_fallback:ctrl+shift+v")
                self.assertEqual(backend.sent_combos, [(wi.VK_CONTROL, wi.VK_SHIFT, wi.VK_V)])

        # Override terminal paste mode to ctrl+v
        win = wi.WindowInfo(51, 501, "WindowsTerminal.exe", "claude")
        backend = FakeWin32Backend(windows=[win])
        inj = wi.WindowsChatInjector(
            backend=backend, terminal_paste_mode="ctrl+v", sleep_fn=lambda _: None
        )
        res = inj.inject_target("com.apple.Terminal", "Claude Code", "hello")
        self.assertEqual(res.focus_strategy, "win32_terminal_title:ctrl+v")
        self.assertEqual(backend.sent_combos, [(wi.VK_CONTROL, wi.VK_V)])

    def test_gui_agent_does_not_hijack_unrelated_terminal_and_copies_fallback(self):
        unrelated_term = wi.WindowInfo(10, 100, "WindowsTerminal.exe", "PowerShell")
        backend = FakeWin32Backend(windows=[unrelated_term], clipboard="old")
        inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)

        with self.assertRaises(TargetAppNotRunningError) as ctx:
            inj.inject_target("com.openai.codex", "Codex", "请帮我重构")
        self.assertEqual(ctx.exception.code, "app_not_running")
        self.assertTrue(ctx.exception.copied_to_clipboard)
        self.assertIn("Codex", str(ctx.exception))
        self.assertIn("剪贴板", str(ctx.exception))
        self.assertEqual(backend.clipboard, "请帮我重构")
        self.assertEqual(backend.sent_combos, [])

        # But a terminal explicitly titled "codex" DOES match Codex CLI
        codex_term = wi.WindowInfo(11, 101, "WindowsTerminal.exe", "codex — AI-Passport")
        backend2 = FakeWin32Backend(windows=[unrelated_term, codex_term])
        inj2 = wi.WindowsChatInjector(backend=backend2, sleep_fn=lambda _: None)
        res = inj2.inject_target("com.openai.codex", "Codex", "运行测试")
        self.assertEqual(res.focus_strategy, "win32_terminal_title:ctrl+shift+v")
        self.assertEqual(backend2.focused_hwnds, [11])

    def test_auto_send_and_legacy_inject_and_submit(self):
        codex_win = wi.WindowInfo(21, 201, "Codex.exe", "Codex")
        ag_win = wi.WindowInfo(22, 202, "Antigravity.exe", "Antigravity")
        backend = FakeWin32Backend(windows=[codex_win, ag_win], clipboard="saved")
        inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)

        res = inj.inject(AGENT_CODEX, "部署更新", auto_send=True)
        self.assertEqual(res.agent, AGENT_CODEX)
        self.assertEqual(backend.sent_combos, [(wi.VK_CONTROL, wi.VK_V), (wi.VK_RETURN,)])
        self.assertEqual(backend.clipboard, "saved")

        backend.sent_combos.clear()
        backend.focused_hwnds.clear()
        sub = inj.submit(AGENT_ANTIGRAVITY)
        self.assertEqual(sub.agent, AGENT_ANTIGRAVITY)
        self.assertEqual(sub.app_name, "Antigravity.exe")
        self.assertEqual(backend.focused_hwnds, [22])
        self.assertEqual(backend.sent_combos, [(wi.VK_RETURN,)])

    def test_closed_desktop_app_never_hijacks_browser_or_explorer_by_title(self):
        browser = wi.WindowInfo(31, 301, "chrome.exe", "WorkBuddy 文档 - Google Chrome")
        explorer = wi.WindowInfo(32, 302, "explorer.exe", "WorkBuddy")
        backend = FakeWin32Backend(windows=[browser, explorer], clipboard="orig")
        inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)

        with self.assertRaises(TargetAppNotRunningError) as ctx:
            inj.inject_target("com.tencent.workbuddy", "WorkBuddy", "在吗")
        self.assertEqual(ctx.exception.code, "app_not_running")
        self.assertEqual(backend.focused_hwnds, [])
        self.assertEqual(backend.sent_combos, [])

        # Non-minimized target process window is preferred over minimized one.
        wb_min = wi.WindowInfo(33, 303, "WorkBuddy-app.exe", "WorkBuddy", is_minimized=True, z_order=0)
        wb_vis = wi.WindowInfo(34, 304, "WorkBuddy-app.exe", "WorkBuddy", is_minimized=False, z_order=1)
        picked = wi.match_target_window([wb_min, wb_vis], wi.resolve_agent_target("com.tencent.workbuddy", "WorkBuddy"))
        self.assertIsNotNone(picked)
        self.assertEqual(picked[0].hwnd, 34)

    def test_foreground_mismatch_aborts_without_typing(self):
        class ForegroundSpyBackend(FakeWin32Backend):
            def __init__(self, windows, fg_hwnd, pid_map):
                super().__init__(windows=windows)
                self._fg_hwnd = fg_hwnd
                self._pid_map = pid_map

            def get_foreground_window(self) -> int:
                return self._fg_hwnd

            def get_window_pid(self, hwnd: int) -> int:
                return self._pid_map.get(hwnd, 0)

        wb = wi.WindowInfo(41, 401, "WorkBuddy-app.exe", "WorkBuddy")
        backend = ForegroundSpyBackend(windows=[wb], fg_hwnd=999, pid_map={41: 401, 999: 888})
        inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)
        with self.assertRaises(ChatInjectionError) as ctx:
            inj.inject_target("com.tencent.workbuddy", "WorkBuddy", "hello", auto_send=True)
        self.assertEqual(ctx.exception.code, "focus_failed")
        self.assertEqual(backend.sent_combos, [])

    def test_unverified_session_switch_aborts_instead_of_misrouting(self):
        wb = wi.WindowInfo(51, 501, "WorkBuddy-app.exe", "WorkBuddy")

        class FakeRealWin32(wi.Win32Backend):
            def __init__(self):
                self.sent_combos = []
                self.sent_text = []

            def enum_windows(self):
                return [wb]

            def focus_window(self, hwnd: int) -> bool:
                return True

            def get_foreground_window(self) -> int:
                return 51

            def get_window_pid(self, hwnd: int) -> int:
                return 501

            def get_clipboard_text(self):
                return None

            def send_unicode_text(self, text: str) -> bool:
                self.sent_text.append(text)
                return True

            def send_key_combo(self, vk_codes) -> bool:
                self.sent_combos.append(tuple(vk_codes))
                return True

        fake_b = FakeRealWin32()
        inj = wi.WindowsChatInjector(backend=fake_b, sleep_fn=lambda _: None)
        with mock.patch.object(inj, "_try_uia_switch_session", return_value="uia_unavailable"):
            with self.assertRaises(ChatInjectionError) as ctx:
                inj.inject_target(
                    "com.tencent.workbuddy",
                    "WorkBuddy",
                    "发给A的消息",
                    auto_send=True,
                    session_id="workbuddy:0127a1a7",
                    session_title="Test project · 测试一下",
                )
        self.assertEqual(ctx.exception.code, "session_switch_unverified")
        self.assertEqual(fake_b.sent_text, [])
        self.assertEqual(fake_b.sent_combos, [])

    def test_workbuddy_deeplink_switches_and_sends_without_uia(self):
        from adapters import get_adapter
        wb_ad = get_adapter("workbuddy")
        wba_ad = get_adapter("workbuddy-ai")
        self.assertEqual(
            wb_ad.session_deeplink_url("workbuddy:0127a1a7-02c2-4ea7-a5c5-2b14035250e4"),
            "workbuddy://chat/0127a1a7-02c2-4ea7-a5c5-2b14035250e4",
        )
        self.assertEqual(
            wba_ad.session_deeplink_url("abc-123456"),
            "workbuddy-ai://chat/abc-123456",
        )
        self.assertEqual(wb_ad.session_deeplink_url("../bad/path"), "")

        wb = wi.WindowInfo(61, 601, "WorkBuddy-app.exe", "WorkBuddy")

        class FakeRealWin32(wi.Win32Backend):
            def __init__(self):
                self.sent_combos = []
                self.sent_text = []

            def enum_windows(self):
                return [wb]

            def focus_window(self, hwnd: int) -> bool:
                return True

            def get_foreground_window(self) -> int:
                return 61

            def get_window_pid(self, hwnd: int) -> int:
                return 601

            def get_clipboard_text(self):
                return None

            def send_unicode_text(self, text: str) -> bool:
                self.sent_text.append(text)
                return True

            def send_key_combo(self, vk_codes) -> bool:
                self.sent_combos.append(tuple(vk_codes))
                return True

        fake_b = FakeRealWin32()
        inj = wi.WindowsChatInjector(backend=fake_b, sleep_fn=lambda _: None)
        with mock.patch.object(wi.os, "startfile", create=True) as spy_start, mock.patch.object(
            inj, "_try_uia_focus_composer", return_value=True
        ):
            res = inj.inject_target(
                "com.tencent.workbuddy",
                "WorkBuddy",
                "发给A的测试消息",
                auto_send=True,
                session_id="workbuddy:0127a1a7-02c2-4ea7-a5c5-2b14035250e4",
                session_title="Test project · 测试一下",
                deeplink_url="workbuddy://chat/0127a1a7-02c2-4ea7-a5c5-2b14035250e4",
            )
        spy_start.assert_called_once_with("workbuddy://chat/0127a1a7-02c2-4ea7-a5c5-2b14035250e4")
        self.assertIn("deeplink_switch", res.focus_strategy)
        self.assertEqual(fake_b.sent_text, ["发给A的测试消息"])
        self.assertEqual(fake_b.sent_combos, [(wi.VK_RETURN,)])

    def test_submit_target_not_running_and_error_cases(self):
        backend = FakeWin32Backend(windows=[])
        inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)

        with self.assertRaises(TargetAppNotRunningError) as ctx:
            inj.submit_target("com.google.antigravity", "Antigravity")
        self.assertEqual(ctx.exception.code, "app_not_running")

        with self.assertRaises(ChatInjectionError) as ctx2:
            inj.inject_target("com.openai.codex", "Codex", "   ")
        self.assertEqual(ctx2.exception.code, "empty_text")

        with self.assertRaises(ChatInjectionError) as ctx3:
            inj.inject(99, "hello")
        self.assertEqual(ctx3.exception.code, "unknown_agent")

        # Focus failure leaves text in clipboard
        win = wi.WindowInfo(30, 300, "Codex.exe", "Codex")
        bad_focus = FakeWin32Backend(windows=[win], focus_ok=False)
        inj_bad = wi.WindowsChatInjector(backend=bad_focus, sleep_fn=lambda _: None)
        with self.assertRaises(ChatInjectionError) as ctx4:
            inj_bad.inject_target("com.openai.codex", "Codex", "保留剪贴板")
        self.assertEqual(ctx4.exception.code, "focus_failed")
        self.assertTrue(ctx4.exception.copied_to_clipboard)
        self.assertEqual(bad_focus.clipboard, "保留剪贴板")

    def test_env_var_overrides_and_key_combo_structs(self):
        custom_win = wi.WindowInfo(77, 777, "MyCustomCodex.exe", "Custom Window")
        backend = FakeWin32Backend(windows=[custom_win])
        inj = wi.WindowsChatInjector(backend=backend, sleep_fn=lambda _: None)
        with mock.patch.dict(
            os.environ,
            {
                "VOPORT_WIN_CODEX_PROCESS": "MyCustomCodex.exe",
                "VOPORT_WIN_CODEX_TITLE": "Custom Window",
            },
        ):
            res = inj.inject_target("com.openai.codex", "Codex", "env override ok")
            self.assertEqual(res.app_name, "MyCustomCodex.exe")
            self.assertEqual(res.focus_strategy, "win32_process_title:ctrl+v")

        # Verify SendInput KEYBDINPUT builder produces down + reversed up events
        inputs = wi.build_key_combo_inputs((wi.VK_CONTROL, wi.VK_SHIFT, wi.VK_V))
        self.assertEqual(len(inputs), 6)
        self.assertEqual([i.union.ki.wVk for i in inputs], [wi.VK_CONTROL, wi.VK_SHIFT, wi.VK_V, wi.VK_V, wi.VK_SHIFT, wi.VK_CONTROL])
        self.assertEqual([i.union.ki.dwFlags for i in inputs], [0, 0, 0, wi.KEYEVENTF_KEYUP, wi.KEYEVENTF_KEYUP, wi.KEYEVENTF_KEYUP])
        expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(wi._INPUT), expected_size)


class TestModelDownloader(unittest.TestCase):
    def test_check_models_status_missing_partial_zero_byte_and_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # 1. Empty directory
            st = md.check_models_status(base)
            self.assertFalse(st["ready"])
            self.assertFalse(st["sensevoice_ready"])
            self.assertFalse(st["vad_ready"])
            self.assertEqual(st["total_mb"], 0.0)
            self.assertEqual(len(st["missing"]), 3)
            self.assertEqual(st["models_dir"], str(base.resolve()))

            # 2. Zero-byte corrupt files should still be reported missing
            sv_dir = base / md.SENSE_VOICE_DIR_NAME
            sv_dir.mkdir(parents=True)
            (sv_dir / "model.int8.onnx").write_bytes(b"")
            (sv_dir / "tokens.txt").write_bytes(b"a 0\n")
            (base / md.SILERO_VAD_FILENAME).write_bytes(b"v" * 1024)
            st2 = md.check_models_status(base)
            self.assertFalse(st2["ready"])
            self.assertFalse(st2["sensevoice_ready"])
            self.assertTrue(st2["vad_ready"])
            self.assertEqual(st2["missing"], [f"{md.SENSE_VOICE_DIR_NAME}/model.int8.onnx"])

            # 3. Complete non-empty files
            (sv_dir / "model.int8.onnx").write_bytes(b"x" * (1024 * 1024))
            st3 = md.check_models_status(base)
            self.assertTrue(st3["ready"])
            self.assertTrue(st3["sensevoice_ready"])
            self.assertTrue(st3["vad_ready"])
            self.assertEqual(st3["missing"], [])
            self.assertGreaterEqual(st3["total_mb"], 1.0)

            # 4. Env var VOPORT_MODELS_DIR override (and legacy AI_PASSPORT_MODELS_DIR fallback)
            with mock.patch.dict(os.environ, {"VOPORT_MODELS_DIR": str(base)}):
                st_env = md.check_models_status()
                self.assertTrue(st_env["ready"])
                self.assertEqual(st_env["models_dir"], str(base.resolve()))

    def test_mirror_url_resolution_and_overrides(self):
        gh_sv = md.resolve_model_sources("sensevoice", mirror="github")
        self.assertEqual(len(gh_sv), 1)
        self.assertIn("github.com/k2-fsa/sherpa-onnx", gh_sv[0].url)

        cn_sv = md.resolve_model_sources("sensevoice", mirror="cn")
        self.assertGreaterEqual(len(cn_sv), 2)
        self.assertTrue(any("modelscope.cn" in s.url for s in cn_sv))
        self.assertTrue(any("hf-mirror.com" in s.url for s in cn_sv))

        auto_sv = md.resolve_model_sources("sensevoice", mirror="auto")
        self.assertEqual(auto_sv[0].name, "github")
        self.assertGreater(len(auto_sv), 1)

        with mock.patch.dict(os.environ, {"VOPORT_MIRROR": "cn"}):
            auto_cn = md.resolve_model_sources("vad", mirror="auto")
            self.assertTrue(auto_cn[0].name.startswith("cn-"))

        with mock.patch.dict(os.environ, {"VOPORT_VAD_URL": "https://example.invalid/vad.onnx"}):
            custom = md.resolve_model_urls("vad", mirror="auto")
            self.assertEqual(custom, ["https://example.invalid/vad.onnx"])

        with self.assertRaises(ValueError):
            md.resolve_model_sources("sensevoice", mirror="mars")

    def test_atomic_tarball_extraction_and_ensure_models_happy_path(self):
        tar_bytes = _make_tar_bz2_bytes(
            {
                f"{md.SENSE_VOICE_DIR_NAME}/model.int8.onnx": b"FAKE_ONNX_MODEL_DATA" * 64,
                f"{md.SENSE_VOICE_DIR_NAME}/tokens.txt": b"<blank> 0\n<unk> 1\n",
            }
        )
        vad_bytes = b"FAKE_SILERO_VAD" * 32
        requested_urls: list[str] = []
        progress_events: list[dict] = []

        def fake_opener(req, timeout=60.0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            requested_urls.append(url)
            if url.endswith(".tar.bz2"):
                return FakeHTTPResponse(tar_bytes)
            if url.endswith("silero_vad.onnx"):
                return FakeHTTPResponse(vad_bytes)
            raise urllib.error.URLError(f"unexpected url: {url}")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            st = md.ensure_models(
                models_dir=base,
                mirror="github",
                progress_cb=progress_events.append,
                opener=fake_opener,
            )
            self.assertTrue(st["ready"])
            self.assertEqual(st["missing"], [])
            self.assertEqual(len(requested_urls), 2)
            # Zero leftover temp directories
            self.assertEqual([p.name for p in base.iterdir() if p.name.startswith(".tmp-")], [])
            self.assertTrue(any(e["stage"] == "extracting" for e in progress_events))
            self.assertTrue(any(e["stage"] == "done" and e["model"] == "sensevoice" for e in progress_events))
            self.assertTrue(any(e["stage"] == "done" and e["model"] == "vad" for e in progress_events))

            # Second call skips network completely
            requested_urls.clear()
            st2 = md.ensure_models(models_dir=base, mirror="github", opener=fake_opener)
            self.assertTrue(st2["ready"])
            self.assertEqual(requested_urls, [])

    def test_mirror_fallback_to_cn_direct_files(self):
        attempts: list[str] = []

        def fake_opener(req, timeout=60.0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            attempts.append(url)
            if "github.com" in url:
                raise urllib.error.URLError("simulated GitHub timeout")
            if url.endswith("model.int8.onnx"):
                return FakeHTTPResponse(b"MS_MODEL_BYTES")
            if url.endswith("tokens.txt"):
                return FakeHTTPResponse(b"tok 0\n")
            if url.endswith("silero_vad.onnx"):
                return FakeHTTPResponse(b"MS_VAD_BYTES")
            raise urllib.error.URLError("unexpected")

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            st = md.ensure_models(models_dir=base, mirror="auto", opener=fake_opener)
            self.assertTrue(st["ready"])
            self.assertTrue(any("github.com" in u for u in attempts))
            self.assertTrue(any("modelscope.cn" in u for u in attempts))

    def test_corrupt_archive_truncated_download_and_path_traversal_leave_no_junk(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # 1. Path traversal in tar archive is rejected
            evil_tar = base / "evil.tar.bz2"
            evil_tar.write_bytes(_make_tar_bz2_bytes({"../escape.txt": b"pwn"}))
            with self.assertRaises(md.ModelDownloadError):
                md.safe_extract_tarball(evil_tar, base / "out")
            self.assertFalse((base / "escape.txt").exists())

            # 2. Archive missing tokens.txt fails atomically without polluting models_dir
            bad_tar_bytes = _make_tar_bz2_bytes(
                {f"{md.SENSE_VOICE_DIR_NAME}/model.int8.onnx": b"DATA"}
            )

            def bad_opener(req, timeout=60.0):
                url = req.full_url if hasattr(req, "full_url") else str(req)
                if url.endswith(".tar.bz2"):
                    return FakeHTTPResponse(bad_tar_bytes)
                return FakeHTTPResponse(b"abc", content_length=9999)  # truncated!

            target_models = base / "models"
            with self.assertRaises(md.ModelDownloadError):
                md.ensure_models(models_dir=target_models, mirror="github", opener=bad_opener)
            self.assertFalse((target_models / md.SENSE_VOICE_DIR_NAME).exists())
            self.assertEqual(
                [p.name for p in target_models.iterdir() if p.name.startswith(".tmp-")],
                [],
            )

    def test_cli_check_exit_codes_and_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = md.main(["--check", "--models-dir", str(base)])
            self.assertEqual(rc, 1)
            payload = json.loads(buf.getvalue())
            self.assertFalse(payload["ready"])

            sv_dir = base / md.SENSE_VOICE_DIR_NAME
            sv_dir.mkdir(parents=True)
            (sv_dir / "model.int8.onnx").write_bytes(b"ok")
            (sv_dir / "tokens.txt").write_bytes(b"ok")
            (base / md.SILERO_VAD_FILENAME).write_bytes(b"ok")

            buf2 = io.StringIO()
            with mock.patch("sys.stdout", buf2):
                rc2 = md.main(["--check", "--models-dir", str(base)])
            self.assertEqual(rc2, 0)
            payload2 = json.loads(buf2.getvalue())
            self.assertTrue(payload2["ready"])

    def test_workbuddy_app_exe_match_and_clipboard_free_unicode_inject(self):
        target = wi.resolve_agent_target("com.tencent.workbuddy", "WorkBuddy")
        self.assertIn("WorkBuddy-app.exe", target.processes)

        windows = [
            wi.WindowInfo(hwnd=101, pid=5001, process_name="WorkBuddy-app.exe", title="WorkBuddy", z_order=0),
        ]
        matched = wi.match_target_window(windows, target)
        self.assertIsNotNone(matched)
        self.assertEqual(matched[1], "win32_process_title")

        # Verify KEYEVENTF_UNICODE builder handles Chinese + Shift+Enter newlines
        events = wi.build_unicode_text_inputs("回复ok\n下一行")
        self.assertGreater(len(events), 8)
        unicode_downs = [e for e in events if (e.union.ki.dwFlags & wi.KEYEVENTF_UNICODE) and not (e.union.ki.dwFlags & wi.KEYEVENTF_KEYUP)]
        self.assertEqual(len(unicode_downs), len("回复ok") + len("下一行"))

        # Verify desktop inject uses send_unicode_text directly without touching clipboard
        unicode_sent: list[str] = []
        combos: list[tuple[int, ...]] = []

        class _UnicodeFakeBackend:
            def enum_windows(self):
                return windows
            def focus_window(self, hwnd):
                return hwnd == 101
            def get_clipboard_text(self):
                return "original_clip"
            def set_clipboard_text(self, text):
                raise AssertionError(f"Clipboard should not be touched for short desktop unicode inject: {text!r}")
            def send_key_combo(self, vk_codes):
                combos.append(tuple(vk_codes))
                return True
            def send_unicode_text(self, text):
                unicode_sent.append(text)
                return True

        inj = wi.WindowsChatInjector(backend=_UnicodeFakeBackend(), sleep_fn=lambda _: None)
        res = inj.inject_target("com.tencent.workbuddy", "WorkBuddy", "回复ok", auto_send=True)
        self.assertEqual(unicode_sent, ["回复ok"])
        self.assertEqual(combos, [(wi.VK_RETURN,)])
        self.assertIn("unicode_direct", res.focus_strategy)
        self.assertTrue(res.paste_verified)


if __name__ == "__main__":
    unittest.main()
