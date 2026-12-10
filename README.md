<div align="center">

# 🎨 IconForge

### Pure-Python Multi-DPI SVG → `.ico`, `.icns`, Android Mipmaps & Windows Start Tiles

*Render vector SVGs in pure Python (no Cairo/ImageMagick/Pillow) into XP+Win11 `.ico` icons (BMP32+AND & PNG slots), Apple `.icns` containers, Android mipmaps, and Windows Store tile assets — with structural validators*

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![Dependencies: Pure Stdlib](https://img.shields.io/badge/Dependencies-Pure%20Stdlib-2ea44f)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

</div>

---

## ⚡ Quick Start

```powershell
pip install -e .
iconforge build app_logo.svg -o assets_out
iconforge ico app_logo.svg -o app.ico
iconforge icns app_logo.svg -o app.icns
iconforge verify app.ico
iconforge verify app.icns
```

## 🧪 Testing

```powershell
python -m unittest discover -s tests -v
```
