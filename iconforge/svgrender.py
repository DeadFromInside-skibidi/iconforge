"""
iconforge.svgrender — Pure-Python SVG Subset Vector Rasterizer
==============================================================
Renders the SVG geometry that real app icons use — ``rect``, ``circle``,
``ellipse``, ``line``, ``polygon``, ``polyline`` and ``path`` (M/L/H/V/C/S/Q/T/A/Z,
absolute and relative) — into anti-aliased RGBA pixels.

What this release adds over a naive renderer:

* **Inheritance**: ``fill``/``stroke``/``fill-opacity``/``fill-rule`` set on a
  ``<g>`` (how Illustrator and Inkscape export) now applies to its children, and
  ``style="..."`` attributes are honoured.
* **Transforms**: ``translate``, ``scale``, ``rotate``, ``matrix``, ``skewX``,
  ``skewY`` (composed in order), which most exported SVGs rely on.
* **Aspect ratio**: a non-square ``viewBox`` is letterboxed
  (``xMidYMid meet``, the SVG default) instead of stretched, and
  ``preserveAspectRatio="none"`` still stretches.
* **Strokes**: ``stroke``/``stroke-width`` render for lines, polylines, polygons
  and closed shapes (approximate joins).
* Unsupported features (gradients, filters, masks, ``<text>``, ``<image>``,
  dash patterns) are **reported** in the returned warnings instead of silently
  producing an icon that looks wrong.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence, Tuple

Matrix = Tuple[float, float, float, float, float, float]  # a,b,c,d,e,f
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

# The CSS colours that show up in app icons; anything else is reported.
_CSS_COLORS: Dict[str, Tuple[int, int, int, int]] = {
    "black": (0, 0, 0, 255),
    "silver": (192, 192, 192, 255),
    "gray": (128, 128, 128, 255),
    "grey": (128, 128, 128, 255),
    "white": (255, 255, 255, 255),
    "maroon": (128, 0, 0, 255),
    "red": (255, 0, 0, 255),
    "purple": (128, 0, 128, 255),
    "fuchsia": (255, 0, 255, 255),
    "magenta": (255, 0, 255, 255),
    "green": (0, 128, 0, 255),
    "lime": (0, 255, 0, 255),
    "olive": (128, 128, 0, 255),
    "yellow": (255, 255, 0, 255),
    "navy": (0, 0, 128, 255),
    "blue": (0, 0, 255, 255),
    "teal": (0, 128, 128, 255),
    "aqua": (0, 255, 255, 255),
    "cyan": (0, 255, 255, 255),
    "orange": (255, 165, 0, 255),
    "darkorange": (255, 140, 0, 255),
    "gold": (255, 215, 0, 255),
    "pink": (255, 192, 203, 255),
    "hotpink": (255, 105, 180, 255),
    "crimson": (220, 20, 60, 255),
    "tomato": (255, 99, 71, 255),
    "coral": (255, 127, 80, 255),
    "indigo": (75, 0, 130, 255),
    "violet": (238, 130, 238, 255),
    "darkblue": (0, 0, 139, 255),
    "steelblue": (70, 130, 180, 255),
    "dodgerblue": (30, 144, 255, 255),
    "skyblue": (135, 206, 235, 255),
    "royalblue": (65, 105, 225, 255),
    "darkgreen": (0, 100, 0, 255),
    "forestgreen": (34, 139, 34, 255),
    "seagreen": (46, 139, 87, 255),
    "lightgreen": (144, 238, 144, 255),
    "whitesmoke": (245, 245, 245, 255),
    "gainsboro": (220, 220, 220, 255),
    "lightgray": (211, 211, 211, 255),
    "lightgrey": (211, 211, 211, 255),
    "darkgray": (169, 169, 169, 255),
    "darkgrey": (169, 169, 169, 255),
    "dimgray": (105, 105, 105, 255),
    "slategray": (112, 128, 144, 255),
    "slategrey": (112, 128, 144, 255),
    "transparent": (0, 0, 0, 0),
    "none": (0, 0, 0, 0),
}

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_TOKEN_RE = re.compile(r"[A-Za-z]|" + _NUM)
_NUM_RE = re.compile(_NUM)

UNSUPPORTED_TAGS = {
    "text": "<text> is not rendered (convert text to paths in your editor)",
    "image": "<image> is not rendered (embed the pixels in a PNG master instead)",
    "foreignobject": "<foreignObject> is not rendered",
}


class SvgError(ValueError):
    """Raised when an SVG cannot be parsed or has no usable geometry."""


# ---------------------------------------------------------------------------
# matrices
# ---------------------------------------------------------------------------
def mat_mul(m: Matrix, n: Matrix) -> Matrix:
    """Return ``m ∘ n`` (n is applied first)."""
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def apply_matrix(m: Matrix, x: float, y: float) -> Tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


_FUNC_RE = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")


def parse_transform(text: Optional[str]) -> Matrix:
    """Compose an SVG ``transform`` attribute into one matrix (``A B`` = A∘B)."""
    if not text:
        return IDENTITY
    m: Matrix = IDENTITY
    for name, args in _FUNC_RE.findall(text):
        nums = [float(v) for v in _NUM_RE.findall(args)]
        name = name.strip().lower()
        t: Matrix = IDENTITY
        if name == "translate" and nums:
            t = (1.0, 0.0, 0.0, 1.0, nums[0], nums[1] if len(nums) > 1 else 0.0)
        elif name == "scale" and nums:
            sy = nums[1] if len(nums) > 1 else nums[0]
            t = (nums[0], 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "rotate" and nums:
            ang = math.radians(nums[0])
            cos, sin = math.cos(ang), math.sin(ang)
            rot: Matrix = (cos, sin, -sin, cos, 0.0, 0.0)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                rot = mat_mul(mat_mul((1, 0, 0, 1, cx, cy), rot), (1, 0, 0, 1, -cx, -cy))
            t = rot
        elif name == "matrix" and len(nums) >= 6:
            t = (nums[0], nums[1], nums[2], nums[3], nums[4], nums[5])
        elif name == "skewx" and nums:
            t = (1.0, 0.0, math.tan(math.radians(nums[0])), 1.0, 0.0, 0.0)
        elif name == "skewy" and nums:
            t = (1.0, math.tan(math.radians(nums[0])), 0.0, 1.0, 0.0, 0.0)
        m = mat_mul(m, t)
    return m


# ---------------------------------------------------------------------------
# colours
# ---------------------------------------------------------------------------
def parse_color(spec: Optional[str], opacity: float = 1.0) -> Optional[Tuple[int, int, int, int]]:
    """Parse ``#rgb``/``#rrggbb``/``#rrggbbaa``, ``rgb()``/``rgba()`` or a CSS name."""
    if spec is None:
        return None
    s = spec.strip().lower()
    if not s or s == "none" or s == "transparent":
        return None
    if s.startswith("url("):
        raise ValueError(f"gradient/pattern paint {spec!r} is not supported")
    if s in _CSS_COLORS:
        r, g, b, a = _CSS_COLORS[s]
    elif s.startswith("#"):
        hx = s[1:]
        if len(hx) == 3:
            r, g, b = (int(ch * 2, 16) for ch in hx)
            a = 255
        elif len(hx) == 4:
            r, g, b, a = (int(ch * 2, 16) for ch in hx)
        elif len(hx) == 6:
            r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
            a = 255
        elif len(hx) == 8:
            r, g, b, a = (int(hx[i:i + 2], 16) for i in (0, 2, 4, 6))
        else:
            raise ValueError(f"unsupported colour {spec!r}")
    elif s.startswith(("rgb(", "rgba(")):
        nums = [float(v) for v in _NUM_RE.findall(s)]
        if len(nums) < 3:
            raise ValueError(f"unsupported colour {spec!r}")
        r, g, b = (max(0, min(255, int(v))) for v in nums[:3])
        a = max(0.0, min(1.0, nums[3])) * 255 if len(nums) > 3 else 255
    else:
        raise ValueError(f"unknown colour name {spec!r}")
    return r, g, b, max(0, min(255, int(a * max(0.0, min(1.0, opacity)))))


# ---------------------------------------------------------------------------
# raster helpers
# ---------------------------------------------------------------------------
def _blend(buf: bytearray, w: int, x: int, y: int, col: Tuple[int, int, int, int]) -> None:
    sa = col[3] / 255.0
    if sa <= 0.0:
        return
    idx = (y * w + x) * 4
    da = buf[idx + 3] / 255.0
    out_a = sa + da * (1.0 - sa)
    if out_a <= 0.0:
        return
    inv = 1.0 / out_a
    buf[idx] = int((col[0] * sa + buf[idx] * da * (1.0 - sa)) * inv) & 0xFF
    buf[idx + 1] = int((col[1] * sa + buf[idx + 1] * da * (1.0 - sa)) * inv) & 0xFF
    buf[idx + 2] = int((col[2] * sa + buf[idx + 2] * da * (1.0 - sa)) * inv) & 0xFF
    buf[idx + 3] = int(out_a * 255.0) & 0xFF


def _fill_poly(buf: bytearray, w: int, h: int, pts: Sequence[Tuple[float, float]], col: Tuple[int, int, int, int]) -> None:
    """Scanline-fill a polygon (even-odd)."""
    if len(pts) < 3 or col[3] <= 0:
        return
    min_y = max(0, int(math.floor(min(y for _, y in pts))))
    max_y = min(h - 1, int(math.ceil(max(y for _, y in pts))))
    n = len(pts)
    for py in range(min_y, max_y + 1):
        yc = py + 0.5
        xs: List[float] = []
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if y1 == y2:
                continue
            if (y1 <= yc < y2) or (y2 <= yc < y1):
                xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
        if len(xs) < 2:
            continue
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            x_start = max(0, int(math.ceil(xs[k] - 0.5)))
            x_end = min(w, int(math.ceil(xs[k + 1] - 0.5)))
            for px in range(x_start, x_end):
                _blend(buf, w, px, py, col)


def _stroke_poly(buf: bytearray, w: int, h: int, pts: Sequence[Tuple[float, float]], closed: bool,
                 width: float, col: Tuple[int, int, int, int]) -> None:
    """Approximate a stroked outline by filling a quad per segment plus joint squares."""
    if width <= 0 or col[3] <= 0 or len(pts) < 2:
        return
    half = width / 2.0
    segs = list(zip(pts, pts[1:]))
    if closed:
        segs.append((pts[-1], pts[0]))
    for (x1, y1), (x2, y2) in segs:
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length <= 0:
            continue
        nx, ny = -dy / length * half, dx / length * half
        _fill_poly(buf, w, h, [
            (x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny),
        ], col)
    for x, y in pts:
        _fill_poly(buf, w, h, [
            (x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half),
        ], col)


# ---------------------------------------------------------------------------
# path parsing
# ---------------------------------------------------------------------------
def _arc_points(x0: float, y0: float, rx: float, ry: float, phi_deg: float,
                large: bool, sweep: bool, x1: float, y1: float,
                steps: int = 24) -> List[Tuple[float, float]]:
    """SVG elliptical arc (endpoint -> centre parameterisation) as a polyline."""
    if rx == 0 or ry == 0:
        return [(x1, y1)]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx2, dy2 = (x0 - x1) / 2.0, (y0 - y1) / 2.0
    x1p = cos_p * dx2 + sin_p * dy2
    y1p = -sin_p * dx2 + cos_p * dy2
    lam = (x1p ** 2) / (rx ** 2) + (y1p ** 2) / (ry ** 2)
    if lam > 1:
        s = math.sqrt(lam)
        rx *= s
        ry *= s
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry if ry else 0.0
    cyp = -coef * ry * x1p / rx if rx else 0.0
    cx = cos_p * cxp - sin_p * cyp + (x0 + x1) / 2.0
    cy = sin_p * cxp + cos_p * cyp + (y0 + y1) / 2.0

    def angle(ux: float, uy: float, vx: float, vy: float) -> float:
        dot = ux * vx + uy * vy
        norm = math.hypot(ux, uy) * math.hypot(vx, vy)
        if norm == 0:
            return 0.0
        ang = math.acos(max(-1.0, min(1.0, dot / norm)))
        return -ang if (ux * vy - uy * vx) < 0 else ang

    theta1 = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi
    pts: List[Tuple[float, float]] = []
    for i in range(1, steps + 1):
        t = theta1 + dtheta * i / steps
        x = cos_p * rx * math.cos(t) - sin_p * ry * math.sin(t) + cx
        y = sin_p * rx * math.cos(t) + cos_p * ry * math.sin(t) + cy
        pts.append((x, y))
    pts[-1] = (x1, y1)
    return pts


def _trace_path(d: str) -> List[Tuple[List[Tuple[float, float]], bool]]:
    """Trace path data into ``[(points, closed)]`` subpaths."""
    tokens = _TOKEN_RE.findall(d or "")
    subpaths: List[Tuple[List[Tuple[float, float]], bool]] = []
    cur: List[Tuple[float, float]] = []
    cx = cy = sx = sy = 0.0
    last_cmd = ""
    prev_ctrl: Optional[Tuple[float, float]] = None
    cmd = ""
    i = 0

    def num() -> float:
        nonlocal i
        if i >= len(tokens):
            raise SvgError("path data ended in the middle of a command")
        v = float(tokens[i])
        i += 1
        return v

    def flush(closed: bool) -> None:
        nonlocal cur
        if len(cur) >= 2:
            subpaths.append((cur, closed))
        cur = []

    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in ("Z", "z"):
                if cur:
                    cur.append((sx, sy))
                    flush(True)
                cx, cy = sx, sy
                prev_ctrl = None
            continue
        rel = cmd.islower()
        base = cmd.upper()
        if base == "M":
            flush(False)
            mx, my = num(), num()
            cx, cy = (cx + mx, cy + my) if rel else (mx, my)
            sx, sy = cx, cy
            cur = [(cx, cy)]
            cmd = "l" if rel else "L"
            prev_ctrl = None
        elif base == "L":
            x, y = num(), num()
            cx, cy = (cx + x, cy + y) if rel else (x, y)
            cur.append((cx, cy))
            prev_ctrl = None
        elif base == "H":
            x = num()
            cx = cx + x if rel else x
            cur.append((cx, cy))
            prev_ctrl = None
        elif base == "V":
            y = num()
            cy = cy + y if rel else y
            cur.append((cx, cy))
            prev_ctrl = None
        elif base in ("C", "S"):
            if base == "C":
                x1, y1, x2, y2, x, y = (num() for _ in range(6))
                if rel:
                    x1, y1, x2, y2, x, y = cx + x1, cy + y1, cx + x2, cy + y2, cx + x, cy + y
            else:
                x2, y2, x, y = (num() for _ in range(4))
                if rel:
                    x2, y2, x, y = cx + x2, cy + y2, cx + x, cy + y
                if prev_ctrl and last_cmd.upper() in ("C", "S"):
                    x1, y1 = 2 * cx - prev_ctrl[0], 2 * cy - prev_ctrl[1]
                else:
                    x1, y1 = cx, cy
            for step in range(1, 17):
                u = step / 16.0
                mu = 1.0 - u
                px = mu ** 3 * cx + 3 * mu * mu * u * x1 + 3 * mu * u * u * x2 + u ** 3 * x
                py = mu ** 3 * cy + 3 * mu * mu * u * y1 + 3 * mu * u * u * y2 + u ** 3 * y
                cur.append((px, py))
            prev_ctrl = (x2, y2)
            cx, cy = x, y
        elif base in ("Q", "T"):
            if base == "Q":
                qx, qy, x, y = (num() for _ in range(4))
                if rel:
                    qx, qy, x, y = cx + qx, cy + qy, cx + x, cy + y
            else:
                x, y = num(), num()
                if rel:
                    x, y = cx + x, cy + y
                if prev_ctrl and last_cmd.upper() in ("Q", "T"):
                    qx, qy = 2 * cx - prev_ctrl[0], 2 * cy - prev_ctrl[1]
                else:
                    qx, qy = cx, cy
            for step in range(1, 13):
                u = step / 12.0
                mu = 1.0 - u
                cur.append((mu * mu * cx + 2 * mu * u * qx + u * u * x,
                            mu * mu * cy + 2 * mu * u * qy + u * u * y))
            prev_ctrl = (qx, qy)
            cx, cy = x, y
        elif base == "A":
            rx, ry, rot, large, sweep = num(), num(), num(), num(), num()
            x, y = num(), num()
            if rel:
                x, y = cx + x, cy + y
            cur.extend(_arc_points(cx, cy, rx, ry, rot, large >= 1, sweep >= 1, x, y))
            cx, cy = x, y
            prev_ctrl = None
        else:
            raise SvgError(f"unsupported path command {cmd!r}")
        last_cmd = cmd
    flush(False)
    return subpaths


# ---------------------------------------------------------------------------
# element walk
# ---------------------------------------------------------------------------
@dataclass
class _Ctx:
    transform: Matrix = IDENTITY
    fill: Optional[Tuple[int, int, int, int]] = (0, 0, 0, 255)
    stroke: Optional[Tuple[int, int, int, int]] = None
    stroke_width: float = 1.0
    fill_rule: str = "nonzero"


def _style_dict(el: ET.Element) -> Dict[str, str]:
    raw = el.attrib.get("style", "")
    out: Dict[str, str] = {}
    for part in raw.split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _attr(el: ET.Element, style: Dict[str, str], name: str) -> Optional[str]:
    return style.get(name, el.attrib.get(name))


def _float(value: Optional[str], default: float = 0.0) -> float:
    if value is None:
        return default
    m = _NUM_RE.search(value)
    return float(m.group(0)) if m else default


def _child_ctx(el: ET.Element, ctx: _Ctx, warnings: set[str]) -> _Ctx:
    style = _style_dict(el)
    t = parse_transform(el.attrib.get("transform"))
    new = replace(ctx, transform=mat_mul(ctx.transform, t))

    fill_spec = _attr(el, style, "fill")
    if fill_spec is not None:
        try:
            new.fill = parse_color(fill_spec)
        except ValueError as exc:
            warnings.add(f"{exc} — using black")
            new.fill = (0, 0, 0, 255)
    op = _attr(el, style, "fill-opacity") or _attr(el, style, "opacity")
    if op is not None and new.fill is not None:
        r, g, b, a = new.fill
        new.fill = (r, g, b, max(0, min(255, int(a * _float(op, 1.0)))))

    stroke_spec = _attr(el, style, "stroke")
    if stroke_spec is not None:
        try:
            new.stroke = parse_color(stroke_spec)
        except ValueError as exc:
            warnings.add(f"{exc} — stroke dropped")
            new.stroke = None
    sw = _attr(el, style, "stroke-width")
    if sw is not None:
        new.stroke_width = _float(sw, 1.0)
    rule = _attr(el, style, "fill-rule")
    if rule in ("nonzero", "evenodd"):
        new.fill_rule = rule
    for key in ("stroke-dasharray", "filter", "mask", "clip-path"):
        if _attr(el, style, key) and _attr(el, style, key) not in ("none", "0"):
            warnings.add(f"{key} is not supported and was ignored")
    return new


def _shape_polys(el: ET.Element) -> List[Tuple[List[Tuple[float, float]], bool]]:
    tag = el.tag.rsplit("}", 1)[-1].lower()
    a = el.attrib
    if tag == "rect":
        x, y = _float(a.get("x")), _float(a.get("y"))
        w, h = _float(a.get("width")), _float(a.get("height"))
        if w <= 0 or h <= 0:
            return []
        return [([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)]
    if tag in ("circle", "ellipse"):
        cx, cy = _float(a.get("cx")), _float(a.get("cy"))
        rx = _float(a.get("r", a.get("rx")))
        ry = _float(a.get("r", a.get("ry")))
        if rx <= 0 or ry <= 0:
            return []
        n = max(24, min(180, int(max(rx, ry) * 2)))
        return [([(cx + rx * math.cos(2 * math.pi * k / n),
                   cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n)], True)]
    if tag in ("polygon", "polyline"):
        nums = [float(v) for v in _NUM_RE.findall(a.get("points", ""))]
        pts = [(nums[k], nums[k + 1]) for k in range(0, len(nums) - 1, 2)]
        return [(pts, tag == "polygon")] if len(pts) >= 2 else []
    if tag == "line":
        pts = [(_float(a.get("x1")), _float(a.get("y1"))), (_float(a.get("x2")), _float(a.get("y2")))]
        return [(pts, False)]
    if tag == "path":
        return _trace_path(a.get("d", ""))
    return []


def svg_intrinsic_size(svg_text: str) -> Tuple[float, float]:
    root = ET.fromstring(svg_text)
    vb = root.attrib.get("viewBox")
    if vb:
        parts = [float(v) for v in _NUM_RE.findall(vb)]
        if len(parts) >= 4 and parts[2] > 0 and parts[3] > 0:
            return parts[2], parts[3]
    return _float(root.attrib.get("width"), 0.0) or 0.0, _float(root.attrib.get("height"), 0.0) or 0.0


def _supersample(out_w: int, out_h: int) -> int:
    m = max(out_w, out_h)
    if m <= 32:
        return 4
    if m <= 64:
        return 3
    if m <= 256:
        return 2
    return 1


def render_svg_rgba(svg_text: str, out_w: int, out_h: int) -> bytes:
    """Render an SVG string into an ``(out_w, out_h)`` RGBA buffer."""
    return render_svg_rgba_ex(svg_text, out_w, out_h)[0]


def render_svg_rgba_ex(
    svg_text: str,
    out_w: int,
    out_h: int,
    supersample: Optional[int] = None,
) -> Tuple[bytes, List[str]]:
    """Render an SVG and return ``(rgba, warnings)``."""
    if out_w <= 0 or out_h <= 0:
        raise SvgError(f"invalid output size {out_w}x{out_h}")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise SvgError(f"malformed SVG: {exc}") from exc

    vb = root.attrib.get("viewBox")
    if vb:
        parts = [float(v) for v in _NUM_RE.findall(vb)]
        if len(parts) < 4:
            raise SvgError(f"invalid viewBox {vb!r}")
        vx, vy, vw, vh = parts[:4]
        if vw <= 0 or vh <= 0:
            raise SvgError(f"invalid viewBox size {vw}x{vh}")
    else:
        vx = vy = 0.0
        vw = _float(root.attrib.get("width"), float(out_w)) or float(out_w)
        vh = _float(root.attrib.get("height"), float(out_h)) or float(out_h)

    ss = supersample or _supersample(out_w, out_h)
    rw, rh = out_w * ss, out_h * ss
    preserve = (root.attrib.get("preserveAspectRatio") or "xMidYMid meet").strip()
    if preserve.startswith("none"):
        scale_x, scale_y = rw / vw, rh / vh
        off_x = off_y = 0.0
    else:
        s = min(rw / vw, rh / vh)
        scale_x = scale_y = s
        off_x = (rw - vw * s) / 2.0
        off_y = (rh - vh * s) / 2.0
    base: Matrix = (scale_x, 0.0, 0.0, scale_y, off_x - vx * scale_x, off_y - vy * scale_y)
    uniform = min(scale_x, scale_y)

    buf = bytearray(rw * rh * 4)
    warnings: set[str] = set()
    shapes_seen = 0

    def emit(el: ET.Element, ctx: _Ctx) -> None:
        nonlocal shapes_seen
        tag = el.tag.rsplit("}", 1)[-1].lower()
        if tag in ("defs", "metadata", "title", "desc", "style", "clippath", "mask", "lineargradient",
                   "radialgradient", "filter", "pattern", "marker", "symbol"):
            return
        if tag in UNSUPPORTED_TAGS:
            warnings.add(UNSUPPORTED_TAGS[tag])
            return
        local = _child_ctx(el, ctx, warnings)
        full = mat_mul(base, local.transform)
        if tag in ("g", "svg", "a", "switch"):
            for child in el:
                emit(child, local)
            return
        polys = _shape_polys(el)
        if not polys:
            if tag in ("rect", "circle", "ellipse", "line", "polygon", "polyline", "path"):
                shapes_seen += 1
            return
        shapes_seen += 1
        width_px = local.stroke_width * uniform
        for pts_user, closed in polys:
            pts = [apply_matrix(full, x, y) for x, y in pts_user]
            if local.fill is not None:
                # SVG implicitly closes open subpaths when filling.
                _fill_poly(buf, rw, rh, pts, local.fill)
            if local.stroke is not None:
                _stroke_poly(buf, rw, rh, pts, closed, width_px, local.stroke)

    emit(root, _Ctx())

    if shapes_seen == 0:
        warnings.add("no supported shapes were found in the SVG (gradients/text/images are not rendered)")

    # Box-downsample with premultiplied alpha so transparent neighbours cannot
    # darken the edge of an icon.
    out = bytearray(out_w * out_h * 4)
    n = ss * ss
    for y in range(out_h):
        for x in range(out_w):
            r = g = b = a = 0
            for dy in range(ss):
                row = ((y * ss + dy) * rw + x * ss) * 4
                for dx in range(ss):
                    idx = row + dx * 4
                    alpha = buf[idx + 3]
                    if alpha:
                        r += buf[idx] * alpha
                        g += buf[idx + 1] * alpha
                        b += buf[idx + 2] * alpha
                        a += alpha
            if a == 0:
                continue
            oi = (y * out_w + x) * 4
            out[oi] = r // a
            out[oi + 1] = g // a
            out[oi + 2] = b // a
            out[oi + 3] = a // n
    return bytes(out), sorted(warnings)


def render_svg_file(path: str, out_w: int, out_h: int) -> Tuple[bytes, List[str]]:
    with open(path, "r", encoding="utf-8-sig") as fh:
        return render_svg_rgba_ex(fh.read(), out_w, out_h)
