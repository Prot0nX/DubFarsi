"""Floating subtitle window: an always-on-top, borderless strip that shows the latest translation
over whatever is playing. Text is laid out with bidi_layout and drawn one word per canvas item,
so Persian mixed with English names / numbers keeps the right order and the OS shapes letters.

Unlocked: drag it with the mouse, mouse wheel = font size, right-click = menu.
Locked: clicks go through to the video underneath (WS_EX_TRANSPARENT).
"""
import ctypes
import time
import tkinter as tk
import tkinter.font as tkfont

import bidi_layout

KEY = "#010101"  # transparent colour key (near-black so antialiased edges blend into the outline)
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000


class Overlay(tk.Toplevel):
    def __init__(self, master, family, cfg, on_change=None):
        super().__init__(master)
        self.cfg = cfg  # dict, kept up to date: x, y, w, size, color, box, show_src, locked, hide_after
        self.on_change = on_change
        self.family = family
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        self.canvas = tk.Canvas(self, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.text = {"src": "", "dst": ""}
        self.last_text = 0.0
        self._drag = None
        self.canvas.bind("<ButtonPress-1>", self._start_drag)
        self.canvas.bind("<B1-Motion>", self._do_drag)
        self.canvas.bind("<ButtonRelease-1>", self._end_drag)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-3>", self._menu)
        self.menu = tk.Menu(self, tearoff=0)
        self.menu.add_command(label="Lock (click-through)", command=lambda: self.set_locked(True))
        self.menu.add_command(label="Bigger", command=lambda: self.resize_font(+2))
        self.menu.add_command(label="Smaller", command=lambda: self.resize_font(-2))
        self.menu.add_command(label="Hide", command=self.hide)
        self._fonts()
        self._place()
        self.after(500, self._tick)

    # ------------------------------------------------------------ geometry
    def _fonts(self):
        size = int(self.cfg.get("size", 26))
        self.f_dst = tkfont.Font(family=self.family, size=size, weight="bold")
        self.f_src = tkfont.Font(family=self.family, size=max(9, int(size * 0.55)))

    def _place(self):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = int(self.cfg.get("w") or sw * 0.7)
        h = int(self.f_dst.metrics("linespace") * 3.2 + (self.f_src.metrics("linespace") * 2 if self.cfg.get("show_src") else 0) + 20)
        x = self.cfg.get("x")
        y = self.cfg.get("y")
        if x is None or y is None or x > sw - 50 or y > sh - 30:
            x, y = (sw - w) // 2, sh - h - 90
        self.cfg.update(x=x, y=y, w=w)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _hwnd(self):
        return ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()

    def _apply_style(self):
        self.update_idletasks()
        hwnd = self._hwnd()
        u = ctypes.windll.user32
        ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE) | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self.cfg.get("locked"):
            ex |= WS_EX_TRANSPARENT
        else:
            ex &= ~WS_EX_TRANSPARENT
        u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)

    # ------------------------------------------------------------- public
    def show(self):
        self.deiconify()
        self.attributes("-topmost", True)
        self._apply_style()
        self.redraw()

    def hide(self):
        self.withdraw()
        if self.on_change:
            self.on_change("hidden")

    def visible(self):
        return self.state() != "withdrawn"

    def set_locked(self, locked):
        self.cfg["locked"] = bool(locked)
        if self.visible():
            self._apply_style()
        self.redraw()
        if self.on_change:
            self.on_change("locked")

    def resize_font(self, delta):
        self.cfg["size"] = max(12, min(72, int(self.cfg.get("size", 26)) + delta))
        self.apply_cfg()
        if self.on_change:
            self.on_change("size")

    def apply_cfg(self):
        self._fonts()
        self._place()
        if self.visible():
            self._apply_style()
        self.redraw()

    def set_text(self, src, dst):
        self.text = {"src": src or "", "dst": dst or ""}
        self.last_text = time.monotonic()
        self.redraw()

    def clear(self):
        self.text = {"src": "", "dst": ""}
        self.redraw()

    # ------------------------------------------------------------ drawing
    def _lines(self, text, font, width, max_lines):
        text = text.strip()
        if not text:
            return []
        rtl, lines = bidi_layout.layout(text, font.measure, width)
        if len(lines) > max_lines:  # live text grows at the end: keep the newest lines
            lines = lines[-max_lines:]
        return lines

    def redraw(self):
        c = self.canvas
        c.delete("all")
        W = self.winfo_width() if self.winfo_width() > 10 else int(self.cfg.get("w", 800))
        H = self.winfo_height() if self.winfo_height() > 10 else 150
        locked = self.cfg.get("locked")
        if not locked:  # visible frame so it can be found and dragged
            c.create_rectangle(1, 1, W - 2, H - 2, outline="#f1c40f", dash=(4, 3), width=2)
            c.create_text(8, 6, text="drag · wheel = size · right-click = menu", anchor="nw",
                          fill="#f1c40f", font=("Segoe UI", 8))
        dst = self._lines(self.text["dst"], self.f_dst, W - 40, 2)
        src = self._lines(self.text["src"], self.f_src, W - 40, 2) if self.cfg.get("show_src") else []
        rows = [(vl, self.f_dst, self.cfg.get("color", "#ffffff")) for vl in dst]
        rows += [(vl, self.f_src, "#d0d0d0") for vl in src]
        if not rows:
            return
        total_h = sum(f.metrics("linespace") + 2 for _, f, _ in rows)
        y = H - total_h - 10
        if self.cfg.get("box", True):
            widest = max(sum(f.measure(t) for t, _ in vl) for vl, f, _ in rows)
            x0 = (W - widest) / 2 - 14
            c.create_rectangle(x0, y - 6, W - x0, H - 4, fill="#141414", outline="")
        for vl, font, color in rows:
            width = sum(font.measure(t) for t, _ in vl)
            x = (W - width) / 2
            for tok, _lvl in vl:
                if not tok.isspace():
                    for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
                        c.create_text(x + dx, y + dy, text=tok, anchor="nw", font=font, fill="#000000")
                    c.create_text(x, y, text=tok, anchor="nw", font=font, fill=color)
                x += font.measure(tok)
            y += font.metrics("linespace") + 2

    def _tick(self):
        hide_after = float(self.cfg.get("hide_after", 6))
        if hide_after > 0 and self.text["dst"] and time.monotonic() - self.last_text > hide_after:
            self.clear()
        self.after(500, self._tick)

    # ------------------------------------------------------------ mouse
    def _start_drag(self, e):
        if not self.cfg.get("locked"):
            self._drag = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _do_drag(self, e):
        if self._drag:
            x, y = e.x_root - self._drag[0], e.y_root - self._drag[1]
            self.geometry(f"+{x}+{y}")
            self.cfg.update(x=x, y=y)

    def _end_drag(self, _e):
        if self._drag and self.on_change:
            self.on_change("moved")
        self._drag = None

    def _wheel(self, e):
        if not self.cfg.get("locked"):
            self.resize_font(+2 if e.delta > 0 else -2)

    def _menu(self, e):
        if not self.cfg.get("locked"):
            self.menu.tk_popup(e.x_root, e.y_root)
