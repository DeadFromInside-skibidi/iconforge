"""
iconforge — Pure-Python Multi-DPI SVG / .ico / .icns Packager & Validator
========================================================================
Rasterize an SVG (or take a PNG master) and write Windows ``.ico``, Apple
``.icns``, Android ``mipmap-*`` and Windows tile assets — then verify the
containers by reading them back. Standard library only.
"""

__version__ = "0.2.0"

from .formats import (
    ANDROID_MIPMAPS,
    ICO_DEFAULT_SIZES,
    ICNS_TYPES,
    WINDOWS_TILES,
    build_icns,
    build_ico,
    emit_ico,
    emit_icns,
    emit_mobile_and_tiles,
    fit_into,
    load_master_rgba,
    verify_icns,
    verify_ico,
)
from .inspector import detect_kind, inspect_target, verify_target
from .pngcodec import (
    PngError,
    decode_png_file,
    decode_png_rgba,
    encode_png_file,
    encode_png_rgba,
    png_info,
    pad_to_square,
    resize_rgba,
)
from .svgrender import SvgError, parse_transform, render_svg_rgba, render_svg_rgba_ex, svg_intrinsic_size

__all__ = [
    "__version__",
    "PngError",
    "decode_png_rgba",
    "decode_png_file",
    "encode_png_rgba",
    "encode_png_file",
    "png_info",
    "resize_rgba",
    "pad_to_square",
    "SvgError",
    "render_svg_rgba",
    "render_svg_rgba_ex",
    "svg_intrinsic_size",
    "parse_transform",
    "build_ico",
    "build_icns",
    "verify_ico",
    "verify_icns",
    "load_master_rgba",
    "emit_mobile_and_tiles",
    "emit_ico",
    "emit_icns",
    "fit_into",
    "ICO_DEFAULT_SIZES",
    "ICNS_TYPES",
    "ANDROID_MIPMAPS",
    "WINDOWS_TILES",
    "detect_kind",
    "inspect_target",
    "verify_target",
]
