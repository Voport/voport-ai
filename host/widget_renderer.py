"""Render WorkBuddy ``show_widget`` HTML/SVG payloads to PNG for mobile clients.

Desktop WorkBuddy renders inline visualizer widgets from a ``widget_code`` HTML/SVG
fragment. VoPort's mobile reader only displays Markdown + raster/vector images, so
we rasterize the fragment once (cached by content hash) into ``~/.voport/widgets``
and attach the resulting local path to ``turn["images"]``. The existing
``/api/reply-media`` allowlist then serves it to Android / iOS.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import struct
import subprocess
import threading
import zlib
from pathlib import Path
from typing import Any

WIDGET_CACHE_DIR = Path.home() / ".voport" / "widgets"
_RENDER_LOCK = threading.Lock()

_MAX_WIDGET_CHARS = 250_000
_MAX_PNG_BYTES = 8 * 1024 * 1024
_MIN_VIEWPORT_W = 480
_MAX_VIEWPORT_W = 900
_DEFAULT_VIEWPORT_W = 720
_DEFAULT_VIEWPORT_H = 1100
_MAX_VIEWPORT_H = 1500
_CHROME_TIMEOUT_SEC = 25

# Light-theme host contract matching WorkBuddy's visualizer widget guidelines.
# widget_code relies on these CSS variables and .c-* / .box / .arr classes being
# provided by the host iframe; without them var(--node-bg) resolves to black.
_WIDGET_BASE_CSS = """
:root{
  color-scheme:light;
  --font-sans:system-ui,-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  --font-mono:"SF Mono",Monaco,"Cascadia Code","Roboto Mono",Consolas,monospace;
  --color-background-primary:#ffffff;
  --color-background-secondary:#f7f7f5;
  --color-background-tertiary:#eeedeb;
  --color-text-primary:#2c2c2a;
  --color-text-secondary:#5f5e5b;
  --color-border-tertiary:#d3d1c7;
  --background:var(--color-background-primary);
  --foreground:var(--color-text-primary);
  --card:var(--background); --card-foreground:var(--foreground);
  --secondary:var(--color-background-secondary); --secondary-foreground:var(--foreground);
  --muted:var(--color-background-secondary); --muted-foreground:var(--color-text-secondary);
  --border:var(--color-border-tertiary);
  --viz-series-1:#378add; --viz-series-2:#1d9e75; --viz-series-3:#d85a30;
  --viz-series-4:#7f77dd; --viz-series-5:#d4537e; --viz-series-6:#ba7517;
  --viz-series-7:#639922; --viz-series-8:#e24b4a; --viz-series-9:#888780;
  --status-info:var(--viz-series-1);
  --status-success:var(--viz-series-7);
  --status-warning:var(--viz-series-6);
  --status-danger:var(--viz-series-8);
  --status-info-surface:color-mix(in srgb,var(--status-info) 12%,var(--background));
  --status-success-surface:color-mix(in srgb,var(--status-success) 12%,var(--background));
  --status-warning-surface:color-mix(in srgb,var(--status-warning) 12%,var(--background));
  --status-danger-surface:color-mix(in srgb,var(--status-danger) 12%,var(--background));
}
html,body{margin:0;padding:0;background:#ffffff;color:var(--foreground);
  font-family:var(--font-sans);font-size:14px;line-height:1.5;}
body{padding:14px;box-sizing:border-box;min-width:320px;}
*,*::before,*::after{box-sizing:border-box;}
#root{width:100%;overflow:visible;overflow-x:hidden;}
#root>svg:only-child{display:block;width:100%;height:auto;}
svg{max-width:100%;height:auto;display:block;}
img{max-width:100%;height:auto;}
svg defs marker#arrowhead{fill:var(--color-text-secondary)!important;}
.t{font-family:var(--font-sans);font-size:14px;fill:var(--color-text-primary);}
.ts{font-family:var(--font-sans);font-size:12px;fill:var(--color-text-secondary);}
.th{font-family:var(--font-sans);font-size:14px;font-weight:500;fill:var(--color-text-primary);}
.box{fill:var(--color-background-secondary);stroke:var(--color-border-tertiary);stroke-width:1;rx:6;}
.arr{stroke:var(--color-text-secondary)!important;stroke-width:1.5;fill:none!important;marker-end:url(#arrowhead);}
.leader{stroke:var(--color-border-tertiary)!important;stroke-width:0.5;stroke-dasharray:4 2;fill:none!important;}
.c-purple{--node-accent:var(--viz-series-4);}
.c-teal{--node-accent:var(--viz-series-2);}
.c-coral{--node-accent:var(--viz-series-3);}
.c-pink{--node-accent:var(--viz-series-5);}
.c-gray{--node-accent:var(--viz-series-9);}
.c-blue{--node-accent:var(--viz-series-1);}
.c-green{--node-accent:var(--viz-series-7);}
.c-amber{--node-accent:var(--viz-series-6);}
.c-red{--node-accent:var(--viz-series-8);}
.c-purple,.c-teal,.c-coral,.c-pink,.c-gray,.c-blue,.c-green,.c-amber,.c-red{
  --node-bg:color-mix(in srgb,var(--node-accent) 14%,transparent);
  --node-border:var(--node-accent);
  --node-text:color-mix(in srgb,var(--node-accent) 24%,var(--foreground));
  --node-text-sub:color-mix(in srgb,var(--node-accent) 56%,var(--foreground));
}
#root .c-purple .box,#root .c-teal .box,#root .c-coral .box,
#root .c-pink .box,#root .c-gray .box,#root .c-blue .box,
#root .c-green .box,#root .c-amber .box,#root .c-red .box{
  fill:var(--node-bg)!important;stroke:var(--node-border)!important;
}
#root .c-purple .t,#root .c-teal .t,#root .c-coral .t,
#root .c-pink .t,#root .c-gray .t,#root .c-blue .t,
#root .c-green .t,#root .c-amber .t,#root .c-red .t,
#root .c-purple .th,#root .c-teal .th,#root .c-coral .th,
#root .c-pink .th,#root .c-gray .th,#root .c-blue .th,
#root .c-green .th,#root .c-amber .th,#root .c-red .th{
  fill:var(--node-text)!important;
}
#root .c-purple .ts,#root .c-teal .ts,#root .c-coral .ts,
#root .c-pink .ts,#root .c-gray .ts,#root .c-blue .ts,
#root .c-green .ts,#root .c-amber .ts,#root .c-red .ts{
  fill:var(--node-text-sub)!important;
}
#root .c-purple rect,#root .c-teal rect,#root .c-coral rect,
#root .c-pink rect,#root .c-gray rect,#root .c-blue rect,
#root .c-green rect,#root .c-amber rect,#root .c-red rect,
#root .c-purple circle,#root .c-teal circle,#root .c-coral circle,
#root .c-pink circle,#root .c-gray circle,#root .c-blue circle,
#root .c-green circle,#root .c-amber circle,#root .c-red circle,
#root .c-purple ellipse,#root .c-teal ellipse,#root .c-coral ellipse,
#root .c-pink ellipse,#root .c-gray ellipse,#root .c-blue ellipse,
#root .c-green ellipse,#root .c-amber ellipse,#root .c-red ellipse{
  fill:var(--node-bg)!important;stroke:var(--node-border)!important;
}
#root .c-purple text,#root .c-teal text,#root .c-coral text,
#root .c-pink text,#root .c-gray text,#root .c-blue text,
#root .c-green text,#root .c-amber text,#root .c-red text{
  fill:var(--node-text)!important;
}
"""

_SCRIPT_RE = re.compile(r"<\s*script\b[^>]*>.*?<\s*/\s*script\s*>", re.IGNORECASE | re.DOTALL)
_UNSAFE_TAG_RE = re.compile(
    r"<\s*/?\s*(?:script|iframe|object|embed|applet|form|link|meta|base)\b[^>]*>",
    re.IGNORECASE,
)
_EVENT_ATTR_RE = re.compile(
    r"\s+on[a-z]+\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+)",
    re.IGNORECASE,
)
_JS_URL_RE = re.compile(r"(?:javascript|vbscript)\s*:", re.IGNORECASE)
_BODY_RE = re.compile(r"<body\b[^>]*>(.*?)</body\s*>", re.IGNORECASE | re.DOTALL)
_SVG_OPEN_RE = re.compile(r"<svg\b([^>]*)>", re.IGNORECASE)
_VIEWBOX_RE = re.compile(r"\bviewBox\s*=\s*[\"']\s*([-\d.]+)[\s,]+([-\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)\s*[\"']", re.IGNORECASE)
_WIDTH_ATTR_RE = re.compile(r"\bwidth\s*=\s*[\"']([\d.]+)(?:px)?[\"']", re.IGNORECASE)
_HEIGHT_ATTR_RE = re.compile(r"\bheight\s*=\s*[\"']([\d.]+)(?:px)?[\"']", re.IGNORECASE)
_BLANK_RE = re.compile(r"[\s\u00a0]+")


def sanitize_widget_code(code: str) -> str:
    """Strip active content from a widget fragment before handing it to the renderer."""
    s = str(code or "")
    if not s.strip():
        return ""
    s = _SCRIPT_RE.sub("", s)
    s = _UNSAFE_TAG_RE.sub("", s)
    s = _EVENT_ATTR_RE.sub("", s)
    s = _JS_URL_RE.sub("", s)
    body_m = _BODY_RE.search(s)
    if body_m:
        s = body_m.group(1)
    return s.strip()


def _find_chrome() -> str | None:
    env = os.environ.get("VOPORT_WIDGET_CHROME", "").strip()
    if env and Path(env).is_file():
        return env
    for name in ("google-chrome", "chromium", "chromium-browser", "msedge", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    candidates = (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Chromium\Application\chrome.exe",
    )
    for cand in candidates:
        if Path(cand).is_file():
            return cand
    return None


def _viewport_for_code(code: str) -> tuple[int, int]:
    """Estimate a sane viewport from an SVG viewBox/width/height, else use defaults."""
    m = _SVG_OPEN_RE.search(code)
    if not m:
        return _DEFAULT_VIEWPORT_W, _DEFAULT_VIEWPORT_H
    attrs = m.group(1) or ""
    vb = _VIEWBOX_RE.search(attrs)
    if vb:
        try:
            vb_w, vb_h = float(vb.group(3)), float(vb.group(4))
            if vb_w > 0 and vb_h > 0:
                w = max(_MIN_VIEWPORT_W, min(_MAX_VIEWPORT_W, int(round(vb_w))))
                ratio = vb_h / vb_w
                h = max(240, min(_MAX_VIEWPORT_H, int(round(w * ratio)) + 48))
                return w, h
        except ValueError:
            pass
    wm = _WIDTH_ATTR_RE.search(attrs)
    hm = _HEIGHT_ATTR_RE.search(attrs)
    if wm and hm:
        try:
            w_raw, h_raw = float(wm.group(1)), float(hm.group(1))
            if w_raw > 0 and h_raw > 0:
                w = max(_MIN_VIEWPORT_W, min(_MAX_VIEWPORT_W, int(round(w_raw))))
                h = max(240, min(_MAX_VIEWPORT_H, int(round(w * h_raw / w_raw)) + 48))
                return w, h
        except ValueError:
            pass
    return _DEFAULT_VIEWPORT_W, _DEFAULT_VIEWPORT_H


def _build_wrapper_html(fragment: str) -> str:
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"<style>{_WIDGET_BASE_CSS}</style></head><body>"
        f'<div id="root">{fragment}</div>'
        "</body></html>"
    )


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_rows(data: bytes) -> tuple[int, int, int, list[bytearray]] | None:
    """Decode a non-interlaced 8-bit RGB/RGBA PNG into unfiltered scanlines."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos = 8
    width = height = color_type = 0
    idat = bytearray()
    while pos + 8 <= len(data):
        chunk_len = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + chunk_len]
        pos += 12 + chunk_len
        if ctype == b"IHDR":
            if chunk_len < 13:
                return None
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(">IIBBBBB", body[:13])
            if bit_depth != 8 or interlace != 0 or color_type not in (2, 6):
                return None
        elif ctype == b"IDAT":
            idat.extend(body)
        elif ctype == b"IEND":
            break
    if width <= 0 or height <= 0 or not idat:
        return None
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error:
        return None
    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    if len(raw) < height * (stride + 1):
        return None
    rows: list[bytearray] = []
    prev = bytearray(stride)
    off = 0
    for _ in range(height):
        filt = raw[off]
        off += 1
        cur = bytearray(raw[off:off + stride])
        off += stride
        if filt == 1:
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif filt == 2:
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + _paeth(left, up, ul)) & 0xFF
        elif filt != 0:
            return None
        rows.append(cur)
        prev = cur
    return width, height, bpp, rows


def _encode_png(width: int, height: int, bpp: int, rows: list[bytearray]) -> bytes:
    color_type = 2 if bpp == 3 else 6

    def chunk(ctype: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + ctype + body + struct.pack(">I", zlib.crc32(ctype + body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    payload = bytearray()
    for row in rows[:height]:
        payload.append(0)  # filter None
        payload.extend(row)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(payload), level=6))
        + chunk(b"IEND", b"")
    )


def _crop_trailing_blank(png_bytes: bytes, pad: int = 24) -> bytes:
    """Trim empty white space below the widget so mobile cards stay compact."""
    decoded = _decode_png_rows(png_bytes)
    if decoded is None:
        return png_bytes
    width, height, bpp, rows = decoded
    # Scan from the bottom to find the last row with visible content.
    last_content = -1
    for y in range(height - 1, -1, -1):
        row = rows[y]
        found = False
        for x in range(width):
            i = x * bpp
            r, g, b = row[i], row[i + 1], row[i + 2]
            alpha = row[i + 3] if bpp == 4 else 255
            if alpha > 8 and (r < 246 or g < 246 or b < 246):
                found = True
                break
        if found:
            last_content = y
            break
    if last_content < 0:
        return png_bytes
    new_height = min(height, last_content + pad + 1)
    if new_height >= height - 8:
        return png_bytes
    return _encode_png(width, new_height, bpp, rows)


def _render_with_chrome(chrome: str, fragment: str, dest: Path) -> bool:
    w, h = _viewport_for_code(fragment)
    wrapper = _build_wrapper_html(fragment)
    tmp_html = dest.with_suffix(".html")
    tmp_png = dest.with_suffix(".tmp.png")
    try:
        tmp_html.write_text(wrapper, encoding="utf-8")
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--disable-background-networking",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--force-device-scale-factor=2",
            f"--window-size={w},{h}",
            f"--screenshot={tmp_png}",
            tmp_html.as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=_CHROME_TIMEOUT_SEC, check=False)
        if proc.returncode != 0 or not tmp_png.is_file():
            return False
        raw = tmp_png.read_bytes()
        if len(raw) < 128 or len(raw) > _MAX_PNG_BYTES:
            return False
        cropped = _crop_trailing_blank(raw)
        os.replace(tmp_png, dest)
        dest.write_bytes(cropped)
        return True
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    finally:
        try:
            tmp_html.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            tmp_png.unlink(missing_ok=True)
        except OSError:
            pass


def render_widget_image(widget_code: str, alt: str = "可视化图表") -> dict[str, str] | None:
    """Return ``{"src": <local path>, "alt": ...}`` for a rendered widget, or None.

    Results are cached by content hash. PNG is preferred; if no headless browser is
    available and the fragment contains an SVG, the sanitized SVG is saved directly
    (``/api/reply-media`` already serves ``image/svg+xml``) as a graceful fallback.
    """
    code = str(widget_code or "")
    if len(code.strip()) < 16 or len(code) > _MAX_WIDGET_CHARS:
        return None
    clean = sanitize_widget_code(code)
    if len(clean) < 16:
        return None
    digest = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:24]
    cache_dir = WIDGET_CACHE_DIR
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    png_path = cache_dir / f"{digest}.png"
    if png_path.is_file() and png_path.stat().st_size > 128:
        return {"src": str(png_path), "alt": alt}

    with _RENDER_LOCK:
        if png_path.is_file() and png_path.stat().st_size > 128:
            return {"src": str(png_path), "alt": alt}
        chrome = _find_chrome()
        if chrome and _render_with_chrome(chrome, clean, png_path):
            return {"src": str(png_path), "alt": alt}
        if _SVG_OPEN_RE.search(clean):
            svg_path = cache_dir / f"{digest}.svg"
            if not svg_path.is_file():
                try:
                    svg_path.write_text(clean, encoding="utf-8")
                except OSError:
                    return None
            return {"src": str(svg_path), "alt": alt}
    return None


__all__ = ["WIDGET_CACHE_DIR", "render_widget_image", "sanitize_widget_code"]
