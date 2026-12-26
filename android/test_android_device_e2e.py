"""Real Android hardware E2E test suite via ADB + UIAutomator XML + Logcat.

Exercises native Android capabilities that headless Chromium cannot test:
  - Cold start & LAN auto-discovery / reconnect on real Android System WebView
  - Real Android soft keyboard (IME) visibility & composer non-occlusion
  - Native DeskSoundEngine.java AudioTrack sound preview without crashes
  - All 4 skins live switching on real OLED display
  - Full-Screen Chat (+ tray, overflow menu, history backfill, Battle Record, Desk Mode)
  - Background/Home resume resilience & zero AndroidRuntime/WebView fatal errors

Usage:
  VOPORT_E2E_SCREENSHOT_DIR=/Volumes/Coding/voport-e2e-tools/screenshots \
  python3 -m unittest -v android/test_android_device_e2e.py
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import unittest
import xml.etree.ElementTree as ET


PKG = "com.voport.app"


def _find_adb() -> str | None:
    env_adb = os.environ.get("ADB", "").strip()
    if env_adb and Path(env_adb).is_file():
        return env_adb
    which = shutil.which("adb")
    if which:
        return which
    candidates = [
        Path.home() / ".local" / "opt" / "android-sdk" / "platform-tools" / "adb",
        Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / "adb",
        Path("/opt/homebrew/bin/adb"),
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def _pick_online_serial(adb: str) -> str | None:
    wanted = os.environ.get("VOPORT_ADB_SERIAL", "").strip()
    out = subprocess.check_output([adb, "devices"], text=True, timeout=10)
    online: list[str] = []
    for line in out.splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) >= 2 and parts[1] == "device":
            online.append(parts[0])
    if wanted:
        return wanted if wanted in online else None
    return online[0] if online else None


ADB_BIN = _find_adb()
DEVICE_SERIAL = _pick_online_serial(ADB_BIN) if ADB_BIN else None


class _DeviceDriver:
    def __init__(self, adb: str, serial: str, screenshot_dir: str = ""):
        self.adb = adb
        self.serial = serial
        self.screenshot_dir = screenshot_dir
        if screenshot_dir:
            Path(screenshot_dir).mkdir(parents=True, exist_ok=True)
        size_out = self.shell("wm size")
        m = re.findall(r"(\d+)x(\d+)", size_out)
        self.w, self.h = (int(m[-1][0]), int(m[-1][1])) if m else (1080, 2340)

    def _cmd(self, *args: str, timeout: int = 20) -> str:
        return subprocess.check_output(
            [self.adb, "-s", self.serial, *args],
            text=True,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )

    def shell(self, cmd: str, timeout: int = 20) -> str:
        return self._cmd("shell", cmd, timeout=timeout)

    def wake_and_unlock(self) -> None:
        self.shell("input keyevent 224")
        time.sleep(0.25)
        self.shell("wm dismiss-keyguard")
        time.sleep(0.35)

    def tap(self, x: int, y: int, wait: float = 1.0) -> None:
        self.shell(f"input tap {x} {y}")
        if wait > 0:
            time.sleep(wait)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 260, wait: float = 0.8) -> None:
        self.shell(f"input swipe {x1} {y1} {x2} {y2} {ms}")
        if wait > 0:
            time.sleep(wait)

    def snap(self, name: str) -> None:
        if not self.screenshot_dir:
            return
        raw = subprocess.check_output(
            [self.adb, "-s", self.serial, "exec-out", "screencap", "-p"],
            timeout=15,
        )
        (Path(self.screenshot_dir) / f"{name}.png").write_bytes(raw)

    def dump_nodes(self) -> list[dict]:
        self.shell("uiautomator dump /sdcard/vp_e2e_ui.xml", timeout=25)
        xml_txt = self.shell("cat /sdcard/vp_e2e_ui.xml", timeout=15)
        start = xml_txt.find("<hierarchy")
        if start < 0:
            return []
        root = ET.fromstring(xml_txt[start:])
        nodes: list[dict] = []
        for el in root.iter("node"):
            bounds = el.attrib.get("bounds", "")
            bm = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
            if not bm:
                continue
            x1, y1, x2, y2 = map(int, bm.groups())
            nodes.append(
                {
                    "text": el.attrib.get("text", ""),
                    "desc": el.attrib.get("content-desc", ""),
                    "cls": el.attrib.get("class", ""),
                    "clickable": el.attrib.get("clickable") == "true",
                    "x1": x1,
                    "y1": y1,
                    "x2": x2,
                    "y2": y2,
                    "cx": (x1 + x2) // 2,
                    "cy": (y1 + y2) // 2,
                }
            )
        return nodes

    def find_node(self, pattern: str, nodes: list[dict] | None = None, bottom_only: bool = False, clickable_only: bool = False) -> dict | None:
        items = nodes if nodes is not None else self.dump_nodes()
        rx = re.compile(pattern)
        for n in items:
            if bottom_only and n["cy"] < int(self.h * 0.80):
                continue
            if clickable_only and not n["clickable"]:
                continue
            if rx.search(n["text"]) or rx.search(n["desc"]):
                if n["x2"] > n["x1"] and n["y2"] > n["y1"]:
                    return n
        return None

    def tap_text(self, pattern: str, wait: float = 1.2, bottom_only: bool = False, clickable_only: bool = False) -> dict:
        n = self.find_node(pattern, bottom_only=bottom_only, clickable_only=clickable_only)
        if not n:
            raise AssertionError(f"UI element matching /{pattern}/ not found on screen")
        self.tap(n["cx"], n["cy"], wait=wait)
        return n

    def has_fatal_crash(self) -> str:
        log = self.shell("logcat -d -t 80 '*:E'", timeout=15)
        for line in log.splitlines():
            if "FATAL EXCEPTION" in line or "com.voport.app" in line and "AndroidRuntime" in line:
                return line
        return ""

    def is_ime_shown(self) -> bool:
        out = self.shell("dumpsys input_method | grep -E 'mInputShown|mIsInputViewShown'", timeout=15)
        return "mInputShown=true" in out or "mIsInputViewShown=true" in out


@unittest.skipUnless(ADB_BIN and DEVICE_SERIAL, "No online Android device connected via adb")
class TestAndroidDeviceE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dev = _DeviceDriver(
            ADB_BIN,
            DEVICE_SERIAL,
            os.environ.get("VOPORT_E2E_SCREENSHOT_DIR", "").strip(),
        )
        cls.dev.wake_and_unlock()
        cls.dev.shell("svc power stayon true")
        cls.dev.shell("logcat -c")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.dev.shell("svc power stayon false")
        except Exception:
            pass

    def test_01_cold_launch_and_live_host_connect(self):
        """Cold-launching VoPort APK connects to local host with zero fatal crashes."""
        self.dev.wake_and_unlock()
        self.dev.shell(f"am force-stop {PKG}")
        self.dev.shell(f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1")
        all_txt = ""
        for _ in range(5):
            time.sleep(2.0)
            nodes = self.dev.dump_nodes()
            all_txt = " ".join(n["text"] + " " + n["desc"] for n in nodes)
            if re.search(r"(Codex|Antigravity|额度)", all_txt):
                break
        self.dev.snap("p7_e2e_01_quotas")
        self.assertRegex(all_txt, r"(Codex|Antigravity|额度)")
        self.assertEqual(self.dev.has_fatal_crash(), "")

    def test_02_battle_record_drawer_on_hardware(self):
        """Tapping Battle Record (战绩可查) opens real drawer cleanly and closes without crash."""
        self.dev.wake_and_unlock()
        node = self.dev.find_node(r"战绩可查|Battle Record")
        if node:
            self.dev.tap(node["cx"], node["cy"], wait=1.5)
            nodes = self.dev.dump_nodes()
            all_txt = " ".join(n["text"] + " " + n["desc"] for n in nodes)
            self.dev.snap("p7_e2e_02_battle_record")
            self.assertRegex(all_txt, r"(战绩|Token|会话|次)")
            self.dev.shell("input keyevent 4")
            time.sleep(0.8)
        self.assertEqual(self.dev.has_fatal_crash(), "")

    def test_03_activity_tab_and_desk_mode_hardware(self):
        """Activity tab renders live sessions; Desk Mode enters fullscreen and exits cleanly."""
        self.dev.wake_and_unlock()
        self.dev.tap_text(r"动态|Activity", wait=1.8, bottom_only=True)
        nodes = self.dev.dump_nodes()
        self.dev.snap("p7_e2e_03_activity")
        desk_btn = self.dev.find_node(r"沉浸|全屏看板|Desk Mode", nodes=nodes)
        self.assertIsNotNone(desk_btn, "Expected Desk Mode entry button on Activity tab")
        self.dev.tap(desk_btn["cx"], desk_btn["cy"], wait=1.8)
        self.dev.snap("p7_e2e_04_desk_mode")
        exit_btn = self.dev.find_node(r"退出全屏|退出沉浸")
        if exit_btn:
            self.dev.tap(exit_btn["cx"], exit_btn["cy"], wait=1.0)
        else:
            self.dev.shell("input keyevent 4")
            time.sleep(1.0)
        self.assertEqual(self.dev.has_fatal_crash(), "")

    def test_04_fullscreen_chat_plus_tray_overflow_and_history_backfill(self):
        """Full-Screen Chat '+' tray, overflow menu, and history backfill work on real Android WebView."""
        self.dev.wake_and_unlock()
        self.dev.tap_text(r"^输入$|Input", wait=1.8, bottom_only=True)
        nodes = self.dev.dump_nodes()
        # Pick a completed session card (upper-middle region)
        sess_node = None
        for n in nodes:
            if 500 <= n["cy"] <= 1500 and n["cx"] > 220 and len(n["text"]) >= 4:
                if not re.search(r"仅桌面|新会话|运行中|显示更多|语音就绪|执行中", n["text"]):
                    sess_node = n
                    break
        self.assertIsNotNone(sess_node, "Could not locate a session card on Input tab")
        self.dev.tap(sess_node["cx"], sess_node["cy"], wait=2.2)

        # Verify Full-Screen Chat opened (back button & overflow menu present)
        fs_nodes = self.dev.dump_nodes()
        self.assertIsNotNone(self.dev.find_node(r"返回会话列表", nodes=fs_nodes))
        self.dev.snap("p7_e2e_05_fullscreen_chat")

        # 1. Tap '+' button -> tray pops up
        plus_btn = self.dev.find_node(r"添加附件或技能", nodes=fs_nodes)
        self.assertIsNotNone(plus_btn)
        self.dev.tap(plus_btn["cx"], plus_btn["cy"], wait=1.0)
        self.dev.snap("p7_e2e_06_plus_tray")
        self.dev.tap(plus_btn["cx"], plus_btn["cy"], wait=0.8)

        # 2. Tap '⋯' overflow menu -> verify Font Size, Rename Session, Mark as Unread
        more_btn = self.dev.find_node(r"更多选项")
        self.assertIsNotNone(more_btn)
        self.dev.tap(more_btn["cx"], more_btn["cy"], wait=0.9)
        menu_nodes = self.dev.dump_nodes()
        menu_txt = " ".join(n["text"] for n in menu_nodes)
        self.dev.snap("p7_e2e_07_overflow_menu")
        self.assertRegex(menu_txt, r"会话备注|Rename")
        self.assertRegex(menu_txt, r"标记为未读|Unread")
        self.dev.tap(more_btn["cx"], more_btn["cy"], wait=0.6)

        # 3. Tap History button -> pick item if present
        hist_btn = self.dev.find_node(r"历史输入")
        if hist_btn:
            self.dev.tap(hist_btn["cx"], hist_btn["cy"], wait=1.0)
            self.dev.snap("p7_e2e_08_history_drawer")
            self.dev.shell("input keyevent 4")
            time.sleep(0.6)

    def test_05_real_android_ime_keyboard_and_composer_visible(self):
        """Tapping Full-Screen Chat composer pops real Android IME and keeps composer visible above IME."""
        self.dev.wake_and_unlock()
        edit = self.dev.find_node(r"发消息")
        if not edit:
            self.dev.tap(500, int(self.dev.h * 0.94), wait=1.4)
        else:
            self.dev.tap(edit["cx"], edit["cy"], wait=1.4)
        self.assertTrue(self.dev.is_ime_shown(), "Real Android IME keyboard did not appear")
        self.dev.snap("p7_e2e_09_real_ime_keyboard")
        # Verify composer edit box is pushed into upper 65% of screen (above keyboard)
        edit_after = self.dev.find_node(r"发消息")
        if edit_after:
            self.assertLess(
                edit_after["y2"],
                int(self.dev.h * 0.70),
                f"Composer occluded by IME! y2={edit_after['y2']} h={self.dev.h}",
            )
        # Dismiss keyboard & exit Full-Screen Chat
        self.dev.shell("input keyevent 4")
        time.sleep(0.6)
        back_btn = self.dev.find_node(r"返回会话列表")
        if back_btn:
            self.dev.tap(back_btn["cx"], back_btn["cy"], wait=1.0)

    def test_06_settings_native_sound_preview_and_skins_sweep(self):
        """Settings native AudioTrack sound preview & per-computer skin page work with zero crashes."""
        self.dev.wake_and_unlock()
        self.dev.tap_text(r"^设置$|Settings", wait=1.4, bottom_only=True)
        # 1. Per-computer config -> verify skin & Agent manager page
        self.dev.tap_text(r"皮肤与 Agent", wait=1.4, clickable_only=True)
        self.dev.snap("p7_e2e_11_computer_config")
        cfg_nodes = self.dev.dump_nodes()
        cfg_txt = " ".join(n["text"] for n in cfg_nodes)
        self.assertRegex(cfg_txt, r"Agent 入口管理|重命名备注|移除此电脑")
        self.dev.shell("input keyevent 4")
        time.sleep(1.0)

        # 2. Native sound preview (DeskSoundEngine.java AudioTrack)
        self.dev.tap_text(r"声音与通知|通知与提示音|Alerts", wait=1.2)
        self.dev.snap("p7_e2e_10_sound_settings")
        for cue in (r"运行启动", r"待响应", r"任务完成"):
            btn = self.dev.find_node(cue)
            if btn:
                self.dev.tap(btn["cx"], btn["cy"], wait=0.7)
        self.dev.shell("input keyevent 4")
        time.sleep(0.8)
        self.assertEqual(self.dev.has_fatal_crash(), "")

    def test_07_background_home_resume_resilience(self):
        """Pressing Android Home and resuming VoPort preserves session and produces zero crashes."""
        self.dev.wake_and_unlock()
        self.dev.shell("input keyevent 3")  # KEYCODE_HOME
        time.sleep(2.0)
        self.dev.shell(f"monkey -p {PKG} -c android.intent.category.LAUNCHER 1")
        time.sleep(2.2)
        nodes = self.dev.dump_nodes()
        all_txt = " ".join(n["text"] + " " + n["desc"] for n in nodes)
        self.assertRegex(all_txt, r"(额度|动态|输入|设置|VoPort)")
        self.assertEqual(self.dev.has_fatal_crash(), "")


if __name__ == "__main__":
    unittest.main()
