<div align="center">

# 🎨 IconForge

### Pure-Python SVG Rasterizer & Multi-DPI `.ico`, `.icns`, Android Mipmap & Windows Tile Packager

*Turn a single SVG or PNG into XP/Win11 `.ico` icons (BMP32+AND & PNG), macOS `.icns` containers, Android `mipmap-*` folders, and Windows Start-tile PNGs — zero Cairo, Pillow, or ImageMagick required*

[![CI](https://github.com/DeadFromInside-skibidi/iconforge/actions/workflows/ci.yml/badge.svg)](https://github.com/DeadFromInside-skibidi/iconforge/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Graphics & DPI](https://img.shields.io/badge/Domain-ICO%20%7C%20ICNS%20%7C%20Multi--DPI-f97316)](#)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Pure%20Stdlib-2ea44f)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[Plain-English Guide](#-plain-english-guide) · [Why IconForge?](#-why-iconforge) · [Architecture](#-architecture-explained) · [Core Logic](#-core-logic-explained) · [How to Use](#-how-to-use) · [CLI Reference](#-cli-reference) · [CI Recipe](#-github-actions-ci-recipe) · [FAQ](#-troubleshooting--faq)

</div>

---

## 🌍 Plain-English Guide

Every OS has strict icon rules: Windows looks blurry on 150%/200% displays unless your `.ico` packs crisp 16, 24, 32, 48 (classic 32-bit BMP DIB) and 256 px (PNG) slots; macOS needs `.icns` chunks labeled with exact 4-letter codes (`icp4`..`ic10`); Android needs five `mipmap-*` density folders; and Microsoft Store apps expect scaled Start tiles. Normally, automating that requires installing heavy C libraries (`cairosvg`, `ImageMagick`, `Pillow`, `iconutil`).

**IconForge** does the entire pipeline cleanly in pure Python stdlib: it renders SVG vector shapes directly into anti-aliased RGBA pixels (supersampled), resizes per DPI slot on premultiplied alpha, writes spec-compliant `.ico` / `.icns` / PNG sets, and checks every header and pixel dimension via built-in validators. It ships a CLI and a small Tkinter GUI.

---

## 💡 Why IconForge?

| Heavy C Image Stacks | IconForge |
|---|---|
| `cairo` / `ImageMagick` / `libpng` fail or lag inside clean CI containers | Zero native dependencies — Python 3.10+ stdlib (`math`, `zlib`, `struct`, XML) only |
| Naive PNG→ICO renames break Windows Explorer / XP-Vista compatibility | Encodes `<64px` slots as classic 32-bit BGRA `BITMAPINFOHEADER` + 1-bpp `AND` masks and `>=64px` as PNG |
| Apple `iconutil` only runs on macOS | Generates `.icns` `icp4`..`ic10` chunks cross-platform & verifies embedded `IHDR` dimensions |

---

## 🏗️ Architecture Explained

```mermaid
flowchart LR
    IN["logo.svg / master.png"] --> RAST["iconforge.svgrender / pngcodec<br/>2x Supersampled SVG Rasterizer<br/>&amp; Bilinear RGBA Resampler"]
    RAST -->|ico| ICO["iconforge.formats<br/>ICONDIR + BMP32/AND &amp; PNG<br/>(app.ico)"]
    RAST -->|icns| ICNS["iconforge.formats<br/>icns OSType PNG Chunks<br/>(icp4..ic10)"]
    RAST -->|build| TILES["Android mipmap-* &amp;<br/>Windows Scale-150/200 Tiles"]
    ICO -->|verify| V1["verify_ico / verify_icns"]
    ICNS -->|verify| V1
```

| Module | Responsibility |
|---|---|
| `iconforge/pngcodec.py` | CRC-checked 8-bit RGB/RGBA/gray PNG decoder (all 5 scanline filters), RGBA encoder, premultiplied area/bilinear resizer |
| `iconforge/svgrender.py` | Supersampled anti-aliased SVG subset renderer (shapes, `path` with curves/arcs, groups, transforms, strokes, `style=`, letterboxed `viewBox`) |
| `iconforge/formats.py` | `.ico` writer/verifier (32-bit bottom-up DIB + 1-bpp `AND` mask & PNG), `.icns` writer/verifier, Android mipmaps & Windows tiles |
| `iconforge/inspector.py` | `detect_kind`, `inspect_target`, `verify_target` for `.ico`/`.icns`/`.png`/`.svg` |
| `iconforge/__main__.py` | CLI entrypoint (`build`, `ico`, `icns`, `png`, `inspect`, `verify`, `gui`) |
| `iconforge/gui.py` | Tkinter GUI: Build (with preview), Inspect and Verify tabs |

---

## ⚙️ Core Logic Explained

1. **Supersampled Vector Rasterizer (`iconforge.svgrender`)**: Evaluates SVG geometry at 2–4× pixel density with scanline polygon intersection, inherits paint down `<g>` groups while composing `transform` matrices, draws strokes, and box-filters (on premultiplied alpha) down to crisp RGBA edges. A non-square `viewBox` is letterboxed unless `preserveAspectRatio="none"` asks for stretching.
2. **Legacy-Safe Windows `.ico` Hybrid Packing (`iconforge.formats`)**: Slots below 64 px encode bottom-up 32-bit BGRA scanlines (`biHeight = 2*h`) followed by 4-byte padded 1-bpp `AND` transparency masks, while 64–256 px slots store compact PNG payloads (`wb=0` for 256 px). `verify_ico()` checks the header, every entry's offset range, overlap, DIB size/height/bpp, AND-mask length and embedded PNG `IHDR` dimensions. Sizes above 256 are refused.
3. **OSType `.icns` Chunk Packing (`iconforge.formats`)**: Prefixes each PNG payload with Apple's big-endian 4-byte OSType (`icp4`=16, `icp5`=32, `icp6`=64, `ic07`=128, `ic08`=256, `ic09`=512, `ic10`=1024) + length header, and `verify_icns()` bounds-checks every chunk length (a length below 8 is an error, not an endless loop).
4. **Premultiplied Resampling (`iconforge.pngcodec`)**: Area filter when shrinking and bilinear when growing, both on premultiplied samples, so transparent neighbours cannot darken the edge.

---

## 🚀 How to Use

```powershell
pip install git+https://github.com/DeadFromInside-skibidi/iconforge

# 1. Build app.ico, app.icns, Android mipmap-* & Windows tiles in one command
iconforge build app_logo.svg -o dist_icons

# 2. Or build single containers & verify headers/dimensions
iconforge ico app_logo.svg -o dist\app.ico --sizes 16,24,32,48,64,256
iconforge icns app_logo.svg -o dist\app.icns
iconforge png app_logo.svg -o dist\app.png --size 512
iconforge verify dist\app.ico dist\app.icns

# 3. Desktop GUI (Build / Inspect / Verify)
iconforge gui
```

<details>
<summary>📋 Sample Output (<code>iconforge build</code> &amp; <code>iconforge verify</code>)</summary>

```text
Master: 1024x1024
ICO  -> dist\demo.ico ['16x16:BMP32', '24x24:BMP32', '32x32:BMP32', '48x48:BMP32', '64x64:PNG', '256x256:PNG']
ICNS -> dist\demo.icns
22 Android/Windows asset(s) under dist

dist\demo.ico: ICO OK slots=['16x16:BMP32', '24x24:BMP32', '32x32:BMP32', '48x48:BMP32', '64x64:PNG', '256x256:PNG']
dist\demo.icns: ICNS OK chunks=['icp4', 'icp5', 'icp6', 'ic07', 'ic08', 'ic09', 'ic10']
```

</details>

---

## 📖 CLI Reference

| Command | Options | Purpose |
|---|---|---|
| `iconforge build <svg\|png>` | `-o <dir>`, `--name`, `--sizes`, `--background`, `--json` | Generate `app.ico`, `app.icns`, 10 Android mipmaps (square + round) & 12 Windows tile PNGs |
| `iconforge ico <svg\|png>` | `-o <out.ico>`, `--sizes`, `--background`, `--json` | Multi-resolution Windows `.ico` (DIB below 64 px, PNG from 64 px) |
| `iconforge icns <svg\|png>` | `-o <out.icns>`, `--types`, `--background`, `--json` | Apple `.icns` (16..1024 px OSType chunks) |
| `iconforge png <svg\|png>` | `-o <out.png>`, `--size N\|WxH`, `--background`, `--json` | One PNG, aspect kept (Linux `.desktop`, stores) |
| `iconforge verify <files…>` | `--json` | Validate containers; exit code 1 on any problem |
| `iconforge inspect <file>` | `--json` | Describe an `.ico`/`.icns`/`.png`/`.svg` |
| `iconforge gui` | — | Open the desktop window |

Common options: `--master-size` (SVG render size, default 1024) and `--background RRGGBB[AA]` (pad a non-square master instead of transparent).

---

## 🤖 GitHub Actions CI Recipe

```yaml
- name: Generate multi-DPI app icons cleanly in CI
  run: |
    pip install git+https://github.com/DeadFromInside-skibidi/iconforge
    iconforge build assets/logo.svg -o build/icons
    iconforge verify build/icons/app.ico
    iconforge verify build/icons/app.icns
```

---

## 🛠️ Troubleshooting & FAQ

<details>
<summary><strong>Which SVG features are supported?</strong></summary>

Supports `viewBox` (letterboxed), `rect` (with `rx`/`ry`), `circle`, `ellipse`, `line`, `polygon`, `polyline`, `path` (`M/L/H/V/C/S/Q/T/A/Z`, absolute and relative), nested `<g>` with inherited `fill`/`opacity`/`stroke`/`stroke-width`, `transform` (`translate`, `scale`, `rotate`, `matrix`, `skewX`, `skewY`), `style="…"` attributes, `fill-opacity`/`stroke-opacity`/`opacity`, `fill="none"`, and `#RGB`/`#RRGGBB`/`#RRGGBBAA`/`rgb()`/named colours.

Gradients, filters, masks, clip paths and `<text>` are **not** rasterized. They are listed as warnings (also by `iconforge verify`) and the rest of the drawing still renders. For such artwork, export a 1024×1024 PNG and pass that as the master.

</details>

<details>
<summary><strong>Why are my icon edges dark?</strong></summary>

They are not, in 0.2.0. Resizing works on premultiplied alpha, so transparent pixels do not pull black into the edges. If you see a dark ring, ask `iconforge inspect` for the render warnings — the artwork probably uses a feature that is not rasterized.

</details>

---

## 🧪 Development & Testing

```powershell
git clone https://github.com/DeadFromInside-skibidi/iconforge
cd iconforge
pip install -e .
python -m unittest discover -s tests -v
```

## 📄 License

[MIT](LICENSE)
