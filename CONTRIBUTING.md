# Contributing to IconForge

Thanks for helping improve **IconForge**! Keep SVG rendering, PNG decoding/resizing, and `.ico`/`.icns` packaging zero-dependency Python stdlib.

## Setup

```powershell
git clone https://github.com/DeadFromInside-skibidi/iconforge
cd iconforge
pip install -e .
python -m unittest discover -s tests -v
```

The tests run without installing (`python -m unittest discover -s tests` from the
project directory). The GUI needs Tkinter, which ships with the python.org
Windows/macOS builds; the test suite skips the GUI check when it is missing.

## Codebase Map

| Module | Role |
|---|---|
| `iconforge/pngcodec.py` | CRC-checked 8-bit RGB/RGBA/gray PNG codec (filters 0–4), premultiplied area/bilinear resampler, `pad_to_square` |
| `iconforge/svgrender.py` | Supersampled SVG rasterizer: shapes, paths (curves + arcs), `<g>` inheritance, transforms, `style=`, strokes, letterboxed `viewBox` |
| `iconforge/formats.py` | `.ico` (DIB+AND/PNG), `.icns` OSType chunks, Android mipmaps, Windows tiles — writers **and** read-back verifiers |
| `iconforge/inspector.py` | `detect_kind`, `inspect_target`, `verify_target` shared by the CLI and the GUI |
| `iconforge/__main__.py` | `iconforge` CLI (`build`, `ico`, `icns`, `png`, `inspect`, `verify`, `gui`) |
| `iconforge/gui.py` | Tkinter GUI; workers run in a thread and return through a queue |

## Ground Rules

- **Stdlib only.** No Pillow, no Cairo, no `numpy`. A new dependency needs a strong reason.
- **Bounds-check every read.** A parser that trusts a length field is a bug (iconforge 0.1.0 looped forever on an ICNS chunk with `length < 8`).
- **Read back what you write.** `build_ico`/`build_icns` call their verifier before returning; keep it that way.
- **Resample on premultiplied alpha.** Straight-alpha averaging darkens icon edges. The halo test in `tests/` guards this.
- **Warn, do not guess.** If the SVG uses a gradient, filter, mask or `<text>`, record a warning. Never draw something plausible and stay silent.
- **Tk values stay on the main thread.** Snapshot `StringVar`s before starting a worker; return results through `self._queue`.
- **Test the spec, not your own writer.** Assert raw headers (ICO `biHeight == 2*h`, ICNS chunk lengths) and feed the verifier crafted corrupt files.
