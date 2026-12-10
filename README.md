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

**IconForge** does the entire pipeline cleanly in pure Python stdlib: it renders SVG vector shapes directly into anti-aliased RGBA pixels (`2x` supersampled), resizes bilinearly per DPI slot, writes spec-compliant `.ico` / `.icns` / PNG sets, and checks every header and pixel dimension via built-in validators.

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
| `iconforge/pngcodec.py` | Pure-Python 8-bit RGB/RGBA PNG decoder (all 5 scanline filters), RGBA encoder & bilinear resizer |
| `iconforge/svgrender.py` | 2x supersampled anti-aliased SVG subset renderer (`rect`, `circle`, `ellipse`, `polygon`, `path` Bezier/polyline) |
| `iconforge/formats.py` | `.ico` writer/verifier (32-bit bottom-up DIB + 1-bpp `AND` mask & PNG), `.icns` writer/verifier & multi-DPI emitter |
| `iconforge/__main__.py` | CLI entrypoint (`build`, `ico`, `icns`, `verify`) |

---

## ⚙️ Core Logic Explained

1. **2x Supersampled Vector Rasterizer (`iconforge.svgrender`)**: Evaluates SVG geometry at double pixel density (`out_w*2 × out_h*2`) with scanline polygon intersection and Porter-Duff `source-over` alpha blending, then box-filters `2×2` pixel quads down to crisp anti-aliased RGBA edges.
2. **Legacy-Safe Windows `.ico` Hybrid Packing (`iconforge.formats`)**: Slots below 64 px encode bottom-up 32-bit BGRA scanlines (`biHeight = 2*h`) followed by 4-byte padded 1-bpp `AND` transparency masks (`_rgba_to_ico_dib`), while large 64–256 px slots store compact PNG payloads (`wb=0` for 256 px). `verify_ico()` checks both BMP headers and embedded PNG `IHDR` dimensions.
3. **OSType `.icns` Chunk Packing (`iconforge.formats`)**: Prefixes each PNG payload with Apple's big-endian 4-byte OSType (`icp4`=16, `icp5`=32, `icp6`=64, `ic07`=128, `ic08`=256, `ic09`=512, `ic10`=1024) + length header and validates chunk-sum integrity on readback.

---

## 🚀 How to Use

```powershell
pip install git+https://github.com/DeadFromInside-skibidi/iconforge

# 1. Build app.ico, app.icns, Android mipmap-* & Windows Store tiles in one command
iconforge build app_logo.svg -o dist_icons

# 2. Or build single containers & verify headers/dimensions
iconforge ico app_logo.svg -o dist\app.ico
iconforge icns app_logo.svg -o dist\app.icns
iconforge verify dist\app.ico
iconforge verify dist\app.icns
```

<details>
<summary>📋 Sample Output (<code>iconforge ico</code> &amp; <code>iconforge verify</code>)</summary>

```text
Built ICO -> app.ico (19,183 B)
ICO OK: {'count': 5, 'slots': ['16x16:BMP32', '24x24:BMP32', '32x32:BMP32', '48x48:BMP32', '256x256:PNG']}
```

</details>

---

## 📖 CLI Reference

| Command | Options | Purpose |
|---|---|---|
| `iconforge build <svg\|png>` | `-o <dir>` *(req)* | Generate `app.ico`, `app.icns`, 5 Android mipmaps & 6 Windows tile PNGs |
| `iconforge ico <svg\|png>` | `-o <out.ico>` *(req)* | Build multi-resolution Windows `.ico` (16/24/32/48 DIB + 256 PNG) |
| `iconforge icns <svg\|png>` | `-o <out.icns>` *(req)* | Build Apple `.icns` (16..1024 px OSType chunks) |
| `iconforge verify <file>` | — | Verify `.ico` or `.icns` container headers, chunk lengths & PNG/DIB pixel sizes |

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

Supports `viewBox`, `rect`, `circle`, `ellipse`, `polygon`, `polyline`, `path` (`M/m/L/l/H/h/V/v/C/c/Z`), `fill`, `opacity`/`fill-opacity`, `#RGB`/`#RRGGBB`/`#RRGGBBAA`, and named CSS colors. For complex gradients/filters, export a 1024×1024 master `.png` and pass that PNG directly to `iconforge`!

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
