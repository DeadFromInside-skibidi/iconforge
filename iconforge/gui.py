"""
iconforge.gui — Desktop GUI (Tkinter)
=====================================
A small Windows-style dialog in front of the same code the CLI uses:

* **Build** — pick an ``.svg``/``.png`` master, preview it at 16/32/48/256 px,
  choose ICO sizes and a background, then write ``.ico``, ``.icns``, Android
  mipmaps and Windows tile assets in one click.
* **Inspect** — describe any ``.ico``/``.icns``/``.png``/``.svg``.
* **Verify** — run the container validators and see the problems.

Rendering runs on a worker thread so the window never freezes; the preview uses
Tk's built-in PNG reader (no Pillow).
"""

from __future__ import annotations

import base64
import os
import queue
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, Optional

PREVIEW_SIZES = (16, 32, 48)


class IconForgeApp(ttk.Frame):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, padding=8)
        self.master = master
        self.pack(fill="both", expand=True)
        self._queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._current_box: Optional[tk.Text] = None
        self._preview_images: Dict[str, tk.PhotoImage] = {}
        self._master = None  # (w, h, rgba)
        self._master_key: Optional[tuple] = None

        self.input_var = tk.StringVar()
        self.outdir_var = tk.StringVar()
        self.name_var = tk.StringVar(value="app")
        self.sizes_var = tk.StringVar(value="16,24,32,48,64,256")
        self.bg_var = tk.StringVar()
        self.inspect_var = tk.StringVar()
        self.verify_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready")

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True)
        notebook.add(self._tab_build(notebook), text="Build")
        notebook.add(self._tab_inspect(notebook), text="Inspect")
        notebook.add(self._tab_verify(notebook), text="Verify")

        ttk.Separator(self).pack(fill="x", pady=(6, 2))
        ttk.Label(self, textvariable=self.status_var, anchor="w").pack(fill="x")
        self._after_id: Optional[str] = self.after(80, self._drain)
        master.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_close(self) -> None:
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        self.master.destroy()

    # ---- plumbing ------------------------------------------------------
    def _text_box(self, parent: tk.Widget, height: int = 10) -> tk.Text:
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, pady=(6, 0))
        box = tk.Text(frame, height=height, wrap="none", font=("Consolas", 9))
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=box.yview)
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=box.xview)
        box.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set, state="disabled")
        box.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return box

    @staticmethod
    def _write(box: tk.Text, text: str) -> None:
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("1.0", text)
        box.configure(state="disabled")

    def _show(self, text: str) -> None:
        if self._current_box is not None:
            self._write(self._current_box, text)

    def _run(self, label: str, work: Callable[..., None], *args: Any) -> None:
        """Run *work* off the UI thread. Tk values must be read before the call."""
        self.status_var.set(f"{label}…")
        self.update_idletasks()

        def runner() -> None:
            try:
                work(*args)
            except Exception as exc:  # noqa: BLE001 - shown to the user
                msg = f"ERROR: {exc}"
                self._queue.put(lambda m=msg: self.status_var.set(m))
                self._queue.put(lambda m=msg, lbl=label: messagebox.showerror(lbl, m, parent=self.master))
                return
            self._queue.put(lambda: self.status_var.set("Ready"))

        threading.Thread(target=runner, daemon=True).start()

    def _paths(self) -> tuple:
        """Snapshot the Tk values the workers need (main thread only)."""
        return (
            self.input_var.get().strip(),
            self.outdir_var.get().strip(),
            self.name_var.get().strip() or "app",
            self.sizes_var.get(),
            self.bg_var.get(),
        )

    def _drain(self) -> None:
        try:
            while True:
                self._queue.get_nowait()()
        except queue.Empty:
            pass
        self._after_id = self.after(80, self._drain)

    def _pick_input(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.master,
            title="Master icon", filetypes=[("SVG or PNG", "*.svg *.png"), ("All files", "*.*")]
        )
        if path:
            self.input_var.set(path)
            self._load_preview()

    def _pick_dir(self) -> None:
        path = filedialog.askdirectory(parent=self.master, title="Output folder")
        if path:
            self.outdir_var.set(path)

    # ---- preview -------------------------------------------------------
    def _load_preview(self) -> None:
        path, _out, _name, _sizes, bg_text = self._paths()
        self._run("Rendering preview", self._preview_work, path, bg_text)

    def _preview_work(self, path: str, bg_text: str) -> None:
        from .__main__ import parse_background
        from .formats import fit_into, load_master_rgba
        from .pngcodec import encode_png_rgba

        if not path:
            raise ValueError("choose a master .svg or .png first")
        w, h, rgba, warnings = load_master_rgba(
            path, size_hint=512, background=parse_background(bg_text or None)
        )
        self._master = (w, h, rgba)
        self._master_key = (os.path.abspath(path), bg_text.strip(), 512)
        thumb = fit_into(w, h, rgba, 128, 128)
        png = encode_png_rgba(128, 128, thumb)
        self._queue.put(lambda: self._apply_preview_png(png, w, h, warnings))

    def _apply_preview_png(self, png: bytes, w: int, h: int, warnings) -> None:
        self._preview_images.clear()
        data = base64.b64encode(png).decode("ascii")
        img = tk.PhotoImage(data=data, format="png")
        self._preview_images["preview"] = img
        self.preview_label.configure(image=img)
        lines = [f"Master: {w}x{h}"]
        lines.extend(f"  ! {warning}" for warning in warnings)
        lines.append("")
        lines.append("Preview at 128 px. Transparent areas show the window colour.")
        self._write(self.build_log, "\n".join(lines))

    # ---- tabs ----------------------------------------------------------
    def _tab_build(self, parent: tk.Widget) -> tk.Widget:
        tab = ttk.Frame(parent, padding=8)

        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Label(row, text="Master:").pack(side="left")
        ttk.Entry(row, textvariable=self.input_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="Browse…", command=self._pick_input).pack(side="left")
        ttk.Button(row, text="Preview", command=self._load_preview).pack(side="left", padx=(6, 0))

        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Output:").pack(side="left")
        ttk.Entry(row, textvariable=self.outdir_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="Browse…", command=self._pick_dir).pack(side="left")

        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(4, 0))
        ttk.Label(row, text="Name:").pack(side="left")
        ttk.Entry(row, textvariable=self.name_var, width=14).pack(side="left", padx=(4, 10))
        ttk.Label(row, text="ICO sizes:").pack(side="left")
        ttk.Entry(row, textvariable=self.sizes_var, width=20).pack(side="left", padx=(4, 10))
        ttk.Label(row, text="Background:").pack(side="left")
        ttk.Entry(row, textvariable=self.bg_var, width=10).pack(side="left", padx=(4, 4))
        ttk.Label(row, text="(RRGGBB, empty = transparent)").pack(side="left")

        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True, pady=(8, 0))
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Preview").pack(anchor="w")
        self.preview_label = ttk.Label(left, anchor="center", relief="sunken", padding=4)
        self.preview_label.pack(side="top", pady=(4, 0))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.build_log = self._text_box(right, height=8)

        buttons = ttk.Frame(tab)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Build everything", command=self._build_all).pack(side="right")
        ttk.Button(buttons, text=".ico only", command=lambda: self._build_one("ico")).pack(side="right", padx=(0, 6))
        ttk.Button(buttons, text=".icns only", command=lambda: self._build_one("icns")).pack(side="right", padx=(0, 6))
        return tab

    def _build_all(self) -> None:
        path, out, name, sizes_text, bg_text = self._paths()
        self._run("Building icons", self._build_all_work, path, out, name, sizes_text, bg_text)

    def _build_all_work(self, path: str, out: str, name: str, sizes_text: str, bg_text: str) -> None:
        from .__main__ import parse_background, parse_sizes
        from .formats import build_icns, build_ico, emit_mobile_and_tiles, verify_ico

        if not out:
            raise ValueError("choose an output folder")
        safe_name = re.sub(r'[<>:"/\\|?*]+', "-", name).strip(" .") or "app"
        w, h, rgba = self._master_for(path, bg_text)
        sizes = parse_sizes(sizes_text) or list((16, 24, 32, 48, 64, 256))
        os.makedirs(out, exist_ok=True)
        ico_path = os.path.join(out, f"{safe_name}.ico")
        icns_path = os.path.join(out, f"{safe_name}.icns")
        ico_data = build_ico(w, h, rgba, sizes)
        with open(ico_path, "wb") as fh:
            fh.write(ico_data)
        icns_data = build_icns(w, h, rgba)
        with open(icns_path, "wb") as fh:
            fh.write(icns_data)
        assets = emit_mobile_and_tiles(w, h, rgba, out)
        info = verify_ico(ico_data)
        text = "\n".join([
            f"ICO  -> {ico_path} ({len(ico_data):,} B)",
            f"  slots: {info['slots']}",
            f"ICNS -> {icns_path} ({len(icns_data):,} B)",
            f"{len(assets)} Android/Windows asset(s) written under {out}",
        ])
        self._queue.put(lambda t=text: self._write(self.build_log, t))

    def _build_one(self, kind: str) -> None:
        path, out, name, sizes_text, bg_text = self._paths()
        self._run(f"Building .{kind}", self._build_one_work, kind, path, out, name, sizes_text, bg_text)

    def _build_one_work(self, kind: str, path: str, out: str, name: str,
                        sizes_text: str, bg_text: str) -> None:
        from .__main__ import parse_sizes
        from .formats import build_icns, build_ico

        if not out:
            raise ValueError("choose an output folder")
        safe_name = re.sub(r'[<>:"/\\|?*]+', "-", name).strip(" .") or "app"
        w, h, rgba = self._master_for(path, bg_text)
        os.makedirs(out, exist_ok=True)
        target = os.path.join(out, f"{safe_name}.{kind}")
        if kind == "ico":
            data = build_ico(w, h, rgba, parse_sizes(sizes_text) or (16, 24, 32, 48, 64, 256))
        else:
            data = build_icns(w, h, rgba)
        with open(target, "wb") as fh:
            fh.write(data)
        text = f"Built {target} ({len(data):,} B)"
        self._queue.put(lambda t=text: self._write(self.build_log, t))

    def _master_for(self, path: str, bg_text: str) -> tuple:
        """Return the cached master if it matches *path*, *bg_text*, and build resolution."""
        if not path:
            raise ValueError("choose a master .svg or .png first")
        if not path.lower().endswith((".svg", ".png")):
            raise ValueError("master must be .svg or .png")
        key = (os.path.abspath(path), bg_text.strip(), 1024)
        if self._master is None or self._master_key != key:
            from .__main__ import parse_background
            from .formats import load_master_rgba

            w, h, rgba, _warn = load_master_rgba(
                path, size_hint=1024, background=parse_background(bg_text or None)
            )
            self._master = (w, h, rgba)
            self._master_key = key
        return self._master

    def _tab_inspect(self, parent: tk.Widget) -> tk.Widget:
        tab = ttk.Frame(parent, padding=8)
        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Label(row, text="File:").pack(side="left")
        ttk.Entry(row, textvariable=self.inspect_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="Browse…", command=lambda: self._pick_into(self.inspect_var)).pack(side="left")
        box = self._text_box(tab, height=14)
        self.inspect_box = box

        def go() -> None:
            self._current_box = box
            self._run("Inspecting", self._inspect_work, self.inspect_var.get().strip())

        ttk.Button(tab, text="Inspect", command=go).pack(anchor="e", pady=(6, 0))
        return tab

    def _inspect_work(self, path: str) -> None:
        from .inspector import inspect_target

        if not path:
            raise ValueError("choose an icon file first")
        info = inspect_target(path)
        lines = [f"{info['path']}", f"Kind: {info['kind']}"]
        for key, value in info.items():
            if key in ("path", "kind"):
                continue
            if isinstance(value, (list, tuple)) and not value:
                continue
            lines.append(f"  {key}: {value}")
        text = "\n".join(lines)
        self._queue.put(lambda t=text: self._write(self.inspect_box, t))

    def _pick_into(self, var: tk.StringVar) -> None:
        path = filedialog.askopenfilename(
            parent=self.master,
            title="Icon file",
            filetypes=[("Icons", "*.ico *.icns *.png *.svg"), ("All files", "*.*")],
        )
        if path:
            var.set(path)

    def _tab_verify(self, parent: tk.Widget) -> tk.Widget:
        tab = ttk.Frame(parent, padding=8)
        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Label(row, text="File:").pack(side="left")
        ttk.Entry(row, textvariable=self.verify_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="Browse…", command=lambda: self._pick_into(self.verify_var)).pack(side="left")
        box = self._text_box(tab, height=14)
        self.verify_box = box

        def go() -> None:
            self._current_box = box
            self._run("Verifying", self._verify_work, self.verify_var.get().strip())

        ttk.Button(tab, text="Verify", command=go).pack(anchor="e", pady=(6, 0))
        return tab

    def _verify_work(self, path: str) -> None:
        from .inspector import verify_target

        if not path:
            raise ValueError("choose an icon file first")
        res = verify_target(path)
        lines = [f"{res['path']}", f"Kind: {res['kind']}"]
        if res["problems"]:
            lines.append(f"{len(res['problems'])} problem(s):")
            lines.extend(f"  x {p}" for p in res["problems"])
        else:
            lines.append("OK")
        for key in ("slots", "chunks", "warnings"):
            if res.get(key):
                lines.append(f"  {key}: {res[key]}")
        text = "\n".join(lines)
        self._queue.put(lambda t=text: self._write(self.verify_box, t))


def launch_gui() -> None:
    """Open the iconforge desktop GUI (blocking until the window is closed)."""
    root = tk.Tk()
    root.title("IconForge — Multi-DPI Icon Builder")
    root.geometry("1000x680")
    root.minsize(820, 520)
    try:
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        elif "winnative" in style.theme_names():
            style.theme_use("winnative")
    except tk.TclError:
        pass
    IconForgeApp(root)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
