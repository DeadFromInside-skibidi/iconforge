"""
iconforge.pngcodec — Pure-Python PNG Codec & Alpha-Correct Resampler
=====================================================================
Decodes 8-bit grayscale/RGB/RGBA PNGs (all five scanline filters, CRC-checked)
and encodes RGBA PNGs. Every chunk length and the decompressed size are
validated, so a truncated or hostile PNG raises :class:`PngError` instead of
``struct.error`` / ``IndexError``.

Resampling is done in **premultiplied alpha**: interpolating straight alpha
(R,G,B,A) pulls the colour of fully transparent pixels (usually black) into the
edge, which is what makes resized icons look like they have a dark halo.
Downscaling uses an area (box) filter so thin 1-pixel details do not alias away;
upscaling uses bilinear interpolation.
"""

from __future__ import annotations

import struct
import zlib
from typing import Dict, List, Sequence, Tuple

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_PIXELS = 8192 * 8192


class PngError(ValueError):
    """Raised when a PNG cannot be decoded."""


def _chunk(ctype: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)


def encode_png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    """Encode an RGBA buffer as a PNG (deterministic: fixed filter 0, level 6)."""
    if width <= 0 or height <= 0:
        raise PngError(f"invalid PNG size {width}x{height}")
    if len(rgba) != width * height * 4:
        raise PngError(f"expected {width * height * 4} RGBA bytes, got {len(rgba)}")
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    stride = width * 4
    rows = bytearray((stride + 1) * height)
    for y in range(height):
        base = y * (stride + 1)
        rows[base] = 0  # filter: none
        rows[base + 1: base + 1 + stride] = rgba[y * stride:(y + 1) * stride]
    idat = zlib.compress(bytes(rows), 6)
    return PNG_MAGIC + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def parse_png_chunks(data: bytes, path: str = "<memory>", check_crc: bool = True) -> List[Tuple[bytes, bytes]]:
    """Split a PNG into ``[(type, payload)]`` with length and CRC validation."""
    if not data.startswith(PNG_MAGIC):
        raise PngError(f"{path}: not a PNG (bad magic)")
    pos = len(PNG_MAGIC)
    out: List[Tuple[bytes, bytes]] = []
    while True:
        if pos + 8 > len(data):
            raise PngError(f"{path}: truncated PNG chunk header at 0x{pos:X}")
        length = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4: pos + 8]
        if pos + 12 + length > len(data):
            raise PngError(
                f"{path}: PNG chunk {ctype!r} at 0x{pos:X} claims {length} byte(s), "
                f"file has {len(data) - pos - 12}"
            )
        payload = data[pos + 8: pos + 8 + length]
        if check_crc:
            want = struct.unpack_from(">I", data, pos + 8 + length)[0]
            got = zlib.crc32(ctype + payload) & 0xFFFFFFFF
            if want != got:
                raise PngError(f"{path}: PNG chunk {ctype!r} at 0x{pos:X} has a bad CRC")
        out.append((ctype, payload))
        pos += 12 + length
        if ctype == b"IEND":
            break
    return out


def decode_png_rgba(data: bytes, path: str = "<memory>", check_crc: bool = True) -> Tuple[int, int, bytes]:
    """Decode an 8-bit grayscale/RGB/RGBA PNG into ``(width, height, RGBA bytes)``."""
    chunks = parse_png_chunks(data, path, check_crc=check_crc)
    ihdr = next((p for t, p in chunks if t == b"IHDR"), None)
    if ihdr is None or len(ihdr) < 13:
        raise PngError(f"{path}: PNG has no valid IHDR")
    w, h, depth, color, _comp, _filt, interlace = struct.unpack_from(">IIBBBBB", ihdr, 0)
    if depth != 8:
        raise PngError(f"{path}: only 8-bit PNGs are supported (this one is {depth}-bit)")
    if color not in (0, 2, 4, 6):
        raise PngError(
            f"{path}: palette PNGs are not supported (color type {color}); re-export as RGB or RGBA"
        )
    if interlace:
        raise PngError(f"{path}: interlaced (Adam7) PNGs are not supported; re-export without interlacing")
    if w <= 0 or h <= 0 or w * h > MAX_PIXELS:
        raise PngError(f"{path}: implausible PNG size {w}x{h}")

    idat = b"".join(p for t, p in chunks if t == b"IDAT")
    if not idat:
        raise PngError(f"{path}: PNG has no IDAT data")
    try:
        raw = zlib.decompress(idat)
    except zlib.error as exc:
        raise PngError(f"{path}: corrupt PNG image data ({exc})") from exc

    bpp = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    stride = w * bpp
    need = (stride + 1) * h
    if len(raw) < need:
        raise PngError(f"{path}: PNG image data is short ({len(raw)} < {need} bytes)")

    recon = bytearray(stride * h)
    for y in range(h):
        base = y * (stride + 1)
        flt = raw[base]
        src = raw[base + 1: base + 1 + stride]
        cur = recon[y * stride: (y + 1) * stride]
        prev = recon[(y - 1) * stride: y * stride] if y else None
        if flt == 0:
            cur[:] = src
        elif flt == 1:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                cur[i] = (src[i] + a) & 0xFF
        elif flt == 2:
            if prev is None:
                cur[:] = src
            else:
                for i in range(stride):
                    cur[i] = (src[i] + prev[i]) & 0xFF
        elif flt == 3:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i] if prev is not None else 0
                cur[i] = (src[i] + ((a + b) >> 1)) & 0xFF
        elif flt == 4:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i] if prev is not None else 0
                c = prev[i - bpp] if (prev is not None and i >= bpp) else 0
                cur[i] = (src[i] + _paeth(a, b, c)) & 0xFF
        else:
            raise PngError(f"{path}: unsupported PNG filter type {flt} on row {y}")
        recon[y * stride: (y + 1) * stride] = cur

    out = bytearray(w * h * 4)
    for px in range(w * h):
        s = px * bpp
        o = px * 4
        if color == 6:
            out[o: o + 4] = recon[s: s + 4]
        elif color == 2:
            out[o: o + 3] = recon[s: s + 3]
            out[o + 3] = 255
        elif color == 0:
            v = recon[s]
            out[o: o + 4] = bytes((v, v, v, 255))
        else:  # grayscale + alpha
            v = recon[s]
            out[o: o + 4] = bytes((v, v, v, recon[s + 1]))
    return w, h, bytes(out)


def decode_png_file(path: str, check_crc: bool = True) -> Tuple[int, int, bytes]:
    with open(path, "rb") as fh:
        return decode_png_rgba(fh.read(), path, check_crc=check_crc)


def encode_png_file(path: str, width: int, height: int, rgba: bytes) -> None:
    with open(path, "wb") as fh:
        fh.write(encode_png_rgba(width, height, rgba))


def png_info(data: bytes, path: str = "<memory>") -> Dict[str, object]:
    """Header summary without decoding the image data."""
    chunks = parse_png_chunks(data, path, check_crc=False)
    ihdr = next((p for t, p in chunks if t == b"IHDR"), b"")
    if len(ihdr) < 13:
        raise PngError(f"{path}: PNG has no valid IHDR")
    w, h, depth, color, comp, filt, interlace = struct.unpack_from(">IIBBBBB", ihdr, 0)
    names = {0: "gray", 2: "rgb", 3: "palette", 4: "gray+alpha", 6: "rgba"}
    return {
        "path": path,
        "kind": "png",
        "width": w,
        "height": h,
        "bit_depth": depth,
        "color_type": names.get(color, str(color)),
        "interlaced": bool(interlace),
        "size_bytes": len(data),
        "chunks": [t.decode("ascii", "replace") for t, _ in chunks],
    }


# ---------------------------------------------------------------------------
# resampling
# ---------------------------------------------------------------------------
def _axis_weights(src_len: int, dst_len: int) -> List[List[Tuple[int, float]]]:
    """Area-average weights for one axis (fractional coverage, sums to 1.0)."""
    scale = src_len / dst_len
    table: List[List[Tuple[int, float]]] = []
    for d in range(dst_len):
        start = d * scale
        end = start + scale
        first = int(start)
        last = min(src_len, max(first + 1, int(end + 0.999999)))
        weights: List[Tuple[int, float]] = []
        total = 0.0
        for s in range(first, last):
            lo = max(start, s)
            hi = min(end, s + 1)
            w = hi - lo
            if w > 0:
                weights.append((s, w))
                total += w
        if total <= 0:
            weights = [(min(src_len - 1, first), 1.0)]
            total = 1.0
        table.append([(s, w / total) for s, w in weights])
    return table


def _premultiply(rgba: bytes) -> List[float]:
    out = [0.0] * len(rgba)
    for i in range(0, len(rgba), 4):
        a = rgba[i + 3]
        if a == 255:
            out[i] = float(rgba[i])
            out[i + 1] = float(rgba[i + 1])
            out[i + 2] = float(rgba[i + 2])
        else:
            af = a / 255.0
            out[i] = rgba[i] * af
            out[i + 1] = rgba[i + 1] * af
            out[i + 2] = rgba[i + 2] * af
        out[i + 3] = float(a)
    return out


def resize_rgba(
    src_w: int,
    src_h: int,
    src: bytes,
    dst_w: int,
    dst_h: int,
    method: str = "auto",
) -> bytes:
    """Resize an RGBA buffer with correct alpha handling.

    ``method`` is ``auto`` (area filter when shrinking, bilinear when growing),
    ``area`` or ``bilinear``.
    """
    if dst_w <= 0 or dst_h <= 0:
        raise ValueError(f"invalid destination size {dst_w}x{dst_h}")
    if len(src) != src_w * src_h * 4:
        raise ValueError(f"source buffer is {len(src)} bytes, expected {src_w * src_h * 4}")
    if (src_w, src_h) == (dst_w, dst_h):
        return src
    if method == "auto":
        method = "area" if (dst_w < src_w or dst_h < src_h) else "bilinear"

    if method == "area":
        xw = _axis_weights(src_w, dst_w)
        yw = _axis_weights(src_h, dst_h)
        pre = _premultiply(src)

        # horizontal pass: src_h rows of dst_w pixels
        tmp = [0.0] * (dst_w * src_h * 4)
        for y in range(src_h):
            srow = y * src_w * 4
            drow = y * dst_w * 4
            for dx, weights in enumerate(xw):
                r = g = b = a = 0.0
                for sx, w in weights:
                    i = srow + sx * 4
                    r += pre[i] * w
                    g += pre[i + 1] * w
                    b += pre[i + 2] * w
                    a += pre[i + 3] * w
                o = drow + dx * 4
                tmp[o] = r
                tmp[o + 1] = g
                tmp[o + 2] = b
                tmp[o + 3] = a

        out = bytearray(dst_w * dst_h * 4)
        row_stride = dst_w * 4
        for dy, weights in enumerate(yw):
            drow = dy * row_stride
            if len(weights) == 1:
                src_row = weights[0][0] * row_stride
                out[drow: drow + row_stride] = _rows_to_bytes(tmp, src_row, row_stride)
                continue
            for x in range(dst_w):
                r = g = b = a = 0.0
                for sy, w in weights:
                    i = sy * row_stride + x * 4
                    r += tmp[i] * w
                    g += tmp[i + 1] * w
                    b += tmp[i + 2] * w
                    a += tmp[i + 3] * w
                o = drow + x * 4
                _store(out, o, r, g, b, a)
        return bytes(out)

    # bilinear on premultiplied samples
    pre = _premultiply(src)
    out = bytearray(dst_w * dst_h * 4)
    sx_ratio = src_w / dst_w
    sy_ratio = src_h / dst_h
    for y in range(dst_h):
        fy = (y + 0.5) * sy_ratio - 0.5
        y0 = max(0, min(src_h - 1, int(fy)))
        y1 = min(src_h - 1, y0 + 1)
        wy = min(1.0, max(0.0, fy - y0))
        for x in range(dst_w):
            fx = (x + 0.5) * sx_ratio - 0.5
            x0 = max(0, min(src_w - 1, int(fx)))
            x1 = min(src_w - 1, x0 + 1)
            wx = min(1.0, max(0.0, fx - x0))
            i00 = (y0 * src_w + x0) * 4
            i10 = (y0 * src_w + x1) * 4
            i01 = (y1 * src_w + x0) * 4
            i11 = (y1 * src_w + x1) * 4
            w00 = (1 - wx) * (1 - wy)
            w10 = wx * (1 - wy)
            w01 = (1 - wx) * wy
            w11 = wx * wy
            r = pre[i00] * w00 + pre[i10] * w10 + pre[i01] * w01 + pre[i11] * w11
            g = pre[i00 + 1] * w00 + pre[i10 + 1] * w10 + pre[i01 + 1] * w01 + pre[i11 + 1] * w11
            b = pre[i00 + 2] * w00 + pre[i10 + 2] * w10 + pre[i01 + 2] * w01 + pre[i11 + 2] * w11
            a = pre[i00 + 3] * w00 + pre[i10 + 3] * w10 + pre[i01 + 3] * w01 + pre[i11 + 3] * w11
            _store(out, (y * dst_w + x) * 4, r, g, b, a)
    return bytes(out)


def _store(out: bytearray, o: int, r: float, g: float, b: float, a: float) -> None:
    """Write one premultiplied sample, converting back to straight alpha."""
    if a <= 0.5:
        out[o] = out[o + 1] = out[o + 2] = out[o + 3] = 0
        return
    inv = 255.0 / a
    r = int(r * inv + 0.5)
    g = int(g * inv + 0.5)
    b = int(b * inv + 0.5)
    a = int(a + 0.5)
    out[o] = 255 if r > 255 else (0 if r < 0 else r)
    out[o + 1] = 255 if g > 255 else (0 if g < 0 else g)
    out[o + 2] = 255 if b > 255 else (0 if b < 0 else b)
    out[o + 3] = 255 if a > 255 else a


def _rows_to_bytes(tmp: List[float], start: int, length: int) -> bytes:
    return b"".join(_unpremultiply(*tmp[i: i + 4]) for i in range(start, start + length, 4))


def _unpremultiply(r: float, g: float, b: float, a: float) -> bytes:
    if a <= 0.5:
        return b"\x00\x00\x00\x00"
    inv = 255.0 / a
    return bytes((
        min(255, max(0, int(r * inv + 0.5))),
        min(255, max(0, int(g * inv + 0.5))),
        min(255, max(0, int(b * inv + 0.5))),
        min(255, max(0, int(a + 0.5))),
    ))


def pad_to_square(
    width: int,
    height: int,
    rgba: bytes,
    background: Sequence[int] = (0, 0, 0, 0),
) -> Tuple[int, int, bytes]:
    """Centre a non-square image on a transparent (or coloured) square canvas."""
    if width == height:
        return width, height, rgba
    side = max(width, height)
    out = bytearray(side * side * 4)
    if background[3] > 0:
        pixel = bytes(background[:4])
        out[:] = pixel * (side * side)
    dx = (side - width) // 2
    dy = (side - height) // 2
    for y in range(height):
        src = y * width * 4
        dst = ((y + dy) * side + dx) * 4
        out[dst: dst + width * 4] = rgba[src: src + width * 4]
    return side, side, bytes(out)
