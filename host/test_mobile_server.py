from __future__ import annotations

import base64
import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

import mobile_server as ms
import workbuddy_usage

_TEST_TMPDIR: tempfile.TemporaryDirectory | None = None
_ORIG_HISTORY_FILE: Path | None = None
_ORIG_HOSTED_QUEUE_ENV: str | None = None


def setUpModule() -> None:
    """Isolate persisted history & hosted-queue files so tests never pollute real user data."""
    global _TEST_TMPDIR, _ORIG_HISTORY_FILE, _ORIG_HOSTED_QUEUE_ENV
    _TEST_TMPDIR = tempfile.TemporaryDirectory(prefix="voport_test_ms_")
    _ORIG_HISTORY_FILE = ms.HISTORY_FILE
    _ORIG_HOSTED_QUEUE_ENV = os.environ.get("VOPORT_HOSTED_QUEUE_PATH")
    ms.HISTORY_FILE = Path(_TEST_TMPDIR.name) / "mobile_history.json"
    os.environ["VOPORT_HOSTED_QUEUE_PATH"] = "none"


def tearDownModule() -> None:
    global _TEST_TMPDIR, _ORIG_HISTORY_FILE, _ORIG_HOSTED_QUEUE_ENV
    if _ORIG_HISTORY_FILE is not None:
        ms.HISTORY_FILE = _ORIG_HISTORY_FILE
    if _ORIG_HOSTED_QUEUE_ENV is None:
        os.environ.pop("VOPORT_HOSTED_QUEUE_PATH", None)
    else:
        os.environ["VOPORT_HOSTED_QUEUE_PATH"] = _ORIG_HOSTED_QUEUE_ENV
    if _TEST_TMPDIR is not None:
        _TEST_TMPDIR.cleanup()
        _TEST_TMPDIR = None


class TestMobileServerParsing(unittest.TestCase):
    def test_parse_models_from_description(self):
        desc = "Models within this group: Gemini 4 Neon, Gemini 4 Carbon, Orchestrator (Neon)"
        self.assertEqual(
            ms.parse_models_from_description(desc),
            ["Gemini 4 Neon", "Gemini 4 Carbon", "Orchestrator (Neon)"],
        )

    def test_parse_codex_rich(self):
        now = datetime(2026, 12, 9, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        payload = {
            "ordinaryUsageAllowed": True,
            "rateLimits": {
                "planType": "pro",
                "primary": {
                    "usedPercent": 68,
                    "windowDurationMins": 10080,
                    "resetsAt": 1797267338,
                },
                "secondary": None,
                "credits": {
                    "hasCredits": True,
                    "unlimited": False,
                    "balance": "33982.044",
                },
            },
        }
        out = ms.parse_codex_rich(payload, now=now)
        self.assertTrue(out["ok"])
        self.assertEqual(out["plan_type"], "pro")
        self.assertEqual(len(out["windows"]), 1)
        self.assertEqual(out["windows"][0]["remaining_pct"], 32.0)
        self.assertEqual(out["windows"][0]["label"], "周额度")
        self.assertEqual(out["credits"]["balance"], 33982.04)

    def test_parse_antigravity_rich(self):
        now = datetime(2026, 12, 9, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        payload = {
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "description": "Models within this group: Gemini 4 Neon, Gemini 4 Carbon",
                            "buckets": [
                                {
                                    "window": "5h",
                                    "remaining_fraction": 0.95,
                                    "reset_time": "2026-12-09T08:33:35Z",
                                },
                                {
                                    "window": "weekly",
                                    "remaining_fraction": 0.827,
                                    "reset_time": "2026-12-13T07:08:07Z",
                                },
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "description": "Models within this group: Claude Opus 5.5, Claude Sonnet 5.5",
                            "buckets": [
                                {"window": "weekly", "remaining_fraction": 1.0},
                                {"window": "5h", "remaining_fraction": 1.0},
                            ],
                        },
                    ]
                },
            },
        }
        out = ms.parse_antigravity_rich(payload, now=now)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["groups"]), 2)
        gem = out["groups"][0]
        self.assertEqual(gem["id"], "gemini")
        self.assertEqual(gem["models"], ["Gemini 4 Neon", "Gemini 4 Carbon"])
        self.assertEqual([w["id"] for w in gem["windows"]], ["weekly", "5h"])
        self.assertEqual(gem["windows"][0]["remaining_pct"], 82.7)
        self.assertEqual(out["groups"][1]["windows"][0]["reset_label"], "已满额")

    def test_load_agent_catalog_defaults_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "agents.json"
            with mock.patch.object(ms, "AGENTS_CONFIG_FILE", cfg):
                catalog = ms.load_agent_catalog()
                ids = [a["id"] for a in catalog]
                for expected in (
                    "codex",
                    "antigravity",
                    "claude",
                    "claude-desktop",
                    "gemini",
                    "grokbuild",
                    "opencode",
                    "openclaw",
                    "hermes",
                    "pi",
                    "mcode",
                    "kimi",
                    "dsh",
                    "omp",
                    "copilot",
                    "workbuddy",
                    "workbuddy-ai",
                    "codebuddy",
                    "muse",
                    "zcode",
                ):
                    self.assertIn(expected, ids)
                self.assertEqual(len(ids), 20)

                cfg.write_text(
                    json.dumps(
                        [
                            {"id": "claude", "bundle_id": "com.custom.claude", "default_enabled": True},
                            {"id": "windsurf", "name": "Windsurf", "bundle_id": "com.exafunction.windsurf"},
                        ]
                    ),
                    encoding="utf-8",
                )
                merged = ms.load_agent_catalog()
                by_id = {a["id"]: a for a in merged}
                self.assertEqual(by_id["claude"]["bundle_id"], "com.custom.claude")
                self.assertTrue(by_id["claude"]["default_enabled"])
                self.assertIn("windsurf", by_id)
                self.assertEqual(by_id["windsurf"]["name"], "Windsurf")

    def test_host_os_name_and_lan_ips(self):
        self.assertIn(ms.host_os_name(), ("macOS", "Windows", "Linux"))
        ips = ms.local_lan_ips()
        for ip in ips:
            self.assertFalse(ip.startswith("127."))
            self.assertFalse(ip.startswith("169.254."))
            self.assertNotIn(":", ip)

    def test_inject_text_deduplicates_client_msg_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist_file = Path(tmp) / "history.json"
            fake_injector = mock.MagicMock()
            fake_injector.inject_target.return_value = SimpleNamespace(
                app_name="Antigravity",
                focus_strategy="ax-focused",
                paste_verified=True,
            )
            with mock.patch.object(ms, "HISTORY_FILE", hist_file):
                state = ms.MobileCompanionState(no_asr=True)
                state.injector = fake_injector
                first = state.inject_text(
                    "antigravity", "你好世界", auto_send=True, client_msg_id="dup-1"
                )
                second = state.inject_text(
                    "antigravity", "你好世界", auto_send=True, client_msg_id="dup-1"
                )
                third = state.inject_text(
                    "antigravity", "第二条", auto_send=True, client_msg_id="dup-2"
                )
                self.assertTrue(first["ok"])
                self.assertFalse(first.get("deduplicated", False))
                self.assertTrue(second["ok"])
                self.assertTrue(second.get("deduplicated"))
                self.assertTrue(third["ok"])
                self.assertFalse(third.get("deduplicated", False))
                self.assertEqual(fake_injector.inject_target.call_count, 2)

    def test_targeted_session_routing_codex_and_antigravity(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist_file = Path(tmp) / "history.json"
            fake_injector = mock.MagicMock()
            fake_injector.inject_target.side_effect = ms.ChatInjectionError(
                "No open window matches", code="window_not_matched"
            )
            with mock.patch.object(ms, "HISTORY_FILE", hist_file):
                state = ms.MobileCompanionState(no_asr=True)
                state.injector = fake_injector
                state._sessions_cache = {
                    "ok": True,
                    "sessions": [
                        {
                            "id": "codex:01a2-thread",
                            "raw_session_id": "01a2-thread",
                            "agent": "codex",
                            "title": "DemoCRM · 检查线上分支",
                            "project": "DemoCRM",
                            "cwd": tmp,
                            "lifecycle": "succeeded",
                            "is_desktop": True,
                        },
                        {
                            "id": "antigravity:conv-busy",
                            "raw_session_id": "conv-busy",
                            "agent": "antigravity",
                            "title": "AI-Passport · 运行中任务",
                            "project": "AI-Passport",
                            "cwd": tmp,
                            "lifecycle": "running",
                            "is_desktop": True,
                        },
                        {
                            "id": "antigravity:conv-idle",
                            "raw_session_id": "conv-idle",
                            "agent": "antigravity",
                            "title": "AgentPager · 钥匙串排查",
                            "project": "AgentPager",
                            "cwd": tmp,
                            "lifecycle": "succeeded",
                            "is_desktop": True,
                        },
                    ],
                }
                state._sessions_fetched_at = 1e18

                # 1a. When Codex Desktop IS running but sidebar lookup misses, NEVER fall back to `codex queue --resume`
                #     (otherwise Codex CLI steals the thread lock and Codex Desktop shows "已在另一个应用中打开")
                fake_injector.inject_target.side_effect = ms.ChatInjectionError(
                    "未在桌面左侧边栏找到该会话", code="session_not_found_in_sidebar"
                )
                with mock.patch.object(state, "_find_cli_binary", return_value="/usr/local/bin/codex"), \
                     mock.patch.object(ms.subprocess, "run") as m_run_blocked:
                    res_blocked = state.inject_text(
                        "codex",
                        "请帮我确认 prod 分支",
                        auto_send=True,
                        target_session_id="codex:01a2-thread",
                    )
                    self.assertFalse(res_blocked["ok"])
                    self.assertEqual(res_blocked["error_code"], "session_not_found_in_sidebar")
                    m_run_blocked.assert_not_called()

                # 1b. Only when Codex Desktop is NOT running, route via `codex queue --thread ... --resume`
                fake_injector.inject_target.side_effect = ms.TargetAppNotRunningError(
                    "Codex Desktop is not running"
                )
                with mock.patch.object(state, "_find_cli_binary", return_value="/usr/local/bin/codex"), \
                     mock.patch.object(ms.subprocess, "run") as m_run:
                    m_run.return_value = SimpleNamespace(returncode=0, stdout="queued", stderr="")
                    res = state.inject_text(
                        "codex",
                        "请帮我确认 prod 分支",
                        auto_send=True,
                        target_session_id="codex:01a2-thread",
                    )
                    self.assertTrue(res["ok"])
                    self.assertEqual(res["focus_strategy"], "codex_queue")
                    self.assertEqual(res["routed_session_id"], "codex:01a2-thread")
                    called_cmd = m_run.call_args[0][0]
                    self.assertEqual(called_cmd[:6], [
                        "/usr/local/bin/codex", "queue", "--thread", "01a2-thread", "--message", "请帮我确认 prod 分支"
                    ])
                    self.assertIn("--resume", called_cmd)

                # 2. Antigravity targeted session passes session_id to desktop sidebar switcher & succeeds when verified
                fake_injector.inject_target.side_effect = None
                fake_injector.inject_target.return_value = SimpleNamespace(
                    app_name="Antigravity",
                    focus_strategy="sidebar_switch:ax_focus",
                    paste_verified=True,
                    window_title="DemoApp Product Name Ideas",
                )
                res_ag_ok = state.inject_text(
                    "antigravity",
                    "查一下钥匙串报错",
                    auto_send=True,
                    target_session_id="antigravity:conv-idle",
                )
                self.assertTrue(res_ag_ok["ok"])
                self.assertEqual(res_ag_ok["focus_strategy"], "sidebar_switch:ax_focus")
                self.assertEqual(res_ag_ok["routed_session_id"], "antigravity:conv-idle")
                self.assertEqual(fake_injector.inject_target.call_args.kwargs.get("session_id"), "conv-idle")

                # 3. Antigravity sidebar switch failure on an idle session MUST return ok=False (never fake success!)
                state._last_sent_to_session.clear()
                fake_injector.inject_target.side_effect = ms.ChatInjectionError(
                    "未在桌面左侧边栏找到该会话", code="session_not_found_in_sidebar"
                )
                res_ag_fail = state.inject_text(
                    "antigravity",
                    "顺便改一下",
                    auto_send=True,
                    target_session_id="antigravity:conv-idle",
                )
                self.assertFalse(res_ag_fail["ok"])
                self.assertEqual(res_ag_fail["error_code"], "session_not_found_in_sidebar")

    def test_upload_auto_cleanup_policy_7d_30d_and_toggle(self):
        import os
        import tempfile
        from pathlib import Path
        from unittest import mock

        now = 1_797_200_000.0
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            up_dir = root / "uploads"
            up_dir.mkdir()
            prefs = root / "desktop_prefs.json"

            def make_file(name: str, age_days: float):
                p = up_dir / name
                p.write_bytes(b"hello-img")
                ts = now - age_days * 86400.0
                os.utime(p, (ts, ts))
                return p

            f_recent = make_file("recent.jpg", 2.0)
            f_10d = make_file("mid_10d.jpg", 10.0)
            f_40d = make_file("old_40d.jpg", 40.0)

            with mock.patch.object(ms, "create_asr", return_value=None):
                state = ms.MobileCompanionState()
            state._upload_dir = up_dir
            state._desktop_prefs_path = prefs

            # Default policy: enabled=True, days=7 -> removes 10d & 40d, keeps 2d
            res7 = state.cleanup_expired_uploads(now_epoch=now)
            self.assertTrue(res7["enabled"])
            self.assertEqual(res7["days"], 7)
            self.assertEqual(res7["removed_count"], 2)
            self.assertTrue(f_recent.exists())
            self.assertFalse(f_10d.exists())
            self.assertFalse(f_40d.exists())

            # Recreate 10d and 40d, switch to 30d -> removes 40d only, keeps 10d & 2d
            f_10d = make_file("mid_10d.jpg", 10.0)
            f_40d = make_file("old_40d.jpg", 40.0)
            res30 = state.update_upload_cleanup_policy(enabled=True, days=30, now_epoch=now)
            self.assertEqual(res30["days"], 30)
            self.assertEqual(res30["removed_count"], 1)
            self.assertTrue(f_10d.exists())
            self.assertFalse(f_40d.exists())

            # Disable auto-cleanup -> keeps even 40d file unless run_now=True
            f_40d = make_file("old_40d.jpg", 40.0)
            res_off = state.update_upload_cleanup_policy(enabled=False, days=30, now_epoch=now)
            self.assertFalse(res_off["enabled"])
            self.assertEqual(res_off["removed_count"], 0)
            self.assertTrue(f_40d.exists())

            # Invalid day choice rejected
            with self.assertRaises(ValueError):
                state.update_upload_cleanup_policy(days=15, now_epoch=now)


class TestComposerQueueVisibility(unittest.TestCase):
    """Regression: WorkBuddy queued messages must stay visible on the phone."""

    def _state(self, lifecycle="succeeded"):
        state = ms.MobileCompanionState(no_asr=True)
        state.injector = None  # no Accessibility calls in unit tests
        state._sessions_cache = {"sessions": [
            {"id": "workbuddy:w1", "agent": "workbuddy", "lifecycle": lifecycle},
            {"id": "antigravity:a1", "agent": "antigravity", "lifecycle": lifecycle},
        ]}
        return state

    def test_app_queued_message_survives_desktop_turn_ending(self):
        state = self._state()
        item = state._record_queued_message("workbuddy", "workbuddy:w1", "帮我继续")
        item["sent_epoch"] = time.time() - 10  # older than the old 4s idle prune
        out = state.get_composer_state("workbuddy", session_id="workbuddy:w1", force=True)
        self.assertEqual([q["text"] for q in out["queued_messages"]], ["帮我继续"])
        # The activity feed reads the aggregate snapshot, not this single-agent call.
        agg = state.get_all_composer_queues()
        self.assertEqual(
            agg["queues_by_agent"]["workbuddy"]["workbuddy:w1"][0]["text"], "帮我继续"
        )

    def test_desktop_ax_preview_still_pruned_when_idle(self):
        state = self._state()
        state._pending_queues = {"workbuddy": [{
            "id": "ax_0", "text": "桌面预览", "source": "desktop",
            "agent": "workbuddy", "session_id": "", "sent_epoch": time.time() - 10,
        }]}
        out = state.get_composer_state("workbuddy", force=True)
        self.assertEqual(out["queues_by_session"], {})

    def test_aggregate_queues_are_isolated_per_agent(self):
        state = self._state()
        state._record_queued_message("workbuddy", "workbuddy:w1", "W")
        state._record_queued_message("antigravity", "antigravity:a1", "A")
        agg = state.get_all_composer_queues()["queues_by_agent"]
        self.assertEqual(set(agg), {"workbuddy", "antigravity"})
        self.assertEqual(agg["workbuddy"]["workbuddy:w1"][0]["text"], "W")
        self.assertEqual(agg["antigravity"]["antigravity:a1"][0]["text"], "A")

    def test_app_queue_expires_after_max_age(self):
        state = self._state("running")
        item = state._record_queued_message("workbuddy", "workbuddy:w1", "旧消息")
        item["sent_epoch"] = time.time() - ms.QUEUE_MAX_AGE_SEC - 5
        self.assertEqual(state.get_all_composer_queues()["queues_by_agent"], {})

    def test_dispatched_queue_item_pruned_when_matching_active_user_prompt(self):
        state = self._state("running")
        state._sessions_cache["sessions"][1]["user_prompt"] = "上一轮正在做的旧任务"
        state._record_queued_message(
            "antigravity",
            "antigravity:a1",
            "但是我觉得你刚才做的这个黄色的方案 B 做得不错，暖阳小鸭的这个方案做得不错。你可以再多做一些方向，我来选看看",
        )
        state._record_queued_message("antigravity", "antigravity:a1", "刚才你做的这个胶囊按钮也不错")
        # Now the desktop Agent dequeues #1 and starts executing it (preview truncated with "...")
        state._sessions_cache["sessions"][1]["user_prompt"] = (
            "但是我觉得你刚才做的这个黄色的方案 B 做得不错，暖阳小鸭的这个方案做得不错..."
        )
        out = state.get_composer_state("antigravity", session_id="antigravity:a1", force=True)
        self.assertEqual([q["text"] for q in out["queued_messages"]], ["刚才你做的这个胶囊按钮也不错"])
        agg = state.get_all_composer_queues()["queues_by_agent"]
        self.assertEqual(
            [q["text"] for q in agg["antigravity"]["antigravity:a1"]],
            ["刚才你做的这个胶囊按钮也不错"],
        )

    def test_aggregate_queues_respect_per_agent_idle_grace(self):
        state = self._state("succeeded")
        wb_item = state._record_queued_message("workbuddy", "workbuddy:w1", "WB 排队")
        ag_item = state._record_queued_message("antigravity", "antigravity:a1", "AG 排队")
        # 30s idle: exceeds Antigravity's 15s adapter grace, still inside WorkBuddy's 120s grace
        wb_item["sent_epoch"] = time.time() - 30
        ag_item["sent_epoch"] = time.time() - 30
        agg = state.get_all_composer_queues()["queues_by_agent"]
        self.assertIn("workbuddy", agg)
        self.assertNotIn("antigravity", agg)


class TestSteerQueueNoDuplicate(unittest.TestCase):
    """Regression: '直接发' on an App-queued message must not send it twice."""

    def _state(self):
        state = ms.MobileCompanionState(no_asr=True)
        state._sessions_cache = {"sessions": []}
        return state

    def test_app_queued_item_only_interrupts_never_reinjects(self):
        state = self._state()
        item = state._record_queued_message("workbuddy", "workbuddy:w1", "同一条消息")
        self.assertEqual(item["source"], "app")
        self.assertTrue(item["injected"])
        fake = mock.Mock()
        fake.steer_queued.return_value = {"ok": False}  # AX steer button unavailable
        fake.stop_generation.return_value = {"ok": True, "message": "已发送停止指令"}
        state.injector = fake
        with mock.patch.object(state, "inject_text", wraps=state.inject_text) as spy:
            res = state.steer_queued_message(
                "workbuddy", queue_id=item["id"], text="同一条消息", session_id="workbuddy:w1"
            )
            self.assertFalse(spy.called, "must not paste the queued text again")
        self.assertTrue(res["ok"])
        self.assertTrue(res.get("steered"))
        fake.stop_generation.assert_called_once()
        self.assertEqual(state.get_all_composer_queues()["queues_by_agent"], {})

    def test_without_stop_capability_still_never_resends(self):
        state = self._state()
        item = state._record_queued_message("workbuddy", "workbuddy:w1", "别发两遍")
        state.injector = SimpleNamespace(steer_queued=lambda bid: {"ok": False})
        with mock.patch.object(state, "inject_text", wraps=state.inject_text) as spy:
            res = state.steer_queued_message("workbuddy", queue_id=item["id"], text="别发两遍")
            self.assertFalse(spy.called)
        self.assertTrue(res["ok"])
        self.assertTrue(res.get("deduplicated"))

    def test_desktop_ax_preview_keeps_original_resend_fallback(self):
        state = self._state()
        qkey = state._composer_queue_key("workbuddy", "workbuddy:w1")
        state._get_pending_queue_store()[qkey] = [{
            "id": "q_desktop", "text": "桌面排队", "agent": "workbuddy",
            "session_id": "workbuddy:w1", "sent_epoch": time.time(), "source": "desktop",
        }]
        state.injector = SimpleNamespace(steer_queued=lambda bid: {"ok": False})
        with mock.patch.object(state, "inject_text", return_value={"ok": True}) as spy:
            res = state.steer_queued_message(
                "workbuddy", queue_id="q_desktop", text="桌面排队", session_id="workbuddy:w1"
            )
            self.assertTrue(spy.called)
        self.assertTrue(res.get("steered"))

    def test_antigravity_app_queued_steer_uses_alt_enter_without_interrupt(self):
        state = self._state()
        item = state._record_queued_message("antigravity", "antigravity:a1", "立即发送测试")
        fake = mock.Mock()
        fake.steer_queued.return_value = {"ok": False}
        state.injector = fake
        with mock.patch.object(state, "inject_text", return_value={"ok": True}) as spy:
            res = state.steer_queued_message(
                "antigravity", queue_id=item["id"], text="立即发送测试", session_id="antigravity:a1"
            )
            spy.assert_called_once()
            self.assertFalse(spy.call_args.kwargs.get("interrupt_first"))
            self.assertEqual(spy.call_args.kwargs.get("submit_shortcut"), "alt+enter")
        self.assertTrue(res["ok"])
        self.assertTrue(res.get("steered"))

    def test_all_other_agents_hosted_steer_uses_enter_without_interrupt(self):
        """Codex, WorkBuddy, WorkBuddy AI, CodeBuddy & Claude Desktop steer immediately via Enter without cancelling."""
        for aid in ("codex", "workbuddy", "workbuddy-ai", "codebuddy", "claude-desktop"):
            state = self._state()
            sid = f"{aid}:s1"
            item = state._record_queued_message(
                aid,
                sid,
                f"直接发-{aid}",
                hosted=True,
                dispatch_payload={"text": f"直接发-{aid}", "target_session_id": sid},
            )
            with mock.patch.object(state, "inject_text", return_value={"ok": True}) as spy:
                res = state.steer_queued_message(
                    aid, queue_id=item["id"], text=f"直接发-{aid}", session_id=sid
                )
                spy.assert_called_once()
                self.assertFalse(spy.call_args.kwargs.get("interrupt_first"), f"{aid} must not cancel before steering")
                self.assertEqual(spy.call_args.kwargs.get("submit_shortcut"), "enter")
            self.assertTrue(res["ok"])
            self.assertTrue(res.get("steered"))

    def test_get_interactive_prompt_uses_adapter_without_name_error(self):
        state = self._state()
        state.injector = None
        res = state.get_interactive_prompt("antigravity", session_id="antigravity:nonexistent-conv")
        self.assertTrue(res.get("ok"))

    def test_http_server_silences_benign_disconnect_and_keeps_real_errors(self):
        srv = object.__new__(ms.VoPortHTTPServer)
        with mock.patch("http.server.ThreadingHTTPServer.handle_error") as super_err:
            try:
                raise ConnectionResetError(54, "Connection reset by peer")
            except ConnectionResetError:
                srv.handle_error(None, ("127.0.0.1", 1234))
            super_err.assert_not_called()

            try:
                raise BrokenPipeError(32, "Broken pipe")
            except BrokenPipeError:
                srv.handle_error(None, ("127.0.0.1", 1234))
            super_err.assert_not_called()

            try:
                raise RuntimeError("unexpected bug")
            except RuntimeError:
                srv.handle_error(None, ("127.0.0.1", 1234))
            super_err.assert_called_once()

    def test_enforce_fd_log_cap_trims_oversized_log_keeping_newest_lines(self):
        import os
        import tempfile

        with tempfile.TemporaryFile(mode="w+b") as tf:
            # Write 20 KB of numbered lines, cap at 8 KB keeping newest 3 KB
            for i in range(400):
                tf.write(f"line-{i:04d} " + ("x" * 40) + "\n".encode().decode() if False else f"line-{i:04d} {'x'*40}\n".encode("utf-8"))
            tf.flush()
            self.assertGreater(os.fstat(tf.fileno()).st_size, 8192)

            trimmed = ms.enforce_fd_log_cap(tf.fileno(), max_bytes=8192, keep_bytes=3072)
            self.assertTrue(trimmed)
            new_size = os.fstat(tf.fileno()).st_size
            self.assertLessEqual(new_size, 4096)

            tf.seek(0)
            content = tf.read().decode("utf-8", errors="replace")
            self.assertIn("[voport] log trimmed", content)
            self.assertIn("line-0399", content)
            self.assertNotIn("line-0001", content)

            # Second call below cap must be a no-op
            self.assertFalse(ms.enforce_fd_log_cap(tf.fileno(), max_bytes=8192, keep_bytes=3072))

    def test_host_managed_queue_cancel_and_auto_dispatch_fifo(self):
        state = self._state()
        state._sessions_cache = {"sessions": [
            {"id": "antigravity:a1", "agent": "antigravity", "lifecycle": "running", "title": "测试会话"},
        ]}
        fake = mock.Mock()
        fake.inject_target.return_value = SimpleNamespace(
            app_name="Antigravity", focus_strategy="sidebar_switch", paste_verified=True, window_title="测试会话"
        )
        state.injector = fake

        # 1. Enqueue 2 messages while running -> MUST be held in host queue (NOT injected prematurely!)
        r1 = state.inject_text("antigravity", "第一条排队", auto_send=True, target_session_id="antigravity:a1")
        r2 = state.inject_text("antigravity", "第二条排队", auto_send=True, target_session_id="antigravity:a1")
        self.assertTrue(r1["ok"] and r1.get("hosted_queue"))
        self.assertTrue(r2["ok"] and r2.get("hosted_queue"))
        fake.inject_target.assert_not_called()

        # Desktop server UI summary lists both items
        summary = state.get_local_queues_summary()
        self.assertEqual(summary["count"], 2)
        self.assertEqual([it["text"] for it in summary["items"]], ["第一条排队", "第二条排队"])

        # 2. User taps '×' to cancel #1 -> permanently removed, NEVER sent!
        state._clear_queued_messages("antigravity", "antigravity:a1", queue_id=r1["queued_item"]["id"])
        self.assertEqual([it["text"] for it in state.get_local_queues_summary()["items"]], ["第二条排队"])

        # 3. Session finishes -> 1st idle poll debounces (does NOT dispatch prematurely),
        #    2nd consecutive idle poll dispatches ONLY #2 (never #1!) with require_idle=True
        state._sessions_cache["sessions"][0]["lifecycle"] = "succeeded"
        with mock.patch.object(state, "get_sessions", return_value=state._sessions_cache):
            first_poll = state.dispatch_due_hosted_queues()
            self.assertEqual(first_poll, [])
            fake.inject_target.assert_not_called()
            dispatched = state.dispatch_due_hosted_queues()
        self.assertEqual(len(dispatched), 1)
        self.assertTrue(dispatched[0]["ok"])
        fake.inject_target.assert_called_once()
        self.assertEqual(fake.inject_target.call_args.kwargs.get("text"), "第二条排队")
        self.assertTrue(fake.inject_target.call_args.kwargs.get("require_idle"))
        self.assertEqual(state.get_local_queues_summary()["count"], 0)
        # Auto-dispatching a hosted queue item must NOT duplicate it in mobile_history
        ag_hist = [h["text"] for h in state.get_history().get("antigravity", [])]
        self.assertEqual(ag_hist.count("第二条排队"), 1)

    def test_host_managed_queue_requeues_when_desktop_still_busy_and_post_send_grace(self):
        from chat_injector import ChatInjectionError
        state = self._state()
        state._sessions_cache = {"sessions": [
            {"id": "codex:c1", "raw_session_id": "c1", "agent": "codex", "lifecycle": "succeeded", "title": "演示会话"},
        ]}
        fake = mock.Mock()
        fake.inject_target.return_value = SimpleNamespace(
            app_name="Codex", focus_strategy="sidebar_switch", paste_verified=True, window_title="ChatGPT"
        )
        state.injector = fake

        # 1. First message sends immediately (session idle), recording post-send grace window
        r0 = state.inject_text("codex", "第一条指令", auto_send=True, target_session_id="codex:c1")
        self.assertTrue(r0["ok"] and not r0.get("hosted_queue"))
        self.assertEqual(fake.inject_target.call_count, 1)

        # 2. Rapid follow-up within 3s grace window MUST be held in host queue even if cache still says succeeded
        r1 = state.inject_text("codex", "紧跟的排队指令", auto_send=True, target_session_id="codex:c1")
        self.assertTrue(r1["ok"] and r1.get("hosted_queue"))
        self.assertEqual(fake.inject_target.call_count, 1)

        # 3. Expire post-send grace, but desktop injector reports target_session_busy -> MUST re-queue at head!
        state._last_sent_to_session.clear()
        fake.inject_target.side_effect = ChatInjectionError("仍在生成", code="target_session_busy", copied_to_clipboard=False)
        with mock.patch.object(state, "get_sessions", return_value=state._sessions_cache):
            self.assertEqual(state.dispatch_due_hosted_queues(), [])
            res_busy = state.dispatch_due_hosted_queues()
        self.assertEqual(res_busy, [])
        self.assertEqual(state.get_local_queues_summary()["count"], 1)
        self.assertEqual(state.get_local_queues_summary()["items"][0]["text"], "紧跟的排队指令")

        # 4. Once desktop is truly idle, next 2 polls dispatch cleanly
        fake.inject_target.side_effect = None
        fake.inject_target.return_value = SimpleNamespace(
            app_name="Codex", focus_strategy="sidebar_switch", paste_verified=True, window_title="ChatGPT"
        )
        with mock.patch.object(state, "get_sessions", return_value=state._sessions_cache):
            self.assertEqual(state.dispatch_due_hosted_queues(), [])
            dispatched = state.dispatch_due_hosted_queues()
        self.assertEqual(len(dispatched), 1)
        self.assertTrue(dispatched[0]["ok"])
        self.assertEqual(state.get_local_queues_summary()["count"], 0)

    def test_pair_info_selects_preferred_host_and_windows_injector_accepts_deeplink(self):
        import cli_discovery as cd
        import win_injector as wi
        state = self._state()
        with mock.patch.object(ms, "local_lan_ips", return_value=["192.168.1.10", "192.168.1.20", "100.64.0.10"]):
            p_default = state.pair_info(8768)
            self.assertEqual(p_default["selected_host"], "192.168.1.10")
            self.assertIn("http://192.168.1.10:8768/m/", p_default["web_url"])
            p_alt = state.pair_info(8768, preferred_host="100.64.0.10")
            self.assertEqual(p_alt["selected_host"], "100.64.0.10")
            self.assertIn("http://100.64.0.10:8768/m/", p_alt["web_url"])

        # Verify WindowsChatInjector.inject_target accepts deeplink_url and project_hint without TypeError
        fake_backend = mock.Mock()
        fake_backend.enum_windows.return_value = [
            wi.WindowInfo(hwnd=1, pid=100, title="ChatGPT", process_name="Codex.exe")
        ]
        fake_backend.focus_window.return_value = True
        fake_backend.get_foreground_window.return_value = 1
        fake_backend.get_window_pid.return_value = 100
        fake_backend.get_clipboard_text.return_value = ""
        win_inj = wi.WindowsChatInjector(backend=fake_backend, sleep_fn=lambda _: None)
        res = win_inj.inject_target(
            bundle_id="com.openai.codex",
            agent_name="Codex",
            text="测试 Windows 定向发送",
            auto_send=True,
            session_id="01a2-test",
            deeplink_url="codex://threads/01a2-test",
            project_hint="AI-Passport",
        )
        self.assertEqual(res.agent_name, "Codex")
        self.assertIn("dsh", cd._WIN_REGISTRY_KEYWORDS)
        self.assertIn("dsh", cd._WIN_APP_EXE_NAMES)

    def test_host_managed_queue_steer_pops_and_interrupts_once(self):
        state = self._state()
        state._sessions_cache = {"sessions": [
            {"id": "antigravity:a1", "agent": "antigravity", "lifecycle": "running", "title": "测试会话"},
        ]}
        fake = mock.Mock()
        fake.inject_target.return_value = SimpleNamespace(
            app_name="Antigravity", focus_strategy="sidebar_switch", paste_verified=True, window_title="测试会话"
        )
        state.injector = fake

        r1 = state.inject_text("antigravity", "插队消息", auto_send=True, target_session_id="antigravity:a1")
        fake.inject_target.assert_not_called()

        steer_res = state.steer_queued_message(
            "antigravity", queue_id=r1["queued_item"]["id"], text="插队消息", session_id="antigravity:a1"
        )
        self.assertTrue(steer_res["ok"] and steer_res.get("steered"))
        fake.inject_target.assert_called_once()
        self.assertFalse(fake.inject_target.call_args.kwargs.get("interrupt_first"))
        self.assertEqual(fake.inject_target.call_args.kwargs.get("submit_shortcut"), "alt+enter")
        self.assertEqual(state.get_local_queues_summary()["count"], 0)
        # Double-tap on same queue_id is deduplicated and never injects a second time
        dup_res = state.steer_queued_message(
            "antigravity", queue_id=r1["queued_item"]["id"], text="插队消息", session_id="antigravity:a1"
        )
        self.assertTrue(dup_res["ok"] and dup_res.get("deduplicated"))
        fake.inject_target.assert_called_once()

    def test_client_tracking_revoke_persistence_and_unrevoke(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            state = self._state()
            state.quota_store = ms.quota_store.QuotaStore(db_path=Path(td) / "voport.db")
            state._revoked_clients_path = Path(td) / "revoked_clients.json"
            state._known_clients_path = Path(td) / "known_clients.json"
            state._revoked_clients = set()
            state._connected_clients = {}

            state.record_connected_client("and_phone1", "Demo Phone A", "192.0.2.11")
            state.record_connected_client("and_phone2", "Demo Phone B", "192.0.2.12")
            summary = state.get_local_clients_summary()
            self.assertEqual(len(summary["clients"]), 2)
            self.assertFalse(state.is_client_revoked("and_phone1"))

            # Revoke Demo Phone A -> persisted on disk, Demo Phone B unaffected
            after = state.revoke_client("and_phone1")
            self.assertTrue(state.is_client_revoked("and_phone1"))
            self.assertFalse(state.is_client_revoked("and_phone2"))
            self.assertEqual([c["client_id"] for c in after["clients"]], ["and_phone2"])

            # Survives restart (reload from disk)
            reloaded = state._load_revoked_clients()
            self.assertIn("and_phone1", reloaded)

            # Re-scanning fresh QR code calls unrevoke_client -> access restored
            state.unrevoke_client("and_phone1")
            self.assertFalse(state.is_client_revoked("and_phone1"))


class _ScriptedWbipcChannel:
    """Minimal WBIPC broker double that answers with real HMAC proofs."""

    def __init__(self, ticket, endpoint, summary, break_proof=False):
        self.ticket = ticket
        self.endpoint = endpoint
        self.summary = summary
        self.break_proof = break_proof
        self.sent = []
        self.server_nonce = "server-nonce-abc"
        self.client_nonce = ""

    def send(self, obj):
        self.sent.append(obj)

    def recv(self):
        last = self.sent[-1]
        kind = last.get("type")
        if kind == "session_hello":
            self.client_nonce = last["client_nonce"]
            proof = workbuddy_usage._proof(
                self.ticket, "server", self.endpoint, self.client_nonce, self.server_nonce
            )
            return {
                "type": "session_challenge",
                "protocol": 1,
                "server_nonce": self.server_nonce,
                "server_proof": "tampered" if self.break_proof else proof,
            }
        if kind == "session_prove":
            expected = workbuddy_usage._proof(
                self.ticket, "client", self.endpoint, self.client_nonce, self.server_nonce
            )
            if last.get("client_proof") != expected:
                return {"type": "session_hello_error", "code": "auth_failed"}
            return {"type": "session_hello_ack", "protocol": 1}
        rid = last.get("id")
        method = last.get("method")
        if method == "broker/ListPipes":
            return {"jsonrpc": "2.0", "id": rid, "result": {"pipes": ["wb.request"]}}
        if method == "broker/GetPipe":
            return {"jsonrpc": "2.0", "id": rid, "result": {"channel": "c:wb.request", "methods": ["http.fetch"]}}
        if method == "c:wb.request/http.fetch":
            body = {"code": 0, "data": self.summary}
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "status": 200,
                    "body_b64": base64.b64encode(json.dumps(body).encode()).decode(),
                },
            }
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": "E_BAD_REQUEST"}}

    def close(self):
        pass


BILLING_SAMPLE = {
    "TotalCredits": "343.16000023",
    "SubscriptionPackageName": "体验版",
    "IsPaidUser": False,
    "CreditGroups": [
        {"Kind": "plan_base", "Name": "套餐基础积分", "CycleTotalCapacity": "500",
         "CycleRemainCapacity": "43.16", "CycleUsedCapacity": "456.84"},
        {"Kind": "benefit", "Name": "平台奖励积分", "CycleTotalCapacity": "300",
         "CycleRemainCapacity": "300", "CycleUsedCapacity": "0"},
    ],
}


class TestWorkBuddyCredits(unittest.TestCase):
    """Regression: the phone quota page must show WorkBuddy's real credit balance."""

    def test_parse_summary(self):
        out = workbuddy_usage._parse_summary(BILLING_SAMPLE)
        self.assertTrue(out["ok"])
        self.assertEqual(out["credits"], 343.16)
        self.assertEqual(out["credits_total"], 800.0)
        self.assertEqual(out["credits_used"], 456.84)
        self.assertEqual(out["remaining_pct"], 42.9)
        self.assertEqual(out["plan"], "体验版")
        self.assertEqual(len(out["groups"]), 2)
        self.assertEqual(out["groups"][0]["name"], "套餐基础积分")

    def test_parse_summary_rejects_missing_or_invalid_balance(self):
        with self.assertRaises(workbuddy_usage.WorkBuddyUsageError):
            workbuddy_usage._parse_summary({"SubscriptionPackageName": "体验版"})
        with self.assertRaises(workbuddy_usage.WorkBuddyUsageError):
            workbuddy_usage._parse_summary({"TotalCredits": "n/a"})

    def test_fetch_summary_full_handshake(self):
        ch = _ScriptedWbipcChannel("ticket-xyz", "/tmp/wb.sock", BILLING_SAMPLE)
        with mock.patch.object(workbuddy_usage, "_endpoint_info", return_value=("/tmp/wb.sock", "ticket-xyz")), \
             mock.patch.object(workbuddy_usage, "_FrameChannel", return_value=ch):
            data = workbuddy_usage._fetch_summary()
        self.assertEqual(data["TotalCredits"], "343.16000023")
        self.assertEqual(ch.sent[0]["type"], "session_hello")
        self.assertEqual(ch.sent[0]["ticket_id"], workbuddy_usage._ticket_id("ticket-xyz"))
        self.assertEqual(ch.sent[-1]["params"]["path"], "/billing/meter/get-user-resource-summary")
        self.assertEqual(json.loads(base64.b64decode(ch.sent[-1]["params"]["body_b64"])), {})

    def test_fetch_summary_rejects_untrusted_endpoint(self):
        ch = _ScriptedWbipcChannel("ticket-xyz", "/tmp/wb.sock", BILLING_SAMPLE, break_proof=True)
        with mock.patch.object(workbuddy_usage, "_endpoint_info", return_value=("/tmp/wb.sock", "ticket-xyz")), \
             mock.patch.object(workbuddy_usage, "_FrameChannel", return_value=ch):
            with self.assertRaises(workbuddy_usage.WorkBuddyUsageError):
                workbuddy_usage._fetch_summary()

    def test_read_credits_degrades_to_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            snap = Path(td) / "last_workbuddy_credits.json"
            snap.write_text(json.dumps({"ok": True, "credits": 123.45, "plan": "体验版"}), encoding="utf-8")
            with mock.patch.object(workbuddy_usage, "_snapshot_path", return_value=snap), \
                 mock.patch.object(workbuddy_usage, "_fetch_summary", side_effect=RuntimeError("boom")):
                out = workbuddy_usage.read_workbuddy_credits(force=True)
            self.assertEqual(out["credits"], 123.45)
            self.assertTrue(out["stale"])
            self.assertIn("boom", out["error"])

    def test_read_credits_without_snapshot_is_neutral(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(workbuddy_usage, "_snapshot_path", return_value=Path(td) / "none.json"), \
                 mock.patch.object(workbuddy_usage, "_fetch_summary", side_effect=RuntimeError("boom")):
                out = workbuddy_usage.read_workbuddy_credits(force=True)
            self.assertFalse(out["ok"])
            self.assertIsNone(out["credits"])

    def test_get_quotas_includes_workbuddy(self):
        state = ms.MobileCompanionState(no_asr=True)
        with tempfile.TemporaryDirectory() as td:
            state._quota_disk_path = Path(td) / "last_quotas.json"
            with mock.patch.object(state, "_read_codex_live", return_value={"ok": True}), \
                 mock.patch.object(state, "_read_antigravity_live", return_value={"ok": True}), \
                 mock.patch.object(state, "_read_workbuddy_live", return_value={"ok": True, "credits": 343.16}):
                out = state.get_quotas(force=True)
        self.assertTrue(out["ok"])
        self.assertEqual(out["workbuddy"]["credits"], 343.16)
        self.assertEqual(state._last_wb["credits"], 343.16)
        self.assertEqual(ms.empty_workbuddy_quota()["credits"], None)

    def test_find_apk_path(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            apk = root / "android" / "build" / "voport.apk"
            apk.parent.mkdir(parents=True)
            apk.write_bytes(b"0" * 200_000)
            with mock.patch.object(ms, "ROOT", root):
                self.assertEqual(ms.find_apk_path(), apk)

    def test_load_persisted_quotas_restores_workbuddy(self):
        state = ms.MobileCompanionState(no_asr=True)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "last_quotas.json"
            path.write_text(json.dumps({
                "ok": True, "codex": {"ok": True}, "antigravity": {"ok": True},
                "workbuddy": {"ok": True, "credits": 88.5},
            }), encoding="utf-8")
            state._quota_disk_path = path
            state._load_persisted_quotas()
        self.assertEqual(state._last_wb["credits"], 88.5)
        self.assertEqual(state._quota_cache["workbuddy"]["credits"], 88.5)

    def test_web_pwa_pair_info_and_manifest(self):
        state = ms.MobileCompanionState(no_asr=True, auth_token="secret-tok-123")
        info = state.pair_info(8768)
        self.assertTrue(info["ok"])
        self.assertIn("/m/#pair_code=vpcode_", info["web_url"])
        self.assertNotIn("secret-tok-123", info["web_url"])
        self.assertNotIn("secret-tok-123", info["uri"])
        self.assertIn("os=", info["web_url"])
        self.assertIn("hosts=", info["web_url"])
        self.assertIn("<svg", info["web_svg"])
        manifest = json.loads(ms._build_web_app_manifest().decode("utf-8"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"], "/m/")
        web_dir = ms._resolve_web_app_dir()
        self.assertIsNotNone(web_dir)
        self.assertTrue((web_dir / "index.html").is_file())

    def test_stop_composer_generation_forwards_session_context_all_agents(self):
        """Regression: stopping a task must forward session_id + session_title across ALL agents and clear queues."""
        calls = []

        class _TargetedStopInjector:
            def stop_generation(self, bundle_id, session_id="", session_title=""):
                calls.append((bundle_id, session_id, session_title))
                return {"ok": True, "message": "已停止当前桌面任务", "strategy": "ax_stop_button"}

        state = ms.MobileCompanionState(no_asr=True)
        state.injector = _TargetedStopInjector()
        for agent_key in ("antigravity", "codex", "claude", "workbuddy", "workbuddy-ai", "dsh"):
            calls.clear()
            res = state.stop_composer_generation(
                agent_key=agent_key,
                session_id=f"sess-{agent_key}-01",
                session_title=f"Target {agent_key} Session",
            )
            self.assertTrue(res["ok"], f"stop_composer_generation failed for {agent_key}")
            self.assertEqual(res["strategy"], "ax_stop_button")
            self.assertEqual(len(calls), 1)
            _, sid, stitle = calls[0]
            self.assertEqual(sid, f"sess-{agent_key}-01")
            self.assertEqual(stitle, f"Target {agent_key} Session")

        # Legacy 1-arg injector fallback must not raise TypeError
        legacy_calls = []

        class _LegacyStopInjector:
            def stop_generation(self, bundle_id):
                legacy_calls.append(bundle_id)
                return {"ok": True, "message": "ok", "strategy": "key_escape"}

        state.injector = _LegacyStopInjector()
        res_legacy = state.stop_composer_generation("codex", session_id="s1", session_title="t1")
        self.assertTrue(res_legacy["ok"])
        self.assertEqual(len(legacy_calls), 1)

    def test_localhost_csrf_blocks_cross_origin_and_null_origin_mutations(self):
        # Cross-site browser Origin / null Origin / Sec-Fetch-Site: cross-site must be rejected
        self.assertFalse(
            ms.is_localhost_request(
                "127.0.0.1",
                {"Host": "127.0.0.1:8768", "Origin": "https://evil.example"},
                require_same_origin=True,
            )
        )
        self.assertFalse(
            ms.is_localhost_request(
                "127.0.0.1",
                {"Host": "127.0.0.1:8768", "Origin": "null"},
                require_same_origin=True,
            )
        )
        self.assertFalse(
            ms.is_localhost_request(
                "127.0.0.1",
                {"Host": "127.0.0.1:8768", "Sec-Fetch-Site": "cross-site"},
                require_same_origin=True,
            )
        )
        self.assertFalse(
            ms.is_localhost_request(
                "127.0.0.1",
                {"Host": "127.0.0.1:8768", "Referer": "https://evil.example/attack"},
                require_same_origin=True,
            )
        )
        # Same-origin desktop console and headerless local CLI/tests still pass
        self.assertTrue(
            ms.is_localhost_request(
                "127.0.0.1",
                {"Host": "127.0.0.1:8768", "Origin": "http://127.0.0.1:8768", "Sec-Fetch-Site": "same-origin"},
                require_same_origin=True,
            )
        )
        self.assertTrue(
            ms.is_localhost_request(
                "127.0.0.1",
                {"Host": "127.0.0.1:8768"},
                require_same_origin=True,
            )
        )

    def test_reply_media_svg_sets_sandbox_csp_and_upload_mode_0600(self):
        import http.client
        import os
        import stat
        import threading

        with tempfile.TemporaryDirectory() as td:
            state = ms.MobileCompanionState(no_asr=True, auth_token="tok-svg-test")
            state.quota_store = ms.quota_store.QuotaStore(db_path=Path(td) / "voport.db")
            state._revoked_clients_path = Path(td) / "revoked_clients.json"
            state._known_clients_path = Path(td) / "known_clients.json"
            state._revoked_clients = set()
            state._connected_clients = {}
            state._upload_dir = Path(td) / "uploads"
            pair_info = state.pair_info(8768)
            ex = state.exchange_pair_code(pair_info["pair_code"], client_id="svg_dev", client_name="SVG Test", ip="127.0.0.1")
            dev_tok = ex["device_token"]
            up = state.save_uploaded_bytes("xss.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', mime="image/svg+xml")
            svg_path = Path(up["path"])
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(svg_path.stat().st_mode), 0o600)

            handler_cls = ms.make_handler(state, 0)
            srv = ms.VoPortHTTPServer(("127.0.0.1", 0), handler_cls)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", f"/api/reply-media?path={svg_path}", headers={"X-VoPort-Token": dev_tok})
                resp = conn.getresponse()
                resp.read()
                self.assertEqual(resp.status, 200)
                self.assertIn("sandbox", (resp.getheader("Content-Security-Policy") or "").lower())
                self.assertIn("attachment", (resp.getheader("Content-Disposition") or "").lower())
                self.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff")

                # Live POST CSRF check against /api/pair-rotate
                conn2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn2.request(
                    "POST",
                    "/api/pair-rotate",
                    body=b"{}",
                    headers={
                        "Host": f"127.0.0.1:{port}",
                        "Origin": "https://evil.example",
                        "Content-Type": "application/json",
                    },
                )
                r2 = conn2.getresponse()
                r2.read()
                self.assertEqual(r2.status, 403)
                self.assertEqual(state.auth_token, "tok-svg-test")
            finally:
                srv.shutdown()
                srv.server_close()

    def test_onetime_pair_code_per_device_token_and_true_revocation(self):
        with tempfile.TemporaryDirectory() as td:
            state = ms.MobileCompanionState(no_asr=True, auth_token="master-secret-xyz")
            state.quota_store = ms.quota_store.QuotaStore(db_path=Path(td) / "voport.db")
            state._revoked_clients_path = Path(td) / "revoked_clients.json"
            state._known_clients_path = Path(td) / "known_clients.json"
            state._revoked_clients = set()
            state._connected_clients = {}

            # Regression: client_version is strictly sanitized (strips control/HTML/BiDi chars)
            # and URL-encoded '+' in client_name decodes to spaces.
            state.record_connected_client(
                "and_real1", "Pixel+7+Pro", "192.168.61.1", client_version="v1.5.0 (b299)<script>\r\n\u202e"
            )
            # Follow-up request without client_version preserves the last known sanitized version
            state.record_connected_client("and_real1", "Pixel 7 Pro", "192.168.61.1")
            self.assertEqual(state._connected_clients["and_real1"]["client_name"], "Pixel 7 Pro")
            self.assertEqual(state._connected_clients["and_real1"]["client_version"], "v1.5.0 (b299)script")
            summary_v = state.get_local_clients_summary()
            self.assertEqual(summary_v["clients"][0]["client_version"], "v1.5.0 (b299)script")
            # Custom alias persists across reconnects and clears when empty
            renamed = state.rename_client("and_real1", "我的主力机")
            self.assertEqual(renamed["clients"][0]["custom_name"], "我的主力机")
            state.record_connected_client("and_real1", "Pixel 7 Pro", "192.168.61.1")
            self.assertEqual(state.get_local_clients_summary()["clients"][0]["custom_name"], "我的主力机")
            cleared = state.rename_client("and_real1", "")
            self.assertEqual(cleared["clients"][0]["custom_name"], "")
            state._connected_clients.clear()

            # Legacy shared master token MUST be rejected by default (independent vpdev_ tokens only)
            ok_legacy, st_legacy, code_legacy, _ = state.verify_request_token(
                "master-secret-xyz", client_id="legacy_dev", ip="192.168.1.50"
            )
            self.assertFalse(ok_legacy)
            self.assertEqual(st_legacy, 401)
            self.assertEqual(code_legacy, "invalid_token")

            # 1. Issue two separate one-time pair_codes for Phone A and Phone B
            info_a = state.pair_info(8768)
            code_a = info_a["pair_code"]
            ex_a = state.exchange_pair_code(code_a, client_id="phone_a", client_name="Phone A", ip="192.168.1.10")
            self.assertTrue(ex_a["ok"])
            self.assertEqual(state.get_local_clients_summary()["pair_consumed_seq"], 1)
            tok_a = ex_a["device_token"]
            self.assertTrue(tok_a.startswith("vpdev_"))

            # Reusing the same QR screenshot pair_code MUST fail immediately
            replay = state.exchange_pair_code(code_a, client_id="phone_a", client_name="Phone A", ip="192.168.1.10")
            self.assertFalse(replay["ok"])
            self.assertEqual(replay["error_code"], "pair_code_invalid")

            info_b = state.pair_info(8768)
            ex_b = state.exchange_pair_code(info_b["pair_code"], client_id="phone_b", client_name="Phone B", ip="192.168.1.11")
            self.assertTrue(ex_b["ok"])
            tok_b = ex_b["device_token"]
            self.assertNotEqual(tok_a, tok_b)

            # Both independent tokens authenticate cleanly
            ok_a, st_a, _, _ = state.verify_request_token(tok_a, client_id="phone_a", ip="192.168.1.10")
            ok_b, st_b, _, _ = state.verify_request_token(tok_b, client_id="phone_b", ip="192.168.1.11")
            self.assertTrue(ok_a and st_a == 200)
            self.assertTrue(ok_b and st_b == 200)

            # 2. Revoke Phone A -> Phone A is permanently blocked EVEN WITH spoofed/empty client_id,
            #    while Phone B keeps working uninterrupted!
            state.revoke_client("phone_a")
            ok_a2, st_a2, code_a2, _ = state.verify_request_token(tok_a, client_id="spoofed_new_id", ip="192.168.1.10")
            self.assertFalse(ok_a2)
            self.assertEqual(st_a2, 403)
            self.assertEqual(code_a2, "device_revoked")

            ok_a3, _, _, _ = state.verify_request_token(tok_a, client_id="", ip="192.168.1.10")
            self.assertFalse(ok_a3)

            ok_b2, st_b2, _, _ = state.verify_request_token(tok_b, client_id="phone_b", ip="192.168.1.11")
            self.assertTrue(ok_b2 and st_b2 == 200)

            # 3. Separate IP rate-limit buckets:
            #    (a) Stale-token 401 flood blocks auth bucket, NOT /api/pair-exchange bucket
            nat_ip = "192.168.1.99"
            for _ in range(10):
                state.verify_request_token("wrong-token", ip=nat_ip)
            allowed, retry_after = state.check_auth_rate_limit(nat_ip)
            self.assertFalse(allowed)
            self.assertGreater(retry_after, 0)

            #    (b) Valid QR scan on same NAT IP succeeds immediately & clears auth bucket
            info_c = state.pair_info(8768)
            good_ex = state.exchange_pair_code(
                info_c["pair_code"], client_id="phone_c", client_name="Phone C", ip=nat_ip
            )
            self.assertTrue(good_ex["ok"])
            self.assertTrue(good_ex["device_token"].startswith("vpdev_"))
            allowed_after, _ = state.check_auth_rate_limit(nat_ip)
            self.assertTrue(allowed_after)

            #    (c) Brute-forcing /api/pair-exchange triggers its own bucket BEFORE lookup (5 fails -> 429)
            brute_ip = "192.168.1.200"
            for _ in range(5):
                r_bad = state.exchange_pair_code("vpcode_wrong_guess", client_id="x", ip=brute_ip)
                self.assertEqual(r_bad.get("status"), 401)
            info_d = state.pair_info(8768)
            # Even a valid pair_code from the brute-forcing IP is blocked at the gate with 429
            blocked_ex = state.exchange_pair_code(info_d["pair_code"], client_id="x", ip=brute_ip)
            self.assertFalse(blocked_ex["ok"])
            self.assertEqual(blocked_ex.get("status"), 429)
            # And the valid pair_code was NOT consumed because rate-limit ran BEFORE lookup!
            still_valid = state.exchange_pair_code(info_d["pair_code"], client_id="phone_d", ip="192.168.1.201")
            self.assertTrue(still_valid["ok"])


class TestDesktopConsoleAndCrossPlatformSmoke(unittest.TestCase):
    """Smoke regressions for adopted desktop console, tray, updater & clipboard-free injector features."""

    def test_desktop_pair_console_ux_and_security_invariants(self):
        root = Path(__file__).resolve().parent
        html = (root / "pair_console.html").read_text(encoding="utf-8")
        tray = (root / "tray_app.py").read_text(encoding="utf-8")

        # 5th sidebar tab About & Updates; zero-idle frosted QR expiry overlay; auto-refresh on pair
        self.assertIn('id="view-about"', html)
        self.assertIn('id="qr-expired-mask"', html)
        self.assertIn("pair_consumed_seq", html)

        # Device list: hover IP tooltip, inline rename endpoint, version pill
        self.assertIn("/api/local-clients/rename", html)
        self.assertIn("client-ver-tag", html)
        self.assertIn("row.title = tipParts.join", html)

        # Settings: Auto (Recommended) ASR source, Open Uploads Folder, clickable Agent footer
        self.assertIn('value="auto"', html)
        self.assertIn("/api/open-uploads", html)
        self.assertIn("/api/local-agents/launch", html)

        # No redundant "打开日志目录" in tray menu; no legacy disable-token button or Codex multi-account row delete
        self.assertNotIn("打开日志目录", tray)
        self.assertNotIn("data-del-cx-row", html)
        self.assertNotIn("/api/pair-disable", html)

    def test_clipboard_free_injection_and_macos_updater_invariants(self):
        root = Path(__file__).resolve().parent
        swift = (root / "macos_injector.swift").read_text(encoding="utf-8")
        win = (root / "win_injector.py").read_text(encoding="utf-8")
        upd = (root / "updater.py").read_text(encoding="utf-8")

        # macOS clipboard-free direct Unicode injection (prevents stale clipboard cross-posting)
        self.assertIn("func typeUnicodeFast(", swift)
        self.assertIn("keyboardSetUnicodeString", swift)

        # Windows WorkBuddy-app.exe + UIA composer focus + clipboard-free KEYEVENTF_UNICODE (Issue #9)
        self.assertIn("WorkBuddy-app.exe", win)
        self.assertIn("def _try_uia_focus_composer(", win)
        self.assertIn("KEYEVENTF_UNICODE", win)

        # macOS auto-updater quits old VoPort.app before replacing bundle with ditto & relaunching
        self.assertIn('ditto "$MNT/VoPort.app" "/Applications/VoPort.app.new"', upd)
        self.assertIn('open -n "/Applications/VoPort.app"', upd)

        # macOS model-pill matcher must reject permission/approval banner buttons (e.g. "Allow Claude to read and...")
        self.assertIn('"allow "', swift)
        self.assertIn('"to read and"', swift)

    def test_workbuddy_models_skips_cache_when_injector_disables_model_switch(self):
        from unittest.mock import MagicMock, patch

        state = ms.MobileCompanionState(no_asr=True)
        state.injector = MagicMock()
        state.injector.supports_model_switch = False
        state.injector.list_models.return_value = {
            "ok": False,
            "currentModel": "",
            "models": [],
            "message": "Windows 端暂不支持读取桌面模型列表",
        }
        with patch.object(
            ms.MobileCompanionState,
            "_read_workbuddy_models_from_cache",
            return_value=[{"name": "GLM-5.1", "selected": False}, {"name": "Kimi-K2.5", "selected": False}],
        ) as mock_cache:
            res = state.list_composer_models("workbuddy", refresh=True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["models"], [])
        self.assertIn("Windows", res["error"])
        mock_cache.assert_not_called()

    def test_head_request_serves_web_app_static_assets(self):
        import http.client
        import threading

        with tempfile.TemporaryDirectory() as td:
            state = ms.MobileCompanionState(no_asr=True, auth_token="tok-head-test")
            state.quota_store = ms.quota_store.QuotaStore(db_path=Path(td) / "voport.db")
            state._revoked_clients_path = Path(td) / "revoked_clients.json"
            state._known_clients_path = Path(td) / "known_clients.json"
            state._revoked_clients = set()
            state._connected_clients = {}
            state._upload_dir = Path(td) / "uploads"

            handler_cls = ms.make_handler(state, 0)
            srv = ms.VoPortHTTPServer(("127.0.0.1", 0), handler_cls)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("HEAD", "/m/vendor/jsQR.js")
                resp = conn.getresponse()
                body = resp.read()
                self.assertEqual(resp.status, 200)
                self.assertIn("javascript", resp.getheader("Content-Type") or "")
                self.assertGreater(int(resp.getheader("Content-Length") or "0"), 0)
                self.assertEqual(body, b"")
                conn.close()

                conn2 = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn2.request("HEAD", "/m/../../etc/passwd")
                resp2 = conn2.getresponse()
                resp2.read()
                self.assertEqual(resp2.status, 404)
                conn2.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_opencode_new_session_returns_flag_and_no_blind_fallback(self):
        from adapters.opencode import OpenCodeAdapter

        with tempfile.TemporaryDirectory() as td:
            state = ms.MobileCompanionState(no_asr=True, auth_token="tok-oc-test")
            state.quota_store = ms.quota_store.QuotaStore(db_path=Path(td) / "voport.db")
            state._revoked_clients_path = Path(td) / "revoked_clients.json"
            state._known_clients_path = Path(td) / "known_clients.json"
            state._revoked_clients = set()
            state._connected_clients = {}
            state._upload_dir = Path(td) / "uploads"
            state._sessions_cache = {
                "sessions": [],
                "agent_projects": {
                    "opencode": [{"name": "AI-Passport", "cwd": "/tmp/AI-Passport", "updated_at_epoch": 1.0}]
                },
            }
            fake_inj = mock.MagicMock()
            state.injector = fake_inj

            with (
                mock.patch.object(OpenCodeAdapter, "discover_service_url", return_value="http://127.0.0.1:49999"),
                mock.patch.object(OpenCodeAdapter, "create_session", return_value={"ok": True, "session_id": "ses_new_1"}) as mock_create,
                mock.patch.object(OpenCodeAdapter, "send_prompt", return_value={"ok": True}) as mock_send,
            ):
                res = state.inject_text(
                    "opencode",
                    "hello project",
                    auto_send=True,
                    new_session=True,
                    project_name="AI-Passport",
                    project_cwd=None,
                )
            self.assertTrue(res["ok"])
            self.assertTrue(res["new_session"])
            self.assertEqual(res["routed_session_id"], "opencode:ses_new_1")
            self.assertEqual(res["routed_label"], "AI-Passport")
            mock_create.assert_called_once_with(directory="/tmp/AI-Passport")
            mock_send.assert_called_once()
            fake_inj.inject_text.assert_not_called()

            # API error must NOT fall through to desktop AX injector.
            with (
                mock.patch.object(OpenCodeAdapter, "discover_service_url", return_value="http://127.0.0.1:49999"),
                mock.patch.object(OpenCodeAdapter, "create_session", return_value={"ok": False, "error": "boom"}),
            ):
                err_res = state.inject_text(
                    "opencode",
                    "should fail cleanly",
                    auto_send=True,
                    new_session=True,
                    project_name="AI-Passport",
                    project_cwd="/tmp/AI-Passport",
                )
            self.assertFalse(err_res["ok"])
            self.assertEqual(err_res["error_code"], "opencode_api_error")
            fake_inj.inject_text.assert_not_called()

    def test_opencode_form_reply_handles_null_indices_and_0_based_matching(self):
        from adapters.opencode import OpenCodeAdapter

        with tempfile.TemporaryDirectory() as td:
            state = ms.MobileCompanionState(no_asr=True, auth_token="tok-form-test")
            state.quota_store = ms.quota_store.QuotaStore(db_path=Path(td) / "voport.db")
            state._revoked_clients_path = Path(td) / "revoked_clients.json"
            state._known_clients_path = Path(td) / "known_clients.json"
            state._revoked_clients = set()
            state._connected_clients = {}
            state._upload_dir = Path(td) / "uploads"

            fake_pending = {
                "found": True,
                "source": "opencode_form",
                "session_id": "ses_f1",
                "form_id": "form_99",
                "kind": "choice",
                "title": "Web Search",
                "questions": [
                    {
                        "index": 0,
                        "id": "provider",
                        "field_type": "string",
                        "is_multi_select": False,
                        "options": [
                            {"index": 0, "label": "Allow Exa", "value": "exa"},
                            {"index": 1, "label": "Other", "value": "other"},
                            {"index": 2, "label": "Disable", "value": "none"},
                        ],
                    },
                    {
                        "index": 1,
                        "id": "remember",
                        "field_type": "boolean",
                        "is_multi_select": False,
                        "options": [
                            {"index": 0, "label": "Yes", "value": "true"},
                            {"index": 1, "label": "No", "value": "false"},
                        ],
                    },
                ],
            }
            with (
                mock.patch.object(OpenCodeAdapter, "find_pending_prompt", return_value=fake_pending),
                mock.patch.object(OpenCodeAdapter, "reply_form", return_value={"ok": True}) as mock_reply,
            ):
                # Must not raise TypeError when legacy client sends null option_indices
                res = state.respond_interactive_prompt(
                    "opencode",
                    action="select",
                    option_indices=[None],
                    answers=[
                        {"option_indices": [None, 2], "option_labels": ["Disable"]},
                        {"option_indices": [1], "option_labels": ["No"]},
                    ],
                    session_id="opencode:ses_f1",
                )
            self.assertTrue(res["ok"])
            mock_reply.assert_called_once_with(
                session_id="ses_f1",
                form_id="form_99",
                answer={"provider": "none", "remember": False},
            )


if __name__ == "__main__":
    unittest.main()
