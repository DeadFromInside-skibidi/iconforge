"""
iconforge.__main__ — Command-Line Interface
===========================================
    iconforge build logo.svg -o dist_icons/     .ico + .icns + Android + Windows tiles
    iconforge ico logo.svg -o app.ico           multi-resolution Windows icon
    iconforge icns logo.svg -o app.icns         Apple icon container
    iconforge png logo.svg -o app.png --size 512 single PNG (useful for Linux/.desktop)
    iconforge verify app.ico [--json]           validate one or more icon files
    iconforge inspect app.icns [--json]         describe an icon file
    iconforge gui                              open the desktop GUI
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .formats import (
    ICO_DEFAULT_SIZES,
    ICNS_TYPES,
    ANDROID_MIPMAPS,
    WINDOWS_TILES,
    build_icns,
    build_ico,
    emit_mobile_and_tiles,
    load_master_rgba,
    verify_icns,
    verify_ico,
)
from .inspector import inspect_target, verify_target
from .pngcodec import PngError, encode_png_rgba
from .svgrender import SvgError

ERROR_PREFIX = "ERROR: "


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def _print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, default=str))


def parse_sizes(text: Optional[str]) -> Optional[List[int]]:
    if not text:
        return None
    out: List[int] = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if part.isdigit():
            out.append(int(part))
            continue
        if "x" in part:
            w, _, h = part.partition("x")
            if not (w.isdigit() and h.isdigit() and w == h):
                raise ValueError(f"ICO sizes must be square, got {part!r}")
            out.append(int(w))
            continue
        raise ValueError(f"cannot parse size {part!r} (use 16,24,32,...)")
    if not out:
        raise ValueError("no sizes given")
    return out


def parse_background(text: Optional[str]) -> Optional[tuple]:
    if not text:
        return None
    s = text.strip().lstrip("#")
    try:
        if len(s) == 3:
            r, g, b = (int(c * 2, 16) for c in s)
            return (r, g, b, 255)
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
        if len(s) == 8:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    except ValueError:
        pass
    raise ValueError(f"cannot parse background {text!r} (use RRGGBB or RRGGBBAA)")


def _load(args: argparse.Namespace):
    w, h, rgba, warnings = load_master_rgba(
        args.input,
        size_hint=args.master_size,
        background=parse_background(getattr(args, "background", None)),
    )
    for warning in warnings:
        print(f"  ! {warning}", file=sys.stderr)
    return w, h, rgba, warnings


def _cmd_build(args: argparse.Namespace) -> int:
    sizes = parse_sizes(args.sizes) or list(ICO_DEFAULT_SIZES)
    w, h, rgba, warnings = _load(args)
    os.makedirs(args.out_dir, exist_ok=True)
    name = args.name or "app"
    ico_path = os.path.join(args.out_dir, f"{name}.ico")
    icns_path = os.path.join(args.out_dir, f"{name}.icns")
    with open(ico_path, "wb") as fh:
        fh.write(build_ico(w, h, rgba, sizes))
    with open(icns_path, "wb") as fh:
        fh.write(build_icns(w, h, rgba))
    extras = emit_mobile_and_tiles(w, h, rgba, args.out_dir)
    ico_info = verify_ico(open(ico_path, "rb").read())
    if args.json:
        _print_json({
            "master": {"width": w, "height": h},
            "ico": {"path": os.path.abspath(ico_path), **ico_info},
            "icns": {"path": os.path.abspath(icns_path)},
            "assets": [os.path.abspath(p) for p in extras],
            "warnings": warnings,
        })
        return 0
    print(f"Master: {w}x{h}")
    print(f"ICO  -> {ico_path} {ico_info['slots']}")
    print(f"ICNS -> {icns_path}")
    print(f"{len(extras)} Android/Windows asset(s) under {args.out_dir}")
    return 0


def _cmd_ico(args: argparse.Namespace) -> int:
    sizes = parse_sizes(args.sizes) or list(ICO_DEFAULT_SIZES)
    w, h, rgba, _ = _load(args)
    data = build_ico(w, h, rgba, sizes)
    _ensure_parent(args.output)
    with open(args.output, "wb") as fh:
        fh.write(data)
    info = verify_ico(open(args.output, "rb").read())
    if args.json:
        _print_json({"path": os.path.abspath(args.output), "bytes": len(data), **info})
        return 0
    print(f"Built ICO -> {args.output} ({len(data):,} B)")
    print(f"ICO OK: {info['slots']}")
    return 0


def _cmd_icns(args: argparse.Namespace) -> int:
    types = ICNS_TYPES
    if args.types:
        wanted = {t.strip() for t in args.types.split(",") if t.strip()}
        types = tuple((tag, sz) for tag, sz in ICNS_TYPES if tag in wanted)
        if not types:
            raise ValueError(f"none of {sorted(wanted)} is a supported ICNS type "
                             f"(valid: {', '.join(t for t, _ in ICNS_TYPES)})")
    w, h, rgba, _ = _load(args)
    data = build_icns(w, h, rgba, types)
    _ensure_parent(args.output)
    with open(args.output, "wb") as fh:
        fh.write(data)
    info = verify_icns(open(args.output, "rb").read())
    if args.json:
        _print_json({"path": os.path.abspath(args.output), "bytes": len(data), **info})
        return 0
    print(f"Built ICNS -> {args.output} ({len(data):,} B)")
    print(f"ICNS OK: {info['chunks']}")
    return 0


def _cmd_png(args: argparse.Namespace) -> int:
    w, h, rgba, _ = _load(args)
    if "x" in str(args.size):
        sw, _, sh = str(args.size).partition("x")
        size = (int(sw), int(sh))
    else:
        size = (int(args.size), int(args.size))
    from .formats import fit_into

    out_rgba = fit_into(w, h, rgba, size[0], size[1])
    data = encode_png_rgba(size[0], size[1], out_rgba)
    _ensure_parent(args.output)
    with open(args.output, "wb") as fh:
        fh.write(data)
    if args.json:
        _print_json({"path": os.path.abspath(args.output), "width": size[0], "height": size[1],
                     "bytes": len(data)})
        return 0
    print(f"Built PNG -> {args.output} ({size[0]}x{size[1]}, {len(data):,} B)")
    return 0


def _ensure_parent(path: str) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def _cmd_verify(args: argparse.Namespace) -> int:
    results = [verify_target(target) for target in args.targets]
    if args.json:
        _print_json(results if len(results) > 1 else results[0])
        return 0 if all(r["ok"] for r in results) else 1
    for res in results:
        if res["problems"]:
            print(f"{res['path']}: {len(res['problems'])} problem(s)")
            for problem in res["problems"]:
                print(f"  x {problem}", file=sys.stderr)
        else:
            extras = ""
            if res.get("slots"):
                extras = f" slots={res['slots']}"
            elif res.get("chunks"):
                extras = f" chunks={res['chunks']}"
            elif res.get("warnings"):
                extras = f" ({len(res['warnings'])} render warning(s))"
            print(f"{res['path']}: {res['kind'].upper()} OK{extras}")
    return 0 if all(r["ok"] for r in results) else 1


def _cmd_inspect(args: argparse.Namespace) -> int:
    info = inspect_target(args.file)
    if args.json:
        _print_json(info)
        return 0
    print(f"File: {info['path']}")
    print(f"Kind: {info['kind']}")
    for key in ("width", "height", "count", "slots", "chunks", "sizes", "max_size",
                "color_type", "bit_depth", "interlaced", "size_bytes", "coverage_at_64px"):
        if key in info and info[key] not in (None, []):
            print(f"  {key}: {info[key]}")
    for warning in info.get("warnings", []):
        print(f"  ! {warning}")
    return 0


def _cmd_gui(args: argparse.Namespace) -> int:
    from .gui import launch_gui

    launch_gui()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="iconforge",
        description="Pure-Python SVG/PNG multi-DPI .ico/.icns/mipmap packager & validator",
        epilog="Exit codes: 0 = success, 1 = validation or input error.",
    )
    p.add_argument("--version", action="version", version=f"iconforge {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("input", help="master .svg or .png")
        sp.add_argument("--master-size", type=int, default=1024, help="SVG render size (default 1024)")
        sp.add_argument("--background", metavar="RRGGBB[AA]",
                        help="pad a non-square master on this background instead of transparency")

    pb = sub.add_parser("build", help="emit .ico, .icns, Android mipmaps and Windows tiles")
    common(pb)
    pb.add_argument("-o", "--out-dir", required=True)
    pb.add_argument("--name", default="app", help="base file name (default: app)")
    pb.add_argument("--sizes", help=f"ICO sizes, e.g. 16,24,32,48,256 (default {','.join(map(str, ICO_DEFAULT_SIZES))})")
    pb.add_argument("--json", action="store_true")
    pb.set_defaults(func=_cmd_build)

    pi = sub.add_parser("ico", help="build a multi-resolution Windows .ico file")
    common(pi)
    pi.add_argument("-o", "--output", required=True)
    pi.add_argument("--sizes", help="comma separated sizes")
    pi.add_argument("--json", action="store_true")
    pi.set_defaults(func=_cmd_ico)

    pm = sub.add_parser("icns", help="build an Apple .icns icon file")
    common(pm)
    pm.add_argument("-o", "--output", required=True)
    pm.add_argument("--types", help="comma separated ICNS types, e.g. icp4,icp5,ic07,ic08,ic09")
    pm.add_argument("--json", action="store_true")
    pm.set_defaults(func=_cmd_icns)

    pp = sub.add_parser("png", help="render a single PNG (Linux .desktop, docs, app stores)")
    common(pp)
    pp.add_argument("-o", "--output", required=True)
    pp.add_argument("--size", default="512", help="square size or WxH (default 512)")
    pp.add_argument("--json", action="store_true")
    pp.set_defaults(func=_cmd_png)

    pv = sub.add_parser("verify", help="validate .ico/.icns/.png/.svg files")
    pv.add_argument("targets", nargs="+", metavar="file")
    pv.add_argument("--json", action="store_true")
    pv.set_defaults(func=_cmd_verify)

    pin = sub.add_parser("inspect", help="describe an icon file")
    pin.add_argument("file")
    pin.add_argument("--json", action="store_true")
    pin.set_defaults(func=_cmd_inspect)

    pg = sub.add_parser("gui", help="open the desktop GUI")
    pg.set_defaults(func=_cmd_gui)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    _utf8_console()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"{ERROR_PREFIX}file not found: {exc.filename or exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, PngError, SvgError) as exc:
        print(f"{ERROR_PREFIX}{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
