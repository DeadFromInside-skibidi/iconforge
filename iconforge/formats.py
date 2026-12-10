"""
iconforge.formats — Windows .ico (PNG/DIB), Apple .icns & Multi-DPI Bundles
===========================================================================
"""

from __future__ import annotations

import os
import struct
from typing import Dict, List, Optional, Tuple

from .pngcodec import PNG_MAGIC, decode_png_rgba, encode_png_rgba, resize_rgba
from .svgrender import render_svg_rgba

ICO_DEFAULT_SIZES = (16, 24, 32, 48, 256)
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
WINDOWS_TILES = {
    "StoreLogo.png": 50,
    "Square44x44Logo.png": 44,
    "Square44x44Logo.scale-150.png": 66,
    "Square44x44Logo.scale-200.png": 88,
    "Square150x150Logo.png": 150,
    "Square150x150Logo.scale-200.png": 300,
}


def load_master_rgba(path: str, size_hint: int = 1024) -> Tuple[int, int, bytes]:
    low = path.lower()
    if low.endswith(".svg"):
        with open(path, "r", encoding="utf-8") as fh:
            svg = fh.read()
        return size_hint, size_hint, render_svg_rgba(svg, size_hint, size_hint)
    with open(path, "rb") as fh:
        return decode_png_rgba(fh.read())


def _rgba_to_ico_dib(w: int, h: int, rgba: bytes) -> bytes:
    """Encode a classic XP/Vista-compatible 32-bit BGRA DIB + 1-bpp AND mask for <=48px ICO slots."""
    row_xor = bytearray()
    mask_stride = ((w + 31) // 32) * 4
    and_mask = bytearray()
    for y in range(h - 1, -1, -1):  # bottom-up BMP scanlines
        for x in range(w):
            idx = (y * w + x) * 4
            r, g, b, a = rgba[idx: idx + 4]
            row_xor.extend((b, g, r, a))
        mrow = bytearray(mask_stride)
        for x in range(w):
            a = rgba[(y * w + x) * 4 + 3]
            if a < 128:
                mrow[x // 8] |= 1 << (7 - (x % 8))
        and_mask.extend(mrow)
    # BITMAPINFOHEADER (40B): biHeight = 2*h (XOR + AND masks combined)
    bih = struct.pack("<IIIHHIIIIII", 40, w, h * 2, 1, 32, 0, len(row_xor) + len(and_mask), 0, 0, 0, 0)
    return bih + bytes(row_xor) + bytes(and_mask)


def build_ico(src_w: int, src_h: int, src_rgba: bytes, sizes: Tuple[int, ...] = ICO_DEFAULT_SIZES, bmp_below_64: bool = True) -> bytes:
    """Build a multi-resolution Windows ``.ico`` container."""
    imgs: List[Tuple[int, bytes]] = []
    for sz in sizes:
        rgba = resize_rgba(src_w, src_h, src_rgba, sz, sz)
        payload = _rgba_to_ico_dib(sz, sz, rgba) if (bmp_below_64 and sz < 64) else encode_png_rgba(sz, sz, rgba)
        imgs.append((sz, payload))

    dir_hdr = struct.pack("<HHH", 0, 1, len(imgs))
    cur_off = 6 + len(imgs) * 16
    entries = bytearray()
    bodies = bytearray()
    for sz, payload in imgs:
        wb = 0 if sz >= 256 else sz
        hb = 0 if sz >= 256 else sz
        entries.extend(struct.pack("<BBBBHHII", wb, hb, 0, 0, 1, 32, len(payload), cur_off))
        bodies.extend(payload)
        cur_off += len(payload)
    return dir_hdr + bytes(entries) + bytes(bodies)


def verify_ico(ico_bytes: bytes) -> Dict[str, object]:
    if len(ico_bytes) < 22:
        raise ValueError("ICO file too small")
    res, itype, cnt = struct.unpack_from("<HHH", ico_bytes, 0)
    if res != 0 or itype != 1 or cnt == 0:
        raise ValueError(f"Invalid ICO header res={res} type={itype} count={cnt}")
    slots: List[str] = []
    for i in range(cnt):
        wb, hb, _cc, _r, _pl, _bpp, sz, off = struct.unpack_from("<BBBBHHII", ico_bytes, 6 + i * 16)
        w = 256 if wb == 0 else wb
        h = 256 if hb == 0 else hb
        if off + sz > len(ico_bytes):
            raise ValueError(f"ICO entry {i} ({w}x{h}) truncated")
        blob = ico_bytes[off: off + sz]
        if blob.startswith(PNG_MAGIC):
            pw, ph, _ = decode_png_rgba(blob)
            if (pw, ph) != (w, h):
                raise ValueError(f"ICO PNG dimension mismatch: dir={w}x{h}, png={pw}x{ph}")
            slots.append(f"{w}x{h}:PNG")
        else:
            bi_sz, bw, bh = struct.unpack_from("<Iii", blob, 0)
            if bi_sz != 40 or bw != w or bh != h * 2:
                raise ValueError(f"ICO DIB mismatch at {w}x{h}: got header=({bi_sz},{bw},{bh})")
            slots.append(f"{w}x{h}:BMP32")
    return {"count": cnt, "slots": slots}


def build_icns(src_w: int, src_h: int, src_rgba: bytes, types: Tuple[Tuple[str, int], ...] = ICNS_TYPES) -> bytes:
    """Build an Apple ``icns`` icon container with spec PNG chunks."""
    chunks = bytearray()
    for ostype, sz in types:
        rgba = resize_rgba(src_w, src_h, src_rgba, sz, sz)
        png = encode_png_rgba(sz, sz, rgba)
        chunks.extend(struct.pack(">4sI", ostype.encode("ascii"), 8 + len(png)))
        chunks.extend(png)
    total = 8 + len(chunks)
    return struct.pack(">4sI", b"icns", total) + bytes(chunks)


def verify_icns(icns_bytes: bytes) -> Dict[str, object]:
    if len(icns_bytes) < 16 or icns_bytes[:4] != b"icns":
        raise ValueError("Invalid ICNS magic")
    tot_sz = struct.unpack_from(">I", icns_bytes, 4)[0]
    if tot_sz != len(icns_bytes):
        raise ValueError(f"ICNS length header mismatch: {tot_sz} != {len(icns_bytes)}")
    expected_sizes = dict(ICNS_TYPES)
    pos = 8
    chunks: List[str] = []
    while pos + 8 <= len(icns_bytes):
        ctype, csz = struct.unpack_from(">4sI", icns_bytes, pos)
        tag = ctype.decode("ascii", "replace")
        body = icns_bytes[pos + 8: pos + csz]
        pos += csz
        if tag in expected_sizes:
            pw, ph, _ = decode_png_rgba(body)
            exp = expected_sizes[tag]
            if (pw, ph) != (exp, exp):
                raise ValueError(f"ICNS {tag} expected {exp}x{exp}, got {pw}x{ph}")
        chunks.append(tag)
    return {"size": tot_sz, "chunks": chunks}


def emit_mobile_and_tiles(src_w: int, src_h: int, src_rgba: bytes, out_dir: str) -> List[str]:
    paths: List[str] = []
    for folder, sz in ANDROID_MIPMAPS.items():
        d = os.path.join(out_dir, "android", folder)
        os.makedirs(d, exist_ok=True)
        fp = os.path.join(d, "ic_launcher.png")
        with open(fp, "wb") as fh:
            fh.write(encode_png_rgba(sz, sz, resize_rgba(src_w, src_h, src_rgba, sz, sz)))
        paths.append(fp)
    wdir = os.path.join(out_dir, "windows-assets")
    os.makedirs(wdir, exist_ok=True)
    for fn, sz in WINDOWS_TILES.items():
        fp = os.path.join(wdir, fn)
        with open(fp, "wb") as fh:
            fh.write(encode_png_rgba(sz, sz, resize_rgba(src_w, src_h, src_rgba, sz, sz)))
        paths.append(fp)
    return paths
