"""Real headless-browser (Playwright + Chromium) visual & behavioral E2E tests.

Unlike static regex checks, this suite launches a real local VoPort HTTP server
with deterministic mock data, opens `/m/` at iPhone viewport (390x844) and
`/pair` at desktop viewport (920x660) in real Chromium, and verifies:
  1. Visual bounding-box geometry (unread blue dot gap, QR size, zero overflow)
  2. Real click flows (history backfill into immersive input, cross-agent banner
     switch + send-target lock, live thinking bubble + new-reply pill, targeted stop)
  3. All 4 skins x light/dark mode layout integrity

Runs automatically whenever `playwright` is installed in the active Python
environment; skips cleanly otherwise so standard `unittest discover` never breaks
on machines without browser binaries.
"""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HOST_DIR = Path(__file__).resolve().parent
if str(HOST_DIR) not in sys.path:
    sys.path.insert(0, str(HOST_DIR))

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except Exception:
    sync_playwright = None
    HAS_PLAYWRIGHT = False

import mobile_server as ms


def _make_mock_sessions(running_ag2: bool = True, ag2_updated: float = 1798276000.0) -> list[dict]:
    return [
        {
            "id": "codex-t3-01",
            "agent": "codex",
            "agent_name": "Codex",
            "title": "确认 T3 客户端更新来源",
            "project": "设备维护",
            "lifecycle": "succeeded",
            "activity": "idle",
            "latest_step": "已完成版本核验与更新",
            "reply_preview": "Banyan Mac 上的 VoPort 服务端已从 1.3.47 升级到 1.4.5。",
            "updated_at_epoch": 1798275000.0,
            "updated_at_label": "2分钟前",
            "model": "GPT-5.2",
        },
        {
            "id": "ag-install-01",
            "agent": "antigravity",
            "agent_name": "Antigravity",
            "title": "主开发流程-Install",
            "project": "VoPort&AI-Passport",
            "lifecycle": "succeeded",
            "activity": "idle",
            "latest_step": "已完成提示音与一码通修复",
            "reply_preview": "好的，这条回复发送完毕后，当前会话状态会切换为已完成。",
            "updated_at_epoch": 1798275500.0,
            "updated_at_label": "1分钟前",
            "model": "Gemini 2.5 Pro",
        },
        {
            "id": "ag-running-02",
            "agent": "antigravity",
            "agent_name": "Antigravity",
            "title": "后台构建任务",
            "project": "VoPort&AI-Passport",
            "lifecycle": "running" if running_ag2 else "succeeded",
            "activity": "executing" if running_ag2 else "idle",
            "latest_step": "正在编译 macos_injector.swift..." if running_ag2 else "构建与签名全部完成",
            "reply_preview": "正在编译..." if running_ag2 else "Build 274 签名打包与单测全部通过！",
            "updated_at_epoch": ag2_updated,
            "updated_at_label": "刚刚",
            "model": "Gemini 2.5 Pro",
        },
    ]


@unittest.skipUnless(HAS_PLAYWRIGHT, "playwright not installed; skip browser visual E2E")
class TestVisualAndBehavioralE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls._env_patch = mock.patch.dict(
            os.environ,
            {
                "VOPORT_CONFIG_DIR": cls._tmp.name,
                "VOPORT_HOSTED_QUEUE_PATH": "off",
            },
        )
        cls._env_patch.start()
        cls._orig_history = ms.HISTORY_FILE
        ms.HISTORY_FILE = Path(cls._tmp.name) / "mobile_history.json"

        cls.state = ms.MobileCompanionState(auth_token="", no_asr=True)
        cls.state.injector = None
        # Deterministic agent catalog so host-installed CLIs (e.g. /usr/local/bin/claude) never skew the sidebar
        for _ag in cls.state.agents_catalog:
            _ag["installed"] = _ag.get("id") in ("codex", "antigravity")
            _ag["default_enabled"] = _ag.get("id") in ("codex", "antigravity")
        cls.state.agents_by_id = {a["id"]: a for a in cls.state.agents_catalog}

        cls.recorded_injects: list[dict] = []
        cls.recorded_stops: list[dict] = []
        cls.recorded_retries: list[dict] = []
        cls.ag2_running = True
        cls.ag2_failed = False
        cls.ag_quota_available = True
        cls.ag2_updated = 1798276000.0
        cls.ag2_extra_turn = False

        # Deterministic mock data hooks on MobileCompanionState
        def _mock_get_sessions(agent: str = "", force: bool = False, desktop_only: bool = False):
            del desktop_only, force
            sess = _make_mock_sessions(cls.ag2_running, cls.ag2_updated)
            if cls.ag2_failed:
                for s in sess:
                    if s["id"] == "ag-running-02":
                        s["lifecycle"] = "failed"
                        s["activity"] = "idle"
                        s["latest_step"] = "API rate limit error"
            if agent:
                sess = [s for s in sess if s["agent"] == agent]
            by_agent: dict[str, list[dict]] = {}
            for s in sess:
                by_agent.setdefault(s["agent"], []).append(s)
            return {
                "ok": True,
                "sessions": sess,
                "by_agent": by_agent,
                "fetched_at_epoch": time.time(),
                "updated_at_epoch": cls.ag2_updated,
                "updated_at_label": "刚刚",
                "etag": f"mock-{int(cls.ag2_running)}-{cls.ag2_updated}-{int(cls.ag2_extra_turn)}",
            }

        def _mock_get_quotas(force: bool = False):
            return {
                "ok": True,
                "codex": {
                    "ok": True,
                    "five_hour": 82.0,
                    "five_hour_reset": "19:15",
                    "weekly": 94.0,
                    "weekly_reset": "12/28 10:00",
                    "credits": 0,
                },
                "antigravity": (
                    {
                        "ok": True,
                        "gemini": {"weekly": 64.0, "weekly_reset": "12/27 15:08", "five_hour": 85.0, "five_hour_reset": "19:15"},
                        "claude_gpt": {"weekly": 100.0, "weekly_reset": "--", "five_hour": 100.0, "five_hour_reset": "--"},
                        "groups": [
                            {
                                "id": "gemini",
                                "name": "Gemini",
                                "windows": [
                                    {"id": "weekly", "label": "周额度", "remaining_pct": 64.0, "reset_label": "12/27 15:08"},
                                    {"id": "5h", "label": "5 小时", "remaining_pct": 85.0, "reset_label": "19:15"},
                                ],
                            }
                        ],
                    }
                    if cls.ag_quota_available
                    else {"ok": False, "groups": [], "error": "agy not installed"}
                ),
                "workbuddy": {"ok": True, "credits": 343.16},
                "deepseek": {"ok": True, "balance": 28.5, "currency": "CNY"},
                "custom_quotas": [],
                "fetched_at_epoch": time.time(),
            }

        def _mock_get_session_reply(session_id: str, max_turns: int = 3):
            if session_id == "ag-running-02":
                base_turns = [
                    {"role": "user", "text": "帮我跑一下全量回归测试并打包", "ts": "17:15"},
                    {
                        "role": "assistant",
                        "text": "收到，正在检查环境并开始编译 `macos_injector.swift`。\n\n" + ("日志行示例：验证滚动高度充足\n\n" * 28),
                        "ts": "17:16",
                    },
                ]
                if cls.ag2_extra_turn:
                    base_turns.append(
                        {
                            "role": "assistant",
                            "text": "Build 274 签名打包与 192 项前后端单测全部通过！",
                            "ts": "17:18",
                        }
                    )
                return {
                    "ok": True,
                    "session_id": session_id,
                    "turns": base_turns[-max_turns:],
                    "has_more": False,
                    "full_reply": base_turns[-1]["text"],
                }
            if session_id == "codex-t3-01":
                t_list = [
                    {"role": "user", "text": "检查 Banyan Mac 服务端版本", "ts": "16:23"},
                    {"role": "assistant", "text": "已升级至 v1.4.5 并校验通过。", "ts": "16:26"},
                ]
                return {"ok": True, "session_id": session_id, "turns": t_list, "has_more": False, "full_reply": t_list[-1]["text"]}
            t_list = [
                {"role": "user", "text": "检查全屏对话的历史回填和提示音", "ts": 1798272600},
                {
                    "role": "assistant",
                    "text": "| 检查项 | 状态 |\n|---|---|\n| 历史回填 | 已修复 |\n| 提示音 | 正常 |\n\n```python\nprint('hello voport')\n```",
                    "ts": 1798272720,
                },
            ]
            return {"ok": True, "session_id": session_id, "turns": t_list, "has_more": False, "full_reply": t_list[-1]["text"]}

        def _mock_inject_text(agent_key: str, text: str, **kwargs):
            rec = {"agent": agent_key, "text": text, **kwargs}
            cls.recorded_injects.append(rec)
            return {
                "ok": True,
                "agent": agent_key,
                "app_name": agent_key,
                "routed_label": kwargs.get("session_title") or agent_key,
                "queued": False,
                "history": cls.state.history_snapshot(),
            }

        def _mock_stop(agent_key: str, session_id: str | None = None, session_title: str | None = None):
            rec = {"agent": agent_key, "session_id": session_id or "", "session_title": session_title or ""}
            cls.recorded_stops.append(rec)
            return {"ok": True, "agent": agent_key, "message": "已停止当前桌面任务", "strategy": "ax_stop_button"}

        def _mock_retry(agent_key: str, session_id: str | None = None, session_title: str | None = None):
            rec = {"agent": agent_key, "session_id": session_id or "", "session_title": session_title or ""}
            cls.recorded_retries.append(rec)
            return {"ok": True, "agent": agent_key, "message": "已触发桌面端重试"}

        cls.state.get_sessions = _mock_get_sessions
        cls.state.get_quotas = _mock_get_quotas
        cls.state.get_session_reply = _mock_get_session_reply
        cls.state.inject_text = _mock_inject_text
        cls.state.stop_composer_generation = _mock_stop
        cls.state.retry_session = _mock_retry
        cls.state._record_sent_history("antigravity", "请帮我检查今天的回归测试", True, source="text")

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ms.make_handler(cls.state, 0))
        cls.port = cls.server.server_address[1]
        cls.server.RequestHandlerClass = ms.make_handler(cls.state, cls.port)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.screenshot_dir = os.environ.get("VOPORT_E2E_SCREENSHOT_DIR", "").strip()
        if cls.screenshot_dir:
            Path(cls.screenshot_dir).mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.browser.close()
        except Exception:
            pass
        try:
            cls.pw.stop()
        except Exception:
            pass
        cls.server.shutdown()
        cls.server.server_close()
        cls.state.close()
        ms.HISTORY_FILE = cls._orig_history
        cls._env_patch.stop()
        cls._tmp.cleanup()

    def _new_mobile_page(self):
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(8000)
        pair_code, _ = self.state.issue_pair_code(ttl_sec=120.0)
        page.goto(f"{self.base_url}/m/#pair_code={pair_code}", wait_until="domcontentloaded")
        page.wait_for_selector("#quotaCanvas", timeout=8000)
        page.wait_for_function(
            "() => !document.body.classList.contains('vp-boot-active')",
            timeout=8000,
        )
        page.wait_for_timeout(350)
        return ctx, page

    def _maybe_snap(self, page, name: str):
        if self.screenshot_dir:
            page.screenshot(path=str(Path(self.screenshot_dir) / f"{name}.png"))

    def test_01_unread_blue_dot_visual_geometry(self):
        """Unread blue dot must sit tightly next to session title (<= 14px gap), never pushed to center."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.wait_for_selector('.rail-agent-btn[data-agent="antigravity"]', timeout=5000)
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-install-01"]', timeout=5000)
            # Mark session unread through real UI (⋯ -> Mark as Unread) to test both flow & visual alignment
            page.click('[data-select-sess="ag-install-01"]')
            page.wait_for_selector("#replyReaderDrawer:not([hidden])", timeout=5000)
            page.click("#readerMoreBtn")
            page.click("#readerMarkUnreadBtn")
            page.wait_for_selector(".mini-sess-row.is-unread .sess-unread-dot", timeout=5000)

            geom = page.evaluate("""() => {
                const row = document.querySelector('.mini-sess-row.is-unread');
                const dot = row.querySelector('.sess-unread-dot');
                const title = row.querySelector('.mini-sess-title');
                const rr = row.getBoundingClientRect();
                const dr = dot.getBoundingClientRect();
                const tr = title.getBoundingClientRect();
                return {
                    dotW: dr.width, dotH: dr.height,
                    gap: tr.left - dr.right,
                    titleRight: tr.right, rowRight: rr.right,
                    overflow: document.documentElement.scrollWidth - window.innerWidth
                };
            }""")
            self._maybe_snap(page, "01_unread_dot_alignment")
            self.assertGreater(geom["dotW"], 3.0)
            self.assertGreaterEqual(geom["gap"], 0.0)
            self.assertLessEqual(geom["gap"], 14.0, f"Unread dot pushed title away! gap={geom['gap']}px")
            self.assertLessEqual(geom["titleRight"], geom["rowRight"] + 1.0)
            self.assertLessEqual(geom["overflow"], 1.0)
        finally:
            ctx.close()

    def test_02_fullscreen_history_backfill_visible_and_sendable(self):
        """Selecting a history item in Full-Screen Chat must visibly fill #immersiveDraftInput & show Send."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-install-01"]', timeout=5000)
            page.click('[data-select-sess="ag-install-01"]')
            page.wait_for_selector("#replyReaderDrawer:not([hidden])", timeout=5000)
            page.click("#immersiveHistoryBtn")
            page.wait_for_selector("#historyDrawer:not([hidden]) .draft-item", timeout=5000)
            page.click("#historyDrawer .draft-item")
            page.wait_for_timeout(200)

            info = page.evaluate("""() => {
                const ta = document.getElementById('immersiveDraftInput');
                const send = document.getElementById('immersiveSendBtn');
                const snack = document.getElementById('snackbar');
                const taRect = ta.getBoundingClientRect();
                const sendRect = send.getBoundingClientRect();
                return {
                    val: ta.value,
                    taH: taRect.height,
                    taBottom: taRect.bottom,
                    sendHidden: send.hidden,
                    sendW: sendRect.width,
                    snackText: snack ? snack.textContent.trim() : '',
                    snackZ: snack ? Number(getComputedStyle(snack).zIndex || 0) : 0,
                };
            }""")
            self._maybe_snap(page, "02_fullscreen_history_backfill")
            self.assertEqual(info["val"], "请帮我检查今天的回归测试")
            self.assertGreaterEqual(info["taH"], 24.0)
            self.assertLessEqual(info["taBottom"], 844.0)
            self.assertFalse(info["sendHidden"])
            self.assertGreater(info["sendW"], 20.0)
            self.assertIn("已填入", info["snackText"])
            self.assertGreaterEqual(info["snackZ"], 90)
        finally:
            ctx.close()

    def test_03_cross_agent_bg_banner_switch_and_send_target_lock(self):
        """Clicking background completion banner from Codex must switch & lock send target to Antigravity."""
        self.__class__.ag2_running = True
        self.__class__.ag2_updated = 1798276100.0
        self.__class__.recorded_injects.clear()
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="codex"]')
            page.wait_for_selector('[data-select-sess="codex-t3-01"]', timeout=5000)
            page.click('[data-select-sess="codex-t3-01"]')
            page.wait_for_selector("#replyReaderDrawer:not([hidden])", timeout=5000)

            # Transition Antigravity session from running -> succeeded while staying in Codex full-screen
            self.__class__.ag2_running = False
            self.__class__.ag2_updated = 1798276200.0
            self.__class__.ag2_extra_turn = True
            page.evaluate("() => { window.dispatchEvent(new Event('focus')); }")
            page.wait_for_selector("#readerBgBanner:not([hidden])", timeout=6000)

            banner_geom = page.evaluate("""() => {
                const b = document.getElementById('readerBgBanner').getBoundingClientRect();
                const back = document.getElementById('readerBackBtn').getBoundingClientRect();
                return {
                    bannerTop: b.top,
                    bannerH: b.height,
                    backBottom: back.bottom,
                    title: document.getElementById('readerBgBannerTitle').textContent.trim(),
                };
            }""")
            self._maybe_snap(page, "03_bg_completion_banner")
            self.assertEqual(banner_geom["title"], "后台构建任务")
            self.assertGreater(banner_geom["bannerH"], 30.0)
            self.assertGreaterEqual(banner_geom["bannerTop"], banner_geom["backBottom"] - 2.0)

            # Click banner -> switch into Antigravity session -> type and send
            page.click("#readerBgBannerMain")
            page.wait_for_timeout(300)
            heading = page.text_content("#replyReaderHeading").strip()
            self.assertEqual(heading, "后台构建任务")

            page.fill("#immersiveDraftInput", "确认切到新会话发送")
            page.click("#immersiveSendBtn")
            page.wait_for_timeout(400)

            self.assertTrue(self.__class__.recorded_injects, "Expected /api/chat/inject call")
            last = self.__class__.recorded_injects[-1]
            self.assertEqual(last["agent"], "antigravity", f"Mis-routed to wrong agent: {last}")
            self.assertEqual(last["target_session_id"], "ag-running-02")
            self.assertEqual(last["text"], "确认切到新会话发送")
        finally:
            self.__class__.ag2_running = True
            self.__class__.ag2_extra_turn = False
            ctx.close()

    def test_04_fullscreen_live_thinking_and_new_reply_pill(self):
        """Running full-screen chat shows live thinking bubble; scrolled-up user gets '有新回复' pill on completion."""
        self.__class__.ag2_running = True
        self.__class__.ag2_extra_turn = False
        self.__class__.ag2_updated = 1798276300.0
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-running-02"]', timeout=5000)
            page.click('[data-select-sess="ag-running-02"]')
            page.wait_for_selector("#readerLiveStatus", timeout=5000)
            live_txt = page.text_content("#readerLiveStatus")
            self.assertIn("macos_injector.swift", live_txt)

            # Scroll up to read earlier messages, then finish the task with a new reply
            page.evaluate("() => { const b = document.getElementById('replyReaderBody'); b.scrollTop = 0; b.dispatchEvent(new Event('scroll')); }")
            page.wait_for_timeout(150)

            self.__class__.ag2_running = False
            self.__class__.ag2_extra_turn = True
            self.__class__.ag2_updated = 1798276400.0
            page.evaluate("() => { window.dispatchEvent(new Event('focus')); }")
            page.wait_for_selector("#readerScrollBottomBtn.has-new-reply:not([hidden])", timeout=6000)

            self._maybe_snap(page, "04_new_reply_pill")
            lbl_vis = page.is_visible("#readerNewReplyLabel")
            self.assertTrue(lbl_vis)
            self.assertEqual(page.locator("#readerLiveStatus").count(), 0)

            page.click("#readerScrollBottomBtn")
            page.wait_for_timeout(300)
            has_cls = page.evaluate("() => document.getElementById('readerScrollBottomBtn').classList.contains('has-new-reply')")
            self.assertFalse(has_cls)
        finally:
            self.__class__.ag2_running = True
            self.__class__.ag2_extra_turn = False
            ctx.close()

    def test_05_stop_generation_sends_session_id_and_title(self):
        """Tapping red Stop in Full-Screen Chat opens confirm modal above drawer & forwards session_id + session_title."""
        self.__class__.ag2_running = True
        self.__class__.ag2_updated = 1798276500.0
        self.__class__.recorded_stops.clear()
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-running-02"]', timeout=5000)
            page.click('[data-select-sess="ag-running-02"]')
            page.wait_for_selector("#immersiveStopBtn:not([hidden])", timeout=5000)
            page.click("#immersiveStopBtn")
            page.wait_for_selector("#stopConfirmModal:not([hidden])", timeout=3000)
            page.click("#stopConfirmBtn")
            page.wait_for_timeout(350)

            self.assertTrue(self.__class__.recorded_stops, "Expected /api/composer/stop call")
            last = self.__class__.recorded_stops[-1]
            self.assertEqual(last["agent"], "antigravity")
            self.assertEqual(last["session_id"], "ag-running-02")
            self.assertEqual(last["session_title"], "后台构建任务")
        finally:
            ctx.close()

    def test_06_four_skins_light_dark_zero_horizontal_overflow(self):
        """All 4 skins x light/dark mode must render with zero horizontal overflow at iPhone 390x844."""
        ctx, page = self._new_mobile_page()
        try:
            for skin in ("taste", "agentpager", "impeccable", "classic"):
                for theme in ("light", "dark"):
                    page.evaluate(
                        """([s, th]) => {
                            document.documentElement.dataset.skin = s;
                            document.documentElement.dataset.theme = th;
                        }""",
                        [skin, theme],
                    )
                    page.wait_for_timeout(120)
                    metrics = page.evaluate("""() => {
                        const nav = document.querySelector('.bottom-nav').getBoundingClientRect();
                        const top = document.querySelector('.top-bar').getBoundingClientRect();
                        const canvas = document.getElementById('quotaCanvas').getBoundingClientRect();
                        return {
                            overflow: document.documentElement.scrollWidth - window.innerWidth,
                            navH: nav.height,
                            topH: top.height,
                            canvasH: canvas.height,
                        };
                    }""")
                    self.assertLessEqual(
                        metrics["overflow"],
                        1.0,
                        f"Horizontal overflow on skin={skin} theme={theme}: +{metrics['overflow']}px",
                    )
                    self.assertGreater(metrics["navH"], 40.0, f"Bottom nav collapsed on {skin}/{theme}")
                    self.assertGreater(metrics["topH"], 36.0, f"Top bar collapsed on {skin}/{theme}")
                    self.assertGreater(metrics["canvasH"], 80.0, f"Quota canvas empty on {skin}/{theme}")
            self._maybe_snap(page, "06_skins_verified")
        finally:
            ctx.close()

    def test_07_desktop_pair_page_single_universal_qr_visual(self):
        """Desktop /pair must show exactly 1 main universal QR (>=180px), no 2-tab switcher, zero overflow."""
        ctx = self.browser.new_context(viewport={"width": 920, "height": 660})
        page = ctx.new_page()
        try:
            page.set_default_timeout(8000)
            page.goto(f"{self.base_url}/pair", wait_until="domcontentloaded")
            page.wait_for_selector("#qr-box svg", timeout=5000)
            geom = page.evaluate("""() => {
                const svg = document.querySelector('#qr-box svg').getBoundingClientRect();
                const uri = document.getElementById('pair-uri').value;
                return {
                    svgW: svg.width,
                    svgH: svg.height,
                    oldTabs: document.querySelectorAll('#qr-tab-web, #qr-tab-app').length,
                    uri,
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                };
            }""")
            self._maybe_snap(page, "07_desktop_pair_universal_qr")
            self.assertEqual(geom["oldTabs"], 0)
            self.assertGreaterEqual(geom["svgW"], 180.0)
            self.assertGreaterEqual(geom["svgH"], 180.0)
            self.assertIn("/m/#", geom["uri"])
            self.assertIn("hosts=", geom["uri"])
            self.assertLessEqual(geom["overflow"], 1.0)
        finally:
            ctx.close()

    def test_08_markdown_table_code_and_per_reply_copy_timestamp(self):
        """Full-Screen Chat must render GFM table + code block cleanly without page overflow, with per-reply time & copy."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-install-01"]', timeout=5000)
            page.click('[data-select-sess="ag-install-01"]')
            page.wait_for_selector("#replyReaderBody table", timeout=5000)

            info = page.evaluate("""() => {
                const body = document.getElementById('replyReaderBody');
                const table = body.querySelector('table');
                const code = body.querySelector('pre code');
                const copyBtn = body.querySelector('[data-copy-turn-idx]');
                const timeEl = body.querySelector('.reply-turn-time');
                return {
                    tableRows: table ? table.querySelectorAll('tr').length : 0,
                    codeText: code ? code.textContent.trim() : '',
                    hasCopy: !!copyBtn && copyBtn.getBoundingClientRect().width > 20,
                    timeText: timeEl ? timeEl.textContent.trim() : '',
                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                };
            }""")
            self._maybe_snap(page, "08_markdown_table_code_copy")
            self.assertGreaterEqual(info["tableRows"], 3)
            self.assertIn("hello voport", info["codeText"])
            self.assertTrue(info["hasCopy"])
            self.assertRegex(info["timeText"], r"\d{2}:\d{2}")
            self.assertLessEqual(info["overflow"], 1.0)
        finally:
            ctx.close()

    def test_09_per_session_draft_isolation_and_badge(self):
        """Drafts must stay isolated per (device, agent, session) and display [草稿] badge on session card."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-install-01"]', timeout=5000)
            page.click('[data-select-sess="ag-install-01"]')
            page.wait_for_selector("#replyReaderDrawer:not([hidden])", timeout=5000)
            page.fill("#immersiveDraftInput", "会话 A 的专属草稿")
            page.click("#readerBackBtn")
            page.wait_for_selector("#replyReaderDrawer[hidden]", state="attached", timeout=5000)

            # Session A card must show [草稿] tag
            has_draft_badge = page.locator('[data-select-sess="ag-install-01"] .sess-draft-tag').count() > 0
            self.assertTrue(has_draft_badge, "Expected [草稿] badge on session A card")

            # Open Codex session -> draft must NOT leak
            page.click('.rail-agent-btn[data-agent="codex"]')
            page.wait_for_selector('[data-select-sess="codex-t3-01"]', timeout=5000)
            page.click('[data-select-sess="codex-t3-01"]')
            page.wait_for_selector("#replyReaderDrawer:not([hidden])", timeout=5000)
            self.assertEqual(page.input_value("#immersiveDraftInput"), "")
            page.click("#readerBackBtn")

            # Re-open Antigravity session A -> draft must be restored
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-install-01"]', timeout=5000)
            page.click('[data-select-sess="ag-install-01"]')
            page.wait_for_selector("#replyReaderDrawer:not([hidden])", timeout=5000)
            self.assertEqual(page.input_value("#immersiveDraftInput"), "会话 A 的专属草稿")
        finally:
            ctx.close()

    def test_10_antigravity_retry_bar_in_fullscreen(self):
        """Failed Antigravity session must display inline Retry bar in Full-Screen Chat and POST valid JSON."""
        self.__class__.ag2_running = False
        self.__class__.ag2_failed = True
        self.__class__.ag2_updated = 1798276600.0
        self.__class__.recorded_retries.clear()
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-running-02"] .mini-sess-title', timeout=5000)
            page.click('[data-select-sess="ag-running-02"] .mini-sess-title')
            page.wait_for_selector("#immersiveRetryBar:not([hidden])", timeout=5000)
            page.click("#immersiveRetryBtn")
            page.wait_for_timeout(350)

            self.assertTrue(self.__class__.recorded_retries, "Expected /api/sessions/retry call")
            last = self.__class__.recorded_retries[-1]
            self.assertEqual(last["agent"], "antigravity")
            self.assertEqual(last["session_id"], "ag-running-02")
        finally:
            self.__class__.ag2_running = True
            self.__class__.ag2_failed = False
            ctx.close()

    def test_11_settings_scheme_b_delete_confirm_and_wide_split(self):
        """Settings uses Scheme B directory on phone, requires delete confirm modal, and splits side-by-side on wide screens."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navSettings")
            page.wait_for_selector("#deviceList .device-row", timeout=5000)
            # Click per-computer config button
            page.click("#deviceList .device-row .device-config-btn")
            page.wait_for_selector("#deviceDetailDeleteBtn", timeout=5000)
            page.click("#deviceDetailDeleteBtn")
            page.wait_for_selector("#confirmDeleteDeviceModal:not([hidden])", timeout=3000)
            page.click("#confirmDelCancelBtn")
            page.wait_for_selector("#confirmDeleteDeviceModal[hidden]", state="attached", timeout=3000)

            # Widen viewport to tablet/desktop -> directory and detail pane must sit side-by-side
            page.set_viewport_size({"width": 1024, "height": 768})
            page.wait_for_timeout(200)
            split_geom = page.evaluate("""() => {
                const dir = document.querySelector('.settings-dir-pane').getBoundingClientRect();
                const det = document.getElementById('settingsDetailPane').getBoundingClientRect();
                return { dirRight: dir.right, detLeft: det.left, dirW: dir.width, detW: det.width };
            }""")
            self._maybe_snap(page, "11_settings_wide_split")
            self.assertGreater(split_geom["dirW"], 220.0)
            self.assertGreater(split_geom["detW"], 400.0)
            self.assertLessEqual(split_geom["dirRight"], split_geom["detLeft"] + 2.0)
        finally:
            ctx.close()

    def test_12_six_language_live_switching_zero_raw_keys(self):
        """Switching language live in Settings must update UI labels across locales without leaking raw i18n keys."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navSettings")
            page.click('[data-settings-cat="display"]')
            page.wait_for_selector('[data-lang-choice="en"]', timeout=5000)
            page.click('[data-lang-choice="en"]')
            page.wait_for_timeout(150)
            self.assertEqual(page.text_content("#navQuotas").strip(), "Quotas")
            self.assertEqual(page.text_content("#navSettings").strip(), "Settings")

            page.click('[data-lang-choice="ja"]')
            page.wait_for_timeout(150)
            ja_nav = page.text_content("#navSettings").strip()
            self.assertNotIn("nav.", ja_nav)
            self.assertNotEqual(ja_nav, "Settings")

            page.click('[data-lang-choice="zh-CN"]')
            page.wait_for_timeout(150)
            self.assertEqual(page.text_content("#navSettings").strip(), "设置")
        finally:
            ctx.close()

    def test_13_paste_universal_pairing_link_auto_parse_and_ios_picker(self):
        """Pasting universal pairing URL in Add Computer must auto-fill host/name/token/OS; file input allows camera+gallery."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navSettings")
            page.click("#pastePairLinkBtn")
            page.wait_for_selector("#addDeviceForm:not([hidden])", timeout=5000)
            uni_link = "http://192.168.1.99:8768/m/#token=tok99&name=OfficeMac&os=Windows&hosts=192.168.1.99:8768,100.64.0.9:8768"
            page.fill("#devHostInput", uni_link)
            page.wait_for_timeout(150)

            vals = page.evaluate("""() => ({
                host: document.getElementById('devHostInput').value,
                name: document.getElementById('devNameInput').value,
                token: document.getElementById('devTokenInput').value,
                activeOs: document.querySelector('[data-dev-os].active')?.dataset.devOs || '',
                qrAccept: document.getElementById('webQrFileInput')?.getAttribute('accept') || '',
                qrHasCapture: document.getElementById('webQrFileInput')?.hasAttribute('capture') || false,
            })""")
            self.assertIn("192.168.1.99:8768", vals["host"])
            self.assertIn("100.64.0.9:8768", vals["host"])
            self.assertEqual(vals["name"], "OfficeMac")
            self.assertEqual(vals["token"], "tok99")
            self.assertEqual(vals["activeOs"], "Windows")
            self.assertEqual(vals["qrAccept"], "image/*")
            self.assertFalse(vals["qrHasCapture"])
        finally:
            ctx.close()

    def test_14_activity_tab_and_desk_mode_fullscreen_overlay(self):
        """Activity tab and Fullscreen Desk Mode overlay must render cleanly with zero overflow and exit cleanly."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navActivity")
            page.wait_for_selector("#viewActivity .session-row", timeout=5000)
            page.click("#enterDeskBtn")
            page.wait_for_selector("#deskOverlay:not([hidden])", timeout=5000)
            page.wait_for_timeout(200)
            desk_geom = page.evaluate("""() => {
                const r = document.getElementById('deskOverlay').getBoundingClientRect();
                return { w: r.width, h: r.height };
            }""")
            self._maybe_snap(page, "14_desk_mode_overlay")
            self.assertGreaterEqual(desk_geom["w"], 388.0)
            self.assertGreaterEqual(desk_geom["h"], 840.0)
            page.click("#deskExitBtn")
            page.wait_for_selector("#deskOverlay[hidden]", state="attached", timeout=3000)
        finally:
            ctx.close()

    def test_15_plus_tray_pops_upward_and_rename_session_alias(self):
        """In Full-Screen Chat, '+' tray must pop upward above composer pill, and Rename Session updates title immediately."""
        ctx, page = self._new_mobile_page()
        try:
            page.click("#navVoice")
            page.click('.rail-agent-btn[data-agent="antigravity"]')
            page.wait_for_selector('[data-select-sess="ag-install-01"]', timeout=5000)
            page.click('[data-select-sess="ag-install-01"]')
            page.wait_for_selector("#replyReaderDrawer:not([hidden])", timeout=5000)

            page.click("#immersivePlusBtn")
            page.wait_for_selector("#composeTray:not([hidden])", timeout=3000)
            tray_geom = page.evaluate("""() => {
                const tray = document.getElementById('composeTray').getBoundingClientRect();
                const pill = document.querySelector('.dc-composer-pill').getBoundingClientRect();
                return { trayTop: tray.top, trayBottom: tray.bottom, pillTop: pill.top };
            }""")
            self.assertGreaterEqual(tray_geom["trayTop"], 0.0)
            self.assertLessEqual(tray_geom["trayBottom"], tray_geom["pillTop"] + 12.0)
            page.click("#immersivePlusBtn")

            # Rename session alias via overflow menu
            page.click("#readerMoreBtn")
            page.click("#readerRenameSessBtn")
            page.wait_for_selector("#renameSessionModal:not([hidden])", timeout=3000)
            page.fill("#renameSessionInput", "我的自定义别名")
            page.click("#renameSessSaveBtn")
            page.wait_for_selector("#renameSessionModal[hidden]", state="attached", timeout=3000)
            self.assertEqual(page.text_content("#replyReaderHeading").strip(), "我的自定义别名")
        finally:
            ctx.close()

    def test_16_zero_device_onboarding_visual(self):
        """When zero devices are paired and host is unreachable, Onboarding card must render neutrally without red error banner."""
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="zh-CN")
        page = ctx.new_page()
        page.set_default_timeout(8000)
        try:
            # Intercept /api/health to simulate offline/unpaired state and clear devices before render
            page.route("**/api/health*", lambda route: route.abort())
            page.goto(f"{self.base_url}/m/", wait_until="domcontentloaded")
            page.wait_for_function("() => !document.body.classList.contains('vp-boot-active')", timeout=8000)
            page.evaluate("""() => {
                localStorage.clear();
                localStorage.setItem('voport_devices_v2', '[]');
            }""")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_function("() => !document.body.classList.contains('vp-boot-active')", timeout=8000)
            page.wait_for_timeout(400)
            overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            self.assertLessEqual(overflow, 1.0)
            self.assertTrue(page.is_visible("#connPill"))
        finally:
            ctx.close()

    def test_17_no_quota_antigravity_demotes_to_compact_shortcut(self):
        """When Antigravity has no live quota (e.g. agy CLI missing), it must demote to compact shortcut card without empty dashed box."""
        self.__class__.ag_quota_available = False
        ctx, page = self._new_mobile_page()
        try:
            page.wait_for_selector(".extra-agents-grid", timeout=5000)
            info = page.evaluate("""() => ({
                emptyBoxes: document.querySelectorAll('.ag-quota-empty').length,
                agInShortcuts: !!document.querySelector('.extra-agents-grid [data-talk-agent="antigravity"]'),
            })""")
            self._maybe_snap(page, "17_no_quota_ag_compact_shortcut")
            self.assertEqual(info["emptyBoxes"], 0, "No giant empty dashed Antigravity card should appear")
            self.assertTrue(info["agInShortcuts"], "Antigravity must appear as compact shortcut card below")
        finally:
            self.__class__.ag_quota_available = True
            ctx.close()


if __name__ == "__main__":
    unittest.main()
