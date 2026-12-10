"""
iconforge.pngcodec — Pure-Python RGBA PNG Codec & Bilinear Resampler
=====================================================================
"""

from __future__ import annotations

import struct
import zlib
from typing import Tuple

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _chunk(ctype: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF)


def encode_png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    if len(rgba) != width * height * 4:
        raise ValueError(f"Expected {width * height * 4} RGBA bytes, got {len(rgba)}")
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    stride = width * 4
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        rows.extend(rgba[y * stride: (y + 1) * stride])
    idat = zlib.compress(bytes(rows), 6)
    return PNG_MAGIC + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def decode_png_rgba(data: bytes) -> Tuple[int, int, bytes]:
    if not data.startswith(PNG_MAGIC):
        raise ValueError("Invalid PNG magic")
    pos = 8
    w = h = ctype = bitd = 0
    idat = bytearray()
    while pos + 8 <= len(data):
        ln, kind = struct.unpack_from(">I4s", data, pos)
        payload = data[pos + 8: pos + 8 + ln]
        pos += 12 + ln
        if kind == b"IHDR":
            w, h, bitd, ctype, _cm, _fm, _im = struct.unpack_from(">IIBBBBB", payload, 0)
            if bitd != 8 or ctype not in (2, 6):
                raise ValueError(f"Only 8-bit RGB/RGBA PNGs supported (got depth={bitd}, ctype={ctype})")
        elif kind == b"IDAT":
            idat.extend(payload)
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    bpp = 4 if ctype == 6 else 3
    stride = w * bpp
    recon = bytearray(h * stride)
    for y in range(h):
        flt = raw[y * (stride + 1)]
        row_src = raw[y * (stride + 1) + 1: (y + 1) * (stride + 1)]
        cur = bytearray(stride)
        for i in range(stride):
            x = row_src[i]
            a = cur[i - bpp] if i >= bpp else 0
            b = recon[(y - 1) * stride + i] if y > 0 else 0
            c = recon[(y - 1) * stride + i - bpp] if (y > 0 and i >= bpp) else 0
            if flt == 0:
                v = x
            elif flt == 1:
                v = x + a
            elif flt == 2:
                v = x + b
            elif flt == 3:
                v = x + ((a + b) >> 1)
            elif flt == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                v = x + pr
            else:
                raise ValueError(f"Unsupported PNG filter {flt}")
            cur[i] = v & 0xFF
        recon[y * stride: (y + 1) * stride] = cur

    if bpp == 4:
        return w, h, bytes(recon)
    out = bytearray(w * h * 4)
    for px in range(w * h):
        out[px * 4: px * 4 + 3] = recon[px * 3: px * 3 + 3]
        out[px * 4 + 3] = 255
    return w, h, bytes(out)


def resize_rgba(src_w: int, src_h: int, src: bytes, dst_w: int, dst_h: int) -> bytes:
    if (src_w, src_h) == (dst_w, dst_h):
        return src
    out = bytearray(dst_w * dst_h * 4)
    sx_ratio = src_w / dst_w
    sy_ratio = src_h / dst_h
    for y in range(dst_h):
        fy = (y + 0.5) * sy_ratio - 0.5
        y0 = max(0, min(src_h - 1, int(fy)))
        y1 = min(src_h - 1, y0 + 1)
        wy = max(0.0, fy - y0)
        for x in range(dst_w):
            fx = (x + 0.5) * sx_ratio - 0.5
            x0 = max(0, min(src_w - 1, int(fx)))
            x1 = min(src_w - 1, x0 + 1)
            wx = max(0.0, fx - x0)
            i00 = (y0 * src_w + x0) * 4
            i10 = (y0 * src_w + x1) * 4
            i01 = (y1 * src_w + x0) * 4
            i11 = (y1 * src_w + x1) * 4
            oi = (y * dst_w + x) * 4
            for c in range(4):
                v = (
                    src[i00 + c] * (1 - wx) * (1 - wy)
                    + src[i10 + c] * wx * (1 - wy)
                    + src[i01 + c] * (1 - wx) * wy
                    + src[i11 + c] * wx * wy
                )
                out[oi + c] = int(v + 0.5) & 0xFF
    return bytes(out)
