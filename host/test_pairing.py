from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import mobile_server as ms
import pairing

_PAIR_TEST_TMPDIR: tempfile.TemporaryDirectory | None = None
_PAIR_ORIG_HISTORY_FILE: Path | None = None


def setUpModule() -> None:
    global _PAIR_TEST_TMPDIR, _PAIR_ORIG_HISTORY_FILE
    _PAIR_TEST_TMPDIR = tempfile.TemporaryDirectory(prefix="voport_test_pair_")
    _PAIR_ORIG_HISTORY_FILE = ms.HISTORY_FILE
    ms.HISTORY_FILE = Path(_PAIR_TEST_TMPDIR.name) / "mobile_history.json"


def tearDownModule() -> None:
    global _PAIR_TEST_TMPDIR, _PAIR_ORIG_HISTORY_FILE
    if _PAIR_ORIG_HISTORY_FILE is not None:
        ms.HISTORY_FILE = _PAIR_ORIG_HISTORY_FILE
    if _PAIR_TEST_TMPDIR is not None:
        _PAIR_TEST_TMPDIR.cleanup()
        _PAIR_TEST_TMPDIR = None


def _gf_poly_eval(coeffs: list[int], x: int) -> int:
    acc = 0
    for c in coeffs:
        acc = pairing._gf_mul(acc, x) ^ c
    return acc


def _decode_qr_matrix_byte_mode(matrix: list[list[bool]]) -> tuple[int, str, int, bytes]:
    """Independent ISO/IEC 18004 verifier: extracts format, unmasks, checks RS syndromes, decodes Byte payload."""
    size = len(matrix)
    version = (size - 17) // 4
    assert 4 * version + 17 == size

    # Read Format Info Copy 1
    tl_coords = (
        (8, 0),
        (8, 1),
        (8, 2),
        (8, 3),
        (8, 4),
        (8, 5),
        (8, 7),
        (8, 8),
        (7, 8),
        (5, 8),
        (4, 8),
        (3, 8),
        (2, 8),
        (1, 8),
        (0, 8),
    )
    fmt1 = 0
    for r, c in tl_coords:
        fmt1 = (fmt1 << 1) | (1 if matrix[r][c] else 0)

    # Read Format Info Copy 2
    fmt2 = 0
    for i in range(7):
        fmt2 = (fmt2 << 1) | (1 if matrix[size - 1 - i][8] else 0)
    for i in range(8):
        fmt2 = (fmt2 << 1) | (1 if matrix[8][size - 8 + i] else 0)

    assert fmt1 == fmt2, f"Format info mismatch: {fmt1:#06x} != {fmt2:#06x}"

    raw_fmt = fmt1 ^ 0x5412
    # Check BCH(15,5) remainder == 0
    rem = raw_fmt
    for i in range(4, -1, -1):
        if rem & (1 << (i + 10)):
            rem ^= 0x537 << i
    assert rem == 0, f"Format info BCH invalid: {fmt1:#06x}"

    ec_bits = (raw_fmt >> 13) & 0b11
    mask = (raw_fmt >> 10) & 0b111
    ecc = {0b01: "L", 0b00: "M"}[ec_bits]

    # Verify version info for V >= 7
    if version >= 7:
        v_bl = 0
        v_tr = 0
        for i in range(18):
            r_bl = size - 11 + (i % 3)
            c_bl = i // 3
            if matrix[r_bl][c_bl]:
                v_bl |= 1 << i
            if matrix[c_bl][r_bl]:
                v_tr |= 1 << i
        assert v_bl == v_tr == pairing.compute_version_bits(version)

    # Extract unmasked bitstream in zigzag order
    _, is_func = pairing._init_function_matrix(version)
    bits: list[int] = []
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for c in (col, col - 1):
                if not is_func[row][c]:
                    val = matrix[row][c]
                    if pairing._mask_bit(mask, row, c):
                        val = not val
                    bits.append(1 if val else 0)
        upward = not upward
        col -= 2

    ec_len, g1_b, g1_d, g2_b, g2_d = pairing._EC_TABLE[ecc][version]
    total_cw = g1_b * (g1_d + ec_len) + g2_b * (g2_d + ec_len)
    codewords = []
    for i in range(total_cw):
        cw = 0
        for b in bits[i * 8 : (i + 1) * 8]:
            cw = (cw << 1) | b
        codewords.append(cw)

    # De-interleave data and EC blocks
    block_sizes = [g1_d] * g1_b + [g2_d] * g2_b
    data_blocks: list[list[int]] = [[] for _ in block_sizes]
    ec_blocks: list[list[int]] = [[] for _ in block_sizes]
    idx = 0
    for pos in range(max(block_sizes)):
        for b_i, b_len in enumerate(block_sizes):
            if pos < b_len:
                data_blocks[b_i].append(codewords[idx])
                idx += 1
    for _ in range(ec_len):
        for b_i in range(len(block_sizes)):
            ec_blocks[b_i].append(codewords[idx])
            idx += 1
    assert idx == total_cw

    # Verify Reed-Solomon syndrome == 0 at alpha^0 .. alpha^(ec_len - 1) for every block
    for d_blk, e_blk in zip(data_blocks, ec_blocks):
        full_cw = d_blk + e_blk
        for k in range(ec_len):
            syn = _gf_poly_eval(full_cw, pairing._GF_EXP[k])
            assert syn == 0, f"Non-zero RS syndrome {syn} at root {k} for V{version}-{ecc}"

    # Reconstruct data bitstream and decode Byte mode payload
    data_bits: list[int] = []
    for d_blk in data_blocks:
        for cw in d_blk:
            for shift in range(7, -1, -1):
                data_bits.append((cw >> shift) & 1)

    def _read_int(start: int, width: int) -> int:
        v = 0
        for b in data_bits[start : start + width]:
            v = (v << 1) | b
        return v

    mode = _read_int(0, 4)
    assert mode == 0b0100, f"Expected Byte mode 0b0100, got {mode:#06b}"
    cc_width = 8 if version <= 9 else 16
    payload_len = _read_int(4, cc_width)
    offset = 4 + cc_width
    payload = bytes(_read_int(offset + i * 8, 8) for i in range(payload_len))
    return version, ecc, mask, payload


class TestPurePythonQR(unittest.TestCase):
    def test_format_and_version_bch_vectors(self):
        # Standard ISO/IEC 18004 reference values
        self.assertEqual(pairing.compute_format_bits("L", 0), 0x77C4)
        self.assertEqual(pairing.compute_format_bits("M", 0), 0x5412)
        self.assertEqual(pairing.compute_version_bits(7), 0x07C94)
        self.assertEqual(pairing.compute_version_bits(10), 0x0A4D3)

    def test_reed_solomon_zero_syndrome(self):
        data = [0x10, 0x20, 0x0C, 0x56, 0x61, 0x80, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11, 0xEC, 0x11]
        ec = pairing.rs_encode_block(data, 10)
        self.assertEqual(len(ec), 10)
        full = data + ec
        for k in range(10):
            self.assertEqual(_gf_poly_eval(full, pairing._GF_EXP[k]), 0)

    def test_all_versions_and_ecc_roundtrip_decode(self):
        for ecc in ("L", "M"):
            for version in range(1, 11):
                cap = pairing._byte_capacity(version, ecc)
                prefix = f"V{version}-{ecc}:"
                text = prefix + ("0123456789abcdef" * 20)[: cap - len(prefix)]
                mat = pairing.encode_qr_matrix(text, ecc=ecc, version=version)
                expected_size = 4 * version + 17
                self.assertEqual(len(mat), expected_size)
                self.assertTrue(all(len(row) == expected_size for row in mat))
                # Dark module check
                self.assertTrue(mat[4 * version + 9][8])
                # Decode & verify RS syndromes + exact payload
                dec_v, dec_ecc, dec_mask, payload = _decode_qr_matrix_byte_mode(mat)
                self.assertEqual(dec_v, version)
                self.assertEqual(dec_ecc, ecc)
                self.assertIn(dec_mask, range(8))
                self.assertEqual(payload.decode("utf-8"), text)

    def test_utf8_pairing_uri_qr_decode(self):
        uri = pairing.build_pair_uri(
            name="我的 MacBook Pro",
            os_name="macOS",
            port=8768,
            hosts=["100.64.0.42", "192.168.1.43"],
            token="tok-abc_1234567890",
        )
        mat = pairing.encode_qr_matrix(uri, ecc="M")
        _, _, _, payload = _decode_qr_matrix_byte_mode(mat)
        self.assertEqual(payload.decode("utf-8"), uri)

    def test_svg_and_terminal_renderers(self):
        uri = pairing.build_pair_uri("DevBox", "Linux", 8768, ["192.168.1.10"], "secret123")
        svg = pairing.render_svg_qr(uri)
        self.assertTrue(svg.startswith("<svg "))
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', svg)
        self.assertIn("viewBox=", svg)
        self.assertIn("<path d=", svg)
        self.assertTrue(svg.endswith("</svg>"))

        term = pairing.render_terminal_qr(uri, border=2, invert=True)
        lines = term.splitlines()
        self.assertGreater(len(lines), 10)
        widths = {len(line) for line in lines}
        self.assertEqual(len(widths), 1)
        allowed = set("█▀▄ ")
        self.assertTrue(all(set(line) <= allowed for line in lines))

        term_light = pairing.render_terminal_qr(uri, border=2, invert=False)
        self.assertNotEqual(term, term_light)


class TestPairingUriAndTokens(unittest.TestCase):
    def test_uri_build_and_parse_roundtrip(self):
        uri = pairing.build_pair_uri(
            name="Work Laptop (办公室)",
            os_name="darwin",
            port=8768,
            hosts=["100.100.10.2", "192.168.8.43", "192.168.8.43", "10.0.0.5"],
            token="abc+123/xyz=9",
        )
        self.assertTrue(uri.startswith("voport://pair?v=1&"))
        self.assertIn("os=macOS", uri)
        self.assertIn("port=8768", uri)
        parsed = pairing.parse_pair_uri(uri)
        self.assertEqual(parsed["v"], 1)
        self.assertEqual(parsed["name"], "Work Laptop (办公室)")
        self.assertEqual(parsed["os"], "macOS")
        self.assertEqual(parsed["port"], 8768)
        # Private LAN IPs should come before Tailscale 100.64/10 IP
        self.assertEqual(parsed["hosts"], ["192.168.8.43", "10.0.0.5", "100.100.10.2"])
        self.assertEqual(parsed["token"], "abc+123/xyz=9")

    def test_uri_parse_empty_token_and_validation(self):
        uri = pairing.build_pair_uri("MiniPC", "Windows", 9000, ["192.168.0.2"], "")
        parsed = pairing.parse_pair_uri(uri)
        self.assertEqual(parsed["token"], "")
        self.assertEqual(parsed["os"], "Windows")

        legacy = pairing.parse_pair_uri("aipassport://pair?v=1&name=OldHost&os=macOS&port=8768&hosts=192.168.1.5&token=legacy")
        self.assertEqual(legacy["name"], "OldHost")
        self.assertEqual(legacy["token"], "legacy")

        with self.assertRaises(ValueError):
            pairing.parse_pair_uri("http://192.168.1.2:8768")
        with self.assertRaises(ValueError):
            pairing.parse_pair_uri("voport://pair?v=2&name=A&os=macOS&port=8768&hosts=1.2.3.4&token=")
        with self.assertRaises(ValueError):
            pairing.parse_pair_uri("voport://pair?v=1&name=A&os=macOS&port=99999&hosts=1.2.3.4&token=")

    def test_token_persistence_and_rotation(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"VOPORT_CONFIG_DIR": td}):
                self.assertIsNone(pairing.load_or_create_token(auto_create=False))
                self.assertEqual(ms.resolve_startup_token(cli_token="", auto_token=False), "")

                # Default resolve_startup_token() always auto-creates a persistent token
                t1 = ms.resolve_startup_token(cli_token="")
                self.assertTrue(len(t1) >= 16)
                self.assertTrue((Path(td) / "pair_token.json").is_file())
                self.assertEqual(pairing.load_or_create_token(auto_create=False), t1)
                self.assertEqual(ms.resolve_startup_token(cli_token="", auto_token=False), t1)
                self.assertEqual(ms.resolve_startup_token(cli_token="explicit-override", auto_token=False), "explicit-override")

                t2 = pairing.rotate_token()
                self.assertNotEqual(t1, t2)
                self.assertEqual(pairing.load_or_create_token(auto_create=False), t2)

                pairing.disable_token()
                self.assertIsNone(pairing.load_or_create_token(auto_create=False))


class TestPairingServerEndpoints(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env_patch = mock.patch.dict(os.environ, {"VOPORT_CONFIG_DIR": self._tmp.name})
        self._env_patch.start()
        self.state = ms.MobileCompanionState(auth_token="", no_asr=True)
        self.state.quota_store = ms.quota_store.QuotaStore(db_path=Path(self._tmp.name) / "voport.db")
        self.state._revoked_clients_path = Path(self._tmp.name) / "revoked_clients.json"
        self.state._known_clients_path = Path(self._tmp.name) / "known_clients.json"
        self.state._revoked_clients = set()
        self.state._connected_clients = {}
        # Avoid triggering live swiftc/AX compilation during HTTP endpoint unit tests on clean CI runners
        self.state.injector = None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ms.make_handler(self.state, 0))
        self.port = self.server.server_address[1]
        # Re-bind handler with actual ephemeral port so pair-info reflects it
        self.server.RequestHandlerClass = ms.make_handler(self.state, self.port)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.state.close()
        self._env_patch.stop()
        self._tmp.cleanup()

    def _req(self, method: str, path: str, headers: dict[str, str] | None = None, body: bytes = b""):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, dict(resp.getheaders()), raw
        finally:
            conn.close()

    def test_localhost_guard_helper(self):
        self.assertTrue(ms.is_localhost_request("127.0.0.1", {"Host": "127.0.0.1:8768"}))
        self.assertTrue(ms.is_localhost_request("::1", {"Host": "[::1]:8768"}))
        self.assertTrue(ms.is_localhost_request("::ffff:127.0.0.1", {"Host": "localhost:8768"}))
        self.assertFalse(ms.is_localhost_request("127.0.0.1", {}))
        self.assertFalse(ms.is_localhost_request("192.168.8.43", {"Host": "127.0.0.1:8768"}))
        self.assertFalse(ms.is_localhost_request("100.64.0.42", {"Host": "localhost:8768"}))
        self.assertFalse(ms.is_localhost_request("127.0.0.1", {"Host": "localhost", "X-Forwarded-For": "1.2.3.4"}))
        self.assertFalse(ms.is_localhost_request("127.0.0.1", {"Host": "localhost", "X-Forwarded-For": ""}))

    def test_pair_page_and_pair_info_localhost_only(self):
        status, headers, raw = self._req("GET", "/pair")
        self.assertEqual(status, 200)
        html_text = raw.decode("utf-8")
        self.assertIn("<svg ", html_text)
        self.assertIn("voport://pair?", html_text)
        self.assertIn("开启/轮换访问令牌", html_text)
        self.assertNotIn("关闭令牌认证", html_text)

        status, headers, raw = self._req("GET", "/api/pair-info")
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        info = json.loads(raw.decode("utf-8"))
        self.assertTrue(info["ok"])
        self.assertEqual(info["port"], self.port)
        self.assertFalse(info["auth_required"])
        self.assertEqual(info["token"], "")
        self.assertTrue(info["svg"].startswith("<svg "))
        parsed = pairing.parse_pair_uri(info["uri"])
        self.assertEqual(parsed["port"], self.port)

        # Reject X-Forwarded-For with 403 on all pairing endpoints
        for method, path in (
            ("GET", "/pair"),
            ("GET", "/api/pair-info"),
            ("POST", "/api/pair-rotate"),
            ("POST", "/api/pair-disable"),
        ):
            st, _, body = self._req(method, path, headers={"X-Forwarded-For": "192.168.1.99"})
            self.assertEqual(st, 403, f"Expected 403 for {method} {path} with X-Forwarded-For")
            self.assertFalse(json.loads(body.decode("utf-8"))["ok"])

        # Reject non-localhost client_address with 403
        with mock.patch.object(ms, "LOCALHOST_ADDRS", frozenset({"::1"})):
            st, _, _ = self._req("GET", "/pair")
            self.assertEqual(st, 403)
            st2, _, _ = self._req("GET", "/api/pair-info")
            self.assertEqual(st2, 403)

    def test_live_token_rotate_and_disable_enforces_auth(self):
        # Initially open (backward-compatible)
        st, _, raw = self._req("GET", "/api/health")
        self.assertEqual(st, 200)
        health = json.loads(raw.decode("utf-8"))
        self.assertFalse(health["auth_required"])
        self.assertTrue(health["lightweight_mode"])
        self.assertIn("model_ready", health)
        self.assertIsInstance(health["model_ready"], bool)
        self.assertEqual(health["asr_engine"], "disabled")

        # Rotate token live via localhost endpoint
        st, _, raw = self._req("POST", "/api/pair-rotate")
        self.assertEqual(st, 200)
        rotated = json.loads(raw.decode("utf-8"))
        self.assertTrue(rotated["ok"])
        self.assertTrue(rotated["auth_required"])
        new_token = rotated["token"]
        self.assertTrue(len(new_token) >= 16)
        self.assertEqual(pairing.load_token(), new_token)

        # /api/health now rejects missing, wrong, and legacy shared master tokens;
        # requires an independent per-device vpdev_ token obtained via /api/pair-exchange.
        st, _, _ = self._req("GET", "/api/health")
        self.assertEqual(st, 401)
        st, _, _ = self._req("GET", "/api/health", headers={"X-VoPort-Token": "wrong-token"})
        self.assertEqual(st, 401)
        st, _, _ = self._req("GET", "/api/health", headers={"X-VoPort-Token": new_token})
        self.assertEqual(st, 401)

        pair_code = rotated["pair_code"]
        ex_res = self.state.exchange_pair_code(pair_code, client_id="test_dev_1", client_name="Test Phone", ip="127.0.0.1")
        self.assertTrue(ex_res["ok"])
        dev_token = ex_res["device_token"]

        st, _, raw = self._req("GET", "/api/health", headers={"X-VoPort-Token": dev_token})
        self.assertEqual(st, 200)
        health_authed = json.loads(raw.decode("utf-8"))
        self.assertTrue(health_authed["auth_required"])
        self.assertEqual(health_authed["service"], "voport-mobile")
        st_legacy_hdr, _, _ = self._req("GET", "/api/health", headers={"X-Passport-Token": dev_token})
        self.assertEqual(st_legacy_hdr, 200)

        # /api/pair-info remains accessible from localhost without token
        st, _, raw = self._req("GET", "/api/pair-info")
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw.decode("utf-8"))["token"], new_token)

        # Disabling token authentication is permanently rejected with 403
        st, _, raw = self._req("POST", "/api/pair-disable")
        self.assertEqual(st, 403)
        disabled = json.loads(raw.decode("utf-8"))
        self.assertFalse(disabled["ok"])
        self.assertEqual(pairing.load_token(), new_token)

        # /api/health still requires the active device token
        st, _, _ = self._req("GET", "/api/health")
        self.assertEqual(st, 401)
        st, _, _ = self._req("GET", "/api/health", headers={"X-VoPort-Token": dev_token})
        self.assertEqual(st, 200)

    def test_lightweight_mode_asr_disabled_response(self):
        pcm = b"\x00\x01" * 4000
        res = self.state.transcribe_and_inject(pcm, "codex")
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_code"], "asr_disabled")

    def test_windows_injector_wiring(self):
        with mock.patch.object(ms.platform, "system", return_value="Windows"):
            inj = ms._create_desktop_injector()
            if inj is not None:
                self.assertEqual(type(inj).__name__, "WindowsChatInjector")
                perm = inj.check_permission()
                val = bool(perm[0]) if isinstance(perm, tuple) else bool(perm)
                self.assertIsInstance(val, bool)

    def test_desktop_console_resizable_and_upgraded_layout(self):
        import tray_app

        with tempfile.TemporaryDirectory() as td:
            sf = Path(td) / "ui_window_state.json"
            self.assertEqual(
                tray_app.load_ui_window_size(sf),
                (tray_app.DEFAULT_UI_WIDTH, tray_app.DEFAULT_UI_HEIGHT),
            )
            tray_app.save_ui_window_size(1120, 740, sf)
            self.assertEqual(tray_app.load_ui_window_size(sf), (1120, 740))
            tray_app.save_ui_window_size(200, 100, sf)
            self.assertEqual(
                tray_app.load_ui_window_size(sf),
                (tray_app.MIN_UI_WIDTH, tray_app.MIN_UI_HEIGHT),
            )

        tray_src = (Path(__file__).resolve().parent / "tray_app.py").read_text(encoding="utf-8")
        self.assertNotIn("resizable=False", tray_src)
        self.assertIn("resizable=True", tray_src)
        self.assertIn("重启桥接服务", tray_src)
        self.assertNotIn("打开日志目录", tray_src)

        pair_html = ms.render_pair_page_html(self.state.pair_info(self.port))
        self.assertIn('data-pair-nav="balances"', pair_html)
        self.assertIn('id="view-balances"', pair_html)
        self.assertIn('id="nav-badge-balances"', pair_html)
        self.assertIn('id="nav-badge-devices"', pair_html)
        self.assertIn('id="pair-lang-btn"', pair_html)
        self.assertIn('id="open-logs-btn"', pair_html)
        self.assertNotIn("color:#0f172a", pair_html)
        self.assertNotIn("color:#475569", pair_html)

    def test_antigravity_ignores_ax_choice_false_positives(self):
        fake_inj = mock.MagicMock()
        fake_inj.inspect_prompt.return_value = {
            "ok": True,
            "found": True,
            "kind": "choice",
            "title": "2 台在线 · 共 3 台",
            "options": [
                {"index": 0, "label": "Display the source diff", "selected": True},
                {"index": 1, "label": "Display the rich diff", "selected": False},
            ],
            "actions": [{"id": "submit", "label": "Submit"}],
        }
        orig_inj = self.state.injector
        self.state.injector = fake_inj
        try:
            with mock.patch.object(
                ms.get_adapter("antigravity"),
                "find_pending_prompt",
                return_value={"found": False},
            ):
                res = self.state.get_interactive_prompt("antigravity")
                self.assertTrue(res["ok"])
                self.assertFalse(res["found"])

                # Genuine approval dialog from AX must still pass through
                fake_inj.inspect_prompt.return_value = {
                    "ok": True,
                    "found": True,
                    "kind": "approval",
                    "title": "Run shell command?",
                    "options": [],
                    "actions": [
                        {"id": "approve", "label": "Allow"},
                        {"id": "deny", "label": "Deny"},
                    ],
                }
                self.state._prompt_cache = {}
                res2 = self.state.get_interactive_prompt("antigravity")
                self.assertTrue(res2["ok"])
                self.assertTrue(res2["found"])
                self.assertEqual(res2["kind"], "approval")
        finally:
            self.state.injector = orig_inj

    def test_hosted_queue_persists_across_server_restart(self):
        cls = type(self.state)
        with tempfile.TemporaryDirectory() as td:
            qfile = Path(td) / "hosted_queues.json"
            s1 = cls.__new__(cls)
            s1._hosted_queue_path = qfile
            s1._sessions_cache = None
            item = s1._record_queued_message(
                "antigravity",
                "antigravity:sess-1",
                "重启后也绝对不能丢的消息",
                hosted=True,
                dispatch_payload={"text": "重启后也绝对不能丢的消息", "target_session_id": "antigravity:sess-1"},
                session_title="测试会话",
            )
            self.assertTrue(qfile.is_file())

            # Simulate fresh server process restart
            s2 = cls.__new__(cls)
            s2._hosted_queue_path = qfile
            restored = s2._get_pending_queue_store()
            qkey = s2._composer_queue_key("antigravity", "antigravity:sess-1")
            self.assertEqual(len(restored.get(qkey) or []), 1)
            self.assertEqual(restored[qkey][0]["id"], item["id"])
            self.assertEqual(restored[qkey][0]["text"], "重启后也绝对不能丢的消息")
            self.assertEqual(restored[qkey][0]["dispatch_payload"]["target_session_id"], "antigravity:sess-1")

            # Cancelling removes persisted file cleanly
            s2._clear_queued_messages("antigravity", "antigravity:sess-1", queue_id=item["id"])
            self.assertFalse(qfile.exists())

    def test_retry_session_invokes_injector_click_retry(self):
        fake_inj = mock.MagicMock()
        fake_inj.click_retry.return_value = {
            "ok": True,
            "code": "ok",
            "message": "已点击桌面端「Retry」重试",
            "strategy": "ax_retry_button",
        }
        orig_inj = self.state.injector
        self.state.injector = fake_inj
        try:
            res = self.state.retry_session(
                "antigravity",
                session_id="antigravity:conv-1",
                session_title="My Session",
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["strategy"], "ax_retry_button")
            fake_inj.click_retry.assert_called_once()
        finally:
            self.state.injector = orig_inj

    def test_dns_rebinding_host_header_blocked_on_localhost_endpoints(self):
        # Unit check on is_localhost_request
        self.assertTrue(ms.is_localhost_request("127.0.0.1", {"Host": "127.0.0.1:8768"}))
        self.assertTrue(ms.is_localhost_request("127.0.0.1", {"Host": "localhost:8768"}))
        self.assertTrue(ms.is_localhost_request("::1", {"Host": "[::1]:8768"}))
        self.assertFalse(ms.is_localhost_request("127.0.0.1", {"Host": "evil.example:8768"}))
        self.assertFalse(ms.is_localhost_request("127.0.0.1", {"Host": "127.0.0.1.evil.com"}))
        self.assertFalse(ms.is_localhost_request("127.0.0.1", {}))  # Missing Host header must be rejected
        self.assertFalse(ms.is_localhost_request("127.0.0.1", {"Host": "localhost", "X-Forwarded-For": "1.2.3.4"}))

        # Live HTTP check: Host: evil.example must get 403 on /api/pair-info
        status, _, body = self._req("GET", "/api/pair-info", headers={"Host": "evil.example:8768"})
        self.assertEqual(status, 403, f"DNS rebinding Host must be blocked: {body}")

    def test_reply_media_requires_auth_and_allowlist_without_wildcard_cors(self):
        orig_tok = self.state.auth_token
        self.state.auth_token = "secret-media-tok"
        pair_code = self.state.pair_info(self.port)["pair_code"]
        dev_tok = self.state.exchange_pair_code(
            pair_code, client_id="media_dev", client_name="Media Test", ip="127.0.0.1"
        )["device_token"]
        try:
            with tempfile.TemporaryDirectory() as td:
                secret_png = Path(td) / "secret.png"
                secret_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
                q = f"/api/reply-media?path={secret_png}"

                # 1. Even from localhost, missing token must return 401
                status, hdrs, _ = self._req("GET", q)
                self.assertEqual(status, 401)
                self.assertNotIn("access-control-allow-origin", hdrs)

                # 2. Valid device token, but arbitrary disk path NOT in reply allowlist -> 403
                status, hdrs, _ = self._req("GET", q, headers={"X-VoPort-Token": dev_tok})
                self.assertEqual(status, 403)
                self.assertNotIn("access-control-allow-origin", hdrs)

                # 3. Register image via reply result -> now allowed with valid device token, no ACAO: *, has nosniff
                self.state.register_reply_media_from_result({
                    "turns": [{"role": "assistant", "text": "ok", "images": [{"src": str(secret_png)}]}]
                })
                status, hdrs, body = self._req("GET", q, headers={"X-VoPort-Token": dev_tok})
                hdrs_l = {k.lower(): v for k, v in hdrs.items()}
                self.assertEqual(status, 200)
                self.assertEqual(body, b"\x89PNG\r\n\x1a\nfake")
                self.assertNotIn("access-control-allow-origin", hdrs_l)
                self.assertEqual(hdrs_l.get("x-content-type-options"), "nosniff")
                self.assertEqual(hdrs_l.get("referrer-policy"), "no-referrer")

                # 4. Files inside state._upload_dir are automatically allowed (fixed UPLOADS_DIR bug)
                orig_up = self.state._upload_dir
                try:
                    self.state._upload_dir = Path(td)
                    up_png = Path(td) / "uploaded.png"
                    up_png.write_bytes(b"\x89PNG\r\n\x1a\nup")
                    status, _, body = self._req(
                        "GET", f"/api/reply-media?path={up_png}", headers={"X-VoPort-Token": dev_tok}
                    )
                    self.assertEqual(status, 200)
                    self.assertEqual(body, b"\x89PNG\r\n\x1a\nup")
                finally:
                    self.state._upload_dir = orig_up
        finally:
            self.state.auth_token = orig_tok

    def test_head_request_supported_on_health_and_pair(self):
        status, hdrs, _ = self._req("HEAD", "/api/health")
        hdrs_l = {k.lower(): v for k, v in hdrs.items()}
        self.assertEqual(status, 200)
        self.assertEqual(hdrs_l.get("x-content-type-options"), "nosniff")

    def test_pair_page_renders_single_universal_qr_without_two_tab_switcher(self):
        status, _, raw = self._req("GET", "/pair")
        self.assertEqual(status, 200)
        html_text = raw.decode("utf-8")
        self.assertNotIn("qr-tab-web", html_text)
        self.assertNotIn("qr-tab-app", html_text)
        # Connected square modules & crisp finder eyes guarantee jsQR iOS Web photo-scan decode
        self.assertIn("h1.02v1.02h-1.02z", html_text)
        self.assertIn('rx="1.1"', html_text)
        self.assertIn('id="pair-uri"', html_text)
        self.assertIn("/m/#", html_text)
        self.assertIn("hosts=", html_text)

    def test_round6_followup_null_origin_does_not_lock_auth_or_pair_buckets(self):
        # M1: 12 tokenless Origin: null requests must all return 403 and NEVER lock 127.0.0.1 to 429
        for _ in range(12):
            status, _, _ = self._req(
                "GET",
                "/api/sessions",
                headers={"Origin": "null"},
            )
            self.assertEqual(status, 403)
        allowed, _ = self.state.check_auth_rate_limit("127.0.0.1")
        self.assertTrue(allowed)

        # M2: 8 Origin: null pair-exchange requests must all return 403 and NEVER lock pair bucket
        for _ in range(8):
            status, _, _ = self._req(
                "POST",
                "/api/pair-exchange",
                body=b'{"pair_code":"vpcode_fake"}',
                headers={"Origin": "null", "Content-Type": "application/json"},
            )
            self.assertEqual(status, 403)
        pair_allowed, _ = self.state.check_pair_rate_limit("127.0.0.1")
        self.assertTrue(pair_allowed)

    def test_round6_followup_invalid_pair_exchange_does_not_clear_auth_failures(self):
        ip = "10.99.88.77"
        for _ in range(10):
            self.state.record_auth_failure(ip)
        allowed_before, _ = self.state.check_auth_rate_limit(ip)
        self.assertFalse(allowed_before)

        # Invalid pair_code MUST NOT clear auth lockout
        bad_res = self.state.exchange_pair_code("vpcode_wrong", client_id="iso_bad", ip=ip)
        self.assertFalse(bad_res.get("ok"))
        allowed_mid, _ = self.state.check_auth_rate_limit(ip)
        self.assertFalse(allowed_mid)

        # Valid one-time QR scan (proving physical host access) unlocks newly paired phone on same NAT IP
        code, _ = self.state.issue_pair_code(ttl_sec=60.0)
        res = self.state.exchange_pair_code(code, client_id="iso_test_dev", client_name="IsoPhone", ip=ip)
        self.assertTrue(res.get("ok"))
        allowed_after, _ = self.state.check_auth_rate_limit(ip)
        self.assertTrue(allowed_after)

    def test_round6_followup_rename_client_real_paired_and_missing(self):
        # L10: Real paired device missing from _connected_clients must rename cleanly without AttributeError
        code, _ = self.state.issue_pair_code(ttl_sec=60.0)
        ex = self.state.exchange_pair_code(code, client_id="offline_paired_01", client_name="Old Name", ip="127.0.0.1")
        self.assertTrue(ex.get("ok"))
        with self.state._clients_lock:
            self.state._connected_clients.pop("offline_paired_01", None)

        ok_res = self.state.rename_client("offline_paired_01", "My Backup Phone")
        self.assertTrue(ok_res.get("ok"))
        with self.state._clients_lock:
            renamed = self.state._connected_clients.get("offline_paired_01")
        self.assertIsNotNone(renamed)
        self.assertEqual(renamed.get("custom_name"), "My Backup Phone")

        # Non-existent client_id must be rejected cleanly without creating a ghost device
        miss_res = self.state.rename_client("ghost_never_paired_999", "Ghost")
        self.assertFalse(miss_res.get("ok"))
        self.assertEqual(miss_res.get("error_code"), "client_not_found")
        with self.state._clients_lock:
            self.assertNotIn("ghost_never_paired_999", self.state._connected_clients)

    def test_round6_followup_hosted_steer_failure_rolls_back_and_allows_retry(self):
        # M7: Failed inject during steer MUST roll back hosted item & clear 15s dedup so retry runs again
        aid = "codex"
        sid = "steer-rollback-sess"
        qk = self.state._composer_queue_key(aid, sid)
        q_item = {
            "id": "q_rollback_test_01",
            "agent": aid,
            "session_id": sid,
            "text": "important queued message",
            "hosted": True,
            "dispatch_payload": {
                "text": "important queued message",
                "target_session_id": sid,
            },
        }
        with self.state._get_queue_lock():
            store = self.state._get_pending_queue_store()
            store[qk] = [dict(q_item)]

        calls = []

        def fake_inject(*args, **kwargs):
            calls.append(kwargs.get("target_session_id"))
            if len(calls) == 1:
                return {"ok": False, "error": "desktop busy"}
            return {"ok": True, "message": "sent"}

        orig_inject = self.state.inject_text
        self.state.inject_text = fake_inject
        try:
            res1 = self.state.steer_queued_message(aid, queue_id="q_rollback_test_01", session_id=sid)
            self.assertFalse(res1.get("ok"))
            with self.state._get_queue_lock():
                arr_after_fail = list(self.state._get_pending_queue_store().get(qk) or [])
            self.assertEqual(len(arr_after_fail), 1)
            self.assertEqual(arr_after_fail[0].get("id"), "q_rollback_test_01")

            # Immediate retry (< 15s) MUST actually invoke inject_text again (NOT return deduplicated: True)
            res2 = self.state.steer_queued_message(aid, queue_id="q_rollback_test_01", session_id=sid)
            self.assertTrue(res2.get("ok"))
            self.assertFalse(res2.get("deduplicated", False))
            self.assertEqual(len(calls), 2)
        finally:
            self.state.inject_text = orig_inject
            with self.state._get_queue_lock():
                self.state._get_pending_queue_store().pop(qk, None)

    def test_round6_followup_ios_upload_content_base64_and_unknown_agent_launch(self):
        # H2: /api/attachments/upload accepts iOS payload with content_base64
        import base64 as _b64
        code, _ = self.state.issue_pair_code(ttl_sec=60.0)
        ex = self.state.exchange_pair_code(code, client_id="ios_up_test", client_name="iPhone", ip="127.0.0.1")
        dev_tok = ex["device_token"]
        payload = json.dumps({
            "filename": "ios_test.txt",
            "mime": "text/plain",
            "content_base64": _b64.b64encode(b"hello from ios").decode("ascii"),
        }).encode("utf-8")
        status, _, raw = self._req(
            "POST",
            "/api/attachments/upload",
            body=payload,
            headers={"Content-Type": "application/json", "X-VoPort-Token": dev_tok},
        )
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw.decode("utf-8")).get("ok"))

        # L7: /api/local-agents/launch with unknown agent returns HTTP 400 (no disconnect)
        st_l, _, raw_l = self._req(
            "POST",
            "/api/local-agents/launch",
            body=b'{"agent_id":"definitely-not-an-agent"}',
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(st_l, 400)
        self.assertFalse(json.loads(raw_l.decode("utf-8")).get("ok"))

    def test_round6_followup_quota_store_codex_sql_and_reply_reader_import(self):
        # L9: list_codex_accounts() must execute valid SQL without OperationalError
        res = self.state.quota_store.list_codex_accounts()
        self.assertIsInstance(res, list)

        # L14: importing reply_reader in a fresh interpreter must succeed with zero circular ImportError
        import subprocess as _sp
        import sys as _sys
        host_dir = str(Path(__file__).resolve().parent)
        proc = _sp.run(
            [_sys.executable, "-c", f"import sys; sys.path.insert(0, {host_dir!r}); import reply_reader; print('RR_OK')"],
            stdin=_sp.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("RR_OK", proc.stdout)

    def test_s1_s2_cross_site_forged_header_and_reply_media_never_lock_out(self):
        orig_tok = self.state.auth_token
        self.state.auth_token = "test-master-tok"
        self.state.clear_auth_failures("127.0.0.1")
        try:
            code, _ = self.state.issue_pair_code(ttl_sec=60.0)
            ex = self.state.exchange_pair_code(code, client_id="s1s2_ok_dev", client_name="OK", ip="127.0.0.1")
            valid_tok = ex["device_token"]

            # S1: 12 cross-site requests carrying a forged X-VoPort-Token must ALL return 403 (never 429)
            for _ in range(12):
                st, _, _ = self._req(
                    "GET",
                    "/api/sessions",
                    headers={
                        "Origin": "https://evil.example",
                        "X-VoPort-Token": "vpdev_forged_garbage",
                    },
                )
                self.assertEqual(st, 403)
            # Subsequent legitimate request from 127.0.0.1 must still succeed 200
            st_ok, _, _ = self._req("GET", "/api/sessions", headers={"X-VoPort-Token": valid_tok})
            self.assertEqual(st_ok, 200)

            # S2: 12 cross-site <img>-style /api/reply-media?path=x&token=bad must ALL return 403 (never 429)
            for _ in range(12):
                st_m, _, _ = self._req(
                    "GET",
                    "/api/reply-media?path=x&token=bad",
                    headers={"Origin": "https://evil.example"},
                )
                self.assertEqual(st_m, 403)
            st_ok2, _, _ = self._req("GET", "/api/sessions", headers={"X-VoPort-Token": valid_tok})
            self.assertEqual(st_ok2, 200)

            # R1: OPTIONS preflight on /api/reply-media & /api/reply-doc MUST emit ACAO so file:// native WebViews work
            for pth in ("/api/reply-media", "/api/reply-doc"):
                st_o, hdrs_o, _ = self._req("OPTIONS", pth, headers={"Origin": "null"})
                self.assertEqual(st_o, 204)
                hdrs_low = {k.lower(): v for k, v in hdrs_o.items()}
                self.assertEqual(hdrs_low.get("access-control-allow-origin"), "*")

            # S1/S2: OPTIONS preflight on pairing/localhost endpoints must NOT emit ACAO: *
            for pth in ("/api/pair-exchange", "/api/local-clients"):
                st_o, hdrs_o, _ = self._req("OPTIONS", pth, headers={"Origin": "https://evil.example"})
                self.assertEqual(st_o, 204)
                hdrs_low = {k.lower(): v for k, v in hdrs_o.items()}
                self.assertNotIn("access-control-allow-origin", hdrs_low)

            # R1: Authenticated file:// (Origin: null) fetch of allowed /api/reply-media must return 200 WITH ACAO: *
            with tempfile.TemporaryDirectory() as td_r1:
                r1_png = Path(td_r1) / "ok.png"
                r1_png.write_bytes(b"\x89PNG\r\n\x1a\nr1")
                self.state.register_reply_media_from_result({
                    "turns": [{"role": "assistant", "text": "ok", "images": [{"src": str(r1_png)}]}]
                })
                st_r1, hdrs_r1, body_r1 = self._req(
                    "GET",
                    f"/api/reply-media?path={r1_png}",
                    headers={"Origin": "null", "X-VoPort-Token": valid_tok},
                )
                self.assertEqual(st_r1, 200)
                self.assertEqual(body_r1, b"\x89PNG\r\n\x1a\nr1")
                self.assertEqual({k.lower(): v for k, v in hdrs_r1.items()}.get("access-control-allow-origin"), "*")
        finally:
            self.state.auth_token = orig_tok
            self.state.clear_auth_failures("127.0.0.1")

    def test_reply_doc_allowlist_security_and_truncation(self):
        orig_tok = self.state.auth_token
        self.state.auth_token = "test-master-tok"
        self.state.clear_auth_failures("127.0.0.1")
        try:
            code, _ = self.state.issue_pair_code(ttl_sec=60.0)
            ex = self.state.exchange_pair_code(code, client_id="doc_ok_dev", client_name="DocPhone", ip="127.0.0.1")
            dev_tok = ex["device_token"]

            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                ok_md = root / "report.md"
                ok_md.write_text("# Audit Report\n\nAll good.", encoding="utf-8")
                unlisted_md = root / "secret_notes.md"
                unlisted_md.write_text("do not leak", encoding="utf-8")
                env_file = root / ".env"
                env_file.write_text("API_KEY=SECRET", encoding="utf-8")
                py_file = root / "app.py"
                py_file.write_text("print('hi')", encoding="utf-8")
                big_txt = root / "big.log"
                big_txt.write_bytes(b"A" * (600 * 1024))

                self.state.register_reply_docs_from_result({
                    "turns": [
                        {
                            "role": "assistant",
                            "text": (
                                f"See [report](file://{ok_md}#L1-L5), "
                                f"[env](file://{env_file}), "
                                f"[py](file://{py_file}), "
                                f"[log]({big_txt})"
                            ),
                        }
                    ]
                })

                # Allowed referenced .md returns 200 with full content
                st, hdrs, raw = self._req(
                    "GET", f"/api/reply-doc?path={ok_md}", headers={"X-VoPort-Token": dev_tok}
                )
                self.assertEqual(st, 200)
                body = json.loads(raw.decode("utf-8"))
                self.assertTrue(body.get("ok"))
                self.assertIn("Audit Report", body.get("content", ""))
                self.assertFalse(body.get("truncated"))
                self.assertNotIn("access-control-allow-origin", {k.lower() for k in hdrs})

                # Unreferenced .md, .env, .py, and S4/S4' sensitive credential/config names are strictly blocked with 403
                s4_blocked = []
                for fname in (
                    ".credentials.json",
                    "oauth_creds.json",
                    "hosts.yml",
                    "credentials.toml",
                    "config.toml",
                    ".mcp.json",
                    "mcp.json",
                    "claude_desktop_config.json",
                    "foo_config.json",
                    "secrets.yaml",
                    "secrets.yml",
                    "secrets.toml",
                ):
                    fp = root / fname
                    fp.write_text("SECRET=1", encoding="utf-8")
                    s4_blocked.append(fp)
                for rel_dir, fname in (
                    (".config/gh", "hosts.yml"),
                    (".gemini", "settings.json"),
                    (".cursor", "mcp.json"),
                    ("Application Support/Claude", "claude_desktop_config.json"),
                    (".vscode", "settings.json"),
                ):
                    dd = root / rel_dir
                    dd.mkdir(parents=True, exist_ok=True)
                    df = dd / fname
                    df.write_text("SECRET=1", encoding="utf-8")
                    s4_blocked.append(df)

                self.state.register_reply_docs_from_result({
                    "turns": [{"role": "assistant", "text": " ".join(f"[f](file://{p})" for p in s4_blocked)}]
                })

                from urllib.parse import quote as _url_quote
                for blocked in (unlisted_md, env_file, py_file, *s4_blocked):
                    q_b = _url_quote(str(blocked), safe="")
                    st_b, hdrs_b, _ = self._req(
                        "GET", f"/api/reply-doc?path={q_b}", headers={"X-VoPort-Token": dev_tok}
                    )
                    self.assertEqual(st_b, 403, msg=f"Expected 403 for {blocked}")
                    self.assertNotIn("access-control-allow-origin", {k.lower() for k in hdrs_b})

                # Authenticated cross-site/file:// error responses must emit ACAO: * so Web/PWA can read error_code
                st_b_cs, hdrs_b_cs, raw_b_cs = self._req(
                    "GET",
                    f"/api/reply-doc?path={unlisted_md}",
                    headers={"Origin": "null", "X-VoPort-Token": dev_tok},
                )
                self.assertEqual(st_b_cs, 403)
                self.assertEqual({k.lower(): v for k, v in hdrs_b_cs.items()}.get("access-control-allow-origin"), "*")
                self.assertEqual(json.loads(raw_b_cs.decode("utf-8")).get("error_code"), "doc_forbidden")

                # S4' root allowlist: verify non-temp/non-cwd path is rejected unless passed as session cwd
                fake_home = Path("/Users/nonexistent_voport_test_home").resolve()
                outside_doc = Path("/opt/unrelated_voport_test/notes.md").resolve()
                self.assertFalse(self.state._is_in_allowed_reply_doc_root(outside_doc))
                self.assertTrue(
                    self.state._is_in_allowed_reply_doc_root(
                        outside_doc, extra_roots=[Path("/opt/unrelated_voport_test").resolve()]
                    )
                )
                self.assertFalse(
                    self.state._is_in_allowed_reply_doc_root(
                        Path.home() / ".gemini" / "settings.json"
                    )
                )
                self.assertFalse(
                    self.state._is_in_allowed_reply_doc_root(
                        Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
                    )
                )
                self.assertTrue(
                    self.state._is_in_allowed_reply_doc_root(
                        Path.home() / "Library" / "Application Support" / "Claude-3p" / "local-agent-mode-sessions" / "abc" / "outputs" / "Report.md"
                    )
                )
                self.assertTrue(
                    self.state._is_in_allowed_reply_doc_root(
                        Path.home() / ".gemini" / "antigravity" / "brain" / "conv1" / "report.md"
                    )
                )
                self.assertFalse(
                    self.state._is_in_allowed_reply_doc_root(
                        fake_home / "secret.md", extra_roots=[Path("/")]
                    )
                )

                # Large .log is cleanly truncated at 512 KB
                st_big, _, raw_big = self._req(
                    "GET", f"/api/reply-doc?path={big_txt}", headers={"X-VoPort-Token": dev_tok}
                )
                self.assertEqual(st_big, 200)
                body_big = json.loads(raw_big.decode("utf-8"))
                self.assertTrue(body_big.get("truncated"))
                self.assertEqual(len(body_big.get("content", "")), 512 * 1024)

                # Cross-site probe with forged token returns 403 without locking 127.0.0.1
                for _ in range(12):
                    st_cs, _, _ = self._req(
                        "GET",
                        f"/api/reply-doc?path={ok_md}",
                        headers={"Origin": "https://evil.example", "X-VoPort-Token": "vpdev_bad"},
                    )
                    self.assertEqual(st_cs, 403)
                st_still, _, _ = self._req(
                    "GET", f"/api/reply-doc?path={ok_md}", headers={"X-VoPort-Token": dev_tok}
                )
                self.assertEqual(st_still, 200)
        finally:
            self.state.auth_token = orig_tok
            self.state.clear_auth_failures("127.0.0.1")

    def test_claude_desktop_present_files_extracted_and_previewable(self):
        import reply_reader as _rr

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "Application Support" / "outputs"
            out_dir.mkdir(parents=True)
            report = out_dir / "Review_Report.md"
            report.write_text("# Round 8 Report\n\nEverything passed.", encoding="utf-8")

            links = _rr._extract_presented_file_links([
                {
                    "type": "tool_use",
                    "name": "mcp__cowork__present_files",
                    "input": {"files": [{"file_path": str(report)}]},
                }
            ])
            self.assertEqual(len(links), 1)
            self.assertIn(f"(<file://{report}>)", links[0])

            # Registering the extracted link must allow /api/reply-doc preview even with spaces in path
            self.state.register_reply_docs_from_result({"turns": [{"role": "assistant", "text": links[0]}]})
            self.assertTrue(self.state.is_reply_doc_allowed(report))

    def test_low_severity_hardening_l8_l11_l19(self):
        # L8: cross-site GET /api/pair-info must return 403 and NOT mint a new pair code
        before_codes = dict(self.state._pair_codes)
        st_cs, _, _ = self._req(
            "GET",
            "/api/pair-info",
            headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
        )
        self.assertEqual(st_cs, 403)
        self.assertEqual(dict(self.state._pair_codes), before_codes)

        # L11: non-ASCII token with legacy master token enabled must return 401 cleanly (no 500 TypeError)
        orig_tok = self.state.auth_token
        orig_env = os.environ.get("VOPORT_ALLOW_LEGACY_MASTER_TOKEN")
        try:
            self.state.auth_token = "ascii-master-token"
            os.environ["VOPORT_ALLOW_LEGACY_MASTER_TOKEN"] = "1"
            ok, status, err_code, _ = self.state.verify_request_token(
                "令牌中文测试", ip="127.0.0.99", record_failure=False
            )
            self.assertFalse(ok)
            self.assertEqual(status, 401)
            self.assertEqual(err_code, "invalid_token")
        finally:
            self.state.auth_token = orig_tok
            if orig_env is None:
                os.environ.pop("VOPORT_ALLOW_LEGACY_MASTER_TOKEN", None)
            else:
                os.environ["VOPORT_ALLOW_LEGACY_MASTER_TOKEN"] = orig_env

        # L19: transient exception during dispatch_due_hosted_queues must re-queue item for retry
        import time as _time
        orig_get_sessions = self.state.get_sessions
        orig_inject = self.state._inject_text
        orig_resolve = self.state._resolve_agent
        qkey = self.state._composer_queue_key("codex", "codex:sess-l19")
        store = self.state._get_pending_queue_store()
        try:
            self.state.get_sessions = lambda force=False: {
                "sessions": [{"id": "codex:sess-l19", "raw_session_id": "sess-l19", "lifecycle": "idle"}]
            }
            self.state._resolve_agent = lambda aid: {"id": "codex", "name": "Codex"}

            def _boom(**_kw):
                raise RuntimeError("transient desktop error")

            self.state._inject_text = _boom
            with self.state._get_queue_lock():
                store[qkey] = [{
                    "id": "q_l19_test",
                    "agent": "codex",
                    "session_id": "codex:sess-l19",
                    "text": "keep me",
                    "hosted": True,
                    "sent_epoch": _time.time(),
                    "_idle_streak": 2,
                }]
            res = self.state.dispatch_due_hosted_queues(min_idle_polls=1)
            self.assertEqual(len(res), 1)
            self.assertFalse(res[0]["ok"])
            with self.state._get_queue_lock():
                remaining = list(store.get(qkey) or [])
                store.pop(qkey, None)
            self.assertEqual(len(remaining), 1)
            self.assertEqual(remaining[0]["id"], "q_l19_test")
            self.assertEqual(remaining[0]["_retry_count"], 1)
        finally:
            self.state.get_sessions = orig_get_sessions
            self.state._inject_text = orig_inject
            self.state._resolve_agent = orig_resolve

    def test_issue_14_local_console_quota_endpoints_and_cross_site_guard(self):
        # Same-origin loopback desktop console must access quota endpoints without a mobile vpdev_ token
        st_qp, _, raw_qp = self._req("GET", "/api/quota-providers")
        self.assertEqual(st_qp, 200)
        self.assertTrue(json.loads(raw_qp.decode("utf-8")).get("ok"))

        # Cross-site browser origins hitting 127.0.0.1 must still be blocked with 403
        for method, path in (
            ("GET", "/api/quotas"),
            ("GET", "/api/quota-providers"),
            ("POST", "/api/quota-providers/test"),
        ):
            st_cs, _, _ = self._req(
                method,
                path,
                body=b"{}" if method == "POST" else None,
                headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
            )
            self.assertEqual(st_cs, 403, msg=f"Expected 403 for cross-site {method} {path}")


if __name__ == "__main__":
    unittest.main()
