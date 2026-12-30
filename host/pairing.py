#!/usr/bin/env python3
"""Zero-dependency QR code generator, pairing URI builder/parser, and token persistence.

Implements ISO/IEC 18004 QR Code encoding in pure Python (Byte mode, Versions 1-10,
Error Correction Levels L and M) with both compact Unicode half-block terminal output
and crisp scalable SVG output. Also provides the shared `voport://pair` URI
contract and persistent access token helpers.
"""
from __future__ import annotations

import ipaddress
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, quote, unquote, urlparse

# ---------------------------------------------------------------------------
# ISO/IEC 18004 QR Code Tables (Versions 1-10, ECC Levels L & M)
# ---------------------------------------------------------------------------

# Alignment pattern center coordinates per version (ISO/IEC 18004 Table E.1)
_ALIGNMENT_COORDS: dict[int, tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
}

# Remainder bits per version (ISO/IEC 18004 Table 1)
_REMAINDER_BITS: dict[int, int] = {
    1: 0,
    2: 7,
    3: 7,
    4: 7,
    5: 7,
    6: 7,
    7: 0,
    8: 0,
    9: 0,
    10: 0,
}

# EC block specification: (ec_codewords_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw)
# Verified against ISO/IEC 18004 Table 9.
_EC_TABLE: dict[str, dict[int, tuple[int, int, int, int, int]]] = {
    "L": {
        1: (7, 1, 19, 0, 0),
        2: (10, 1, 34, 0, 0),
        3: (15, 1, 55, 0, 0),
        4: (20, 1, 80, 0, 0),
        5: (26, 1, 108, 0, 0),
        6: (18, 2, 68, 0, 0),
        7: (20, 2, 78, 0, 0),
        8: (24, 2, 97, 0, 0),
        9: (30, 2, 116, 0, 0),
        10: (18, 2, 68, 2, 69),
    },
    "M": {
        1: (10, 1, 16, 0, 0),
        2: (16, 1, 28, 0, 0),
        3: (26, 1, 44, 0, 0),
        4: (18, 2, 32, 0, 0),
        5: (24, 2, 43, 0, 0),
        6: (16, 4, 27, 0, 0),
        7: (18, 4, 31, 0, 0),
        8: (22, 2, 38, 2, 39),
        9: (22, 3, 36, 2, 37),
        10: (26, 4, 43, 1, 44),
    },
}

# 2-bit EC level indicator for format information (ISO/IEC 18004 Table 12)
_EC_FORMAT_BITS: dict[str, int] = {
    "L": 0b01,
    "M": 0b00,
}

# Precomputed GF(256) exp/log tables with primitive polynomial 0x11D (x^8 + x^4 + x^3 + x^2 + 1)
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]

_RS_POLY_CACHE: dict[int, tuple[int, ...]] = {}


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> tuple[int, ...]:
    cached = _RS_POLY_CACHE.get(degree)
    if cached is not None:
        return cached
    poly = [1]
    for i in range(degree):
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    result = tuple(poly)
    _RS_POLY_CACHE[degree] = result
    return result


def rs_encode_block(data: list[int] | bytes, ec_len: int) -> list[int]:
    """Compute Reed-Solomon error correction codewords in GF(256) (poly 0x11D)."""
    gen = _rs_generator_poly(ec_len)
    rem = [0] * ec_len
    for byte in data:
        factor = byte ^ rem[0]
        rem = rem[1:] + [0]
        if factor != 0:
            for j in range(ec_len):
                rem[j] ^= _gf_mul(gen[j + 1], factor)
    return rem


def compute_format_bits(ecc: str, mask: int) -> int:
    """Compute 15-bit BCH(15,5) format information masked with 0x5412."""
    level = ecc.upper()
    if level not in _EC_FORMAT_BITS:
        raise ValueError(f"Unsupported ECC level: {ecc}")
    if not (0 <= mask <= 7):
        raise ValueError(f"Invalid mask pattern: {mask}")
    data = (_EC_FORMAT_BITS[level] << 3) | mask
    rem = data << 10
    for i in range(4, -1, -1):
        if rem & (1 << (i + 10)):
            rem ^= 0x537 << i
    return ((data << 10) | rem) ^ 0x5412


def compute_version_bits(version: int) -> int:
    """Compute 18-bit BCH(18,6) version information for Versions >= 7."""
    if version < 7:
        raise ValueError("Version info is only defined for QR Version >= 7")
    rem = version << 12
    for i in range(5, -1, -1):
        if rem & (1 << (i + 12)):
            rem ^= 0x1F25 << i
    return (version << 12) | rem


def _byte_capacity(version: int, ecc: str) -> int:
    _, g1_b, g1_d, g2_b, g2_d = _EC_TABLE[ecc][version]
    total_data_cw = g1_b * g1_d + g2_b * g2_d
    cc_bits = 8 if version <= 9 else 16
    return (total_data_cw * 8 - 4 - cc_bits) // 8


def _select_version(payload_len: int, ecc: str) -> int:
    for version in range(1, 11):
        if payload_len <= _byte_capacity(version, ecc):
            return version
    max_cap = _byte_capacity(10, ecc)
    raise ValueError(
        f"Payload too large for QR Versions 1-10 at ECC {ecc}: {payload_len} bytes (max {max_cap})"
    )


def _encode_data_codewords(payload: bytes, version: int, ecc: str) -> list[int]:
    _, g1_b, g1_d, g2_b, g2_d = _EC_TABLE[ecc][version]
    total_data_cw = g1_b * g1_d + g2_b * g2_d
    total_data_bits = total_data_cw * 8

    bits: list[int] = []

    def _push(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    # Byte mode indicator (0100) + character count indicator
    _push(0b0100, 4)
    _push(len(payload), 8 if version <= 9 else 16)
    for b in payload:
        _push(b, 8)

    # Terminator (up to 4 zero bits)
    term_len = min(4, total_data_bits - len(bits))
    bits.extend([0] * term_len)

    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        codewords.append(val)

    # Pad bytes alternating 0xEC, 0x11
    pad_cycle = (0xEC, 0x11)
    idx = 0
    while len(codewords) < total_data_cw:
        codewords.append(pad_cycle[idx & 1])
        idx += 1

    return codewords


def _build_interleaved_stream(data_cw: list[int], version: int, ecc: str) -> list[int]:
    ec_len, g1_b, g1_d, g2_b, g2_d = _EC_TABLE[ecc][version]
    data_blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []

    offset = 0
    for _ in range(g1_b):
        blk = data_cw[offset : offset + g1_d]
        offset += g1_d
        data_blocks.append(blk)
        ec_blocks.append(rs_encode_block(blk, ec_len))
    for _ in range(g2_b):
        blk = data_cw[offset : offset + g2_d]
        offset += g2_d
        data_blocks.append(blk)
        ec_blocks.append(rs_encode_block(blk, ec_len))

    interleaved: list[int] = []
    max_data_len = max(len(b) for b in data_blocks)
    for i in range(max_data_len):
        for blk in data_blocks:
            if i < len(blk):
                interleaved.append(blk[i])
    for i in range(ec_len):
        for blk in ec_blocks:
            interleaved.append(blk[i])

    bitstream: list[int] = []
    for cw in interleaved:
        for shift in range(7, -1, -1):
            bitstream.append((cw >> shift) & 1)
    bitstream.extend([0] * _REMAINDER_BITS[version])
    return bitstream


def _init_function_matrix(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 4 * version + 17
    matrix = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def _set_func(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            matrix[r][c] = val
            is_func[r][c] = True

    # 1. Finder patterns (7x7) + 1-module light separator
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    dark = False
                elif dr in (0, 6) or dc in (0, 6):
                    dark = True
                elif 2 <= dr <= 4 and 2 <= dc <= 4:
                    dark = True
                else:
                    dark = False
                _set_func(r, c, dark)

    # 2. Timing patterns (row 6 and col 6)
    for i in range(8, size - 8):
        dark = (i % 2) == 0
        _set_func(6, i, dark)
        _set_func(i, 6, dark)

    # 3. Alignment patterns (5x5)
    coords = _ALIGNMENT_COORDS[version]
    if coords:
        first, last = coords[0], coords[-1]
        for r0 in coords:
            for c0 in coords:
                if (r0 == first and c0 == first) or (r0 == first and c0 == last) or (r0 == last and c0 == first):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        dist = max(abs(dr), abs(dc))
                        _set_func(r0 + dr, c0 + dc, dist != 1)

    # 4. Dark module + reserved format information slots
    _set_func(4 * version + 9, 8, True)
    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(size - 8, size):
        is_func[8][i] = True
    for i in range(size - 7, size):
        is_func[i][8] = True

    # 5. Version information (Versions >= 7)
    if version >= 7:
        vbits = compute_version_bits(version)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r_bl = size - 11 + (i % 3)
            c_bl = i // 3
            _set_func(r_bl, c_bl, bit)
            _set_func(c_bl, r_bl, bit)

    return matrix, is_func


def _place_data_bits(
    matrix: list[list[bool]], is_func: list[list[bool]], bitstream: list[int]
) -> None:
    size = len(matrix)
    bit_idx = 0
    total_bits = len(bitstream)
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for c in (col, col - 1):
                if not is_func[row][c]:
                    if bit_idx < total_bits:
                        matrix[row][c] = bool(bitstream[bit_idx])
                        bit_idx += 1
                    else:
                        matrix[row][c] = False
        upward = not upward
        col -= 2


def _mask_bit(mask: int, r: int, c: int) -> bool:
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    if mask == 7:
        return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0
    raise ValueError(f"Invalid mask pattern: {mask}")


def _write_format_info(matrix: list[list[bool]], ecc: str, mask: int) -> None:
    size = len(matrix)
    bits = compute_format_bits(ecc, mask)

    def _b(pos: int) -> bool:
        return bool((bits >> pos) & 1)

    # Copy 1 around top-left finder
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
    for idx, (r, c) in enumerate(tl_coords):
        matrix[r][c] = _b(14 - idx)

    # Copy 2: bottom-left vertical (bits 14..8) + top-right horizontal (bits 7..0)
    for i in range(7):
        matrix[size - 1 - i][8] = _b(14 - i)
    for i in range(8):
        matrix[8][size - 8 + i] = _b(7 - i)


def _apply_mask(
    base: list[list[bool]], is_func: list[list[bool]], ecc: str, mask: int
) -> list[list[bool]]:
    size = len(base)
    out = [row[:] for row in base]
    for r in range(size):
        for c in range(size):
            if not is_func[r][c] and _mask_bit(mask, r, c):
                out[r][c] = not out[r][c]
    _write_format_info(out, ecc, mask)
    return out


_FINDER_PAT_A = (True, False, True, True, True, False, True, False, False, False, False)
_FINDER_PAT_B = (False, False, False, False, True, False, True, True, True, False, True)


def _penalty_score(matrix: list[list[bool]]) -> int:
    """Evaluate standard ISO/IEC 18004 4-rule mask penalty score."""
    size = len(matrix)
    penalty = 0

    # Rule 1: Runs of >= 5 same-color modules in rows & columns
    for r in range(size):
        row = matrix[r]
        run_color = row[0]
        run_len = 1
        for c in range(1, size):
            if row[c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_color = row[c]
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    for c in range(size):
        run_color = matrix[0][c]
        run_len = 1
        for r in range(1, size):
            if matrix[r][c] == run_color:
                run_len += 1
            else:
                if run_len >= 5:
                    penalty += 3 + (run_len - 5)
                run_color = matrix[r][c]
                run_len = 1
        if run_len >= 5:
            penalty += 3 + (run_len - 5)

    # Rule 2: 2x2 blocks of same-color modules
    for r in range(size - 1):
        row0 = matrix[r]
        row1 = matrix[r + 1]
        for c in range(size - 1):
            v = row0[c]
            if row0[c + 1] == v and row1[c] == v and row1[c + 1] == v:
                penalty += 3

    # Rule 3: 1:1:3:1:1 finder-like patterns with 4-module light quiet on either side
    for r in range(size):
        row = tuple(matrix[r])
        for c in range(size - 10):
            seg = row[c : c + 11]
            if seg == _FINDER_PAT_A or seg == _FINDER_PAT_B:
                penalty += 40
    for c in range(size):
        col = tuple(matrix[r][c] for r in range(size))
        for r in range(size - 10):
            seg = col[r : r + 11]
            if seg == _FINDER_PAT_A or seg == _FINDER_PAT_B:
                penalty += 40

    # Rule 4: Dark/light balance deviation from 50%
    dark_count = sum(1 for row in matrix for cell in row if cell)
    total = size * size
    # k = abs(20 * dark - 10 * total) // total == abs(percent - 50) // 5
    k = abs(dark_count * 20 - total * 10) // total
    penalty += k * 10

    return penalty


def encode_qr_matrix(
    data: str | bytes, ecc: str = "M", version: int | None = None
) -> list[list[bool]]:
    """Encode UTF-8 string or bytes into a standard ISO/IEC 18004 QR boolean matrix.

    Returns a square `size x size` list of booleans where `True` is a dark module
    and `False` is a light module (without quiet zone border).
    """
    level = (ecc or "M").upper()
    if level not in _EC_TABLE:
        raise ValueError(f"Unsupported ECC level: {ecc!r} (expected 'L' or 'M')")

    payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    if version is None:
        ver = _select_version(len(payload), level)
    else:
        if not (1 <= version <= 10):
            raise ValueError(f"Unsupported QR version: {version} (expected 1-10)")
        cap = _byte_capacity(version, level)
        if len(payload) > cap:
            raise ValueError(
                f"Payload ({len(payload)} bytes) exceeds Version {version}-{level} capacity ({cap})"
            )
        ver = version

    data_cw = _encode_data_codewords(payload, ver, level)
    bitstream = _build_interleaved_stream(data_cw, ver, level)
    base, is_func = _init_function_matrix(ver)
    _place_data_bits(base, is_func, bitstream)

    best_matrix: list[list[bool]] | None = None
    best_penalty: int | None = None
    for mask in range(8):
        cand = _apply_mask(base, is_func, level, mask)
        score = _penalty_score(cand)
        if best_penalty is None or score < best_penalty:
            best_penalty = score
            best_matrix = cand

    assert best_matrix is not None
    return best_matrix


def _encode_auto_ecc(data: str | bytes, ecc: str = "M") -> list[list[bool]]:
    level = (ecc or "M").upper()
    try:
        return encode_qr_matrix(data, ecc=level)
    except ValueError:
        if level == "M":
            return encode_qr_matrix(data, ecc="L")
        raise


def render_terminal_qr(
    data: str | bytes,
    ecc: str = "M",
    border: int = 2,
    invert: bool = True,
) -> str:
    """Render a compact Unicode half-block QR code for terminals (2 rows per line).

    With `invert=True` (default), light modules are rendered with full/half ink blocks
    so dark-background terminals display dark QR modules on a bright white quiet zone.
    """
    matrix = _encode_auto_ecc(data, ecc=ecc)
    size = len(matrix)
    pad = max(0, int(border))
    full_size = size + 2 * pad

    def _module(r: int, c: int) -> bool:
        if r < 0 or r >= size or c < 0 or c >= size:
            dark = False
        else:
            dark = matrix[r][c]
        return (not dark) if invert else dark

    lines: list[str] = []
    for y in range(0, full_size, 2):
        row_chars: list[str] = []
        r_top = y - pad
        r_bot = y + 1 - pad
        for x in range(full_size):
            c = x - pad
            top = _module(r_top, c)
            bot = _module(r_bot, c) if (y + 1) < full_size else (True if invert else False)
            if top and bot:
                row_chars.append("█")
            elif top and not bot:
                row_chars.append("▀")
            elif not top and bot:
                row_chars.append("▄")
            else:
                row_chars.append(" ")
        lines.append("".join(row_chars))
    return "\n".join(lines)


def render_svg_qr(
    data: str | bytes,
    ecc: str = "M",
    border: int = 4,
    module_size: int = 8,
    dark: str = "#0f172a",
    light: str = "#ffffff",
    logo: bool = True,
) -> str:
    """Render a crisp, high-reliability SVG QR code (subtle squircle finder eyes,
    connected solid square modules for 100% jsQR / iOS Web photo-scan & camera compatibility,
    4-module ISO quiet zone, and a centered monochrome VoPort emblem)."""
    import math

    matrix = _encode_auto_ecc(data, ecc=ecc)
    size = len(matrix)
    pad = max(0, int(border))
    dim = size + 2 * pad
    px = dim * max(1, int(module_size))

    mid = (size - 1) / 2.0
    # Keep center logo compact and omit on dense multi-host QRs (size >= 45)
    # so ECC M (15%) reserves maximum recovery margin for phone camera / jsQR decoding.
    use_logo = bool(logo and 25 <= size < 45)
    # Keep center cutout compact (<= ~3% of total modules) so ECC M (15%) retains
    # generous recovery headroom for phone camera glare, moire, and jsQR photo decoding.
    cut_r = max(2.8, min(3.8, size * 0.085)) if use_logo else 0.0

    def _in_finder(r: int, c: int) -> bool:
        return (
            (r < 7 and c < 7)
            or (r < 7 and c >= size - 7)
            or (r >= size - 7 and c < 7)
        )

    path_parts: list[str] = []
    for r, row in enumerate(matrix):
        for c, val in enumerate(row):
            if not val or _in_finder(r, c):
                continue
            if use_logo and math.hypot(r - mid, c - mid) <= cut_r:
                continue
            path_parts.append(f"M{c + pad} {r + pad}h1.02v1.02h-1.02z")

    # Three crisp squircle finder eyes (subtle rx preserves ISO 1:1:3:1:1 scan ratios for jsQR)
    finder_origins = (
        (pad, pad),
        (size - 7 + pad, pad),
        (pad, size - 7 + pad),
    )
    finder_svg = "".join(
        f'<rect x="{x0 + 0.5:.1f}" y="{y0 + 0.5:.1f}" width="6" height="6" rx="1.1" '
        f'fill="none" stroke="{dark}" stroke-width="1"/>'
        f'<rect x="{x0 + 2:.1f}" y="{y0 + 2:.1f}" width="3" height="3" rx="0.6" fill="{dark}"/>'
        for x0, y0 in finder_origins
    )

    logo_svg = ""
    if use_logo:
        center = mid + pad + 0.5
        badge_r = cut_r - 0.15
        logo_box = badge_r * 1.38
        scale = logo_box / 36.0
        tx = center - logo_box / 2.0
        ty = center - logo_box / 2.0
        logo_svg = (
            f'<circle cx="{center:.2f}" cy="{center:.2f}" r="{badge_r:.2f}" '
            f'fill="{light}" stroke="{dark}" stroke-width="0.32" stroke-opacity="0.22"/>'
            f'<g transform="translate({tx:.2f} {ty:.2f}) scale({scale:.4f})">'
            f'<rect x="3" y="15" width="4" height="10" rx="2" fill="{dark}"/>'
            f'<rect x="9" y="10" width="4" height="18" rx="2" fill="{dark}"/>'
            f'<rect x="15" y="7" width="4" height="24" rx="2" fill="{dark}"/>'
            f'<rect x="21" y="11" width="4" height="17" rx="2" fill="{dark}"/>'
            f'<rect x="27" y="17" width="4" height="10" rx="2" fill="{dark}"/>'
            f'<path d="M34 3L22 8.5L27.6 10.7L29.8 16L34 3Z" fill="{dark}"/>'
            f"</g>"
        )

    path_d = "".join(path_parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{px}" height="{px}" role="img" aria-label="VoPort Pairing QR Code">'
        f'<rect width="{dim}" height="{dim}" rx="2.5" fill="{light}"/>'
        f'<path d="{path_d}" fill="{dark}"/>'
        f"{finder_svg}"
        f"{logo_svg}"
        f"</svg>"
    )


# ---------------------------------------------------------------------------
# Pairing URI contract:
#   voport://pair?v=1&name=<urlencoded>&os=<macOS|Windows|Linux>&port=<int>&hosts=<comma-separated-ips>&token=<urlencoded>
# ---------------------------------------------------------------------------

PAIR_SCHEME = "voport"
ACCEPTED_PAIR_SCHEMES = ("voport", "aipassport")
PAIR_HOST = "pair"
PAIR_VERSION = 1


def is_tailscale_ip(ip: str) -> bool:
    """Return True if IPv4 address falls in CGNAT / Tailscale 100.64.0.0/10 range."""
    try:
        addr = ipaddress.ip_address(ip.strip())
        if isinstance(addr, ipaddress.IPv4Address):
            return addr in ipaddress.ip_network("100.64.0.0/10")
    except ValueError:
        pass
    return False


def is_private_lan_ip(ip: str) -> bool:
    """Return True if IPv4 address is RFC1918 LAN (10/8, 172.16/12, 192.168/16)."""
    try:
        addr = ipaddress.ip_address(ip.strip())
        if isinstance(addr, ipaddress.IPv4Address):
            return addr.is_private and not is_tailscale_ip(ip) and not addr.is_loopback and not addr.is_link_local
    except ValueError:
        pass
    return False


def sort_hosts_for_pairing(hosts: Iterable[str]) -> list[str]:
    """Deduplicate and prioritize LAN IPs before Tailscale and other IPs."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in hosts:
        h = str(raw or "").strip()
        if not h or h in seen:
            continue
        seen.add(h)
        cleaned.append(h)

    def _rank(ip: str) -> int:
        if is_private_lan_ip(ip):
            return 0
        if is_tailscale_ip(ip):
            return 1
        return 2

    return sorted(cleaned, key=_rank)


def normalize_os_name(os_name: str) -> str:
    low = (os_name or "").strip().lower()
    if low in ("darwin", "macos", "mac", "osx", "os x"):
        return "macOS"
    if low in ("windows", "win", "win32"):
        return "Windows"
    if low in ("linux",):
        return "Linux"
    return (os_name or "Linux").strip() or "Linux"


def build_pair_uri(
    name: str,
    os_name: str,
    port: int,
    hosts: Iterable[str],
    token: str = "",
    pair_code: str = "",
) -> str:
    """Build canonical `voport://pair?...` URI matching Android scanner contract."""
    clean_name = (name or "VoPort-Host").strip() or "VoPort-Host"
    clean_os = normalize_os_name(os_name)
    port_int = int(port)
    if not (1 <= port_int <= 65535):
        raise ValueError(f"Invalid port: {port}")

    ordered_hosts = sort_hosts_for_pairing(hosts)
    hosts_param = ",".join(quote(h, safe=".:[]") for h in ordered_hosts)
    clean_token = (token or "").strip()
    clean_code = (pair_code or "").strip()

    auth_param = (
        f"&pair_code={quote(clean_code, safe='')}"
        if clean_code
        else f"&token={quote(clean_token, safe='')}"
    )

    return (
        f"{PAIR_SCHEME}://{PAIR_HOST}"
        f"?v={PAIR_VERSION}"
        f"&name={quote(clean_name, safe='')}"
        f"&os={quote(clean_os, safe='')}"
        f"&port={port_int}"
        f"&hosts={hosts_param}"
        f"{auth_param}"
    )


def parse_pair_uri(uri: str) -> dict[str, Any]:
    """Parse and validate a `voport://pair?...` (or legacy `aipassport://pair?...`) URI."""
    if not isinstance(uri, str) or not uri.strip():
        raise ValueError("Pairing URI must be a non-empty string")
    parsed = urlparse(uri.strip())
    if parsed.scheme.lower() not in ACCEPTED_PAIR_SCHEMES or parsed.netloc.lower() != PAIR_HOST:
        raise ValueError(f"Invalid pairing URI scheme/host: {uri!r}")

    qs = parse_qs(parsed.query, keep_blank_values=True)

    raw_v = (qs.get("v") or ["1"])[0].strip()
    try:
        version = int(raw_v)
    except ValueError as exc:
        raise ValueError(f"Invalid pairing URI version: {raw_v!r}") from exc
    if version != PAIR_VERSION:
        raise ValueError(f"Unsupported pairing URI version: {version}")

    raw_port = (qs.get("port") or [""])[0].strip()
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise ValueError(f"Invalid pairing URI port: {raw_port!r}") from exc
    if not (1 <= port <= 65535):
        raise ValueError(f"Port out of range: {port}")

    raw_hosts = (qs.get("hosts") or [""])[0]
    hosts = [
        unquote(part).strip()
        for part in raw_hosts.split(",")
        if unquote(part).strip()
    ]

    name = unquote((qs.get("name") or [""])[0]).strip()
    os_name = normalize_os_name(unquote((qs.get("os") or ["Linux"])[0]))
    token = unquote((qs.get("token") or [""])[0]).strip()
    pair_code = unquote((qs.get("pair_code") or [""])[0]).strip()

    out: dict[str, Any] = {
        "v": version,
        "name": name,
        "os": os_name,
        "port": port,
        "hosts": hosts,
        "token": token,
    }
    if pair_code:
        out["pair_code"] = pair_code
    return out


# ---------------------------------------------------------------------------
# Persistent Access Token Helpers
# ---------------------------------------------------------------------------


def get_config_dir() -> Path:
    override = (
        os.environ.get("VOPORT_CONFIG_DIR", "").strip()
        or os.environ.get("AI_PASSPORT_CONFIG_DIR", "").strip()
    )
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "voport"


def get_token_file() -> Path:
    return get_config_dir() / "pair_token.json"


def generate_token(nbytes: int = 18) -> str:
    """Generate a URL-safe cryptographically random access token."""
    return secrets.token_urlsafe(nbytes)


def save_token(token: str) -> Path:
    """Persist access token atomically with restricted file permissions."""
    clean = (token or "").strip()
    path = get_token_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "token": clean,
        "updated_at": int(time.time()),
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    return path


def load_token() -> str | None:
    """Load persisted token if present and non-empty, otherwise return None."""
    path = get_token_file()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            tok = str(data.get("token") or "").strip()
            return tok or None
    except Exception:
        return None
    return None


def load_or_create_token(auto_create: bool = False) -> str | None:
    """Return persisted token if present; optionally generate & persist one if missing."""
    existing = load_token()
    if existing:
        return existing
    if not auto_create:
        return None
    fresh = generate_token()
    save_token(fresh)
    return fresh


def rotate_token() -> str:
    """Generate, persist, and return a brand-new access token."""
    fresh = generate_token()
    save_token(fresh)
    return fresh


def disable_token() -> None:
    """Remove persisted token file so auth is disabled on future startups."""
    path = get_token_file()
    try:
        if path.exists():
            path.unlink()
    except OSError:
        # Fallback: overwrite with empty token if unlink fails on locked file
        save_token("")
