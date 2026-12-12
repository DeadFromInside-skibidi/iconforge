# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] — 2026-12-12

Hardening release: the renderer, the resamplers and every container validator
were rewritten against the PNG, SVG, ICO and ICNS specifications, and a desktop
GUI was added. Data loss and silent corruption found in 0.1.0 are fixed.

### Added

- **Tkinter GUI** (`iconforge gui`, `iconforge-gui`): Build tab with live
  128 px preview, ICO size list, background colour and one-click
  `.ico`/`.icns`/mipmap/tile output; Inspect tab; Verify tab. Work runs on a
  worker thread, so the window stays responsive.
- **`inspect` and `verify` commands with `--json`**, plus `iconforge.inspector`
  (`detect_kind`, `inspect_target`, `verify_target`) so CI can check icons.
- **`png` command** for single PNG output (Linux `.desktop`, stores, docs).
- **`build --sizes` and `build --background`**: choose the ICO slots, and pad a
  non-square master on a colour instead of transparency.
- **ICNS type selection** via `icns --types icp4,ic07,ic09`.
- Round Android launcher icons (`ic_launcher_round.png`) and 12 Windows tile
  assets including `Wide310x150Logo` and `SplashScreen`.
- Tests for PNG codec, SVG renderer, containers, inspector and CLI.

### Fixed

- **PNG decoder**: chunk lengths and CRCs are checked, truncated files raise
  `PngError` instead of reading out of bounds, and interlaced/palette/16-bit
  images are refused with a clear message instead of decoding to garbage.
- **Resampling halos**: resizing now works on premultiplied alpha, so a
  transparent neighbour no longer drags black into icon edges.
- **ICNS `verify` hang**: a chunk whose length field is below 8 no longer
  loops forever; chunk lengths are bounds-checked and trailing bytes rejected.
- **ICO sizes above 256** are now an error. 0.1.0 wrote them as 256 without
  saying so. Duplicate sizes are also refused.
- **ICO verification** now checks the DIB header size, `biHeight = 2*h`,
  32-bpp, AND-mask length and image overlap, and compares PNG payload
  dimensions with the directory entry.
- **SVG**: `<g>` no longer loses `fill`, `fill-opacity`, `stroke`,
  `stroke-width` or `transform`; `style="…"` is parsed; `Q/T/S` curves and
  `A` arcs render; strokes are drawn; `#RGB`, `#RRGGBB`, `#RRGGBBAA`, `rgb()`
  and named colours work.
- **Non-square `viewBox`** is letterboxed (`xMidYMid meet`) instead of being
  stretched; `preserveAspectRatio="none"` still stretches on request.
- Unsupported SVG features (gradients, filters, text) are reported as warnings
  instead of silently rendering a wrong icon.
- Tiles and splash screens keep the master's aspect ratio (letterbox), so the
  wide tile is not distorted.
- **GUI threading**: Tk variables are read on the main thread only; the worker
  thread used to raise `RuntimeError: main thread is not in main loop`.

### Changed

- `load_master_rgba()` returns `(w, h, rgba, warnings)`.
- `WINDOWS_TILES` is a name → `(width, height)` mapping and covers 12 assets;
  `emit_mobile_and_tiles()` writes 22 files.
- Large masters are downscaled once before the per-size passes, which cuts a
  full build from about 60 s to about 15 s on a 1024 px master.
- `main()` returns an exit code (0 success, 1 error), `--version` reports
  `0.2.0`.

## [0.1.0]

Initial public release.

### Added
- Pure-Python RGB/RGBA PNG codec + bilinear resizer (`iconforge.pngcodec`).
- 2x supersampled SVG vector subset rasterizer (`iconforge.svgrender`).
- Multi-resolution Windows `.ico` (32-bit BMP32+AND & PNG) and Apple `.icns` builders + dimension validators, plus Android mipmaps & Windows Store tile generator (`iconforge.formats`).
