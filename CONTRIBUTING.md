# Contributing to IconForge

Thanks for helping improve **IconForge**! Keep SVG rendering, PNG decoding/resizing, and `.ico`/`.icns` packaging zero-dependency Python stdlib.

## Setup

```powershell
git clone https://github.com/DeadFromInside-skibidi/iconforge
cd iconforge
pip install -e .
python -m unittest discover -s tests -v
```

## Codebase Map

| Module | Role |
|---|---|
| `iconforge/pngcodec.py` | 8-bit RGB/RGBA PNG codec (filters 0–4) & bilinear resampler |
| `iconforge/svgrender.py` | 2x supersampled SVG subset vector rasterizer |
| `iconforge/formats.py` | `.ico` (DIB+AND/PNG), `.icns` OSType chunks, Android mipmap & Windows tile writers/validators |
| `iconforge/__main__.py` | `iconforge` CLI entrypoint |
