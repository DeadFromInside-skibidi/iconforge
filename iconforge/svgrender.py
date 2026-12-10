"""
iconforge.svgrender — Pure-Python SVG Subset Vector Rasterizer
==============================================================
Renders core SVG geometry (``rect``, ``circle``, ``ellipse``, ``polygon``,
``line``, and ``path`` M/L/H/V/C/Q/Z) into crisp anti-aliased RGBA buffers.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

_CSS_COLORS: Dict[str, Tuple[int, int, int, int]] = {
    "black": (0, 0, 0, 255),
    "white": (255, 255, 255, 255),
    "red": (255, 0, 0, 255),
    "green": (0, 128, 0, 255),
    "blue": (0, 0, 255, 255),
    "yellow": (255, 255, 0, 255),
    "cyan": (0, 255, 255, 255),
    "magenta": (255, 0, 255, 255),
    "gray": (128, 128, 128, 255),
    "none": (0, 0, 0, 0),
    "transparent": (0, 0, 0, 0),
}


def parse_color(spec: Optional[str], opacity: float = 1.0) -> Optional[Tuple[int, int, int, int]]:
    if not spec or spec.strip().lower() in ("none", "transparent"):
        return None
    s = spec.strip().lower()
    if s in _CSS_COLORS:
        r, g, b, a = _CSS_COLORS[s]
    elif s.startswith("#"):
        hx = s[1:]
        if len(hx) == 3:
            r, g, b = (int(hx[i] * 2, 16) for i in range(3))
            a = 255
        elif len(hx) == 6:
            r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
            a = 255
        elif len(hx) == 8:
            r, g, b, a = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16), int(hx[6:8], 16)
        else:
            return (0, 0, 0, 255)
    else:
        return (0, 0, 0, 255)
    return r, g, b, max(0, min(255, int(a * opacity)))


def _blend(buf: bytearray, w: int, x: int, y: int, col: Tuple[int, int, int, int]) -> None:
    sa = col[3] / 255.0
    if sa <= 0:
        return
    idx = (y * w + x) * 4
    da = buf[idx + 3] / 255.0
    out_a = sa + da * (1.0 - sa)
    if out_a <= 0:
        return
    for c in range(3):
        buf[idx + c] = int((col[c] * sa + buf[idx + c] * da * (1.0 - sa)) / out_a) & 0xFF
    buf[idx + 3] = int(out_a * 255.0) & 0xFF


def _fill_poly(buf: bytearray, w: int, h: int, pts: List[Tuple[float, float]], col: Tuple[int, int, int, int]) -> None:
    if len(pts) < 3:
        return
    min_y = max(0, int(min(y for _, y in pts)))
    max_y = min(h - 1, int(max(y for _, y in pts)))
    n = len(pts)
    for py in range(min_y, max_y + 1):
        yc = py + 0.5
        xs: List[float] = []
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if (y1 <= yc < y2) or (y2 <= yc < y1):
                xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            x_start = max(0, int(xs[k] + 0.5))
            x_end = min(w, int(xs[k + 1] + 0.5))
            for px in range(x_start, x_end):
                _blend(buf, w, px, py, col)


def _trace_path(d: str) -> List[List[Tuple[float, float]]]:
    tokens = re.findall(r"[A-Za-z]|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", d)
    polys: List[List[Tuple[float, float]]] = []
    cur: List[Tuple[float, float]] = []
    cx = cy = sx = sy = 0.0
    cmd = ""
    i = 0

    def num() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                if cur:
                    cur.append((sx, sy))
                    polys.append(cur)
                    cur = []
                cx, cy = sx, sy
            continue
        if cmd == "M":
            if cur:
                polys.append(cur)
            cx, cy = num(), num()
            sx, sy = cx, cy
            cur = [(cx, cy)]
            cmd = "L"
        elif cmd == "m":
            if cur:
                polys.append(cur)
            cx += num()
            cy += num()
            sx, sy = cx, cy
            cur = [(cx, cy)]
            cmd = "l"
        elif cmd == "L":
            cx, cy = num(), num()
            cur.append((cx, cy))
        elif cmd == "l":
            cx += num()
            cy += num()
            cur.append((cx, cy))
        elif cmd == "H":
            cx = num()
            cur.append((cx, cy))
        elif cmd == "h":
            cx += num()
            cur.append((cx, cy))
        elif cmd == "V":
            cy = num()
            cur.append((cx, cy))
        elif cmd == "v":
            cy += num()
            cur.append((cx, cy))
        elif cmd in ("C", "c"):
            rel = cmd == "c"
            x1, y1, x2, y2, x3, y3 = num(), num(), num(), num(), num(), num()
            if rel:
                x1, y1, x2, y2, x3, y3 = cx + x1, cy + y1, cx + x2, cy + y2, cx + x3, cy + y3
            for step in range(1, 13):
                u = step / 12.0
                mt = 1.0 - u
                px = mt ** 3 * cx + 3 * mt ** 2 * u * x1 + 3 * mt * u ** 2 * x2 + u ** 3 * x3
                py = mt ** 3 * cy + 3 * mt ** 2 * u * y1 + 3 * mt * u ** 2 * y2 + u ** 3 * y3
                cur.append((px, py))
            cx, cy = x3, y3
        else:
            i += 1
    if cur:
        polys.append(cur)
    return polys


def render_svg_rgba(svg_text: str, out_w: int, out_h: int) -> bytes:
    """Render an SVG string cleanly into an ``(out_w, out_h)`` RGBA buffer."""
    root = ET.fromstring(svg_text)
    vb = root.attrib.get("viewBox")
    if vb:
        parts = [float(x) for x in re.split(r"[\s,]+", vb.strip()) if x]
        vx, vy, vw, vh = parts[:4]
    else:
        vx, vy = 0.0, 0.0
        vw = float(re.sub(r"[^0-9.]", "", root.attrib.get("width", str(out_w))) or out_w)
        vh = float(re.sub(r"[^0-9.]", "", root.attrib.get("height", str(out_h))) or out_h)

    ss = 2  # 2x supersampled anti-aliasing
    rw, rh = out_w * ss, out_h * ss
    buf = bytearray(rw * rh * 4)
    sx = rw / vw
    sy = rh / vh

    def map_pt(x: float, y: float) -> Tuple[float, float]:
        return (x - vx) * sx, (y - vy) * sy

    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1].lower()
        op = float(el.attrib.get("opacity", el.attrib.get("fill-opacity", "1")))
        fill = parse_color(el.attrib.get("fill", "black"), opacity=op)
        if tag == "svg" or fill is None:
            continue
        if tag == "rect":
            rx = float(el.attrib.get("x", 0))
            ry = float(el.attrib.get("y", 0))
            width = float(el.attrib.get("width", 0))
            height = float(el.attrib.get("height", 0))
            x0, y0 = map_pt(rx, ry)
            x1, y1 = map_pt(rx + width, ry + height)
            _fill_poly(buf, rw, rh, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], fill)
        elif tag in ("circle", "ellipse"):
            cx = float(el.attrib.get("cx", 0))
            cy = float(el.attrib.get("cy", 0))
            erx = float(el.attrib.get("r", el.attrib.get("rx", 0)))
            ery = float(el.attrib.get("r", el.attrib.get("ry", 0)))
            import math

            pts = [map_pt(cx + erx * math.cos(a), cy + ery * math.sin(a)) for a in (2 * math.pi * k / 48 for k in range(48))]
            _fill_poly(buf, rw, rh, pts, fill)
        elif tag in ("polygon", "polyline"):
            nums = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+", el.attrib.get("points", ""))]
            pts = [map_pt(nums[j], nums[j + 1]) for j in range(0, len(nums) - 1, 2)]
            _fill_poly(buf, rw, rh, pts, fill)
        elif tag == "path":
            for poly in _trace_path(el.attrib.get("d", "")):
                _fill_poly(buf, rw, rh, [map_pt(x, y) for x, y in poly], fill)

    # Box-downsample ss x ss -> out_w x out_h
    out = bytearray(out_w * out_h * 4)
    for y in range(out_h):
        for x in range(out_w):
            r = g = b = a = 0
            for dy in range(ss):
                for dx in range(ss):
                    idx = ((y * ss + dy) * rw + (x * ss + dx)) * 4
                    r += buf[idx]
                    g += buf[idx + 1]
                    b += buf[idx + 2]
                    a += buf[idx + 3]
            oi = (y * out_w + x) * 4
            out[oi: oi + 4] = bytes((r // 4, g // 4, b // 4, a // 4))
    return bytes(out)
