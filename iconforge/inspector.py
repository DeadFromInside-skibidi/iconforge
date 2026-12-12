"""
iconforge.inspector — Unified Inspect & Verify Helpers
======================================================
One entry point for the CLI, the GUI and CI scripts:

* :func:`detect_kind` — ``'ico'``, ``'icns'``, ``'png'``, ``'svg'`` or ``'unknown'``.
* :func:`inspect_target` — describe any of those inputs.
* :func:`verify_target` — return ``{"ok": bool, "problems": [...]}``.
"""

from __future__ import annotations

import os
import struct
from typing import Any, Dict, List

from .formats import verify_icns, verify_ico
from .pngcodec import PngError, decode_png_rgba, png_info
from .svgrender import SvgError, render_svg_rgba_ex, svg_intrinsic_size


def detect_kind(path: str) -> str:
    if not os.path.isfile(path):
        return "unknown"
    with open(path, "rb") as fh:
        head = fh.read(8)
    if head.startswith(b"\x89PNG"):
        return "png"
    if head.startswith(b"icns"):
        return "icns"
    if len(head) >= 6:
        res, itype, count = struct.unpack("<HHH", head[:6])
        if res == 0 and itype == 1 and 0 < count <= 256:
            return "ico"
    low = path.lower()
    if low.endswith(".ico"):
        return "ico"
    if low.endswith((".svg", ".svgz")):
        return "svg"
    return "unknown"


def inspect_target(path: str) -> Dict[str, Any]:
    """Describe an ``.ico``, ``.icns``, ``.png`` or ``.svg``."""
    kind = detect_kind(path)
    with open(path, "rb") as fh:
        raw = fh.read()
    if kind == "ico":
        info = verify_ico(raw)
        return {"path": os.path.abspath(path), "kind": "ico", **info}
    if kind == "icns":
        info = verify_icns(raw)
        return {"path": os.path.abspath(path), "kind": "icns", **info}
    if kind == "png":
        info = png_info(raw, path)
        w, h, _rgba = decode_png_rgba(raw, path)
        info.update({"width": w, "height": h, "has_alpha": True})
        return info
    if kind == "svg":
        text = raw.decode("utf-8-sig", "replace")
        w, h = svg_intrinsic_size(text)
        rgba, warnings = render_svg_rgba_ex(text, 64, 64)
        opaque = sum(1 for i in range(3, len(rgba), 4) if rgba[i] > 0)
        return {
            "path": os.path.abspath(path),
            "kind": "svg",
            "width": w,
            "height": h,
            "warnings": warnings,
            "coverage_at_64px": round(opaque / (64 * 64), 4),
        }
    raise ValueError(
        f"{path}: unrecognised input (expected .ico, .icns, .png or .svg)"
    )


def verify_target(path: str) -> Dict[str, Any]:
    """Verify one icon file. Never raises for bad input; returns ``ok``/``problems``."""
    problems: List[str] = []
    try:
        kind = detect_kind(path)
    except OSError as exc:
        return {"path": os.path.abspath(path), "kind": "unknown", "ok": False, "problems": [str(exc)]}
    detail: Dict[str, Any] = {}
    if kind in ("ico", "icns"):
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
            detail = verify_ico(raw) if kind == "ico" else verify_icns(raw)
        except (OSError, ValueError) as exc:
            problems.append(str(exc))
    elif kind == "png":
        try:
            with open(path, "rb") as fh:
                w, h, _ = decode_png_rgba(fh.read(), path)
            detail = {"width": w, "height": h}
        except (OSError, PngError, ValueError) as exc:
            problems.append(str(exc))
    elif kind == "svg":
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                text = fh.read()
            _rgba, warnings = render_svg_rgba_ex(text, 64, 64)
            detail = {"warnings": warnings}
            # Unsupported features are reported but are not failures; an SVG that
            # renders nothing at all is.
            problems.extend(w for w in warnings if "no supported shapes" in w)
        except (OSError, SvgError) as exc:
            problems.append(str(exc))
    else:
        return {
            "path": os.path.abspath(path),
            "kind": "unknown",
            "ok": False,
            "problems": ["unrecognised input (expected .ico, .icns, .png or .svg)"],
        }
    return {"path": os.path.abspath(path), "kind": kind, "ok": not problems,
            "problems": problems, **detail}
