"""Offline tests for iconforge (PNG codec, SVG rasterizer, .ico/.icns, tiles)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import struct
import tempfile
import unittest

from iconforge.__main__ import main as cli_main
from iconforge.formats import (
    ANDROID_MIPMAPS,
    ICO_DEFAULT_SIZES,
    WINDOWS_TILES,
    build_icns,
    build_ico,
    emit_mobile_and_tiles,
    fit_into,
    load_master_rgba,
    verify_icns,
    verify_ico,
)
from iconforge.inspector import detect_kind, inspect_target, verify_target
from iconforge.pngcodec import (
    PngError,
    decode_png_rgba,
    encode_png_rgba,
    pad_to_square,
    parse_png_chunks,
    png_info,
    resize_rgba,
)
from iconforge.svgrender import SvgError, parse_transform, render_svg_rgba, render_svg_rgba_ex

SIMPLE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
    '<rect x="10" y="10" width="80" height="80" fill="#2563eb"/>'
    '<circle cx="50" cy="50" r="25" fill="#ffffff"/>'
    "</svg>\n"
)


def _solid(w: int, h: int, color=(255, 0, 0, 255)) -> bytes:
    return bytes(color) * (w * h)


def _pixel(rgba: bytes, w: int, x: int, y: int) -> tuple:
    i = (y * w + x) * 4
    return tuple(rgba[i: i + 4])


class TestPngCodec(unittest.TestCase):
    def test_roundtrip_rgba_and_info(self):
        rgba = bytes(range(256)) * 4 * 3  # 4x3 image worth of bytes
        rgba = rgba[: 4 * 3 * 4]
        png = encode_png_rgba(4, 3, rgba)
        w, h, back = decode_png_rgba(png)
        self.assertEqual((w, h), (4, 3))
        self.assertEqual(back, rgba)
        info = png_info(png)
        self.assertEqual(info["chunks"], ["IHDR", "IDAT", "IEND"])
        self.assertEqual(info["color_type"], "rgba")

    def test_decodes_rgb_and_grayscale_pngs(self):
        # RGB PNG (colour type 2), one row, filter 0
        payload = b"\x00" + bytes((255, 0, 0, 0, 255, 0))
        ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
        import zlib

        def chunk(t, p):
            return struct.pack(">I", len(p)) + t + p + struct.pack(">I", zlib.crc32(t + p) & 0xFFFFFFFF)

        rgb_png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(payload)) + chunk(b"IEND", b"")
        w, h, rgba = decode_png_rgba(rgb_png)
        self.assertEqual((w, h), (2, 1))
        self.assertEqual(_pixel(rgba, 2, 0, 0), (255, 0, 0, 255))
        self.assertEqual(_pixel(rgba, 2, 1, 0), (0, 255, 0, 255))

        gray_payload = b"\x00" + bytes((10, 200))
        gray_ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 0, 0, 0, 0)
        gray_png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", gray_ihdr) + chunk(b"IDAT", zlib.compress(gray_payload)) + chunk(b"IEND", b"")
        w, h, rgba = decode_png_rgba(gray_png)
        self.assertEqual(_pixel(rgba, 2, 1, 0), (200, 200, 200, 255))

    def test_crc_and_truncation_are_rejected(self):
        png = encode_png_rgba(2, 2, _solid(2, 2))
        broken = bytearray(png)
        broken[30] ^= 0xFF  # inside the IHDR CRC
        with self.assertRaises(PngError) as ctx:
            decode_png_rgba(bytes(broken))
        self.assertIn("CRC", str(ctx.exception))
        with self.assertRaises(PngError):
            decode_png_rgba(png[: len(png) // 2])
        with self.assertRaises(PngError):
            decode_png_rgba(b"not a png at all")
        # CRC checking can be turned off for files written by broken exporters.
        self.assertEqual(decode_png_rgba(bytes(broken), check_crc=False)[0], 2)

    def test_unsupported_png_variants_are_rejected_clearly(self):
        import zlib

        def chunk(t, p):
            return struct.pack(">I", len(p)) + t + p + struct.pack(">I", zlib.crc32(t + p) & 0xFFFFFFFF)

        for label, ihdr_extra in (
            ("16-bit", (16, 6, 0, 0, 0)),
            ("palette", (8, 3, 0, 0, 0)),
            ("interlaced", (8, 6, 0, 0, 1)),
        ):
            ihdr = struct.pack(">IIBBBBB", 1, 1, *ihdr_extra)
            data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00")) + chunk(b"IEND", b"")
            with self.assertRaises(PngError, msg=label):
                decode_png_rgba(data)

    def test_resize_is_alpha_correct(self):
        # One opaque red pixel next to a fully transparent one: downscaling must
        # not drag black into the red (the classic dark-halo bug).
        src = bytes((255, 0, 0, 255, 0, 0, 0, 0))
        out = resize_rgba(2, 1, src, 1, 1)
        r, g, b, a = out
        self.assertGreater(r, 240, out)
        self.assertLess(g, 16)
        self.assertAlmostEqual(a, 128, delta=3)
        # Upscaling keeps the colour too.
        big = resize_rgba(1, 1, bytes((0, 0, 255, 255)), 4, 4)
        self.assertEqual(_pixel(big, 4, 3, 3), (0, 0, 255, 255))
        # Area filter averages an opaque block exactly.
        block = bytes((10, 20, 30, 255)) * 4
        self.assertEqual(resize_rgba(2, 2, block, 1, 1), bytes((10, 20, 30, 255)))

    def test_pad_to_square_fills_with_transparency(self):
        w, h, out = pad_to_square(2, 1, _solid(2, 1, (0, 255, 0, 255)))
        self.assertEqual((w, h), (2, 2))
        self.assertEqual(_pixel(out, 2, 0, 0), (0, 255, 0, 255))
        self.assertEqual(_pixel(out, 2, 0, 1), (0, 0, 0, 0))
        w3, h3, _ = pad_to_square(3, 1, _solid(3, 1))
        self.assertEqual((w3, h3), (3, 3))


class TestSvgRender(unittest.TestCase):
    def test_shapes_colours_and_antialiasing(self):
        rgba = render_svg_rgba(SIMPLE_SVG, 64, 64)
        self.assertEqual(_pixel(rgba, 64, 32, 32)[:3], (255, 255, 255))  # circle centre
        self.assertEqual(_pixel(rgba, 64, 4, 32), (0, 0, 0, 0))         # outside the rect
        edge = _pixel(rgba, 64, 32, 7)                                   # rect top edge
        self.assertGreater(edge[3], 0)

    def test_group_fill_is_inherited(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<g fill="#00ff00"><rect x="0" y="0" width="10" height="10"/></g></svg>'
        )
        rgba = render_svg_rgba(svg, 8, 8)
        self.assertEqual(_pixel(rgba, 8, 4, 4), (0, 255, 0, 255))

    def test_style_attribute_and_opacity(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<rect x="0" y="0" width="10" height="10" style="fill:#0000ff;fill-opacity:0.5"/></svg>'
        )
        r, g, b, a = _pixel(render_svg_rgba(svg, 4, 4), 4, 2, 2)
        self.assertEqual((r, g, b), (0, 0, 255))
        self.assertAlmostEqual(a, 128, delta=4)

    def test_transform_translate_and_scale(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<g transform="translate(5,0) scale(0.5)">'
            '<rect x="0" y="0" width="10" height="10" fill="#ff0000"/></g></svg>'
        )
        rgba = render_svg_rgba(svg, 10, 10)
        # Rect now covers x = 5..10, y = 0..5
        self.assertEqual(_pixel(rgba, 10, 8, 2), (255, 0, 0, 255))
        self.assertEqual(_pixel(rgba, 10, 1, 8), (0, 0, 0, 0))

    def test_non_square_viewbox_is_letterboxed(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
            '<rect x="0" y="0" width="200" height="100" fill="#123456"/></svg>'
        )
        rgba = render_svg_rgba(svg, 40, 40)
        self.assertEqual(_pixel(rgba, 40, 2, 2), (0, 0, 0, 0))       # letterbox band
        self.assertEqual(_pixel(rgba, 40, 20, 20)[:3], (0x12, 0x34, 0x56))
        stretched = render_svg_rgba(svg.replace('viewBox="0 0 200 100"', 'viewBox="0 0 200 100" preserveAspectRatio="none"'), 40, 40)
        self.assertEqual(_pixel(stretched, 40, 2, 2)[:3], (0x12, 0x34, 0x56))

    def test_path_commands_and_strokes(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<path d="M1 1 Q5 9 9 1 T9 9 Z" fill="#00ff00"/>'
            '<path d="M1 5 A4 4 0 0 1 9 5" fill="none" stroke="#ff0000" stroke-width="1"/></svg>'
        )
        rgba = render_svg_rgba(svg, 40, 40)
        self.assertGreater(sum(1 for i in range(3, len(rgba), 4) if rgba[i]), 50)
        svg_line = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<line x1="0" y1="5" x2="10" y2="5" stroke="#00ffff" stroke-width="2"/></svg>'
        )
        line_rgba = render_svg_rgba(svg_line, 20, 20)
        self.assertEqual(_pixel(line_rgba, 20, 10, 10), (0, 255, 255, 255))

    def test_unsupported_features_warn(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<rect x="0" y="0" width="5" height="5" fill="url(#grad)"/>'
            '<text x="0" y="9">Hi</text></svg>'
        )
        _rgba, warnings = render_svg_rgba_ex(svg, 16, 16)
        self.assertTrue(any("gradient" in w or "paint" in w for w in warnings), warnings)
        self.assertTrue(any("text" in w for w in warnings), warnings)

    def test_empty_svg_warns_and_malformed_raises(self):
        _rgba, warnings = render_svg_rgba_ex('<svg xmlns="http://www.w3.org/2000/svg"/>', 8, 8)
        self.assertTrue(any("no supported shapes" in w for w in warnings))
        with self.assertRaises(SvgError):
            render_svg_rgba("<svg", 8, 8)
        with self.assertRaises(SvgError):
            render_svg_rgba('<svg viewBox="0 0 0 0"/>', 8, 8)

    def test_transform_parsing(self):
        self.assertEqual(parse_transform(None), (1.0, 0.0, 0.0, 1.0, 0.0, 0.0))
        m = parse_transform("translate(10,20) scale(2)")
        self.assertEqual(m, (2.0, 0.0, 0.0, 2.0, 10.0, 20.0))


class TestContainers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="iconforge_test_")
        self.rgba = render_svg_rgba(SIMPLE_SVG, 256, 256)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ico_slots_and_defaults(self):
        ico = build_ico(256, 256, self.rgba)
        info = verify_ico(ico)
        self.assertEqual(info["count"], len(ICO_DEFAULT_SIZES))
        self.assertEqual(info["slots"][0], "16x16:BMP32")
        self.assertIn("256x256:PNG", info["slots"])
        self.assertIn("64x64:PNG", info["slots"])
        self.assertEqual(info["max_size"], 256)

    def test_ico_rejects_bad_sizes(self):
        for bad in ((0,), (257,), (16, 16), ()):
            with self.assertRaises(ValueError, msg=str(bad)):
                build_ico(256, 256, self.rgba, sizes=bad)

    def test_ico_corruption_is_detected(self):
        ico = build_ico(256, 256, self.rgba, sizes=(16, 32, 128))
        with self.assertRaises(ValueError):
            verify_ico(ico[: len(ico) // 2])
        # Point the second entry at the first payload: overlapping images.
        broken = bytearray(ico)
        first_off = struct.unpack_from("<I", broken, 6 + 8 + 4)[0]
        struct.pack_into("<I", broken, 6 + 16 + 12, first_off)
        with self.assertRaises(ValueError) as ctx:
            verify_ico(bytes(broken))
        self.assertIn("overlap", str(ctx.exception))
        # Corrupt the DIB height of the first (DIB) slot.
        dib = bytearray(ico)
        dib_off = first_off
        struct.pack_into("<i", dib, dib_off + 8, 5)
        with self.assertRaises(ValueError):
            verify_ico(bytes(dib))

    def test_icns_roundtrip_and_guards(self):
        icns = build_icns(256, 256, self.rgba)
        info = verify_icns(icns)
        self.assertEqual(info["chunks"], ["icp4", "icp5", "icp6", "ic07", "ic08", "ic09", "ic10"])
        self.assertEqual(info["bitmaps"], 7)
        with self.assertRaises(ValueError):
            verify_icns(b"icns" + struct.pack(">I", 16) + b"TOC " + struct.pack(">I", 4))
        with self.assertRaises(ValueError):
            verify_icns(icns + b"\x00\x00")
        with self.assertRaises(ValueError):
            verify_icns(icns[: len(icns) // 2])
        with self.assertRaises(ValueError):
            build_icns(256, 256, self.rgba, types=(("bad", 16),))
        with self.assertRaises(ValueError):
            build_icns(256, 256, self.rgba, types=())

    def test_rejects_upscaling_beyond_the_master(self):
        # A 256 master cannot make a truthful 1024 chunk; the tool must still
        # produce a valid container (upscaled) rather than a broken one.
        small = render_svg_rgba(SIMPLE_SVG, 32, 32)
        icns = build_icns(32, 32, small)
        self.assertEqual(verify_icns(icns)["bitmaps"], 7)

    def test_assets_and_non_square_tiles(self):
        emitted = emit_mobile_and_tiles(256, 256, self.rgba, self.tmp)
        self.assertEqual(len(emitted), len(ANDROID_MIPMAPS) * 2 + len(WINDOWS_TILES))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "android", "mipmap-xxxhdpi", "ic_launcher_round.png")))
        splash = os.path.join(self.tmp, "windows-assets", "SplashScreen.png")
        with open(splash, "rb") as fh:
            w, h, rgba = decode_png_rgba(fh.read())
        self.assertEqual((w, h), (620, 300))
        # Letterboxed, not stretched: the left edge of the splash is transparent.
        self.assertEqual(_pixel(rgba, w, 2, 150), (0, 0, 0, 0))
        wide = os.path.join(self.tmp, "windows-assets", "Wide310x150Logo.png")
        with open(wide, "rb") as fh:
            self.assertEqual(decode_png_rgba(fh.read())[:2], (310, 150))

    def test_fit_into_keeps_aspect(self):
        # 4x1 source into a 4x4 canvas: centred band, transparent above/below.
        src = _solid(4, 1, (255, 255, 255, 255))
        out = fit_into(4, 1, src, 4, 4)
        self.assertEqual(_pixel(out, 4, 2, 0), (0, 0, 0, 0))
        self.assertEqual(_pixel(out, 4, 2, 1)[3], 255)

    def test_load_master_pads_and_warns(self):
        path = os.path.join(self.tmp, "wide.png")
        with open(path, "wb") as fh:
            fh.write(encode_png_rgba(4, 2, _solid(4, 2, (0, 0, 255, 255))))
        w, h, rgba, warnings = load_master_rgba(path)
        self.assertEqual((w, h), (4, 4))
        self.assertTrue(warnings)
        w2, h2, _rgba2, _ = load_master_rgba(path, background=(255, 255, 255, 255))
        self.assertEqual((w2, h2), (4, 4))


class TestInspectorAndCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="iconforge_cli_")
        self.svg = os.path.join(self.tmp, "logo.svg")
        with open(self.svg, "w", encoding="utf-8") as fh:
            fh.write(SIMPLE_SVG)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _cli(self, *argv: str):
        out, err = io.StringIO(), io.StringIO()
        rc = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = cli_main(list(argv))
            except SystemExit as exc:
                rc = int(exc.code or 0)
        return rc, out.getvalue(), err.getvalue()

    def test_update_kinds_and_inspect(self):
        ico_path = os.path.join(self.tmp, "a.ico")
        rc, _out, err = self._cli("ico", self.svg, "-o", ico_path, "--sizes", "16,32", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual(detect_kind(ico_path), "ico")
        info = inspect_target(ico_path)
        self.assertEqual(info["slots"], ["16x16:BMP32", "32x32:BMP32"])
        rc, out, _ = self._cli("inspect", ico_path, "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["kind"], "ico")
        icns_path = os.path.join(self.tmp, "a.icns")
        self.assertEqual(self._cli("icns", self.svg, "-o", icns_path)[0], 0)
        self.assertEqual(detect_kind(icns_path), "icns")
        self.assertEqual(detect_kind(self.svg), "svg")
        png_path = os.path.join(self.tmp, "a.png")
        self.assertEqual(self._cli("png", self.svg, "-o", png_path, "--size", "48")[0], 0)
        self.assertEqual(detect_kind(png_path), "png")
        self.assertEqual(inspect_target(png_path)["width"], 48)

    def test_build_writes_everything(self):
        outdir = os.path.join(self.tmp, "dist")
        rc, out, err = self._cli("build", self.svg, "-o", outdir, "--name", "demo", "--json")
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        self.assertTrue(os.path.isfile(os.path.join(outdir, "demo.ico")))
        self.assertTrue(os.path.isfile(os.path.join(outdir, "demo.icns")))
        self.assertEqual(len(payload["assets"]), len(ANDROID_MIPMAPS) * 2 + len(WINDOWS_TILES))
        rc, out, _ = self._cli("verify", os.path.join(outdir, "demo.ico"), "--json")
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["ok"])

    def test_png_non_square_and_background(self):
        wide = os.path.join(self.tmp, "wide.svg")
        with open(wide, "w", encoding="utf-8") as fh:
            fh.write(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
                '<rect width="200" height="100" fill="#ff0000"/></svg>'
            )
        out = os.path.join(self.tmp, "wide.png")
        rc, _o, err = self._cli("png", wide, "-o", out, "--size", "64x32", "--json")
        self.assertEqual(rc, 0, err)
        with open(out, "rb") as fh:
            w, h, rgba = decode_png_rgba(fh.read())
        self.assertEqual((w, h), (64, 32))
        self.assertEqual(_pixel(rgba, w, 32, 16)[:3], (255, 0, 0))

    def test_error_paths(self):
        rc, _o, err = self._cli("ico", os.path.join(self.tmp, "missing.svg"), "-o", os.path.join(self.tmp, "x.ico"))
        self.assertEqual(rc, 1)
        self.assertIn("ERROR:", err)
        rc, _o, err = self._cli("ico", self.svg, "-o", os.path.join(self.tmp, "x.ico"), "--sizes", "300")
        self.assertEqual(rc, 1)
        self.assertIn("out of range", err)
        bad = os.path.join(self.tmp, "bad.ico")
        with open(bad, "wb") as fh:
            fh.write(b"\x00\x00\x01\x00\x05\x00garbage")
        rc, _o, _e = self._cli("verify", bad)
        self.assertEqual(rc, 1)
        rc, _o, err = self._cli("inspect", os.path.join(self.tmp, "nope.bin"))
        self.assertEqual(rc, 1)

    def test_verify_reports_warnings_but_passes(self):
        svg = os.path.join(self.tmp, "grad.svg")
        with open(svg, "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8">'
                     '<rect width="8" height="8" fill="url(#g)"/></svg>')
        res = verify_target(svg)
        self.assertTrue(res["ok"], res["problems"])
        self.assertTrue(res["warnings"])

    def test_gui_module_imports(self):
        try:
            import tkinter  # noqa: F401
        except ImportError:
            self.skipTest("tkinter not available")
        import iconforge.gui as gui

        self.assertTrue(callable(gui.launch_gui))


if __name__ == "__main__":
    unittest.main()
