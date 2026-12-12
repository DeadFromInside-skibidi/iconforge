"""
iconforge.formats — Windows .ico (PNG/DIB), Apple .icns & Multi-DPI Bundles
===========================================================================
Writers and read-back validators for the icon containers the platforms
actually load:

* Windows ``.ico``: 32-bit bottom-up BGRA DIB + 1-bpp AND mask below 64 px,
  PNG payloads above (``wb=0`` means 256). Sizes above 256 are refused because
  the directory stores them in a byte.
* Apple ``.icns``: PNG chunks with the OSType codes ``icp4``..``ic10``.
* Android ``mipmap-*`` launcher PNGs (square + round).
* Windows Store/UWP tile assets, including the non-square wide tile and splash
  screen, which are letterboxed instead of stretched.

Every payload is re-parsed by the matching verifier before the file is written,
so a container that the OS would reject cannot be produced.
"""

from __future__ import annotations

import os
import struct
from typing import Dict, List, Optional, Sequence, Tuple

from .pngcodec import (
    PngError,
    decode_png_rgba,
    encode_png_rgba,
    pad_to_square,
    resize_rgba,
)
from .svgrender import render_svg_rgba_ex, svg_intrinsic_size

ICO_DEFAULT_SIZES = (16, 24, 32, 48, 64, 256)
ICO_MAX_SIZE = 256
ICNS_TYPES = (
    ("icp4", 16),
    ("icp5", 32),
    ("icp6", 64),
    ("ic07", 128),
    ("ic08", 256),
    ("ic09", 512),
    ("ic10", 1024),
)
ANDROID_MIPMAPS = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}
# name -> (width, height), relative to the Windows asset folder
WINDOWS_TILES: Dict[str, Tuple[int, int]] = {
    "StoreLogo.png": (50, 50),
    "StoreLogo.scale-150.png": (75, 75),
    "StoreLogo.scale-200.png": (100, 100),
    "Square44x44Logo.png": (44, 44),
    "Square44x44Logo.scale-150.png": (66, 66),
    "Square44x44Logo.scale-200.png": (88, 88),
    "Square71x71Logo.png": (71, 71),
    "Square150x150Logo.png": (150, 150),
    "Square150x150Logo.scale-200.png": (300, 300),
    "Square310x310Logo.png": (310, 310),
    "Wide310x150Logo.png": (310, 150),
    "SplashScreen.png": (620, 300),
}


def normalize_icon_size(size: int) -> int:
    if not 1 <= size <= ICO_MAX_SIZE:
        raise ValueError(f"ICO slot size {size} is out of range (1..{ICO_MAX_SIZE})")
    return size


def fit_into(
    src_w: int,
    src_h: int,
    rgba: bytes,
    dst_w: int,
    dst_h: int,
    background: Sequence[int] = (0, 0, 0, 0),
) -> bytes:
    """Scale *rgba* to fit inside ``dst_w x dst_h`` without distorting it, then centre it."""
    if src_w <= 0 or src_h <= 0:
        raise ValueError("source image has zero size")
    scale = min(dst_w / src_w, dst_h / src_h)
    tw = max(1, min(dst_w, int(round(src_w * scale))))
    th = max(1, min(dst_h, int(round(src_h * scale))))
    scaled = resize_rgba(src_w, src_h, rgba, tw, th)
    if (tw, th) == (dst_w, dst_h):
        return scaled
    canvas = bytearray(bytes(background[:4]) * (dst_w * dst_h))
    dx = (dst_w - tw) // 2
    dy = (dst_h - th) // 2
    for y in range(th):
        s = y * tw * 4
        d = ((y + dy) * dst_w + dx) * 4
        canvas[d: d + tw * 4] = scaled[s: s + tw * 4]
    return bytes(canvas)


def load_master_rgba(
    path: str,
    size_hint: int = 1024,
    background: Optional[Sequence[int]] = None,
) -> Tuple[int, int, bytes, List[str]]:
    """Load an SVG (rendered square) or PNG master and return ``(w, h, rgba, warnings)``."""
    warnings: List[str] = []
    low = path.lower()
    if low.endswith((".svg", ".svgz")):
        with open(path, "r", encoding="utf-8-sig") as fh:
            svg = fh.read()
        iw, ih = svg_intrinsic_size(svg)
        side = size_hint
        if iw > 0 and ih > 0:
            # Render at the hint but keep the aspect ratio; pad to a square after.
            side = max(1, int(round(size_hint)))
        rgba, svg_warnings = render_svg_rgba_ex(svg, side, side)
        warnings.extend(svg_warnings)
        w = h = side
    elif low.endswith(".png"):
        with open(path, "rb") as fh:
            w, h, rgba = decode_png_rgba(fh.read(), path)
    else:
        raise ValueError(f"{path}: unsupported input (expected .svg or .png)")

    if w != h:
        original = (w, h)
        w, h, rgba = pad_to_square(w, h, rgba, background if background is not None else (0, 0, 0, 0))
        warnings.append(
            f"source is {original[0]}x{original[1]}; padded to a {w}x{h} square canvas "
            f"({'opaque background' if background is not None and background[3] else 'transparency'})"
        )
    elif background is not None:
        w, h, rgba = pad_to_square(w, h, rgba, background)
    return w, h, rgba, warnings


def _prescale(w: int, h: int, rgba: bytes, max_side: int) -> Tuple[int, int, bytes]:
    """Shrink a large master once so the per-size resizes stay cheap."""
    if max(w, h) <= max_side or max_side <= 0:
        return w, h, rgba
    scale = max_side / max(w, h)
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    return nw, nh, resize_rgba(w, h, rgba, nw, nh)


def _rgba_to_ico_dib(w: int, h: int, rgba: bytes) -> bytes:
    """Classic XP/Vista-compatible 32-bit BGRA DIB + 1-bpp AND mask."""
    row_xor = bytearray()
    mask_stride = ((w + 31) // 32) * 4
    and_mask = bytearray()
    for y in range(h - 1, -1, -1):  # bottom-up BMP scanlines
        row = y * w * 4
        for x in range(w):
            idx = row + x * 4
            r, g, b, a = rgba[idx: idx + 4]
            # Fully transparent pixels carry no colour (Windows composites the
            # AND mask, and a stray colour shows as a box on some shells).
            row_xor.extend((0, 0, 0, 0) if a == 0 else (b, g, r, a))
        mrow = bytearray(mask_stride)
        for x in range(w):
            if rgba[row + x * 4 + 3] < 128:
                mrow[x // 8] |= 1 << (7 - (x % 8))
        and_mask.extend(mrow)
    bih = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0,
                      len(row_xor) + len(and_mask), 0, 0, 0, 0)
    return bih + bytes(row_xor) + bytes(and_mask)


def build_ico(
    src_w: int,
    src_h: int,
    src_rgba: bytes,
    sizes: Sequence[int] = ICO_DEFAULT_SIZES,
    bmp_below_64: bool = True,
) -> bytes:
    """Build a multi-resolution Windows ``.ico`` container."""
    if not sizes:
        raise ValueError("at least one ICO size is required")
    checked: List[int] = []
    for sz in sizes:
        checked.append(normalize_icon_size(int(sz)))
    if len(set(checked)) != len(checked):
        raise ValueError(f"duplicate ICO sizes: {sorted(checked)}")

    src_w, src_h, src_rgba = _prescale(src_w, src_h, src_rgba, max(checked))
    imgs: List[Tuple[int, bytes]] = []
    for sz in checked:
        rgba = resize_rgba(src_w, src_h, src_rgba, sz, sz)
        if bmp_below_64 and sz < 64:
            payload = _rgba_to_ico_dib(sz, sz, rgba)
        else:
            payload = encode_png_rgba(sz, sz, rgba)
        imgs.append((sz, payload))

    dir_hdr = struct.pack("<HHH", 0, 1, len(imgs))
    cur_off = 6 + len(imgs) * 16
    entries = bytearray()
    bodies = bytearray()
    for sz, payload in imgs:
        wb = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", wb, wb, 0, 0, 1, 32, len(payload), cur_off))
        bodies.extend(payload)
        cur_off += len(payload)
    data = dir_hdr + bytes(entries) + bytes(bodies)
    verify_ico(data)  # read-back: never hand out a container we cannot parse
    return data


def verify_ico(ico_bytes: bytes) -> Dict[str, object]:
    """Validate an ``.ico`` container: header, every entry, DIB/PNG payload sizes."""
    if len(ico_bytes) < 6:
        raise ValueError("ICO file too small")
    res, itype, cnt = struct.unpack_from("<HHH", ico_bytes, 0)
    if res != 0 or itype != 1:
        raise ValueError(f"invalid ICO header: reserved={res} type={itype}")
    if cnt == 0:
        raise ValueError("ICO contains no images")
    if 6 + cnt * 16 > len(ico_bytes):
        raise ValueError(f"ICO directory claims {cnt} entries but the file is too small")

    slots: List[str] = []
    ranges: List[Tuple[int, int]] = []
    for i in range(cnt):
        wb, hb, ncolors, _r, planes, bpp, size, off = struct.unpack_from("<BBBBHHII", ico_bytes, 6 + i * 16)
        w = 256 if wb == 0 else wb
        h = 256 if hb == 0 else hb
        if w != h:
            raise ValueError(f"ICO entry {i} is not square: {w}x{h}")
        if size == 0:
            raise ValueError(f"ICO entry {i} ({w}x{h}) has an empty payload")
        if off + size > len(ico_bytes):
            raise ValueError(f"ICO entry {i} ({w}x{h}) is truncated")
        for (o, s) in ranges:
            if off < o + s and o < off + size:
                raise ValueError(f"ICO entry {i} ({w}x{h}) overlaps another image")
        ranges.append((off, size))
        blob = ico_bytes[off: off + size]
        if blob.startswith(b"\x89PNG"):
            try:
                pw, ph, _ = decode_png_rgba(blob, f"<ico entry {i}>")
            except PngError as exc:
                raise ValueError(f"ICO entry {i} ({w}x{h}) has a bad PNG payload: {exc}") from exc
            if (pw, ph) != (w, h):
                raise ValueError(f"ICO PNG dimension mismatch: directory={w}x{h}, png={pw}x{ph}")
            slots.append(f"{w}x{h}:PNG")
        else:
            if len(blob) < 40:
                raise ValueError(f"ICO entry {i} ({w}x{h}) DIB is too small")
            bi_sz, bw, bh, bi_planes, bi_bpp = struct.unpack_from("<IiiHH", blob, 0)
            if bi_sz != 40:
                raise ValueError(f"ICO DIB at {w}x{h}: BITMAPINFOHEADER size is {bi_sz}, expected 40")
            if (bw, bh) != (w, h * 2):
                raise ValueError(f"ICO DIB mismatch at {w}x{h}: got {bw}x{bh}, expected {w}x{h * 2}")
            if bi_bpp != 32:
                raise ValueError(f"ICO DIB at {w}x{h} is {bi_bpp}-bpp, expected 32")
            mask_stride = ((w + 31) // 32) * 4
            expected = 40 + w * h * 4 + mask_stride * h
            if len(blob) < expected:
                raise ValueError(
                    f"ICO DIB at {w}x{h} is {len(blob)} bytes, expected at least {expected} (AND mask missing)"
                )
            slots.append(f"{w}x{h}:BMP32")
    return {
        "count": cnt,
        "slots": slots,
        "sizes": sorted(int(s.split("x")[0]) for s in slots),
        "max_size": max(int(s.split("x")[0]) for s in slots),
    }


def build_icns(
    src_w: int,
    src_h: int,
    src_rgba: bytes,
    types: Sequence[Tuple[str, int]] = ICNS_TYPES,
) -> bytes:
    """Build an Apple ``.icns`` container with PNG chunks."""
    if not types:
        raise ValueError("at least one ICNS type is required")
    src_w, src_h, src_rgba = _prescale(src_w, src_h, src_rgba, max(sz for _tag, sz in types))
    chunks = bytearray()
    for ostype, sz in types:
        if len(ostype) != 4:
            raise ValueError(f"ICNS OSType {ostype!r} must be exactly 4 characters")
        if sz <= 0:
            raise ValueError(f"ICNS type {ostype} has an invalid size {sz}")
        png = encode_png_rgba(sz, sz, resize_rgba(src_w, src_h, src_rgba, sz, sz))
        chunks.extend(struct.pack(">4sI", ostype.encode("ascii"), 8 + len(png)))
        chunks.extend(png)
    data = struct.pack(">4sI", b"icns", 8 + len(chunks)) + bytes(chunks)
    verify_icns(data)
    return data


def verify_icns(icns_bytes: bytes) -> Dict[str, object]:
    """Validate an ``.icns`` container and every PNG chunk's dimensions."""
    if len(icns_bytes) < 16 or icns_bytes[:4] != b"icns":
        raise ValueError("invalid ICNS magic")
    total = struct.unpack_from(">I", icns_bytes, 4)[0]
    if total != len(icns_bytes):
        raise ValueError(f"ICNS length header mismatch: {total} != {len(icns_bytes)}")
    expected = dict(ICNS_TYPES)
    pos = 8
    chunks: List[str] = []
    sizes: List[int] = []
    while pos + 8 <= len(icns_bytes):
        ctype, csz = struct.unpack_from(">4sI", icns_bytes, pos)
        tag = ctype.decode("ascii", "replace")
        if csz < 8:
            raise ValueError(f"ICNS chunk {tag!r} at 0x{pos:X} has an invalid length {csz}")
        if pos + csz > len(icns_bytes):
            raise ValueError(f"ICNS chunk {tag!r} at 0x{pos:X} runs past the end of the file")
        body = icns_bytes[pos + 8: pos + csz]
        pos += csz
        if tag in expected:
            try:
                pw, ph, _ = decode_png_rgba(body, f"<icns {tag}>")
            except PngError as exc:
                raise ValueError(f"ICNS {tag} has a bad PNG payload: {exc}") from exc
            if (pw, ph) != (expected[tag], expected[tag]):
                raise ValueError(f"ICNS {tag} expected {expected[tag]}x{expected[tag]}, got {pw}x{ph}")
            sizes.append(pw)
        chunks.append(tag)
    if pos != len(icns_bytes):
        raise ValueError(f"ICNS has {len(icns_bytes) - pos} trailing byte(s)")
    return {"size": total, "chunks": chunks, "sizes": sorted(sizes), "bitmaps": len(sizes)}


def _write_png(path: str, size: Tuple[int, int], src: Tuple[int, int, bytes]) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    w, h = size
    rgba = fit_into(src[0], src[1], src[2], w, h)
    with open(path, "wb") as fh:
        fh.write(encode_png_rgba(w, h, rgba))
    return path


def emit_mobile_and_tiles(src_w: int, src_h: int, src_rgba: bytes, out_dir: str) -> List[str]:
    """Write Android ``mipmap-*`` launchers and Windows tile PNGs; return the paths."""
    biggest = max(list(ANDROID_MIPMAPS.values()) + [max(wh) for wh in WINDOWS_TILES.values()])
    src_w, src_h, src_rgba = _prescale(src_w, src_h, src_rgba, biggest)
    source = (src_w, src_h, src_rgba)
    paths: List[str] = []
    for folder, sz in ANDROID_MIPMAPS.items():
        d = os.path.join(out_dir, "android", folder)
        paths.append(_write_png(os.path.join(d, "ic_launcher.png"), (sz, sz), source))
        paths.append(_write_png(os.path.join(d, "ic_launcher_round.png"), (sz, sz), source))
    wdir = os.path.join(out_dir, "windows-assets")
    for fn, (tw, th) in WINDOWS_TILES.items():
        paths.append(_write_png(os.path.join(wdir, fn), (tw, th), source))
    return paths


def emit_ico(src_w: int, src_h: int, src_rgba: bytes, path: str,
             sizes: Sequence[int] = ICO_DEFAULT_SIZES) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    data = build_ico(src_w, src_h, src_rgba, sizes)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def emit_icns(src_w: int, src_h: int, src_rgba: bytes, path: str,
              types: Sequence[Tuple[str, int]] = ICNS_TYPES) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    data = build_icns(src_w, src_h, src_rgba, types)
    with open(path, "wb") as fh:
        fh.write(data)
    return path
