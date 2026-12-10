"""Offline tests for iconforge (SVG rasterizer, .ico BMP/PNG, .icns, mipmaps)."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from iconforge.formats import build_icns, build_ico, emit_mobile_and_tiles, load_master_rgba, verify_icns, verify_ico
from iconforge.pngcodec import decode_png_rgba, encode_png_rgba


class TestIconForge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="iconforge_test_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_svg_render_ico_icns_and_mobile_tiles(self):
        svg_path = os.path.join(self.tmp, "logo.svg")
        with open(svg_path, "w", encoding="utf-8") as fh:
            fh.write(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
                '<rect x="10" y="10" width="80" height="80" fill="#2563eb"/>'
                '<circle cx="50" cy="50" r="25" fill="#ffffff"/>'
                "</svg>\n"
            )
        w, h, rgba = load_master_rgba(svg_path, size_hint=128)
        self.assertEqual((w, h), (128, 128))
        # Center pixel inside white circle should be near white
        ci = (64 * 128 + 64) * 4
        self.assertGreater(rgba[ci], 240)
        self.assertGreater(rgba[ci + 3], 240)

        ico = build_ico(w, h, rgba, sizes=(16, 32, 48, 128), bmp_below_64=True)
        iinfo = verify_ico(ico)
        self.assertEqual(iinfo["slots"], ["16x16:BMP32", "32x32:BMP32", "48x48:BMP32", "128x128:PNG"])

        icns = build_icns(w, h, rgba, types=(("icp4", 16), ("icp5", 32), ("ic07", 128)))
        cinfo = verify_icns(icns)
        self.assertEqual(cinfo["chunks"], ["icp4", "icp5", "ic07"])

        emitted = emit_mobile_and_tiles(w, h, rgba, self.tmp)
        self.assertEqual(len(emitted), 11)
        with open(emitted[0], "rb") as fh:
            mw, mh, _ = decode_png_rgba(fh.read())
            self.assertEqual((mw, mh), (48, 48))

        # Round-trip raw PNG encoding/decoding check
        png = encode_png_rgba(w, h, rgba)
        rw, rh, rrgba = decode_png_rgba(png)
        self.assertEqual((rw, rh, rrgba), (w, h, rgba))


if __name__ == "__main__":
    unittest.main()
