"""Mini control panel: a small always-on-top window with the controls you need while watching
(start / stop, mute, replay, dub volume, latency) while the main window is hidden."""
import tkinter as tk
from tkinter import ttk


class MiniPanel(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        t = app.tr
        c = app.colors
        self.title(t("app_title").strip("‫‬"))
        self.configure(bg=c["rail"])
        self.resizable(False, False)
        try:
            self.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", app.close_mini)
        side = app.side
        body = ttk.Frame(self, style="Bar.TFrame", padding=(10, 8))
        body.pack(fill="both", expand=True)
        row = ttk.Frame(body, style="Bar.TFrame")
        row.pack(fill="x")
        self.btn = ttk.Button(row, command=app.toggle, width=-9)
        self.btn.pack(side=side)
        self.mute = ttk.Button(row, command=app.toggle_mute, width=-8)
        self.mute.pack(side=side, padx=4)
        ttk.Button(row, text=t("replay"), command=app.replay, width=-7).pack(side=side)
        ttk.Button(row, text="⤢", command=app.close_mini, width=3).pack(side=side, padx=(4, 0))
        row2 = ttk.Frame(body, style="Bar.TFrame")
        row2.pack(fill="x", pady=(8, 0))
        ttk.Label(row2, text=t("dub_vol"), style="Bar.TLabel").pack(side=side)
        ttk.Scale(row2, from_=0, to=200, variable=app.vol_var, command=app._vol_changed, length=150).pack(
            side=side, padx=6, fill="x", expand=True)
        self.info = ttk.Label(body, text="", style="Bar.Muted.TLabel", anchor=app.A)
        self.info.pack(fill="x", pady=(6, 0))
        self.refresh()  # sets the button texts first, so the size below is the final one
        self.update_idletasks()
        pos = app.prefs.get("mini", {})
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        if pos.get("x") is not None and pos.get("y") is not None:
            x, y = min(max(0, pos["x"]), sw - w), min(max(0, pos["y"]), sh - h)  # keep it fully on screen
        else:
            x, y = sw - w - 40, 80
        self.geometry(f"+{x}+{y}")
        self.bind("<Configure>", self._moved)

    def _moved(self, e):
        if e.widget is self:
            self.app.prefs["mini"] = {"x": self.winfo_x(), "y": self.winfo_y()}

    def refresh(self, info=""):
        a, t = self.app, self.app.tr
        try:
            running = bool(a.worker)
            self.btn.config(text=t("stop").replace("  ", " ") if running else t("start").replace("  ", " "),
                            style="Danger.TButton" if running else "Accent.TButton")
            self.mute.config(text=t("unmute") if a.muted.get() else t("mute"))
            self.info.config(text=info)
        except tk.TclError:
            pass
