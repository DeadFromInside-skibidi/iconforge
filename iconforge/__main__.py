"""
iconforge.__main__ — Command-Line Interface
===========================================
    iconforge build icon.svg -o dist_icons/
    iconforge ico icon.svg -o app.ico
    iconforge icns icon.svg -o app.icns
    iconforge verify app.ico | app.icns
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import List

from . import __version__
from .formats import (
    build_icns,
    build_ico,
    emit_mobile_and_tiles,
    load_master_rgba,
    verify_icns,
    verify_ico,
)


def main(argv: List[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="iconforge", description="Pure-Python SVG/PNG multi-DPI .ico/.icns/mipmap packager & validator")
    p.add_argument("--version", action="version", version=f"iconforge {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("build", help="emit app.ico, app.icns, Android mipmaps, and Windows Start tiles")
    pb.add_argument("input")
    pb.add_argument("-o", "--out-dir", required=True)

    pi = sub.add_parser("ico", help="build a multi-resolution Windows .ico file")
    pi.add_argument("input")
    pi.add_argument("-o", "--output", required=True)

    pm = sub.add_parser("icns", help="build an Apple .icns icon file")
    pm.add_argument("input")
    pm.add_argument("-o", "--output", required=True)

    pv = sub.add_parser("verify", help="validate .ico or .icns headers & dimensions")
    pv.add_argument("target")

    args = p.parse_args(argv)
    try:
        if args.cmd == "build":
            w, h, rgba = load_master_rgba(args.input, size_hint=1024)
            os.makedirs(args.out_dir, exist_ok=True)
            ico_p = os.path.join(args.out_dir, "app.ico")
            with open(ico_p, "wb") as fh:
                fh.write(build_ico(w, h, rgba))
            icns_p = os.path.join(args.out_dir, "app.icns")
            with open(icns_p, "wb") as fh:
                fh.write(build_icns(w, h, rgba, types=(("icp4", 16), ("icp5", 32), ("ic07", 128), ("ic08", 256), ("ic09", 512))))
            extras = emit_mobile_and_tiles(w, h, rgba, args.out_dir)
            print(f"Generated {ico_p}, {icns_p}, and {len(extras)} Android/Windows PNG assets")
        elif args.cmd == "ico":
            w, h, rgba = load_master_rgba(args.input, size_hint=256)
            raw = build_ico(w, h, rgba)
            with open(args.output, "wb") as fh:
                fh.write(raw)
            print(f"Built ICO -> {args.output} ({len(raw):,} B)")
        elif args.cmd == "icns":
            w, h, rgba = load_master_rgba(args.input, size_hint=512)
            raw = build_icns(w, h, rgba)
            with open(args.output, "wb") as fh:
                fh.write(raw)
            print(f"Built ICNS -> {args.output} ({len(raw):,} B)")
        elif args.cmd == "verify":
            with open(args.target, "rb") as fh:
                raw = fh.read()
            if args.target.lower().endswith(".ico"):
                print(f"ICO OK: {verify_ico(raw)}")
            elif args.target.lower().endswith(".icns"):
                print(f"ICNS OK: {verify_icns(raw)}")
            else:
                raise ValueError(f"Unsupported file: {args.target}")
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
