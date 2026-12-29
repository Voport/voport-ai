"""Tests for show_widget -> PNG rendering and generic JSONL widget extraction."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import session_monitor  # noqa: F401  (import order avoids circular import)
import reply_reader as rr
import widget_renderer as wr

_SAMPLE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 120" width="360" height="120">'
    '<rect x="1" y="1" width="358" height="118" rx="8" fill="#eff6ff" stroke="#0284c7"/>'
    '<text x="20" y="60" font-size="15" fill="#0369a1">更新检查的访问路径</text>'
    '</svg>'
)


class WidgetRendererTests(unittest.TestCase):
    def test_sanitize_removes_active_content(self):
        dirty = (
            '<div onclick="alert(1)"><script>alert("x")</script>'
            '<iframe src="https://evil.example"></iframe>'
            '<a href="javascript:alert(2)">link</a>ok</div>'
        )
        clean = wr.sanitize_widget_code(dirty)
        self.assertNotIn("script", clean.lower())
        self.assertNotIn("iframe", clean.lower())
        self.assertNotIn("onclick", clean.lower())
        self.assertNotIn("javascript:", clean.lower())
        self.assertIn("ok", clean)

    def test_sanitize_unwraps_full_html_document(self):
        doc = '<!doctype html><html><head><style>body{color:red}</style></head><body><svg viewBox="0 0 10 10"></svg></body></html>'
        clean = wr.sanitize_widget_code(doc)
        self.assertTrue(clean.startswith("<svg"))
        self.assertNotIn("<html", clean.lower())

    def test_render_png_and_cache(self):
        if not wr._find_chrome():
            self.skipTest("no headless Chrome available")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(wr, "WIDGET_CACHE_DIR", Path(tmp)):
                first = wr.render_widget_image(_SAMPLE_SVG, alt="流程图")
                self.assertIsNotNone(first)
                self.assertEqual(first["alt"], "流程图")
                self.assertTrue(first["src"].endswith(".png"))
                self.assertTrue(Path(first["src"]).is_file())
                self.assertGreater(Path(first["src"]).stat().st_size, 128)
                with Path(first["src"]).open("rb") as f:
                    self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
                with mock.patch.object(wr, "_render_with_chrome", side_effect=AssertionError("re-rendered")):
                    second = wr.render_widget_image(_SAMPLE_SVG)
                self.assertEqual(first["src"], second["src"])

    def test_svg_fallback_without_chrome(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(wr, "WIDGET_CACHE_DIR", Path(tmp)), \
                 mock.patch.object(wr, "_find_chrome", return_value=None):
                res = wr.render_widget_image(_SAMPLE_SVG)
                self.assertIsNotNone(res)
                self.assertTrue(res["src"].endswith(".svg"))
                self.assertTrue(Path(res["src"]).is_file())


class WidgetExtractionTests(unittest.TestCase):
    def test_extract_widget_code_variants(self):
        code = _SAMPLE_SVG
        self.assertEqual(
            rr._extract_widget_code({"type": "function_call", "name": "show_widget", "arguments": json.dumps({"widget_code": code})}),
            code,
        )
        self.assertEqual(
            rr._extract_widget_code({"type": "assistant", "content": [{"type": "tool_use", "name": "visualizer:show_widget", "input": {"widgetCode": code}}]}),
            code,
        )
        self.assertEqual(
            rr._extract_widget_code({"type": "custom_tool_call", "name": "show_widget", "providerData": {"rawInput": {"arguments": {"widget_code": code}}}}),
            code,
        )
        self.assertEqual(
            rr._extract_widget_code({"type": "function_call", "name": "other_tool", "arguments": json.dumps({"widget_code": code})}),
            "",
        )

    def test_generic_jsonl_full_turns_attaches_widget_png(self):
        sid = "aaaa1111-2222-3333-4444-555566667777"
        lines = [
            {"role": "user", "content": [{"type": "input_text", "text": "<user_query>帮我画个图</user_query>"}], "timestamp": "2026-12-29T10:00:00Z"},
            {"role": "assistant", "content": [{"type": "output_text", "text": "我把链路画成图："}], "timestamp": "2026-12-29T10:00:10Z"},
            {"type": "function_call", "name": "show_widget", "arguments": json.dumps({"widget_code": _SAMPLE_SVG}), "timestamp": "2026-12-29T10:00:11Z"},
            {"role": "assistant", "content": [{"type": "output_text", "text": "两边都指向官方仓库。"}], "timestamp": "2026-12-29T10:00:12Z"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            proj = home / ".workbuddy" / "projects" / "demo"
            proj.mkdir(parents=True)
            (proj / f"{sid}.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in lines), encoding="utf-8"
            )
            with mock.patch.object(rr, "_render_widget_image", return_value={"src": "/tmp/widget.png", "alt": "可视化图表"}):
                res = rr.get_session_full_reply(f"workbuddy:{sid}", home=home)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["turns"]), 2)
            # The widget must be inlined between the two text paragraphs, not
            # appended to turn.images (which renders after the whole turn).
            self.assertEqual(
                res["turns"][1]["text"],
                "我把链路画成图：\n\n![可视化图表](/tmp/widget.png)\n\n两边都指向官方仓库。",
            )
            self.assertEqual(res["turns"][1].get("images") or [], [])

    def test_generic_jsonl_widget_before_first_reply_is_prepended(self):
        sid = "bbbb2222-3333-4444-5555-666677778888"
        lines = [
            {"role": "user", "content": [{"type": "input_text", "text": "<user_query>直接上图</user_query>"}], "timestamp": "2026-12-29T10:00:00Z"},
            {"type": "function_call", "name": "show_widget", "arguments": json.dumps({"widget_code": _SAMPLE_SVG}), "timestamp": "2026-12-29T10:00:01Z"},
            {"role": "assistant", "content": [{"type": "output_text", "text": "图如上。"}], "timestamp": "2026-12-29T10:00:02Z"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            proj = home / ".workbuddy" / "projects" / "demo"
            proj.mkdir(parents=True)
            (proj / f"{sid}.jsonl").write_text(
                "\n".join(json.dumps(x, ensure_ascii=False) for x in lines), encoding="utf-8"
            )
            with mock.patch.object(rr, "_render_widget_image", return_value={"src": "/tmp/w2.png", "alt": "可视化图表"}):
                res = rr.get_session_full_reply(f"workbuddy:{sid}", home=home)
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["turns"]), 2)
            self.assertEqual(res["turns"][1]["text"], "![可视化图表](/tmp/w2.png)\n\n图如上。")
            self.assertEqual(res["turns"][1].get("images") or [], [])


if __name__ == "__main__":
    unittest.main()
