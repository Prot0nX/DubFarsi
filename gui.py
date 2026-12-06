#!/usr/bin/env python3
"""Persian Live Dubber - GUI front-end for dubber.py (tkinter)."""
import argparse
import asyncio
import ctypes
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox, filedialog, simpledialog, colorchooser

import pyaudiowpatch as pyaudio

import applog
import bidi_layout
import dubber
import keypool
import pronounce
import history
import vad
import winutil
import ytdl
from i18n import Tr, RLE, PDF
from mini import MiniPanel
from overlay import Overlay
from profiles import Store, glossary_from_csv, glossary_to_csv
from transcript import Transcript, SubtitleWriter, _ts

# next to the .exe when frozen by PyInstaller, otherwise next to this file
HERE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(HERE, ".env")
WHOLE = "(Whole system)"
DEFAULT_OUT = "(Default output)"
MODEL = "gemini-4-live-translate"
LANGS = {
    "Persian (fa)": "fa", "English (en)": "en", "Arabic (ar)": "ar", "Turkish (tr)": "tr",
    "Russian (ru)": "ru", "French (fr)": "fr", "German (de)": "de", "Spanish (es)": "es",
    "Hindi (hi)": "hi", "Urdu (ur)": "ur", "Chinese (zh)": "zh", "Japanese (ja)": "ja",
}
STYLES = {
    "(Default)": None,
    "Natural & conversational": "natural",
    "Casual / friendly": "casual",
    "Formal": "formal",
    "Documentary narrator": "documentary",
    "Short & synced": "concise",
}
SPEEDS = ["1x", "1.25x", "1.5x", "2x"]
KEYS_URL = "https://aistudio.google.com/api-keys"  # where to create a Gemini API key
TEXT_MODEL = "gemini-3.8-flash"  # default text model (subtitle translation, summaries)
MEDIA_EXT = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".flv", ".m4v", ".mp3", ".wav", ".m4a", ".aac",
             ".ogg", ".opus", ".flac", ".wma")
MEDIA_TYPES = [("Video / audio", " ".join("*" + e for e in MEDIA_EXT)), ("All", "*.*")]
ANSI = re.compile(r"\x1b\[[0-9;]*m")
THEMES = {
    "light": {"bg": "#f3f4f6", "rail": "#ffffff", "surf": "#ffffff", "surf2": "#f1f3f5", "line": "#dfe3e8",
              "fg": "#14181c", "field": "#f7f8fa", "text_bg": "#f3f4f6", "src": "#5f6b76", "dst": "#14181c",
              "sys": "#07806b", "err": "#c2321f", "muted": "#56626e", "sel": "#cfeae4", "acc": "#07806b",
              "acct": "#ffffff", "accbg": "#dff3ee", "acc_h": "#066b59", "dng": "#c2321f", "dngt": "#ffffff",
              "dng_h": "#a52815", "hover": "#e6e9ed", "swoff": "#c3c9d1", "swknob": "#ffffff"},
    "dark": {"bg": "#0f1114", "rail": "#13161a", "surf": "#171a1f", "surf2": "#1e2228", "line": "#272c33",
             "fg": "#e9ecee", "field": "#0f1114", "text_bg": "#0f1114", "src": "#9aa4b0", "dst": "#e9ecee",
             "sys": "#34d3b0", "err": "#ff7a6b", "muted": "#9aa4b0", "sel": "#1f4d44", "acc": "#34d3b0",
             "acct": "#06251f", "accbg": "#12312c", "acc_h": "#5fe0c3", "dng": "#ff7a6b", "dngt": "#2a0b07",
             "dng_h": "#ff9486", "hover": "#2a3038", "swoff": "#3a414a", "swknob": "#9aa4b0"},
}
# Segoe MDL2 Assets / Segoe Fluent Icons glyphs
ICONS = {"dub": "", "subs": "", "gloss": "", "file": "", "gear": "",
         "copy": "", "trash": "", "refresh": "",
         "mic": "\ue717", "history": "\ue81c", "summary": "\ue8a5", "mini": "\ue73f"}


class VScroll(tk.Frame):
    """Vertically scrolling page; the scrollbar only shows when the content is taller than the pane."""

    def __init__(self, master, bg, sb_side="right"):
        super().__init__(master, bg=bg)
        self.sb_side = sb_side
        self.cv = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=self._set)
        self.body = tk.Frame(self.cv, bg=bg)
        self.win = self.cv.create_window(0, 0, window=self.body, anchor="nw")
        self.cv.pack(side="left", fill="both", expand=True)
        self.body.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self.win, width=e.width))
        self.bind_all("<MouseWheel>", self._wheel, add="+")

    def _set(self, a, b):
        self.sb.set(a, b)
        if float(a) <= 0 and float(b) >= 1:
            self.sb.pack_forget()
        elif not self.sb.winfo_ismapped():
            self.sb.pack(side=self.sb_side, fill="y", before=self.cv)

    def _wheel(self, e):
        try:
            w = self.winfo_containing(e.x_root, e.y_root)
            while w is not None and w is not self:
                w = w.master
            if w is self and self.sb.winfo_ismapped():
                self.cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
        except (tk.TclError, KeyError):
            pass


def load_fonts():
    """Make the bundled Vazirmatn available to this process only (no install needed)."""
    dirs = [os.path.join(HERE, "fonts")]
    if getattr(sys, "frozen", False):
        dirs.append(os.path.join(getattr(sys, "_MEIPASS", HERE), "fonts"))
    for d in dirs:
        if os.path.isdir(d):
            for f in os.listdir(d):
                if f.lower().endswith((".ttf", ".otf")):
                    ctypes.windll.gdi32.AddFontResourceExW(os.path.join(d, f), 0x10, 0)  # FR_PRIVATE


class LogWriter:
    """File-like object that forwards print() output of dubber.py to the GUI."""

    def __init__(self, q):
        self.q, self.buf = q, ""

    def write(self, s):
        self.buf += ANSI.sub("", s)
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.q.put(("sys", line))
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False


class Worker(threading.Thread):
    """Runs one dubbing pipeline (dubber.main_async) on its own event loop. mic: translate this
    microphone (name) instead of the system / app audio; ctx: the pipeline's dubber.Ctx."""

    def __init__(self, args, q, ctx=None, mic=None, done="done", tag=""):
        super().__init__(daemon=True)
        self.args, self.q, self.ctx, self.mic, self.done_kind, self.tag = args, q, ctx, mic, done, tag
        self.loop = self.task = None
        self.stop_requested = False
        self.lock = threading.Lock()

    def _default_out(self, pa):
        host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        return pa.get_device_info_by_index(host["defaultOutputDevice"])

    def run(self):
        pa = pyaudio.PyAudio()
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            if self.mic is not None:
                mic_dev = dubber.pick(dubber.input_devices(pa), self.mic) if self.mic else None
                if mic_dev is None:
                    host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                    mic_dev = pa.get_device_info_by_index(host["defaultInputDevice"])
                out_dev = dubber.pick(dubber.output_devices(pa), self.args.out_device) if self.args.out_device else None
                coro = dubber.main_async(self.args, pa, None, out_dev or self._default_out(pa), follow=False,
                                         ctx=self.ctx, mic_dev=mic_dev)
            else:
                cap_dev, out_dev = dubber.resolve_devices(pa, self.args)
                coro = dubber.main_async(self.args, pa, cap_dev, out_dev, follow=self.args.source is None,
                                         app=self.args.app, ctx=self.ctx)
            task = loop.create_task(coro)
            with self.lock:
                self.loop, self.task = loop, task
                if self.stop_requested:  # Stop was clicked while we were still starting
                    loop.call_soon(task.cancel)
            loop.run_until_complete(task)
        except asyncio.CancelledError:
            pass
        except SystemExit as e:
            self.q.put(("err", self.tag + str(e)))
        except Exception as e:
            self.q.put(("err", f"{self.tag}{type(e).__name__}: {e}"))
        finally:
            try:
                pa.terminate()
            except Exception:
                pass
            self.q.put((self.done_kind, ""))

    def stop(self):
        with self.lock:
            self.stop_requested = True
            if self.loop and self.task and not self.task.done():
                self.loop.call_soon_threadsafe(self.task.cancel)


class SourceMonitor(threading.Thread):
    """Reports the peak level of the chosen source (an app, or every app) once a second, for
    automatic start / stop. Our own process (the dub) is excluded."""

    def __init__(self, q, get_target):
        super().__init__(daemon=True)
        self.q, self.get_target = q, get_target
        self.enabled = False    # report the chosen source's level (auto start / stop)
        self.want_apps = False  # report which apps are playing (automatic profile switching)

    def run(self):
        try:
            import comtypes

            comtypes.CoInitialize()
            from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        except Exception:
            return
        me = os.getpid()
        target = ""
        while True:
            time.sleep(1)
            if not (self.enabled or self.want_apps):
                continue
            try:  # reads a Tk variable: fails while Tk is not running its loop (start-up / exit)
                target = (self.get_target() or "").lower().removesuffix(".exe")
            except Exception:
                pass  # keep the last known target; never let this thread die
            best = 0.0
            playing = set()
            try:
                for s in AudioUtilities.GetAllSessions():
                    if not s.ProcessId or s.ProcessId == me or not s.Process:
                        continue
                    try:
                        name = s.Process.name().lower().removesuffix(".exe")
                        peak = s._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue()
                    except Exception:
                        continue
                    if peak > 0.003:
                        playing.add(name)
                    if target and target not in name:
                        continue
                    best = max(best, peak)
            except Exception:
                continue
            if self.enabled:
                self.q.put(("peak", best))
            if self.want_apps:
                self.q.put(("apps", playing))


STATE_TAG = {"playing": "   ▶ playing", "audio": "   ♪ audio", "idle": ""}


def app_choices():
    """([(label, name)], {name: state}) - every running app; playing first, then apps with audio, then the rest."""
    apps = dubber.running_apps()
    rank = {"playing": 0, "audio": 1, "idle": 2}
    order = sorted(apps, key=lambda n: (rank[apps[n]], n.lower()))
    return [(n + STATE_TAG[apps[n]], n) for n in order], apps


def list_out_devices():
    pa = pyaudio.PyAudio()
    try:
        return [d["name"] for d in dubber.output_devices(pa)]
    finally:
        pa.terminate()


def open_folder(path):
    try:
        os.makedirs(path, exist_ok=True)
        os.startfile(path)
    except OSError:
        pass


class App(tk.Tk):
    _g_profile = False  # glossary tab shows the profile's own list (else the global one)

    def __init__(self, instance=None, minimized=False):
        load_fonts()
        super().__init__()
        fams = set(tkfont.families())
        self.fa = "Vazirmatn" if "Vazirmatn" in fams else "Segoe UI"
        self.icon_font = next((n for n in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if n in fams), None)
        self.store = Store(HERE)
        self.prefs = self.store.prefs
        self.tr = Tr(self.prefs.get("ui_lang", "fa"))
        self.q = queue.Queue()
        self.flog = applog.FileLog(os.path.join(HERE, "logs"))
        self.flog.install_hooks(lambda m: self.q.put(("err", m)))
        self.flog.write("start", "Persian Live Dubber " + applog.system_info().splitlines()[2])
        self.worker = self.file_job = self.tray = self.hotkeys = self.writer = None
        self.mic_worker = self.hist = self.hist_last = self.mini = self.srt_job = None
        self.mic_entries, self.fqueue, self.h_rows = [], [], []
        self.cap_warned = set()
        self._cap_msg = False
        self._ap = {"cand": None, "since": 0.0, "last": 0.0}
        self._restart_profile = None
        self.entries, self._last_w, self._resize_job, self.lag_val = [], 0, None, None
        self.app_map = {}
        self.stopping = False
        self.auto_started = False
        self.auto_block = False      # after a manual stop, wait for silence before auto-starting again
        self.play_since = None
        self.last_play = time.monotonic()
        self.fonts = {"src": tkfont.Font(family=self.fa), "dst": tkfont.Font(family=self.fa),
                      "h": tkfont.Font(family=self.fa, weight="bold")}
        self._set_font_sizes()

        self.title("Persian Live Dubber")
        self.geometry("1180x800")
        self.minsize(1000, 620)

        self.transcript = Transcript()
        self.transcript.on_update.append(self._on_block_update)
        self.transcript.on_close.append(self._on_block_close)

        sys.stdout = sys.stderr = LogWriter(self.q)
        dubber.HOOKS["src"] = lambda t: self.q.put(("src", t))
        dubber.HOOKS["dst"] = lambda t: self.q.put(("dst", t))
        dubber.HOOKS["turn"] = lambda: self.q.put(("turn", ""))
        dubber.HOOKS["lag"] = lambda v: self.q.put(("lag", v))
        # the microphone pipeline has its own context, so it never mixes with the main dub
        self.mic_ctx = dubber.Ctx(hooks={"src": lambda t: self.q.put(("msrc", t)),
                                         "dst": lambda t: self.q.put(("mdst", t)),
                                         "turn": lambda: self.q.put(("mturn", "")), "lag": lambda v: None},
                                  log=lambda m: self.q.put(("msys", m)))
        self.mic_transcript = Transcript()
        self.mic_transcript.on_close.append(self._on_mic_block)

        self._make_vars()
        self.overlay = Overlay(self, self.fa, self.prefs["overlay"], on_change=self._overlay_changed)
        self._build()
        self.refresh_lists()
        if self.ov_on.get():
            self.overlay.show()
        threading.Thread(target=self._restore_volumes, daemon=True).start()
        self.monitor = SourceMonitor(self.q, lambda: self._target_app())
        self.monitor.enabled = bool(self.prefs.get("auto"))
        self.monitor.want_apps = bool(self.prefs.get("auto_profile"))
        self.monitor.start()
        self._start_hotkeys()
        self._start_tray()
        if instance is not None:  # a second start of the app shows this window instead
            instance.listen(lambda: self.q.put(("tray", "show")))
        if minimized:
            self.after(50, self.withdraw if self.tray else self.iconify)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self.pump)
        self.after(500, self._tick_stats)

    # ================================================================ variables
    def _make_vars(self):
        p, pr = self.store.profile(), self.prefs
        self.key = tk.StringVar(value=os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "")
        self.remember = tk.BooleanVar(value=bool(self.key.get()))
        self.profile_var = tk.StringVar(value=self.store.active)
        self.app_var, self.out_var, self.lang_var = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.voice_var, self.style_var, self.custom_var = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.keep_en, self.skip_silence, self.catchup = tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar()
        self.subs_only = tk.BooleanVar()
        self.duck_var, self.vol_var = tk.IntVar(), tk.IntVar()
        self.muted = tk.BooleanVar(value=False)
        self.vad_var, self.triggers_var = tk.BooleanVar(value=True), tk.StringVar()
        self._load_profile(p)
        # subtitles
        ov = pr["overlay"]
        self.ov_on = tk.BooleanVar(value=ov.get("enabled", False))
        self.ov_lock = tk.BooleanVar(value=ov.get("locked", False))
        self.ov_size = tk.IntVar(value=ov.get("size", 26))
        self.ov_box = tk.BooleanVar(value=ov.get("box", True))
        self.ov_src = tk.BooleanVar(value=ov.get("show_src", False))
        self.ov_hide = tk.IntVar(value=ov.get("hide_after", 6))
        self.save_subs = tk.BooleanVar(value=pr.get("save_subs", False))
        self.subs_dir = tk.StringVar(value=pr.get("subs_dir") or os.path.join(HERE, "subtitles"))
        self.subs_bi = tk.BooleanVar(value=pr.get("subs_bilingual", False))
        # glossary
        self.gloss_on = tk.BooleanVar(value=pr.get("glossary_on", True))
        self.g_term, self.g_as = tk.StringVar(), tk.StringVar()
        # file
        self.f_path, self.f_out = tk.StringVar(), tk.StringVar()
        self.f_speed = tk.StringVar(value="1x")
        self.f_orig = tk.IntVar(value=25)
        self.f_prog = tk.DoubleVar(value=0)
        self.f_status = tk.StringVar()
        # options
        self.ui_lang = tk.StringVar(value="فارسی" if self.tr.rtl else "English")
        self.theme_var = tk.StringVar(value=pr.get("theme", "light"))
        self.font_size = tk.IntVar(value=pr.get("font_size", 14))
        self.tray_on = tk.BooleanVar(value=pr.get("tray", True))
        self.close_tray = tk.BooleanVar(value=pr.get("close_to_tray", False))
        hk = pr.get("hotkeys", {})
        self.hk = {n: tk.StringVar(value=hk.get(n, "")) for n in ("toggle", "mute", "overlay", "replay", "mini", "mic")}
        self.auto_var = tk.BooleanVar(value=pr.get("auto", False))
        self.auto_min = tk.DoubleVar(value=pr.get("auto_stop_min", 2))
        self.rate_in = tk.StringVar(value=str(pr.get("rate_in", 0.0)))
        self.rate_out = tk.StringVar(value=str(pr.get("rate_out", 0.0)))
        # v2
        self.auto_profile = tk.BooleanVar(value=pr.get("auto_profile", False))
        mic = pr.get("mic", {})
        self.mic_dev = tk.StringVar(value=mic.get("device", ""))
        self.mic_out = tk.StringVar(value=mic.get("out", ""))
        self.mic_lang = tk.StringVar(value=mic.get("lang", "English (en)"))
        self.mic_voice = tk.StringVar(value=mic.get("voice", ""))
        self.mic_with = tk.BooleanVar(value=mic.get("with_main", False))
        fp = pr.get("file", {})
        self.f_speed.set(fp.get("speed", "1x"))
        self.f_orig.set(fp.get("orig", 25))
        self.f_out.set(fp.get("out_dir", ""))
        self.f_parallel = tk.IntVar(value=fp.get("parallel", 3))
        self.f_format = tk.StringVar(value=fp.get("format", "mkv"))
        self.f_hardsub = tk.BooleanVar(value=fp.get("hardsub", False))
        self.f_sync = tk.BooleanVar(value=fp.get("sync", True))
        self.f_cookies = tk.StringVar(value=fp.get("cookies_browser", ""))
        self.f_cookie_file = tk.StringVar(value=fp.get("cookies_file", ""))
        self.f_add = tk.StringVar()
        self.s_path, self.s_status = tk.StringVar(), tk.StringVar()
        self.s_prog = tk.DoubleVar(value=0)
        old_tm = pr.get("text_model")  # the old default ("gemini-flash-latest") moves to the new one
        self.text_model = tk.StringVar(value=old_tm if old_tm not in (None, "", "gemini-flash-latest") else TEXT_MODEL)
        self.hist_on = tk.BooleanVar(value=pr.get("history_on", True))
        self.hist_dir = tk.StringVar(value=pr.get("history_dir") or os.path.join(HERE, "history"))
        self.h_query = tk.StringVar()
        self.cap_unit = tk.StringVar(value=pr.get("cap_unit", "min"))
        self.cap_daily = tk.StringVar(value=f"{float(pr.get('cap_daily', 0) or 0):g}")
        self.cap_session = tk.StringVar(value=f"{float(pr.get('cap_session', 0) or 0):g}")
        try:
            on = winutil.autostart_enabled()
        except Exception:
            on = False
        self.autostart = tk.BooleanVar(value=on)
        self.start_min = tk.BooleanVar(value=pr.get("start_minimized", True))

    def _load_profile(self, p):
        self.app_var.set(p.get("app", WHOLE))
        self.out_var.set(p.get("out", DEFAULT_OUT))
        self.lang_var.set(p.get("lang", "Persian (fa)"))
        self.voice_var.set(p.get("voice", "") or "")
        self.style_var.set(p.get("style", "Natural & conversational"))
        self.custom_var.set(p.get("custom", ""))
        self.keep_en.set(p.get("keep_en", True))
        self.skip_silence.set(p.get("skip_silence", True))
        self.catchup.set(p.get("catchup", True))
        self.subs_only.set(p.get("subs_only", False))
        self.duck_var.set(p.get("duck", 20))
        self.vol_var.set(p.get("volume", 100))
        self.vad_var.set(p.get("vad", True))
        self.triggers_var.set(p.get("triggers", ""))

    def _collect_profile(self):
        return {
            "app": self.app_map.get(self.app_var.get(), self.app_var.get()), "out": self.out_var.get(),
            "lang": self.lang_var.get(), "voice": self._voice_name() or "", "duck": int(round(self.duck_var.get())),
            "skip_silence": self.skip_silence.get(), "style": self.style_var.get(), "custom": self.custom_var.get(),
            "keep_en": self.keep_en.get(), "catchup": self.catchup.get(), "subs_only": self.subs_only.get(),
            "volume": int(round(self.vol_var.get())), "vad": self.vad_var.get(),
            "triggers": self.triggers_var.get().strip(),
        }

    def _collect_prefs(self):
        pr = self.prefs
        ov = pr["overlay"]
        ov.update(enabled=self.ov_on.get(), locked=self.ov_lock.get(), size=int(self.ov_size.get()),
                  box=self.ov_box.get(), show_src=self.ov_src.get(), hide_after=self._num(self.ov_hide, 6))
        pr.update(ui_lang=self.tr.lang, theme=self.theme_var.get(), font_size=int(self.font_size.get()),
                  save_subs=self.save_subs.get(), subs_dir=self.subs_dir.get(), subs_bilingual=self.subs_bi.get(),
                  glossary_on=self.gloss_on.get(), tray=self.tray_on.get(), close_to_tray=self.close_tray.get(),
                  hotkeys={n: v.get().strip() for n, v in self.hk.items()}, auto=self.auto_var.get(),
                  auto_stop_min=self._num(self.auto_min, 2), rate_in=self._num(self.rate_in, 0.0),
                  rate_out=self._num(self.rate_out, 0.0))
        pr.update(auto_profile=self.auto_profile.get(),
                  mic={"device": self.mic_dev.get(), "out": self.mic_out.get(), "lang": self.mic_lang.get(),
                       "voice": self.mic_voice.get(), "with_main": self.mic_with.get(), "vad": True},
                  file={"parallel": int(self._num(self.f_parallel, 3)), "format": self.f_format.get(),
                        "hardsub": self.f_hardsub.get(), "sync": self.f_sync.get(), "speed": self.f_speed.get(),
                        "orig": int(self._num(self.f_orig, 25)), "out_dir": self.f_out.get().strip(),
                        "cookies_browser": self.f_cookies.get(), "cookies_file": self.f_cookie_file.get().strip()},
                  text_model=self.text_model.get().strip() or TEXT_MODEL,
                  history_on=self.hist_on.get(), history_dir=self._own_dir(self.hist_dir, "history"),
                  cap_unit=self.cap_unit.get(), cap_daily=self._num(self.cap_daily, 0.0),
                  cap_session=self._num(self.cap_session, 0.0), start_minimized=self.start_min.get())

    @staticmethod
    def _num(var, default):
        try:
            return float(var.get())
        except (tk.TclError, ValueError):
            return default

    def save_all(self):
        self.store.profiles[self.store.active] = self._collect_profile()
        self._collect_prefs()
        self.store.save()

    # ================================================================ layout helpers
    def g(self, w, row, col, span=1, sticky="w", **kw):
        """grid() that mirrors columns (3-column forms) for right-to-left UI."""
        if self.tr.rtl:
            col = 3 - col - span
            sticky = sticky.translate(str.maketrans("ew", "we"))
        kw.setdefault("padx", 8)
        kw.setdefault("pady", 3)
        w.grid(row=row, column=col, columnspan=span, sticky=sticky, **kw)
        return w

    @property
    def side(self):
        return "right" if self.tr.rtl else "left"

    @property
    def oside(self):
        return "left" if self.tr.rtl else "right"

    def _form(self, parent):
        f = ttk.Frame(parent, padding=6)
        f.columnconfigure(1, weight=1)
        return f

    def L(self, parent, key, *fmt, **kw):
        return ttk.Label(parent, text=self.tr(key, *fmt), **kw)

    # ---------------------------------------------------------------- design helpers
    @property
    def A(self):
        """anchor for text that starts at the reading edge"""
        return "e" if self.tr.rtl else "w"

    def glyph(self, name):
        return ICONS.get(name, "") if self.icon_font else ""

    def card(self, parent, title_key=None):
        c = self.colors
        outer = tk.Frame(parent, bg=c["surf"], highlightbackground=c["line"], highlightcolor=c["line"],
                         highlightthickness=1, bd=0)
        outer.pack(fill="x", padx=18, pady=(0, 12))
        inner = ttk.Frame(outer, padding=(16, 14, 16, 4))
        inner.pack(fill="x")
        if title_key:
            ttk.Label(inner, text=self.tr(title_key), style="Title.TLabel", anchor=self.A).pack(fill="x", pady=(0, 12))
        return inner

    def fld(self, parent, key, make, hint=None, inrow=False):
        """Caption above a control. make(frame) builds and returns the control (packed by us)."""
        f = ttk.Frame(parent)
        ttk.Label(f, text=self.tr(key), style="Cap.TLabel", anchor=self.A).pack(fill="x", pady=(0, 5))
        w = make(f)
        w.pack(fill="x")
        if hint:
            ttk.Label(f, text=self.tr(hint), style="Hint.TLabel", anchor=self.A, wraplength=380,
                      justify="right" if self.tr.rtl else "left").pack(fill="x", pady=(4, 0))
        if inrow:
            f.pack(side=self.side, fill="x", expand=True, padx=4, anchor="n")
        else:
            f.pack(fill="x", pady=(0, 12))
        return w

    def hrow(self, parent, pady=(0, 12)):
        r = ttk.Frame(parent)
        r.pack(fill="x", pady=pady)
        return r

    def combo_row(self, parent, *widgets_and_pad):
        """frame holding widgets laid out from the reading edge; a widget given as (w, True) expands"""
        r = ttk.Frame(parent)
        for item in widgets_and_pad:
            w, expand = item if isinstance(item, tuple) else (item, False)
            w.pack(in_=r, side=self.side, fill="x" if expand else "none", expand=expand, padx=(0, 8) if expand else (0, 0))
        return r

    def sw(self, parent, text, var, command=None):
        w = ttk.Checkbutton(parent, text=text, variable=var, style=self.swstyle, command=command)
        w.pack(fill="x", pady=1)
        return w

    def slider(self, parent, key, var, lo, hi, command):
        top = ttk.Frame(parent)
        top.pack(fill="x", pady=(0, 4))
        lbl = ttk.Label(top, text=self.tr(key), anchor=self.A)
        val = ttk.Label(top, style="Accent.TLabel")
        val.pack(side=self.oside)
        lbl.pack(side=self.side, fill="x", expand=True)
        ttk.Scale(parent, from_=lo, to=hi, variable=var, command=command).pack(fill="x", pady=(0, 12))
        return val

    def tbtn(self, parent, text, command, style="TButton", **kw):
        return ttk.Button(parent, text=text, command=command, style=style, **kw)

    def ibtn(self, parent, name, command, fallback):
        if self.icon_font:
            return ttk.Button(parent, text=self.glyph(name), command=command, style="Icon.TButton", width=3)
        return ttk.Button(parent, text=fallback, command=command)

    # ================================================================ UI
    def _build(self):
        t = self.tr
        self._apply_theme()
        c = self.colors
        self.configure(bg=c["bg"])

        # ---- header
        head = ttk.Frame(self, style="Bar.TFrame", padding=(20, 11))
        head.pack(fill="x")
        ttk.Label(head, text=t("app_title"), style="Head.TLabel").pack(side=self.side)
        prof = ttk.Frame(head, style="Bar.TFrame")
        prof.pack(side=self.oside)
        ttk.Label(prof, text=t("profile"), style="Bar.TLabel").pack(side=self.side)
        self.prof_combo = ttk.Combobox(prof, textvariable=self.profile_var, state="readonly", width=18,
                                       values=list(self.store.profiles))
        self.prof_combo.pack(side=self.side, padx=8)
        self.prof_combo.bind("<<ComboboxSelected>>", self._profile_selected)
        ttk.Button(prof, text=t("save"), command=self._profile_save).pack(side=self.side)
        ttk.Button(prof, text=t("save_as"), command=self._profile_save_as).pack(side=self.side, padx=6)
        ttk.Button(prof, text=t("delete"), command=self._profile_delete).pack(side=self.side)
        ttk.Button(prof, text=t("mini"), command=self.open_mini).pack(side=self.side, padx=(16, 0))
        tk.Frame(self, bg=c["line"], height=1).pack(fill="x")

        # ---- dock (start / stop, status, lag) packed first so the body takes the rest
        dock = ttk.Frame(self, style="Bar.TFrame", padding=(20, 12))
        dock.pack(side="bottom", fill="x")
        tk.Frame(self, bg=c["line"], height=1).pack(side="bottom", fill="x")
        acts = ttk.Frame(dock, style="Bar.TFrame")
        acts.pack(side=self.side)
        self.btn = ttk.Button(acts, text=t("stop") if self.worker else t("start"),
                              style="Danger.TButton" if self.worker else "Accent.TButton", command=self.toggle)
        self.btn.pack(side=self.side)
        self.mute_btn = ttk.Button(acts, text=t("unmute") if self.muted.get() else t("mute"), command=self.toggle_mute, width=9)
        self.mute_btn.pack(side=self.side, padx=10)
        ttk.Button(acts, text=t("replay"), command=self.replay, width=-9).pack(side=self.side)
        self.mic_lbl = ttk.Label(acts, text="", style="Bar.Muted.TLabel")
        self.mic_lbl.pack(side=self.side, padx=12)
        info = ttk.Frame(dock, style="Bar.TFrame")
        info.pack(side=self.oside)
        self.status = ttk.Label(info, text="● " + t("idle"), style="Status.TLabel")
        self.status.pack(side=self.side)
        self.lag_lbl = ttk.Label(info, text="", style="Bar.Muted.TLabel")
        self.lag_lbl.pack(side=self.side, padx=14)

        # ---- body: rail | settings | transcript
        body = tk.Frame(self, bg=c["bg"])
        body.pack(fill="both", expand=True)
        rail = tk.Frame(body, bg=c["rail"], width=92)
        rail.pack(side=self.side, fill="y")
        rail.pack_propagate(False)
        tk.Frame(body, bg=c["line"], width=1).pack(side=self.side, fill="y")
        settings = tk.Frame(body, bg=c["bg"], width=488)
        settings.pack(side=self.side, fill="y")
        settings.pack_propagate(False)
        tk.Frame(body, bg=c["line"], width=1).pack(side=self.side, fill="y")
        right = tk.Frame(body, bg=c["text_bg"])
        right.pack(side=self.side, fill="both", expand=True)

        mark = tk.Label(rail, text=self.glyph("dub") or "D", font=(self.icon_font or self.fa, 16), bg=c["acc"], fg=c["acct"],
                        width=3, pady=6)
        mark.pack(pady=(12, 8))
        self.rail_items = {}
        self.pages = {}
        tabs = [("tab_dub", "dub", self._build_dub), ("tab_mic", "mic", self._build_mic),
                ("tab_subs", "subs", self._build_subs), ("tab_gloss", "gloss", self._build_gloss),
                ("tab_file", "file", self._build_file), ("tab_hist", "history", self._build_hist),
                ("tab_opts", "gear", self._build_opts)]
        for key, icon, fn in tabs:
            self._rail_item(rail, key, icon)
            page = VScroll(settings, c["bg"], self.oside)
            tk.Frame(page.body, bg=c["bg"], height=16).pack()
            fn(page.body)
            self.pages[key] = page
        self._show_tab(getattr(self, "cur_tab", "tab_dub"))

        # ---- transcript
        th = tk.Frame(right, bg=c["text_bg"])
        th.pack(fill="x", padx=16, pady=(12, 6))
        tk.Label(th, text=t("live"), bg=c["text_bg"], fg=c["fg"], font=(self.fa, 11, "bold")).pack(side=self.side)
        tools = tk.Frame(th, bg=c["text_bg"])
        tools.pack(side=self.oside)
        self.ibtn(tools, "trash", self.clear_log, t("clear")).pack(side=self.side)
        self.ibtn(tools, "copy", self.copy_text, t("copy")).pack(side=self.side, padx=6)
        self.ibtn(tools, "summary", self.summarize_current, t("summary")).pack(side=self.side)
        tk.Frame(right, bg=c["line"], height=1).pack(fill="x")
        frame = tk.Frame(right, bg=c["text_bg"])
        frame.pack(fill="both", expand=True, padx=(4, 4), pady=(0, 8))
        self.log = tk.Text(frame, wrap="word", state="disabled", font=("Segoe UI", 10), relief="flat", borderwidth=0,
                           padx=14, pady=8, bg=c["text_bg"], fg=c["fg"], insertbackground=c["fg"],
                           selectbackground=c["sel"], highlightthickness=0)
        sb = ttk.Scrollbar(frame, command=self.log.yview)
        def log_scroll(a, b, sb=sb):
            sb.set(a, b)
            if float(a) <= 0 and float(b) >= 1:
                sb.pack_forget()
            elif not sb.winfo_ismapped():
                sb.pack(side="right", fill="y", before=self.log)
        self.log.configure(yscrollcommand=log_scroll)
        self.log.pack(side="left", fill="both", expand=True)
        self._text_tags(self.log)
        self.log.bind("<Configure>", self._on_resize)
        self.set_running(bool(self.worker))
        self.render_all()
        self._mic_state()

    def _text_tags(self, w):
        """Tags for transcript text in any Text widget (log, mic box, history / summary windows)."""
        c = self.colors
        for role, extra in (("src", dict(spacing1=10)), ("dst", dict(spacing1=2, spacing3=8)),
                            ("h", dict(spacing1=12, spacing3=4))):
            col = c["dst" if role == "h" else role]
            w.tag_configure(role, foreground=col, font=self.fonts[role], **extra)
            for i in (0, 1):  # two near-identical tags, alternated per word, force one Tk chunk per word
                shade = col[:-1] + "%x" % (int(col[-1], 16) + i)
                w.tag_configure(f"{role}R{i}", foreground=shade, font=self.fonts[role], justify="right",
                                wrap="none", **extra)
        w.tag_configure("sys", foreground=c["sys"], font=("Consolas", 9))
        w.tag_configure("info", foreground=c["sys"], font=(self.fa, 10))
        w.tag_configure("err", foreground=c["err"], font=("Consolas", 9, "bold"))

    def _rail_item(self, rail, key, icon):
        c = self.colors
        f = tk.Frame(rail, bg=c["rail"], cursor="hand2", width=76, height=58)
        f.pack(pady=2)
        f.pack_propagate(False)
        g = tk.Label(f, text=self.glyph(icon) or "•", font=(self.icon_font or self.fa, 16), bg=c["rail"], fg=c["muted"])
        g.pack(pady=(7, 1))
        tl = tk.Label(f, text=self.tr(key), font=(self.fa, 9), bg=c["rail"], fg=c["muted"])
        tl.pack()
        for w in (f, g, tl):
            w.bind("<Button-1>", lambda e, k=key: self._show_tab(k))
            w.bind("<Enter>", lambda e, k=key: self._rail_paint(k, hover=True))
            w.bind("<Leave>", lambda e, k=key: self._rail_paint(k))
        self.rail_items[key] = (f, g, tl)

    def _rail_paint(self, key, hover=False):
        c = self.colors
        on = key == getattr(self, "cur_tab", None)
        bg = c["accbg"] if on else (c["surf2"] if hover else c["rail"])
        fg = c["acc"] if on else (c["fg"] if hover else c["muted"])
        for w in self.rail_items[key]:
            w.configure(bg=bg)
        self.rail_items[key][1].configure(fg=fg)
        self.rail_items[key][2].configure(fg=fg)

    def _show_tab(self, key):
        self.cur_tab = key
        for k, page in self.pages.items():
            page.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        for k in self.rail_items:
            self._rail_paint(k)

    def _switch_image(self, on):
        from PIL import Image, ImageDraw, ImageTk
        c, k, w, h = self.colors, 4, 38, 22
        im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=h * k // 2, fill=c["acc"] if on else c["swoff"])
        cx, r = ((w - 11) if on else 11) * k, (h - 7) * k // 2
        d.ellipse((cx - r, h * k // 2 - r, cx + r, h * k // 2 + r), fill="#ffffff" if on else c["swknob"])
        return ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))

    def _apply_theme(self):
        dark = self.theme_var.get() == "dark"
        self.colors = c = THEMES["dark" if dark else "light"]
        st = ttk.Style(self)
        st.theme_use("clam")
        fam = "Vazirmatn" if self.fa == "Vazirmatn" else "Segoe UI"
        base = (fam, 10)
        st.configure(".", background=c["surf"], foreground=c["fg"], fieldbackground=c["field"], bordercolor=c["line"],
                     lightcolor=c["surf"], darkcolor=c["surf"], troughcolor=c["line"], selectbackground=c["sel"],
                     selectforeground=c["fg"], insertcolor=c["fg"], focuscolor=c["surf"], font=base)
        st.map(".", foreground=[("disabled", c["muted"])])
        # buttons
        st.configure("TButton", background=c["surf2"], foreground=c["fg"], bordercolor=c["line"], lightcolor=c["surf2"],
                     darkcolor=c["surf2"], focuscolor=c["surf2"], padding=(12, 4), relief="flat")
        st.map("TButton", background=[("disabled", c["surf"]), ("active", c["hover"])],
               lightcolor=[("active", c["hover"])], darkcolor=[("active", c["hover"])])
        for name, bg, fg, hov in (("Accent", c["acc"], c["acct"], c["acc_h"]), ("Danger", c["dng"], c["dngt"], c["dng_h"])):
            st.configure(f"{name}.TButton", background=bg, foreground=fg, bordercolor=bg, lightcolor=bg, darkcolor=bg,
                         focuscolor=bg, padding=(28, 9), font=(fam, 11, "bold"))
            st.map(f"{name}.TButton", background=[("disabled", c["line"]), ("active", hov)],
                   foreground=[("disabled", c["muted"])], lightcolor=[("active", hov)], darkcolor=[("active", hov)],
                   bordercolor=[("disabled", c["line"]), ("active", hov)])
        st.configure("Icon.TButton", font=(self.icon_font or fam, 11), padding=(4, 5))
        # entries
        for w in ("TEntry", "TSpinbox", "TCombobox"):
            st.configure(w, fieldbackground=c["field"], foreground=c["fg"], bordercolor=c["line"],
                         lightcolor=c["field"], darkcolor=c["field"], padding=(8, 5), arrowcolor=c["muted"], insertcolor=c["fg"])
            st.map(w, bordercolor=[("focus", c["acc"])], lightcolor=[("focus", c["acc"])],
                   darkcolor=[("focus", c["acc"])], fieldbackground=[("disabled", c["surf2"]), ("readonly", c["field"])],
                   foreground=[("disabled", c["muted"])], selectbackground=[("readonly", c["field"])],
                   selectforeground=[("readonly", c["fg"])])
        st.configure("TCombobox", background=c["field"], arrowsize=14)
        st.configure("TSpinbox", background=c["field"], arrowsize=12)
        st.map("TCombobox", background=[("active", c["field"])])
        # labels / frames
        st.configure("Bar.TFrame", background=c["rail"])
        st.configure("Bar.TLabel", background=c["rail"], foreground=c["muted"])
        st.configure("Bar.Muted.TLabel", background=c["rail"], foreground=c["muted"])
        st.configure("Head.TLabel", background=c["rail"], foreground=c["fg"], font=(fam, 13, "bold"))
        st.configure("Status.TLabel", background=c["rail"], foreground=c["muted"], font=(fam, 10, "bold"))
        st.configure("Title.TLabel", font=(fam, 11, "bold"), foreground=c["fg"])
        st.configure("Cap.TLabel", font=(fam, 9, "bold"), foreground=c["muted"])
        st.configure("Hint.TLabel", font=(fam, 9), foreground=c["muted"])
        st.configure("Accent.TLabel", font=(fam, 10, "bold"), foreground=c["acc"])
        st.configure("TSeparator", background=c["line"])
        # sliders, bars, scrollbar, tree
        st.configure("Horizontal.TScale", background=c["acc"], troughcolor=c["line"], bordercolor=c["surf"],
                     lightcolor=c["acc"], darkcolor=c["acc"], sliderlength=16)
        st.configure("Horizontal.TProgressbar", background=c["acc"], troughcolor=c["line"], bordercolor=c["line"],
                     lightcolor=c["acc"], darkcolor=c["acc"])
        st.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.configure("Vertical.TScrollbar", background=c["line"], troughcolor=c["bg"], bordercolor=c["bg"],
                     lightcolor=c["line"], darkcolor=c["line"], width=10, gripcount=0)
        st.map("Vertical.TScrollbar", background=[("active", c["muted"])])
        st.configure("Treeview", background=c["field"], fieldbackground=c["field"], foreground=c["fg"],
                     bordercolor=c["line"], rowheight=28, lightcolor=c["field"], darkcolor=c["field"])
        st.map("Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["fg"])])
        st.configure("Treeview.Heading", background=c["surf2"], foreground=c["muted"], relief="flat",
                     font=(fam, 9, "bold"), padding=(8, 6))
        # switch checkbuttons (drawn with Pillow); fall back to plain checkbuttons without it
        self.swstyle = "TCheckbutton"
        st.configure("TCheckbutton", indicatorbackground=c["field"], indicatorforeground=c["acc"])
        st.map("TCheckbutton", background=[("active", c["surf"])])
        try:
            self._sw_n = getattr(self, "_sw_n", 0) + 1
            self._sw_imgs = (self._switch_image(False), self._switch_image(True))
            el = f"Sw{self._sw_n}.indicator"
            st.element_create(el, "image", self._sw_imgs[0], ("selected", self._sw_imgs[1]), sticky="")
            ind, lab = ("left", "right") if self.tr.rtl else ("right", "left")
            st.layout("Switch.TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
                (el, {"side": ind, "sticky": ""}),
                ("Checkbutton.label", {"side": lab, "expand": 1, "sticky": "nswe"})]})])
            st.configure("Switch.TCheckbutton", padding=(0, 5), anchor=self.A)
            st.map("Switch.TCheckbutton", background=[("active", c["surf"])])
            self.swstyle = "Switch.TCheckbutton"
        except Exception:
            pass
        st.configure("TNotebook", tabposition="ne" if self.tr.rtl else "nw")
        self.option_add("*TCombobox*Listbox.background", c["field"])
        self.option_add("*TCombobox*Listbox.foreground", c["fg"])
        self.option_add("*TCombobox*Listbox.selectBackground", c["sel"])
        self.option_add("*TCombobox*Listbox.selectForeground", c["fg"])
        self.configure(bg=c["bg"])

    # ---------------------------------------------------------------- pages
    # ---- API keys: one entry per key; self.key stays the comma-joined string everything else uses
    def _key_rebuild(self, keys, focus=False):
        for w in self.key_box.winfo_children():
            w.destroy()
        self._key_vars, self._key_entries, self._key_stat = [], [], []
        for i, k in enumerate(keys or [""]):
            v = tk.StringVar(value=k)
            row = ttk.Frame(self.key_box)
            row.pack(fill="x", pady=(0, 4))
            ttk.Label(row, text=str(i + 1), width=2, anchor="center").pack(side=self.side)
            e = ttk.Entry(row, textvariable=v, show="•")
            e.pack(side=self.side, fill="x", expand=True, padx=(0, 6))
            b = ttk.Button(row, text="✕", width=3, command=lambda i=i: self._key_remove(i))
            b.pack(side=self.side)
            st = ttk.Label(row, text="", style="Hint.TLabel", width=16, anchor="center")
            st.pack(side=self.side, padx=(6, 0))
            self._key_stat.append(st)
            v.trace_add("write", self._key_changed)
            self._key_vars.append(v)
            self._key_entries.append((e, b))
        if focus:
            self._key_entries[-1][0].focus_set()
        self._key_sync()

    def _key_sync(self):
        self.key.set(",".join(v.get().strip() for v in self._key_vars if v.get().strip()))

    def _key_changed(self, *_):
        # several keys pasted into one box (commas / spaces / new lines): give each its own row
        if any(len(keypool.parse(v.get())) > 1 for v in self._key_vars):
            self.after_idle(lambda: self._key_rebuild(keypool.parse(" ".join(v.get() for v in self._key_vars))))
        self._key_sync()

    def _key_remove(self, i):
        keys = [v.get().strip() for v in self._key_vars]
        del keys[i]
        self._key_rebuild([k for k in keys if k])

    KEY_COLORS = {"active": "#2e9e5b", "ready": "#2e9e5b", "burst": "#e67e22", "daily": "#e67e22", "bad": "#d64541"}

    def _key_status_refresh(self):
        """The state of every key next to its box: in use / ready / resting until hh:mm / rejected."""
        for v, lbl in zip(getattr(self, "_key_vars", []), getattr(self, "_key_stat", [])):
            k = v.get().strip()
            if not k or k not in keypool._keys:  # not used or tested yet
                text, color = "", None
            else:
                state, until = keypool.status(k)
                text = self.tr("key_" + state, time.strftime("%H:%M", time.localtime(until)) if until else "")
                color = self.KEY_COLORS.get(state)
            try:
                lbl.config(text=text.strip(RLE + PDF), foreground=color or "")
            except tk.TclError:
                pass

    def _build_dub(self, f):
        t = self.tr
        # input & output
        c1 = self.card(f, "card_io")

        def key_ctl(p):
            r = ttk.Frame(p)
            self.key_box = ttk.Frame(r)  # one row (entry + remove button) per API key
            self.key_box.pack(fill="x")
            self._key_rebuild(keypool.parse(self.key.get()))
            bar = ttk.Frame(r)
            bar.pack(fill="x", pady=(4, 0))
            self.key_add_btn = self.tbtn(bar, t("add_key"), lambda: self._key_rebuild(
                [v.get().strip() for v in self._key_vars if v.get().strip()] + [""], focus=True))
            self.key_add_btn.pack(side=self.side, padx=(0, 8))
            self.tbtn(bar, t("test"), self.test_key).pack(side=self.side, padx=(0, 8))
            self.tbtn(bar, t("get_key"), lambda: __import__("webbrowser").open(KEYS_URL)).pack(side=self.side, padx=(0, 8))
            return r
        self.fld(c1, "api_key", key_ctl)
        self.hint(c1, "keys_hint", pady=(0, 6))
        self.sw(c1, t("remember"), self.remember).pack_configure(pady=(0, 10))

        def src_ctl(p):
            r = ttk.Frame(p)
            self.app_combo = ttk.Combobox(r, textvariable=self.app_var)
            self.app_combo.pack(side=self.side, fill="x", expand=True)
            self.ibtn(r, "refresh", self.refresh_lists, t("refresh")).pack(side=self.side, padx=(0, 8))
            return r
        self.fld(c1, "source", src_ctl, hint="source_hint")

        def out_ctl(p):
            self.out_combo = ttk.Combobox(p, textvariable=self.out_var, state="readonly")
            return self.out_combo
        self.fld(c1, "play_on", out_ctl)
        self.fld(c1, "triggers", lambda p: ttk.Entry(p, textvariable=self.triggers_var), hint="triggers_hint")

        # language & voice
        c2 = self.card(f, "card_voice")
        row = self.hrow(c2, pady=(0, 12))
        self.fld(row, "lang", lambda p: ttk.Combobox(p, textvariable=self.lang_var, values=list(LANGS), state="readonly", width=12),
                 inrow=True)
        self.fld(row, "style", lambda p: ttk.Combobox(p, textvariable=self.style_var, values=list(STYLES), state="readonly", width=14),
                 inrow=True)

        def voice_ctl(p):
            r = ttk.Frame(p)
            self.voice_labels = [t("voice_default")] + dubber.VOICES
            self.voice_combo = ttk.Combobox(r, values=self.voice_labels, state="readonly", width=14)
            self.voice_combo.pack(side=self.side, fill="x", expand=True)
            self.voice_combo.set(self.voice_var.get() or self.voice_labels[0])
            self.voice_combo.bind("<<ComboboxSelected>>", lambda e: self.voice_var.set(self._voice_name() or ""))
            self.preview_btn = self.tbtn(r, t("preview"), self.preview_voice)
            self.preview_btn.pack(side=self.side, padx=(0, 8))
            return r
        self.fld(c2, "voice", voice_ctl)
        self.fld(c2, "extra", lambda p: ttk.Entry(p, textvariable=self.custom_var))
        self.sw(c2, t("keep_en"), self.keep_en).pack_configure(pady=(0, 10))

        # audio balance
        c3 = self.card(f, "card_mix")
        self.duck_lbl = self.slider(c3, "duck", self.duck_var, 5, 100, self._duck_changed)
        self._duck_changed()
        self.vol_lbl = self.slider(c3, "dub_vol", self.vol_var, 0, 200, self._vol_changed)
        self._vol_changed()
        self.sw(c3, t("skip_silence"), self.skip_silence)
        self.sw(c3, t("vad"), self.vad_var)
        if not vad.available():
            self.hint(c3, "vad_na", pady=(0, 4))
        self.sw(c3, t("catchup"), self.catchup)
        self.sw(c3, t("subs_only"), self.subs_only).pack_configure(pady=(1, 10))

    def _build_subs(self, f):
        t = self.tr
        c1 = self.card(f, "card_overlay")
        self.sw(c1, t("overlay_on"), self.ov_on, self._overlay_toggle)
        self.sw(c1, t("overlay_lock"), self.ov_lock, lambda: self.overlay.set_locked(self.ov_lock.get()))
        ttk.Frame(c1, height=10).pack()
        row = self.hrow(c1, pady=0)

        def size_ctl(p):
            return ttk.Spinbox(p, from_=12, to=72, textvariable=self.ov_size, width=6, command=self._overlay_cfg)
        self.fld(row, "overlay_size", size_ctl, inrow=True)
        self.fld(row, "overlay_hide", lambda p: ttk.Spinbox(p, from_=0, to=60, textvariable=self.ov_hide, width=6,
                                                           command=self._overlay_cfg), inrow=True)
        brow = self.hrow(c1, pady=(0, 10))
        self.tbtn(brow, t("overlay_color"), self._overlay_color).pack(side=self.side)
        self.tbtn(brow, t("overlay_reset"), self._overlay_reset).pack(side=self.side, padx=8)
        self.sw(c1, t("overlay_box"), self.ov_box, self._overlay_cfg)
        self.sw(c1, t("overlay_src"), self.ov_src, self._overlay_cfg)
        ttk.Label(c1, text=t("overlay_hint"), style="Hint.TLabel", anchor=self.A, wraplength=380,
                  justify="right" if t.rtl else "left").pack(fill="x", pady=(6, 10))

        c2 = self.card(f, "card_save")
        self.sw(c2, t("save_subs"), self.save_subs)
        ttk.Frame(c2, height=8).pack()

        def dir_ctl(p):
            r = ttk.Frame(p)
            ttk.Entry(r, textvariable=self.subs_dir).pack(side=self.side, fill="x", expand=True)
            self.tbtn(r, t("browse"), lambda: self._pick_dir(self.subs_dir)).pack(side=self.side, padx=(8, 0))
            self.tbtn(r, t("open"), lambda: open_folder(self.subs_dir.get())).pack(side=self.side, padx=(8, 0))
            return r
        self.fld(c2, "subs_dir", dir_ctl)
        self.sw(c2, t("subs_bi"), self.subs_bi).pack_configure(pady=(0, 10))

    def _build_mic(self, f):
        t = self.tr
        c1 = self.card(f, "card_mic")
        self.hint(c1, "mic_hint", pady=(0, 12))
        self.mic_combo = self.fld(c1, "mic_dev", lambda p: ttk.Combobox(p, textvariable=self.mic_dev, state="readonly"))
        self.mic_out_combo = self.fld(c1, "mic_out", lambda p: ttk.Combobox(p, textvariable=self.mic_out, state="readonly"),
                                      hint="mic_out_hint")
        row = self.hrow(c1, pady=(0, 12))
        self.fld(row, "mic_lang", lambda p: ttk.Combobox(p, textvariable=self.mic_lang, values=list(LANGS),
                                                         state="readonly", width=12), inrow=True)

        def mvoice(p):
            labels = [t("voice_default")] + dubber.VOICES
            cb = ttk.Combobox(p, values=labels, state="readonly", width=14)
            cb.set(self.mic_voice.get() or labels[0])
            cb.bind("<<ComboboxSelected>>", lambda e: self.mic_voice.set(cb.get() if cb.get() in dubber.VOICES else ""))
            return cb
        self.fld(row, "voice", mvoice, inrow=True)
        self.sw(c1, t("mic_with"), self.mic_with, self._prefs_changed)
        arow = self.hrow(c1, pady=(10, 12))
        self.mic_btn = ttk.Button(arow, command=self.toggle_mic)
        self.mic_btn.pack(side=self.side)
        self.ibtn(arow, "refresh", self._mic_fill_devices, t("refresh")).pack(side=self.side, padx=8)

        c2 = self.card(f, "card_mic_log")
        self.mic_log = tk.Text(c2, height=11, wrap="word", state="disabled", relief="flat", borderwidth=0, padx=8,
                               pady=6, bg=self.colors["field"], fg=self.colors["fg"], highlightthickness=0,
                               font=(self.fa, 10))
        self.mic_log.pack(fill="x", pady=(0, 12))
        self._text_tags(self.mic_log)
        self._mic_fill_devices()
        self._mic_render()
        self._mic_state()

    def _build_gloss(self, f):
        t = self.tr
        c1 = self.card(f, "card_gloss")
        self.sw(c1, t("gloss_on"), self.gloss_on)
        ttk.Frame(c1, height=8).pack()

        def scope_ctl(p):
            self.g_scope = ttk.Combobox(p, state="readonly",
                                        values=[t("gloss_global"), t("gloss_profile", self.store.active)])
            self.g_scope.current(1 if self._g_profile else 0)
            self.g_scope.bind("<<ComboboxSelected>>", self._gloss_scope_changed)
            return self.g_scope
        self.fld(c1, "gloss_scope", scope_ctl)
        cols = ("as", "term") if t.rtl else ("term", "as")
        self.gtree = ttk.Treeview(c1, columns=cols, show="headings", height=8)
        for cname in cols:
            self.gtree.heading(cname, text=t("gloss_term" if cname == "term" else "gloss_as"))
            self.gtree.column(cname, width=170, anchor="e" if t.rtl else "w")
        self.gtree.pack(fill="x", pady=(0, 12))
        self.gtree.bind("<<TreeviewSelect>>", self._gloss_pick)
        self.fld(c1, "gloss_term", lambda p: ttk.Entry(p, textvariable=self.g_term))
        self.fld(c1, "gloss_as", lambda p: ttk.Entry(p, textvariable=self.g_as))
        brow = self.hrow(c1, pady=(0, 10))
        self.tbtn(brow, t("add"), self._gloss_add, "Accent.TButton", padding=(18, 7)).pack(side=self.side)
        self.tbtn(brow, t("delete"), self._gloss_del).pack(side=self.side, padx=8)
        brow2 = self.hrow(c1, pady=(0, 10))
        self.tbtn(brow2, t("import_csv"), self._gloss_import).pack(side=self.side)
        self.tbtn(brow2, t("export_csv"), self._gloss_export).pack(side=self.side, padx=8)
        self.hint(c1, "gloss_hint2")
        self._gloss_fill()

    def _build_file(self, f):
        t = self.tr

        def path_ctl(var, cmd):
            def make(p):
                r = ttk.Frame(p)
                ttk.Entry(r, textvariable=var).pack(side=self.side, fill="x", expand=True)
                self.tbtn(r, t("browse"), cmd).pack(side=self.side, padx=(8, 0))
                return r
            return make

        # ---- queue
        c1 = self.card(f, "card_queue")

        def add_ctl(p):
            r = ttk.Frame(p)
            e = ttk.Entry(r, textvariable=self.f_add)
            e.pack(side=self.side, fill="x", expand=True)
            e.bind("<Return>", lambda _e: self._queue_add_entry())
            self.tbtn(r, t("add_item"), self._queue_add_entry).pack(side=self.side, padx=(8, 0))
            return r
        self.fld(c1, "file", add_ctl, hint="add_hint")
        brow = self.hrow(c1, pady=(0, 8))
        self.tbtn(brow, t("add_files"), self._queue_add_files).pack(side=self.side)
        self.tbtn(brow, t("add_folder"), self._queue_add_folder).pack(side=self.side, padx=8)
        cols = ("status", "name") if t.rtl else ("name", "status")
        self.qtree = ttk.Treeview(c1, columns=cols, show="headings", height=5, selectmode="extended")
        self.qtree.heading("name", text=t("q_name"))
        self.qtree.heading("status", text=t("q_status"))
        self.qtree.column("name", width=250, anchor="e" if t.rtl else "w")
        self.qtree.column("status", width=120, anchor="center")
        self.qtree.pack(fill="x", pady=(0, 8))
        rrow = self.hrow(c1, pady=(0, 12))
        self.tbtn(rrow, t("remove"), self._queue_remove).pack(side=self.side)
        self.tbtn(rrow, t("clear"), self._queue_clear).pack(side=self.side, padx=8)
        self._queue_fill()

        # ---- output options
        c2 = self.card(f, "card_file_opts")
        self.fld(c2, "out_dir", path_ctl(self.f_out, lambda: self._pick_dir(self.f_out)), hint="same_dir")
        row = self.hrow(c2, pady=0)
        self.fld(row, "speed", lambda p: ttk.Combobox(p, textvariable=self.f_speed, values=SPEEDS, state="readonly",
                                                      width=7), inrow=True)
        self.fld(row, "orig_mix", lambda p: ttk.Spinbox(p, from_=0, to=100, increment=5, textvariable=self.f_orig,
                                                        width=6), inrow=True)
        row2 = self.hrow(c2, pady=0)
        self.fld(row2, "parallel", lambda p: ttk.Spinbox(p, from_=1, to=8, textvariable=self.f_parallel, width=6),
                 inrow=True)
        self.fld(row2, "fmt", lambda p: ttk.Combobox(p, textvariable=self.f_format, values=["mkv", "mp4"],
                                                     state="readonly", width=7), inrow=True)
        self.sw(c2, t("sync"), self.f_sync)
        self.sw(c2, t("hardsub"), self.f_hardsub)
        ttk.Frame(c2, height=10).pack()
        row3 = self.hrow(c2, pady=0)

        def browser_ctl(p):
            none = t("none_opt")
            cb = ttk.Combobox(p, values=[none] + ytdl.BROWSERS[1:], state="readonly", width=10)
            cb.set(self.f_cookies.get() or none)
            cb.bind("<<ComboboxSelected>>", lambda e: self.f_cookies.set("" if cb.get() == none else cb.get()))
            return cb
        self.fld(row3, "cookies", browser_ctl, inrow=True)
        self.fld(row3, "cookies_file", path_ctl(self.f_cookie_file, lambda: self._pick_into(
            self.f_cookie_file, [("cookies.txt", "*.txt"), ("All", "*.*")])), inrow=True)
        self.hint(c2, "cookies_hint")
        arow = self.hrow(c2, pady=(4, 8))
        self.f_btn = ttk.Button(arow, text=t("file_cancel") if self.file_job else t("q_start"),
                                command=self.toggle_file, style="Accent.TButton")
        self.f_btn.pack(side=self.side)
        ttk.Progressbar(arow, variable=self.f_prog, maximum=100).pack(side=self.side, fill="x", expand=True, padx=12)
        ttk.Label(c2, textvariable=self.f_status, anchor=self.A, wraplength=400).pack(fill="x", pady=(0, 6))
        self.hint(c2, "file_hint2")

        # ---- subtitle translation
        c3 = self.card(f, "card_srt")
        self.fld(c3, "srt_file", path_ctl(self.s_path, self._pick_srt))
        srow = self.hrow(c3, pady=(0, 8))
        self.srt_btn = ttk.Button(srow, text=t("file_cancel") if self.srt_job else t("srt_start"),
                                  command=self.toggle_srt, style="Accent.TButton")
        self.srt_btn.pack(side=self.side)
        ttk.Progressbar(srow, variable=self.s_prog, maximum=100).pack(side=self.side, fill="x", expand=True, padx=12)
        ttk.Label(c3, textvariable=self.s_status, anchor=self.A, wraplength=400).pack(fill="x", pady=(0, 6))
        self.hint(c3, "srt_hint")

    def _pick_into(self, var, types):
        p = filedialog.askopenfilename(filetypes=types)
        if p:
            var.set(p)

    def _build_hist(self, f):
        t = self.tr
        c1 = self.card(f, "card_hist")
        self.sw(c1, t("hist_on"), self.hist_on, self._prefs_changed)
        ttk.Frame(c1, height=8).pack()

        def dir_ctl(p):
            r = ttk.Frame(p)
            ttk.Entry(r, textvariable=self.hist_dir).pack(side=self.side, fill="x", expand=True)
            self.tbtn(r, t("browse"), lambda: (self._pick_dir(self.hist_dir), self.hist_reset())).pack(
                side=self.side, padx=(8, 0))
            self.tbtn(r, t("open"), lambda: open_folder(self._hist_folder())).pack(side=self.side, padx=(8, 0))
            return r
        self.fld(c1, "subs_dir", dir_ctl)

        def search_ctl(p):
            r = ttk.Frame(p)
            e = ttk.Entry(r, textvariable=self.h_query)
            e.pack(side=self.side, fill="x", expand=True)
            e.bind("<Return>", lambda _e: self.hist_search())
            self.tbtn(r, t("search"), self.hist_search).pack(side=self.side, padx=(8, 0))
            self.tbtn(r, t("h_all"), self.hist_reset).pack(side=self.side, padx=(8, 0))
            return r
        self.fld(c1, "search", search_ctl)
        self.h_info = ttk.Label(c1, text="", style="Hint.TLabel", anchor=self.A)
        self.h_info.pack(fill="x", pady=(0, 4))
        cols = ("len", "title", "date") if t.rtl else ("date", "title", "len")
        self.htree = ttk.Treeview(c1, columns=cols, show="headings", height=7)
        for cname, key, width in (("date", "h_date", 110), ("title", "h_title", 220), ("len", "h_len", 70)):
            self.htree.heading(cname, text=t(key))
            self.htree.column(cname, width=width, anchor=("e" if t.rtl else "w") if cname == "title" else "center")
        self.htree.pack(fill="x", pady=(0, 10))
        self.htree.bind("<Double-1>", lambda e: self.hist_open())
        # two rows so the buttons never run past the card's width
        brow = self.hrow(c1, pady=(0, 6))
        self.tbtn(brow, t("h_open"), self.hist_open, "Accent.TButton", padding=(18, 7)).pack(side=self.side)
        self.tbtn(brow, t("summary"), self.hist_summary).pack(side=self.side, padx=8)
        brow2 = self.hrow(c1, pady=(0, 12))
        self.tbtn(brow2, t("h_export"), self.hist_export).pack(side=self.side)
        self.tbtn(brow2, t("delete"), self.hist_delete).pack(side=self.side, padx=8)
        self.hist_reset()

    def _build_opts(self, f):
        t = self.tr
        c1 = self.card(f, "card_iface")
        row = self.hrow(c1, pady=0)

        def lang_ctl(p):
            cb = ttk.Combobox(p, textvariable=self.ui_lang, values=["فارسی", "English"], state="readonly", width=10)
            cb.bind("<<ComboboxSelected>>", self._ui_lang_changed)
            return cb
        self.fld(row, "ui_lang", lang_ctl, inrow=True)

        def theme_ctl(p):
            self.theme_combo = ttk.Combobox(p, values=[t("light"), t("dark")], state="readonly", width=8)
            self.theme_combo.current(1 if self.theme_var.get() == "dark" else 0)
            self.theme_combo.bind("<<ComboboxSelected>>", self._theme_changed)
            return self.theme_combo
        self.fld(row, "theme", theme_ctl, inrow=True)
        self.fld(row, "font_size", lambda p: ttk.Spinbox(p, from_=9, to=32, textvariable=self.font_size, width=5,
                                                        command=self._font_changed), inrow=True)
        ttk.Frame(c1, height=12).pack()
        self.sw(c1, t("tray"), self.tray_on, self._tray_toggle)
        self.sw(c1, t("close_tray"), self.close_tray).pack_configure(pady=(1, 10))

        c2 = self.card(f, "hotkeys")
        for name, key in (("toggle", "hk_toggle"), ("mute", "hk_mute"), ("overlay", "hk_overlay"),
                          ("replay", "hk_replay"), ("mini", "hk_mini"), ("mic", "hk_mic")):
            self.fld(c2, key, lambda p, n=name: ttk.Entry(p, textvariable=self.hk[n]))
        arow = self.hrow(c2, pady=(0, 6))
        self.tbtn(arow, t("hk_apply"), self._start_hotkeys).pack(side=self.side)
        ttk.Label(c2, text=t("hk_hint"), style="Hint.TLabel", anchor=self.A, wraplength=380,
                  justify="right" if t.rtl else "left").pack(fill="x", pady=(0, 10))

        c3 = self.card(f, "card_auto")
        self.sw(c3, t("auto"), self.auto_var, self._auto_toggle)
        arow = self.hrow(c3, pady=(4, 12))
        ttk.Spinbox(arow, from_=0.5, to=60, increment=0.5, textvariable=self.auto_min, width=6).pack(side=self.side)
        ttk.Label(arow, text=t("minutes"), style="Hint.TLabel").pack(side=self.side, padx=8)
        self.sw(c3, t("auto_profile"), self.auto_profile, self._auto_profile_toggle).pack_configure(pady=(0, 10))

        c4 = self.card(f, "usage")
        row = self.hrow(c4, pady=0)
        self.fld(row, "rate_in", lambda p: ttk.Entry(p, textvariable=self.rate_in, width=10), inrow=True)
        self.fld(row, "rate_out", lambda p: ttk.Entry(p, textvariable=self.rate_out, width=10), inrow=True)
        ttk.Label(c4, text=t("rate_hint"), style="Hint.TLabel", anchor=self.A, wraplength=380,
                  justify="right" if t.rtl else "left").pack(fill="x", pady=(0, 10))
        urow = self.hrow(c4, pady=(0, 10))
        self.total_lbl = ttk.Label(urow)
        self.total_lbl.pack(side=self.side)
        self.tbtn(urow, t("reset"), self._usage_reset).pack(side=self.side, padx=12)
        self._update_totals()

        c5 = self.card(f, "card_limits")
        row = self.hrow(c5, pady=0)

        def unit_ctl(p):
            cb = ttk.Combobox(p, values=[t("unit_min"), t("unit_usd")], state="readonly", width=12)
            cb.current(1 if self.cap_unit.get() == "usd" else 0)
            cb.bind("<<ComboboxSelected>>", lambda e: (self.cap_unit.set("usd" if cb.current() == 1 else "min"),
                                                         self._prefs_changed()))
            return cb
        self.fld(row, "cap_unit", unit_ctl, inrow=True)
        self.fld(row, "cap_daily", lambda p: ttk.Entry(p, textvariable=self.cap_daily, width=8), inrow=True)
        self.fld(row, "cap_session", lambda p: ttk.Entry(p, textvariable=self.cap_session, width=8), inrow=True)
        self.today_lbl = ttk.Label(c5, text="", anchor=self.A)
        self.today_lbl.pack(fill="x", pady=(0, 6))
        self.hint(c5, "cap_hint")
        self._update_today()

        c6 = self.card(f, "card_ai")

        def model_ctl(p):
            r = ttk.Frame(p)
            self.model_combo = ttk.Combobox(r, textvariable=self.text_model, values=[self.text_model.get()])
            self.model_combo.pack(side=self.side, fill="x", expand=True)
            self.tbtn(r, t("list_models"), self.load_models).pack(side=self.side, padx=(8, 0))
            return r
        self.fld(c6, "text_model", model_ctl)

        c7 = self.card(f, "card_startup")
        self.sw(c7, t("autostart"), self.autostart, self._autostart_toggle)
        self.sw(c7, t("start_min"), self.start_min, self._autostart_toggle).pack_configure(pady=(1, 10))

        c8 = self.card(f, "card_diag")
        brow = self.hrow(c8, pady=(0, 8))
        self.tbtn(brow, t("open_logs"), lambda: open_folder(self.flog.folder)).pack(side=self.side)
        self.tbtn(brow, t("make_report"), self.make_report).pack(side=self.side, padx=8)
        self.hint(c8, "diag_hint")

    def _rebuild(self):
        self.save_all()
        mini_open, self.mini = self.mini is not None, None  # destroyed below with the other children
        for w in self.winfo_children():
            if w is not self.overlay and not isinstance(w, tk.Menu):
                w.destroy()
        self._build()
        self.refresh_lists(announce=False)
        if mini_open:
            self.open_mini()
        if self.tray:  # menu labels follow the UI language
            self._stop_tray()
            self._start_tray()

    # ================================================================ small handlers
    def _set_font_sizes(self):
        size = int(self.prefs.get("font_size", 14))
        self.fonts["dst"].configure(size=size)
        self.fonts["src"].configure(size=max(8, round(size * 0.72)))
        self.fonts["h"].configure(size=size)

    def _font_changed(self):
        self.prefs["font_size"] = int(self._num(self.font_size, 14))
        self._set_font_sizes()
        self.render_all()

    def _theme_changed(self, _e=None):
        self.theme_var.set("dark" if self.theme_combo.current() == 1 else "light")
        self._rebuild()

    def _ui_lang_changed(self, _e=None):
        self.tr.lang = "fa" if self.ui_lang.get() == "فارسی" else "en"
        self.voice_var.set(self._voice_name() or "")
        self._rebuild()

    def _duck_changed(self, *_):
        v = int(round(self.duck_var.get()))
        self.duck_lbl.config(text=self.tr("off") if v >= 100 else f"{v}%")

    def _vol_changed(self, *_):
        v = int(round(self.vol_var.get()))
        self.vol_lbl.config(text=f"{v}%")
        p = dubber.STATS.get("player")
        if p is not None:
            p.gain = v / 100

    def toggle_mute(self):
        self.muted.set(not self.muted.get())
        p = dubber.STATS.get("player")
        if p is not None:
            p.muted = self.muted.get()
        self.mute_btn.config(text=self.tr("unmute") if self.muted.get() else self.tr("mute"))

    def _voice_name(self):
        try:
            v = self.voice_combo.get()
        except (AttributeError, tk.TclError):
            return self.voice_var.get() or None
        return v if v in dubber.VOICES else None

    def _target_app(self):
        app = self.app_var.get().strip()
        app = self.app_map.get(app, app)
        return None if app in ("", WHOLE) else app

    def _pick_dir(self, var):
        d = filedialog.askdirectory(initialdir=var.get() or HERE)
        if d:
            var.set(d)


    # ---------------------------------------------------------------- profiles
    def _profile_selected(self, _e=None):
        self._switch_profile(self.profile_var.get())

    def _profile_save(self):
        self.save_all()
        self.add("info", f"✓ {self.store.active}")

    def _profile_save_as(self):
        name = simpledialog.askstring("Persian Live Dubber", self.tr("new_profile").strip("‫‬"), parent=self)
        if not name or not name.strip():
            return
        name = name.strip()
        self.store.rename_profile_glossary(self.store.active, name, copy=True)
        self.store.profiles[name] = self._collect_profile()
        self.store.active = name
        self.profile_var.set(name)
        self.prof_combo["values"] = list(self.store.profiles)
        self.save_all()

    def _profile_delete(self):
        if len(self.store.profiles) <= 1:
            return
        name = self.store.active
        if not messagebox.askyesno("Persian Live Dubber", self.tr("del_profile_q", name).strip("‫‬")):
            return
        del self.store.profiles[name]
        self.store.pglossary.pop(name, None)
        self.store.active = next(iter(self.store.profiles))
        self.profile_var.set(self.store.active)
        self.prof_combo["values"] = list(self.store.profiles)
        self._load_profile(self.store.profile())
        self.voice_combo.set(self.voice_var.get() or self.voice_labels[0])
        self._gloss_scope_refresh()
        self.store.save()

    # ---------------------------------------------------------------- glossary
    def _gloss_fill(self):
        self.gtree.delete(*self.gtree.get_children())
        for i, e in enumerate(self._gloss_items()):
            vals = (e.get("as", ""), e.get("term", "")) if self.tr.rtl else (e.get("term", ""), e.get("as", ""))
            self.gtree.insert("", "end", iid=str(i), values=vals)

    def _gloss_pick(self, _e=None):
        sel = self.gtree.selection()
        if sel:
            e = self._gloss_items()[int(sel[0])]
            self.g_term.set(e.get("term", ""))
            self.g_as.set(e.get("as", ""))

    def _gloss_add(self):
        term, eq = self.g_term.get().strip(), self.g_as.get().strip()
        if not term:
            return
        items = self._gloss_items()
        for e in items:
            if e.get("term", "").lower() == term.lower():
                e.update(term=term, **{"as": eq})
                break
        else:
            items.append({"term": term, "as": eq})
        self.g_term.set("")
        self.g_as.set("")
        self.store.save()
        self._gloss_fill()

    def _gloss_del(self):
        for iid in sorted((int(i) for i in self.gtree.selection()), reverse=True):
            del self._gloss_items()[iid]
        self.store.save()
        self._gloss_fill()

    # ---------------------------------------------------------------- overlay
    def _overlay_cfg(self):
        self._collect_prefs()
        self.overlay.apply_cfg()
        self.store.save()

    def _overlay_toggle(self):
        if self.ov_on.get():
            self.overlay.show()
        else:
            self.overlay.withdraw()
        self._collect_prefs()
        self.store.save()

    def _overlay_color(self):
        c = colorchooser.askcolor(self.prefs["overlay"].get("color", "#ffffff"), parent=self)
        if c and c[1]:
            self.prefs["overlay"]["color"] = c[1]
            self.overlay.redraw()
            self.store.save()

    def _overlay_reset(self):
        self.prefs["overlay"].update(x=None, y=None, w=None)
        self.overlay.apply_cfg()
        self.store.save()

    def _overlay_changed(self, what):
        ov = self.prefs["overlay"]
        if what == "hidden":
            self.ov_on.set(False)
        elif what == "locked":
            self.ov_lock.set(ov.get("locked", False))
        elif what == "size":
            self.ov_size.set(ov.get("size", 26))
        self._collect_prefs()
        self.store.save()

    # ---------------------------------------------------------------- tray / hotkeys
    def _start_tray(self):
        if not self.tray_on.get() or self.tray:
            return
        try:
            import pystray
            from PIL import Image, ImageDraw

            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.ellipse((2, 2, 62, 62), fill=(39, 174, 96, 255))
            d.polygon([(24, 18), (24, 46), (46, 32)], fill=(255, 255, 255, 255))
            post = lambda what: (lambda icon, item: self.q.put(("tray", what)))
            t = lambda k: self.tr(k).strip("‫‬")
            menu = pystray.Menu(
                pystray.MenuItem(t("tray_show"), post("show"), default=True),
                pystray.MenuItem(f"{t('start').strip('▶ ')} / {t('stop').strip('■ ')}", post("toggle")),
                pystray.MenuItem(t("mute"), post("mute")),
                pystray.MenuItem(t("replay").strip("⟲ "), post("replay")),
                pystray.MenuItem(t("tab_subs"), post("overlay")),
                pystray.MenuItem(t("hk_mic"), post("mic")),
                pystray.MenuItem(t("mini"), post("mini")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(t("tray_exit"), post("exit")),
            )
            self.tray = pystray.Icon("PersianDubber", img, "Persian Live Dubber", menu)
            self.tray.run_detached()
        except Exception as e:
            self.tray = None
            self.add("err", f"tray: {type(e).__name__}: {e}")

    def _stop_tray(self):
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
            self.tray = None

    def _tray_toggle(self):
        if self.tray_on.get():
            self._start_tray()
        else:
            self._stop_tray()
        self._collect_prefs()
        self.store.save()

    def _start_hotkeys(self):
        from winhotkey import Hotkeys

        if self.hotkeys:
            self.hotkeys.stop()
        combos = {n: v.get().strip() for n, v in self.hk.items()}
        self.hotkeys = Hotkeys(combos, lambda n: self.q.put(("hotkey", n)),
                               on_error=lambda n, m: self.q.put(("err", f"hotkey: {m}")))
        self.hotkeys.start()
        self._collect_prefs()
        self.store.save()

    def _command(self, what):
        if what == "toggle":
            self.toggle()
        elif what == "mute":
            self.toggle_mute()
        elif what == "overlay":
            self.ov_on.set(not self.ov_on.get())
            self._overlay_toggle()
        elif what == "replay":
            self.replay()
        elif what == "mini":
            self.toggle_mini()
        elif what == "mic":
            self.toggle_mic()
        elif what == "show":
            if self.mini is not None:
                self.close_mini(show_main=False)
            self.deiconify()
            self.lift()
            self.focus_force()
        elif what == "exit":
            self.really_exit()

    # ---------------------------------------------------------------- usage
    def _rates(self):
        return self._num(self.rate_in, 0.0), self._num(self.rate_out, 0.0)

    def _update_totals(self):
        pr = self.prefs
        live_in = dubber.STATS.get("sent", 0.0) if self.worker else 0.0
        live_out = dubber.STATS.get("recv", 0.0) if self.worker else 0.0
        tin = pr.get("usage_total_in", 0.0) + live_in / 60
        tout = pr.get("usage_total_out", 0.0) + live_out / 60
        text = self.tr("usage_total", tin, tout)
        ri, ro = self._rates()
        if ri or ro:
            text += "   " + self.tr("cost", tin * ri + tout * ro)
        try:
            self.total_lbl.config(text=text)
        except tk.TclError:
            pass

    def _add_usage(self, sent, recv):
        self.prefs["usage_total_in"] = self.prefs.get("usage_total_in", 0.0) + sent / 60
        self.prefs["usage_total_out"] = self.prefs.get("usage_total_out", 0.0) + recv / 60
        self.store.add_daily(sent / 60, recv / 60)
        self.store.save()

    def _usage_reset(self):
        self.prefs["usage_total_in"] = self.prefs["usage_total_out"] = 0.0
        self.store.save()
        self._update_totals()

    # ---------------------------------------------------------------- auto start / stop
    def _auto_toggle(self):
        self.monitor.enabled = self.auto_var.get()
        self.auto_block = False
        self.play_since = None
        self._collect_prefs()
        self.store.save()

    def _on_peak(self, peak):
        if not self.auto_var.get() or self.file_job:
            return
        now = time.monotonic()
        playing = peak > 0.003
        if not playing:
            self.play_since = None
            self.auto_block = False
        if self.worker:
            if playing:
                self.last_play = now
            elif not self.stopping and now - self.last_play > self._num(self.auto_min, 2) * 60:
                self.add("info", self.tr("auto_stopped"))
                self.toggle(auto=True)
        elif playing and not self.auto_block and not self.stopping and not self._cap_blocked(quiet=True):
            self.play_since = self.play_since or now
            if now - self.play_since >= 1.5:
                self.play_since = None
                self.add("info", self.tr("auto_started"))
                self.toggle(auto=True)

    # ================================================================ state
    def _save_key(self):
        if not self.remember.get() and not os.path.exists(ENV_FILE):
            return
        try:
            lines = []
            if os.path.exists(ENV_FILE):
                with open(ENV_FILE, encoding="utf-8") as f:
                    lines = [l for l in f.read().splitlines() if not l.startswith("GEMINI_API_KEY=")]
            if self.remember.get():
                lines.append(f"GEMINI_API_KEY={self.key.get().strip()}")
            with open(ENV_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except OSError:
            pass

    def refresh_lists(self, announce=True):
        choices, apps = app_choices()
        self.app_map = {label: name for label, name in choices}
        self.app_combo["values"] = [WHOLE] + [label for label, _ in choices]
        try:
            outs = list_out_devices()
        except Exception:
            outs = []
        self.out_combo["values"] = [DEFAULT_OUT] + outs
        if self.out_var.get() not in self.out_combo["values"]:
            self.out_var.set(DEFAULT_OUT)
        self._mic_fill_devices()
        now = [n for n, s in apps.items() if s == "playing"]
        if now and announce:
            self.add("info", self.tr("playing_now") + ", ".join(sorted(now)))

    def set_status(self, key, color):
        self.status_key = (key, color)
        self.status.config(text="● " + self.tr(key), foreground=color)

    def set_running(self, running):
        state = "disabled" if running else "!disabled"
        for e, b in self._key_entries:
            e.state([state])
            b.state([state])
        self.key_add_btn.state([state])
        self.app_combo.state([state])
        self.out_combo.state(["disabled"] if running else ["!disabled", "readonly"])
        self.btn.config(text=self.tr("stop") if running else self.tr("start"),
                        style="Danger.TButton" if running else "Accent.TButton")
        key, color = getattr(self, "status_key", ("idle", "#888"))
        self.status.config(text="● " + self.tr(key), foreground=color)

    def _restore_volumes(self):
        n = dubber.restore_ducked_volumes()
        if n:
            self.q.put(("info", self.tr("restored", n)))

    # ================================================================ transcript / log
    # Each block is one utterance: original text on top, its translation below; both lines grow
    # live. Right-to-left lines are laid out by bidi_layout (word-level bidi + our own line
    # breaking) because Tk cannot do paragraph bidi.
    def _on_block_update(self, b):
        self.log.configure(state="normal")
        if not self.entries or self.entries[-1] is not b:
            self.entries.append(b)
            self.log.mark_set("blk", "end-1c")
            self.log.mark_gravity("blk", "left")
        self.log.delete("blk", "end-1c")
        self._insert_block(b)
        self.log.see("end")
        self.log.configure(state="disabled")
        if b["dst"].strip() or self.ov_src.get():
            self.overlay.set_text(b["src"], b["dst"])

    def _on_block_close(self, b):
        if self.hist:
            try:
                self.hist.write(b)
            except Exception as e:
                self.add("err", f"history: {e}")
        if self.writer:
            try:
                self.writer.write(b)
            except Exception as e:
                self.add("err", f"subtitle file: {e}")

    def _insert_text(self, text, role, w=None, width=None):
        """Insert one logical line/paragraph for `role` ('src', 'dst', 'h') into w (default: the log),
        direction chosen automatically."""
        w = w or self.log
        text = text.strip()
        if not text:
            return
        if not bidi_layout.paragraph_is_rtl(text):
            w.insert("end-1c", text + "\n", role)  # plain LTR: let Tk wrap it
            return
        cur = w.winfo_width()
        width = max(200, (cur if cur > 50 else (width or 600)) - 40)
        _, lines = bidi_layout.layout(text, self.fonts[role].measure, width, True)
        for vl in lines:
            for i, (tok, _lvl) in enumerate(vl):
                w.insert("end-1c", tok, f"{role}R{i % 2}")  # alternate tags -> one chunk per word
            w.insert("end-1c", "\n", f"{role}R0")

    def _insert_block(self, c, w=None, width=None):
        self._insert_text(c["src"], "src", w, width)
        self._insert_text(c["dst"], "dst", w, width)

    def render_all(self):
        """Rebuild the whole log (used when the window width changes and lines must be re-broken)."""
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        for e in self.entries:
            if isinstance(e, dict):
                if e is self.entries[-1]:
                    self.log.mark_set("blk", "end-1c")
                    self.log.mark_gravity("blk", "left")
                self._insert_block(e)
            else:
                self.log.insert("end-1c", e[1] + "\n", e[0])
        self.log.see("end")
        self.log.configure(state="disabled")

    def _on_resize(self, _event=None):
        w = self.log.winfo_width()
        if w == self._last_w:
            return
        self._last_w = w
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(150, self.render_all)

    def add(self, kind, text):
        if kind in ("src", "dst"):
            self.transcript.add(kind, text)
            return
        if kind == "turn":
            self.transcript.turn()
            return
        self.flog.write(kind, text)
        self.transcript.finish()  # status / error lines end the current block
        self.entries.append((kind, text))
        self.log.configure(state="normal")
        self.log.insert("end-1c", text + "\n", kind)
        self.log.see("end")
        self.log.configure(state="disabled")

    def copy_text(self):
        """Copy the transcript in logical reading order (the widget text is in visual order)."""
        out = []
        for e in self.entries:
            if isinstance(e, dict):
                out += [x.strip() for x in (e["src"], e["dst"]) if x.strip()] + [""]
        self.clipboard_clear()
        self.clipboard_append("\n".join(out).strip())

    def clear_log(self):
        self.transcript.finish()
        self.entries = []
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.overlay.clear()

    def _tick_stats(self):
        p = dubber.STATS.get("player") if self.worker else None
        bits = []
        if self.lag_val is not None and self.worker:
            bits.append(self.tr("lag", self.lag_val))
        if p is not None:
            bits.append(self.tr("queue", p.backlog()) + (f" x{p.speed:g}" if p.speed > 1 else ""))
        if self.worker:
            st = dubber.STATS
            if st.get("vad") == "vad":
                bits.append("VAD")
            if st.get("resumed"):
                bits.append(f"↻{st['resumed']}")
            keys = keypool.parse(self.key.get())
            if len(keys) > 1 and st.get("key") in keys:
                bits.append(self.tr("key_n", keys.index(st["key"]) + 1, len(keys)))
            s, r = dubber.STATS.get("sent", 0.0) / 60, dubber.STATS.get("recv", 0.0) / 60
            u = self.tr("usage_live", s, r)
            ri, ro = self._rates()
            if ri or ro:
                u += " " + self.tr("cost", s * ri + r * ro)
            bits.append(u)
        try:
            self.lag_lbl.config(text="  ·  ".join(bits))
        except tk.TclError:
            pass
        self._key_status_refresh()
        self._update_totals()
        self._update_today()
        self._cap_check()
        if self.mini is not None:
            self.mini.refresh("  ·  ".join(bits[:2]))
        self.after(500, self._tick_stats)

    def pump(self):
        try:
            while True:
                kind, text = self.q.get_nowait()
                if kind == "done":
                    self._session_done()
                elif kind == "lag":
                    self.lag_val = text
                elif kind == "peak":
                    self._on_peak(text)
                elif kind == "apps":
                    self._on_apps(text)
                elif kind in ("hotkey", "tray"):
                    self._command(text)
                elif kind == "fprog":
                    i, pos, dur = text
                    pct = 100 * pos / dur if dur else 0
                    self.f_prog.set(pct)
                    name = self.fqueue[i]["name"] if 0 <= i < len(self.fqueue) else ""
                    self.f_status.set(f"{name}: {pos / 60:.1f} / {dur / 60:.1f} min")
                    self._queue_set(i, "q_dub", int(pct))
                elif kind == "fitem":
                    self._queue_set(*text)
                elif kind == "fname":
                    i, name = text
                    if 0 <= i < len(self.fqueue):
                        self.fqueue[i]["name"] = name
                        self._queue_fill()
                elif kind == "fusage":
                    self._add_usage(*text)
                elif kind == "fdone":
                    self._file_done(text)
                elif kind == "sprog":
                    a, b = text
                    self.s_prog.set(100 * a / b if b else 0)
                elif kind == "sdone":
                    self._srt_done(text)
                elif kind == "preview_done":
                    try:
                        self.preview_btn.state(["!disabled"])
                    except tk.TclError:
                        pass
                elif kind in ("msrc", "mdst"):
                    self.mic_transcript.add(kind[1:], text)
                elif kind == "mturn":
                    self.mic_transcript.turn()
                elif kind == "msys":
                    self.add("sys", "[mic] " + text)
                elif kind == "mdone":
                    self._mic_done()
                elif kind == "summary":
                    md, path = text
                    self._show_summary(md, path)
                elif kind == "models":
                    try:
                        self.model_combo["values"] = text
                    except tk.TclError:
                        pass
                    self.add("info", self.tr("models_loaded", len(text)))
                elif kind == "report":
                    self.add("info", self.tr("report_done", text))
                    winutil.reveal(text)
                else:
                    self.add(kind, text)
                    if kind == "sys":
                        if text.startswith("[connected]"):
                            self.set_status("subtitling" if self.subs_only.get() else "dubbing", "#27ae60")
                        elif text.startswith(("[session ended]", "[reconnect]")):
                            self.set_status("reconnecting", "#e67e22")
        except queue.Empty:
            pass
        self.transcript.tick()
        self.mic_transcript.tick()
        self.after(100, self.pump)

    # ================================================================ control
    def _build_args(self):
        app = self._target_app()
        out = self.out_var.get()
        return argparse.Namespace(
            app=app, source=None,
            out_device=None if out == DEFAULT_OUT else out,
            model=MODEL,
            lang=LANGS.get(self.lang_var.get(), "fa"),
            voice=self._voice_name(),
            style=STYLES.get(self.style_var.get()),
            instruction=self.custom_var.get().strip() or None,
            keep_english=self.keep_en.get(),
            keep=None,
            glossary=self.store.glossary_pairs(self.store.active) if self.gloss_on.get() else None,
            preroll=0.3,
            max_speed=1.3 if self.catchup.get() else 1.0,
            gate=100.0 if self.skip_silence.get() else 0.0,
            hangover=1.0,  # the sender also keeps going while the dub is still speaking
            duck=int(round(self.duck_var.get())) / 100,
            dub_volume=int(round(self.vol_var.get())) / 100,
            muted=self.muted.get(),
            subs_only=self.subs_only.get(),
            show_text=True,
            vad=self.vad_var.get(),
            resume=True,
        )

    def toggle(self, auto=False):
        if self.worker:
            if self.stopping:
                return
            self.stopping = True
            if not auto:
                self.auto_block = True
            self.set_status("stopping", "#e67e22")
            self.btn.state(["disabled"])
            self.worker.stop()
            if self.mic_worker and self.mic_with.get() and not self._restart_profile:
                self.mic_worker.stop()
            self.after(300, self._wait_stop)
            return
        if self.file_job:
            messagebox.showinfo("Persian Live Dubber", self.tr("file_busy").strip("‫‬"))
            return
        key = self.key.get().strip()
        if not key:
            if not auto:
                messagebox.showwarning("API key", self.tr("need_key").strip("‫‬"))
            return
        if self._cap_blocked(quiet=auto):
            return
        os.environ["GEMINI_API_KEY"] = key
        self._save_key()
        self.save_all()
        args = self._build_args()
        self.transcript.finish()
        self.transcript.reset_clock()
        if self.save_subs.get():
            try:
                self.writer = SubtitleWriter(self.subs_dir.get() or os.path.join(HERE, "subtitles"),
                                             bilingual=self.subs_bi.get())
            except OSError as e:
                self.writer = None
                self.add("err", f"subtitle folder: {e}")
        if self.hist_on.get():
            try:
                self.hist = history.HistoryWriter(self._hist_folder(), profile=self.store.active,
                                                  app=args.app or "(system)", lang=args.lang)
            except OSError as e:
                self.hist = None
                self.add("err", f"history: {e}")
        self.cap_warned.discard("s")
        self.auto_started = auto
        self.last_play = time.monotonic()
        self.lag_val = None
        self.worker = Worker(args, self.q)
        self.set_status("starting", "#e67e22")
        self.set_running(True)
        self.worker.start()
        if self.mic_with.get() and not self.mic_worker:
            self.toggle_mic(auto=True)

    def _session_done(self):
        sent, recv = dubber.STATS.get("sent", 0.0), dubber.STATS.get("recv", 0.0)
        self._add_usage(sent, recv)
        dubber.STATS["sent"] = dubber.STATS["recv"] = 0.0
        self.worker = None
        self.stopping = False
        self.transcript.finish()
        if self.writer:
            self.writer.close()
            self.add("info", "💾 " + self.writer.base + ".srt")
            self.writer = None
        if self.hist:
            self.hist.close(sent=round(sent, 1), recv=round(recv, 1))
            self.hist_last = self.hist.path if os.path.exists(self.hist.path) else None
            self.hist = None
            if getattr(self, "cur_tab", "") == "tab_hist" and not self.h_query.get().strip():
                self.hist_reset()
        self.set_status("idle", "#888")
        self.set_running(False)
        self.btn.state(["!disabled"])
        if self._restart_profile:  # automatic profile switch: start again with the new profile
            name, self._restart_profile = self._restart_profile, None
            self._switch_profile(name)
            self.after(300, lambda: self.toggle(auto=True))

    def _wait_stop(self):
        if self.worker and self.worker.is_alive():
            self.after(300, self._wait_stop)
        else:
            self.btn.state(["!disabled"])

    def test_key(self):
        key = self.key.get().strip()
        if not key:
            messagebox.showwarning("API key", self.tr("need_key").strip("‫‬"))
            return
        self.add("info", self.tr("testing"))
        lang = LANGS.get(self.lang_var.get(), "fa")

        def run():
            ok, msg = dubber.test_connection(key, MODEL, lang)
            self.q.put(("info" if ok else "err", ("✓ " if ok else "✗ ") + msg))
        threading.Thread(target=run, daemon=True).start()

    def preview_voice(self):
        key = self.key.get().strip()
        if not key:
            messagebox.showwarning("API key", self.tr("need_key").strip("‫‬"))
            return
        self.add("info", self.tr("previewing"))
        self.preview_btn.state(["disabled"])
        voice, lang = self._voice_name(), LANGS.get(self.lang_var.get(), "fa")
        out = self.out_var.get()
        out = None if out == DEFAULT_OUT else out

        def run():
            try:
                ok, msg = dubber.preview_voice(key, voice, lang, MODEL, out)
            except Exception as e:
                ok, msg = False, f"{type(e).__name__}: {e}"
            finally:
                self.q.put(("preview_done", ""))
            self.q.put(("info" if ok else "err", ("✓ " if ok else "✗ ") + msg))
        threading.Thread(target=run, daemon=True).start()

    # ================================================================ v2: small helpers
    @property
    def J(self):
        return "right" if self.tr.rtl else "left"

    def hint(self, parent, key, *fmt, pady=(0, 10)):
        ttk.Label(parent, text=self.tr(key, *fmt), style="Hint.TLabel", anchor=self.A, wraplength=400,
                  justify=self.J).pack(fill="x", pady=pady)

    def plain(self, key, *fmt):
        """translated text without the RLE/PDF marks (for message boxes and window titles)"""
        return self.tr(key, *fmt).strip(RLE + PDF)

    @staticmethod
    def _own_dir(var, default_name):
        """A folder setting to save: "" when it is the default folder next to the app, so moving the app
        folder keeps working."""
        d = var.get().strip()
        same = os.path.normcase(os.path.abspath(d)) == os.path.normcase(os.path.join(HERE, default_name)) if d else True
        return "" if same else d

    def _prefs_changed(self, *_):
        self._collect_prefs()
        self.store.save()

    def _need_key(self, quiet=False):
        key = self.key.get().strip()
        if not key and not quiet:
            messagebox.showwarning("API key", self.plain("need_key"))
        return key

    def report_callback_exception(self, exc, val, tb):
        self.flog.exception("tk", exc, val, tb)
        try:
            self.add("err", f"{exc.__name__}: {val}")
        except Exception:
            pass

    # ================================================================ replay / mini window
    _replay = (0, 0.0)  # (how far back the last replay went, when it ends)

    def replay(self):
        """Play the last dub sentence again; pressing again during it (or right after) goes one further back."""
        p = dubber.STATS.get("player")
        now = time.monotonic()
        back = self._replay[0] + 1 if now < self._replay[1] + 2 else 1
        secs = p.replay(back) if p is not None else 0
        if not secs:
            self.add("info", self.tr("replay_none"))
            return
        self._replay = (min(back, len(p.history)), now + secs)

    def open_mini(self):
        if self.mini is not None:
            try:
                self.mini.deiconify()
                self.mini.lift()
                return
            except tk.TclError:
                self.mini = None
        self.mini = MiniPanel(self)
        self.withdraw()

    def close_mini(self, show_main=True):
        m, self.mini = self.mini, None
        if m is not None:
            try:
                m.destroy()
            except tk.TclError:
                pass
        if show_main:
            self.deiconify()
            self.lift()
        self.store.save()

    def toggle_mini(self):
        if self.mini is not None:
            self.close_mini()
        else:
            self.open_mini()

    # ================================================================ microphone translation
    def _mic_fill_devices(self):
        try:
            pa = pyaudio.PyAudio()
            try:
                mics = [d["name"] for d in dubber.input_devices(pa)]
                outs = [d["name"] for d in dubber.output_devices(pa)]
            finally:
                pa.terminate()
        except Exception:
            mics, outs = [], []
        self._mic_outs = outs
        try:
            self.mic_combo["values"] = mics
            self.mic_out_combo["values"] = outs
        except (tk.TclError, AttributeError):
            return
        if mics and self.mic_dev.get() not in mics:
            self.mic_dev.set(mics[0])
        if outs and self.mic_out.get() not in outs:
            cable = next((o for o in outs if "cable input" in o.lower()), None)
            self.mic_out.set(cable or outs[0])

    def _mic_args(self):
        keep = None
        if self.gloss_on.get():  # the other language: Persian equivalents don't apply, but kept terms (and ones
            # with a pronunciation hint) stay untranslated
            k, _, say = pronounce.split_glossary(self.store.glossary_pairs(self.store.active))
            keep = [(t, "") for t in k + [t for t, _ in say]]
        return argparse.Namespace(
            app=None, source=None, out_device=self.mic_out.get() or None, model=MODEL,
            lang=LANGS.get(self.mic_lang.get(), "en"), voice=self.mic_voice.get() or None, style=None,
            instruction=None, keep_english=True, keep=None, glossary=keep, preroll=0.3, max_speed=1.3,
            gate=100.0, hangover=1.0, duck=1.0, dub_volume=1.0, muted=False, subs_only=False, show_text=True,
            vad=True, resume=True)

    def toggle_mic(self, auto=False):
        if self.mic_worker:
            self.mic_worker.stop()
            return
        key = self._need_key(quiet=auto)
        if not key:
            return
        if not self.mic_dev.get():
            self._mic_fill_devices()
        if not self.mic_dev.get():
            self.add("err", self.tr("mic_none"))
            return
        if self._cap_blocked(quiet=auto):
            return
        os.environ["GEMINI_API_KEY"] = key
        if "cable" not in (self.mic_out.get() or "").lower():
            self.add("info", self.tr("mic_no_cable"))
        self._prefs_changed()
        self.mic_transcript.finish()
        self.mic_transcript.reset_clock()
        self.mic_worker = Worker(self._mic_args(), self.q, ctx=self.mic_ctx, mic=self.mic_dev.get(), done="mdone",
                                 tag="[mic] ")
        self.mic_worker.start()
        self._mic_state()

    def _mic_state(self):
        on = bool(self.mic_worker)
        try:
            self.mic_btn.config(text=self.tr("mic_stop") if on else self.tr("mic_start"),
                                style="Danger.TButton" if on else "Accent.TButton")
        except (tk.TclError, AttributeError):
            pass
        try:
            self.mic_lbl.config(text=("🎤 " + self.tr("mic_on")) if on else "")
        except (tk.TclError, AttributeError):
            pass

    def _mic_done(self):
        st = self.mic_ctx.stats
        self._add_usage(st.get("sent", 0.0), st.get("recv", 0.0))
        st["sent"] = st["recv"] = 0.0
        self.mic_worker = None
        self.mic_transcript.finish()
        self._mic_state()

    def _on_mic_block(self, b):
        if b["src"].strip() or b["dst"].strip():
            self.mic_entries = (self.mic_entries + [{"src": b["src"], "dst": b["dst"]}])[-60:]
            self._mic_render()

    def _mic_render(self):
        w = getattr(self, "mic_log", None)
        if w is None:
            return
        try:
            w.configure(state="normal")
            w.delete("1.0", "end")
            for e in self.mic_entries:
                self._insert_block(e, w, width=400)
            w.see("end")
            w.configure(state="disabled")
        except tk.TclError:
            pass

    # ================================================================ automatic profile switching
    def _auto_profile_toggle(self):
        self.monitor.want_apps = self.auto_profile.get()
        self._prefs_changed()

    def _triggers(self, name):
        raw = self.triggers_var.get() if name == self.store.active else self.store.profiles[name].get("triggers", "")
        return [x.strip().lower().removesuffix(".exe") for x in (raw or "").replace("،", ",").split(",") if x.strip()]

    def _on_apps(self, playing):
        if not self.auto_profile.get() or self.file_job or self.stopping or self._restart_profile:
            return
        now = time.monotonic()

        def matches(name):
            return any(tg in app for tg in self._triggers(name) for app in playing)

        if matches(self.store.active):
            self._ap["cand"] = None
            return
        cand = next((n for n in self.store.profiles if n != self.store.active and matches(n)), None)
        if cand != self._ap["cand"]:
            self._ap.update(cand=cand, since=now)
            return
        if not cand or now - self._ap["since"] < 2 or now - self._ap["last"] < 8:
            return
        self._ap.update(cand=None, last=now)
        self.add("info", self.tr("auto_profile_switched", cand))
        if self.worker:
            self._restart_profile = cand  # _session_done switches and starts again
            self.toggle(auto=True)
        else:
            self._switch_profile(cand)

    def _switch_profile(self, name):
        if name == self.store.active or name not in self.store.profiles:
            return
        self.store.profiles[self.store.active] = self._collect_profile()
        self.store.active = name
        self.profile_var.set(name)
        self._load_profile(self.store.profile())
        try:
            self.voice_combo.set(self.voice_var.get() or self.voice_labels[0])
        except (tk.TclError, AttributeError):
            pass
        self._duck_changed()
        self._vol_changed()
        self._gloss_scope_refresh()
        self.store.save()

    # ================================================================ cost limits
    def _metric(self, sent_s, recv_s):
        """seconds sent / received -> the limit's unit (minutes sent, or dollars when prices are set)"""
        if self.cap_unit.get() == "usd":
            ri, ro = self._rates()
            if ri or ro:
                return sent_s / 60 * ri + recv_s / 60 * ro
        return sent_s / 60

    def _live_usage(self):
        s = r = 0.0
        if self.worker:
            s += dubber.STATS.get("sent", 0.0)
            r += dubber.STATS.get("recv", 0.0)
        if self.mic_worker:
            s += self.mic_ctx.stats.get("sent", 0.0)
            r += self.mic_ctx.stats.get("recv", 0.0)
        job = self.file_job
        dub = job.get("dub") if job else None
        if dub is not None:
            s += dub.sent
            r += dub.recv
        return s, r

    def _cap_state(self):
        ls, lr = self._live_usage()
        ds, dr = self.store.daily()  # minutes saved today
        return (self._metric(ds * 60 + ls, dr * 60 + lr), self._num(self.cap_daily, 0.0),
                self._metric(ls, lr), self._num(self.cap_session, 0.0))

    def _cap_blocked(self, quiet=False):
        daily, limit, _, _ = self._cap_state()
        if limit > 0 and daily >= limit:
            if not quiet:
                messagebox.showwarning("Persian Live Dubber", self.plain("cap_blocked"))
            return True
        return False

    def _cap_check(self):
        if not (self.worker or self.mic_worker or self.file_job):
            self.cap_warned.discard("s")
            return
        daily, dl, sess, sl = self._cap_state()
        for key, used, lim in (("d" + self.store.today(), daily, dl), ("s", sess, sl)):
            if lim <= 0:
                continue
            name = self.tr("cap_d" if key[0] == "d" else "cap_s")
            if used >= lim:
                self._cap_stop(name)
                return
            if used >= 0.9 * lim and key not in self.cap_warned:
                self.cap_warned.add(key)
                self.add("err", self.tr("cap_warn", 100 * used / lim, name))

    def _cap_stop(self, name):
        if self.worker and not self.stopping:
            self.toggle(auto=True)
            self.auto_block = True
        if self.mic_worker:
            self.mic_worker.stop()
        if self.file_job:
            self.file_job["cancel"].set()
        if not self._cap_msg:
            self._cap_msg = True
            msg = self.tr("cap_hit", name)
            self.add("err", msg)

            def show():
                messagebox.showwarning("Persian Live Dubber", msg.strip(RLE + PDF))
                self._cap_msg = False
            self.after(10, show)

    def _update_today(self):
        try:
            ds, dr = self.store.daily()
            ls, lr = self._live_usage()
            self.today_lbl.config(text=self.tr("cap_today", ds + ls / 60, dr + lr / 60))
        except (tk.TclError, AttributeError):
            pass

    # ================================================================ glossary scopes / CSV
    def _gloss_items(self):
        return self.store.glossary_list(self.store.active if self._g_profile else None)

    def _gloss_scope_changed(self, _e=None):
        self._g_profile = self.g_scope.current() == 1
        self._gloss_fill()

    def _gloss_scope_refresh(self):
        try:
            self.g_scope["values"] = [self.tr("gloss_global"), self.tr("gloss_profile", self.store.active)]
            self.g_scope.current(1 if self._g_profile else 0)
            self._gloss_fill()
        except (tk.TclError, AttributeError):
            pass

    def _gloss_import(self):
        p = filedialog.askopenfilename(filetypes=[("CSV", "*.csv *.txt"), ("All", "*.*")])
        if not p:
            return
        try:
            with open(p, encoding="utf-8-sig", errors="replace") as f:
                items = glossary_from_csv(f.read())
        except OSError as e:
            self.add("err", str(e))
            return
        lst = self._gloss_items()
        idx = {e.get("term", "").lower(): e for e in lst}
        for it in items:
            if it["term"].lower() in idx:
                idx[it["term"].lower()]["as"] = it["as"]
            else:
                lst.append(it)
                idx[it["term"].lower()] = it
        self.store.save()
        self._gloss_fill()
        self.add("info", self.tr("gloss_imported", len(items)))

    def _gloss_export(self):
        name = "glossary.csv" if not self._g_profile else f"glossary-{self.store.active}.csv"
        p = filedialog.asksaveasfilename(defaultextension=".csv", initialfile=name, filetypes=[("CSV", "*.csv")])
        if p:
            with open(p, "w", encoding="utf-8-sig", newline="") as f:
                f.write(glossary_to_csv(self._gloss_items()))
            self.add("info", "💾 " + p)

    # ================================================================ history
    def _hist_folder(self):
        return self.hist_dir.get().strip() or os.path.join(HERE, "history")

    def _hist_tree_rows(self, rows):
        try:
            self.htree.delete(*self.htree.get_children())
        except (tk.TclError, AttributeError):
            return False
        cols = self.htree["columns"]
        for i, vals in enumerate(rows):
            self.htree.insert("", "end", iid=str(i), values=[vals[c] for c in cols])
        return True

    def hist_reset(self):
        self.h_query.set("")
        self.h_rows, rows = [], []
        for s in history.sessions(self._hist_folder()):
            self.h_rows.append((s["path"], None))
            mins = self.tr("h_min", (s["duration"] or 0) / 60)
            rows.append({"date": s["started"][:16], "title": s["title"] or "…", "len": mins})
        if self._hist_tree_rows(rows):
            self.h_info.config(text="")

    def hist_search(self):
        q = self.h_query.get().strip()
        if not q:
            self.hist_reset()
            return
        hits = history.search(self._hist_folder(), q)
        self.h_rows, rows = [], []
        for path, bi, b in hits:
            self.h_rows.append((path, bi))
            text = b.get("dst", "") if q.lower() in b.get("dst", "").lower() else b.get("src", "")
            rows.append({"date": os.path.basename(path)[:16].replace("_", " "), "title": text[:90],
                         "len": _ts(b.get("s", 0), ".")[:8]})
        if self._hist_tree_rows(rows):
            self.h_info.config(text=self.tr("h_hits", len(hits), q))

    def _hist_selected(self):
        try:
            sel = self.htree.selection()
        except (tk.TclError, AttributeError):
            sel = ()
        if not sel:
            messagebox.showinfo("Persian Live Dubber", self.plain("h_pick"))
            return None
        return self.h_rows[int(sel[0])]

    def hist_open(self):
        row = self._hist_selected()
        if row:
            meta, blocks, _ = history.load(row[0])
            self._transcript_window(meta.get("started", "").replace("T", " "), blocks, row[0], row[1])

    def hist_summary(self):
        row = self._hist_selected()
        if not row:
            return
        sp = history.summary_path(row[0])
        if os.path.isfile(sp):
            with open(sp, encoding="utf-8") as f:
                self._show_summary(f.read(), sp)
            return
        _, blocks, _ = history.load(row[0])
        self._summarize(history.as_text(blocks), sp)

    def hist_export(self, path=None):
        if path is None:
            row = self._hist_selected()
            if not row:
                return
            path = row[0]
        dest = filedialog.asksaveasfilename(initialfile=os.path.splitext(os.path.basename(path))[0] + ".srt",
                                            defaultextension=".srt",
                                            filetypes=[("SRT", "*.srt"), ("Text", "*.txt"), ("Markdown", "*.md")])
        if not dest:
            return
        fmt = os.path.splitext(dest)[1].lower().lstrip(".")
        history.export(path, fmt if fmt in ("srt", "txt", "md") else "txt", dest)
        self.add("info", "💾 " + dest)

    def hist_delete(self):
        row = self._hist_selected()
        if row and messagebox.askyesno("Persian Live Dubber", self.plain("h_del_q")):
            history.delete(row[0])
            if self.h_query.get().strip():
                self.hist_search()
            else:
                self.hist_reset()

    def _toplevel(self, title, size):
        w = tk.Toplevel(self)
        w.title(title)
        w.geometry(size)
        w.configure(bg=self.colors["bg"])
        bar = ttk.Frame(w, style="Bar.TFrame", padding=(12, 8))
        bar.pack(fill="x")
        frame = tk.Frame(w, bg=self.colors["text_bg"])
        frame.pack(fill="both", expand=True)
        txt = tk.Text(frame, wrap="word", relief="flat", borderwidth=0, padx=14, pady=8, bg=self.colors["text_bg"],
                      fg=self.colors["fg"], selectbackground=self.colors["sel"], highlightthickness=0,
                      font=(self.fa, 10))
        sb = ttk.Scrollbar(frame, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        self._text_tags(txt)
        return w, bar, txt

    def _transcript_window(self, title, blocks, path=None, focus=None):
        w, bar, txt = self._toplevel(title, "780x640")
        entries = [{"src": b.get("src", ""), "dst": b.get("dst", "")} for b in blocks]
        text_all = history.as_text(blocks)
        state = {"w": 0}

        def render(_e=None):
            width = txt.winfo_width()
            if width == state["w"] or width < 50:
                return
            state["w"] = width
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            for i, e in enumerate(entries):
                if i == focus:
                    txt.mark_set("focus", "end-1c")
                    txt.mark_gravity("focus", "left")
                self._insert_block(e, txt)
            txt.configure(state="disabled")
            if focus is not None:
                txt.see("focus")

        def copy():
            self.clipboard_clear()
            self.clipboard_append(text_all)

        self.tbtn(bar, self.tr("copy"), copy).pack(side=self.side)
        self.tbtn(bar, self.tr("summary"), lambda: self._summarize(
            text_all, history.summary_path(path) if path else None)).pack(side=self.side, padx=6)
        if path:
            self.tbtn(bar, self.tr("h_export"), lambda: self.hist_export(path)).pack(side=self.side)
        txt.bind("<Configure>", lambda e: w.after(120, render))

    def summarize_current(self):
        blocks = [{"s": e.get("start", 0), "src": e["src"], "dst": e["dst"]} for e in self.entries if isinstance(e, dict)]
        if not any(b["src"].strip() or b["dst"].strip() for b in blocks):
            self.add("info", self.tr("summary_empty"))
            return
        path = self.hist.path if self.hist else self.hist_last
        self._summarize(history.as_text(blocks), history.summary_path(path) if path else None)

    def _summarize(self, text, save_to=None):
        key = self._need_key()
        if not key:
            return
        self.add("info", self.tr("summarizing"))
        model = self.text_model.get().strip() or TEXT_MODEL
        lang = LANGS.get(self.lang_var.get(), "fa")

        def run():
            import textai

            try:
                md = textai.summarize(text, key, lang, model, log=lambda m: self.q.put(("sys", m)))
            except Exception as e:
                self.q.put(("err", f"[summary] {e}"))
                return
            if save_to:
                try:
                    with open(save_to, "w", encoding="utf-8") as f:
                        f.write(md)
                except OSError:
                    pass
            self.q.put(("summary", (md, save_to)))
        threading.Thread(target=run, daemon=True).start()

    def _show_summary(self, md, path=None):
        w, bar, txt = self._toplevel(self.plain("summary"), "680x600")
        lines = []
        for line in md.splitlines():
            line = line.replace("**", "").rstrip()
            if line.startswith("#"):
                lines.append(("h", line.lstrip("#").strip()))
            elif line.lstrip().startswith(("- ", "* ")):
                lines.append(("dst", "• " + line.lstrip()[2:]))
            else:
                lines.append(("dst", line))
        state = {"w": 0}

        def render(_e=None):
            width = txt.winfo_width()
            if width == state["w"] or width < 50:
                return
            state["w"] = width
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            for role, line in lines:
                if line.strip():
                    self._insert_text(line, role, txt)
                else:
                    txt.insert("end-1c", "\n")
            txt.configure(state="disabled")

        def copy():
            self.clipboard_clear()
            self.clipboard_append(md)

        def save():
            p = filedialog.asksaveasfilename(defaultextension=".md", initialfile="summary.md",
                                             filetypes=[("Markdown", "*.md"), ("Text", "*.txt")])
            if p:
                with open(p, "w", encoding="utf-8-sig") as f:
                    f.write(md)
        self.tbtn(bar, self.tr("copy"), copy).pack(side=self.side)
        self.tbtn(bar, self.tr("save_file"), save).pack(side=self.side, padx=6)
        if path:
            self.tbtn(bar, self.tr("open"), lambda: winutil.reveal(path)).pack(side=self.side)
        txt.bind("<Configure>", lambda e: w.after(120, render))

    # ================================================================ file queue
    def _queue_add(self, src):
        src = src.strip().strip('"')
        if not src:
            return False
        if not ytdl.is_url(src) and not os.path.isfile(src):
            messagebox.showwarning("Persian Live Dubber", self.plain("file_none"))
            return False
        if any(it["src"] == src and it["status"] != "q_done" for it in self.fqueue):
            return True
        name = src if ytdl.is_url(src) else os.path.basename(src)
        self.fqueue.append({"src": src, "name": name, "status": "q_waiting", "arg": None})
        self._queue_fill()
        return True

    def _queue_add_entry(self):
        if self._queue_add(self.f_add.get()):
            self.f_add.set("")

    def _queue_add_files(self):
        for p in filedialog.askopenfilenames(filetypes=MEDIA_TYPES):
            self._queue_add(p)

    def _queue_add_folder(self):
        d = filedialog.askdirectory()
        if d:
            for n in sorted(os.listdir(d)):
                if os.path.splitext(n)[1].lower() in MEDIA_EXT:
                    self._queue_add(os.path.join(d, n))

    def _queue_remove(self):
        if self.file_job:
            return
        for iid in sorted((int(i) for i in self.qtree.selection()), reverse=True):
            del self.fqueue[iid]
        self._queue_fill()

    def _queue_clear(self):
        if not self.file_job:
            self.fqueue = []
            self._queue_fill()

    def _q_text(self, it):
        return self.tr(it["status"], it["arg"]) if it.get("arg") is not None else self.tr(it["status"])

    def _queue_fill(self):
        try:
            self.qtree.delete(*self.qtree.get_children())
        except (tk.TclError, AttributeError):
            return
        cols = self.qtree["columns"]
        for i, it in enumerate(self.fqueue):
            vals = {"name": it["name"], "status": self._q_text(it)}
            self.qtree.insert("", "end", iid=str(i), values=[vals[c] for c in cols])

    def _queue_set(self, i, status, arg=None):
        if 0 <= i < len(self.fqueue):
            self.fqueue[i].update(status=status, arg=arg)
            try:
                self.qtree.set(str(i), "status", self._q_text(self.fqueue[i]))
            except tk.TclError:
                pass

    def toggle_file(self):
        if self.file_job:
            self.file_job["cancel"].set()
            return
        if self.f_add.get().strip():
            self._queue_add_entry()
        todo = [i for i, it in enumerate(self.fqueue) if it["status"] != "q_done"]
        if not todo:
            messagebox.showwarning("Persian Live Dubber", self.plain("q_empty"))
            return
        if self.worker:
            messagebox.showinfo("Persian Live Dubber", self.plain("file_busy"))
            return
        key = self._need_key()
        if not key or self._cap_blocked():
            return
        if any(ytdl.is_url(self.fqueue[i]["src"]) for i in todo) and not ytdl.available():
            self.add("err", self.tr("ytdl_missing"))
            return
        import filedub

        os.environ["GEMINI_API_KEY"] = key
        self.save_all()
        args = self._build_args()
        opts = dict(speed=float(self.f_speed.get().rstrip("x") or 1), orig_volume=self._num(self.f_orig, 25) / 100,
                    parallel=int(self._num(self.f_parallel, 3)), fmt=self.f_format.get(),
                    hardsub=self.f_hardsub.get(), sync=self.f_sync.get())
        outdir = self.f_out.get().strip() or None
        cookies = dict(cookies_browser=self.f_cookies.get(), cookies_file=self.f_cookie_file.get().strip())
        cancel = threading.Event()
        job = {"cancel": cancel, "dub": None}
        self.file_job = job
        self.f_btn.config(text=self.tr("file_cancel"))
        self.f_prog.set(0)
        items = [(i, self.fqueue[i]["src"]) for i in todo]
        for i, _ in items:
            self._queue_set(i, "q_waiting")
        post = self.q.put

        def run():
            ok = bad = 0
            last = []
            ffmpeg = filedub.ffmpeg_exe()
            for i, src in items:
                if cancel.is_set():
                    post(("fitem", (i, "q_cancelled", None)))
                    continue
                try:
                    path = src
                    if ytdl.is_url(src):
                        post(("fitem", (i, "q_down", 0)))
                        path, _title = ytdl.download(
                            src, outdir or os.path.join(HERE, "downloads"), ffmpeg, log=lambda m: post(("sys", m)),
                            progress=lambda d, t, i=i: post(("fitem", (i, "q_down", int(100 * d / t) if t else 0))),
                            cancel=cancel, **cookies)
                        post(("fname", (i, os.path.basename(path))))
                    dub = filedub.FileDubber(path, args, key, outdir=outdir, log=lambda m: post(("sys", m)),
                                             progress=lambda pos, dur, i=i: post(("fprog", (i, pos, dur))),
                                             cancel=cancel, **opts)
                    job["dub"] = dub
                    try:
                        files = dub.run()
                    finally:
                        job["dub"] = None
                        post(("fusage", (dub.sent, dub.recv)))
                    ok += 1
                    last = files
                    post(("fitem", (i, "q_done", None)))
                    post(("info", self.tr("file_done") + "\n" + "\n".join(files)))
                except Exception as e:
                    msg = str(e) if isinstance(e, RuntimeError) else f"{type(e).__name__}: {e}"
                    if cancel.is_set():
                        post(("fitem", (i, "q_cancelled", None)))
                    else:
                        bad += 1
                        post(("fitem", (i, "q_err", msg[:70])))
                        post(("err", "[file] " + msg))
            post(("fdone", (ok, bad, last)))
        threading.Thread(target=run, daemon=True, name="file-queue").start()

    def _file_done(self, result):
        ok, bad, files = result
        self.file_job = None
        try:
            self.f_btn.config(text=self.tr("q_start"))
        except tk.TclError:
            pass
        self.f_status.set(self.tr("q_summary", ok, bad))
        if ok:
            self.f_prog.set(100)
        if files:
            open_folder(os.path.dirname(files[0]))

    # ================================================================ subtitle translation
    def _pick_srt(self):
        p = filedialog.askopenfilename(filetypes=[("Subtitles", "*.srt *.vtt"), ("All", "*.*")])
        if p:
            self.s_path.set(p)

    def toggle_srt(self):
        if self.srt_job:
            self.srt_job.set()
            return
        path = self.s_path.get().strip().strip('"')
        if not os.path.isfile(path):
            messagebox.showwarning("Persian Live Dubber", self.plain("srt_none"))
            return
        key = self._need_key()
        if not key:
            return
        lang = LANGS.get(self.lang_var.get(), "fa")
        model = self.text_model.get().strip() or TEXT_MODEL
        glossary = self.store.glossary_pairs(self.store.active) if self.gloss_on.get() else None
        style_code = STYLES.get(self.style_var.get())
        style = dubber.STYLES.get(style_code) if (lang == "fa" and style_code) else None
        extra = self.custom_var.get().strip() or None
        keep = self.keep_en.get()
        cancel = threading.Event()
        self.srt_job = cancel
        self.srt_btn.config(text=self.tr("file_cancel"))
        self.s_prog.set(0)
        self.s_status.set(self.tr("working"))
        post = self.q.put

        def run():
            import textai

            try:
                out = textai.translate_srt(path, key, lang, model, glossary, keep, style, extra,
                                           progress=lambda a, b: post(("sprog", (a, b))), cancel=cancel,
                                           log=lambda m: post(("sys", m)))
                post(("sdone", ("ok", out)))
            except Exception as e:
                post(("sdone", ("err", str(e))))
        threading.Thread(target=run, daemon=True, name="srt").start()

    def _srt_done(self, res):
        self.srt_job = None
        try:
            self.srt_btn.config(text=self.tr("srt_start"))
        except tk.TclError:
            pass
        kind, payload = res
        if kind == "ok":
            self.s_prog.set(100)
            self.s_status.set("✓ " + os.path.basename(payload))
            self.add("info", self.tr("srt_done") + " " + payload)
        else:
            self.s_status.set("✗ " + payload[:80])
            self.add("err", "[srt] " + payload)

    # ================================================================ options: models, startup, report
    def load_models(self):
        key = self._need_key()
        if not key:
            return

        def run():
            import textai

            try:
                self.q.put(("models", textai.list_models(key)))
            except Exception as e:
                self.q.put(("err", f"[models] {type(e).__name__}: {str(e)[:200]}"))
        threading.Thread(target=run, daemon=True).start()

    def _autostart_toggle(self):
        try:
            winutil.set_autostart(self.autostart.get(), minimized=self.start_min.get())
        except OSError as e:
            self.add("err", f"autostart: {e}")
            self.autostart.set(winutil.autostart_enabled())
        self._prefs_changed()

    def make_report(self):
        name = f"PersianDubber-report-{time.strftime('%Y%m%d-%H%M')}.zip"
        desk = os.path.join(os.path.expanduser("~"), "Desktop")
        dest = filedialog.asksaveasfilename(initialdir=desk if os.path.isdir(desk) else HERE, initialfile=name,
                                            defaultextension=".zip", filetypes=[("Zip", "*.zip")])
        if not dest:
            return
        self.add("info", self.tr("working"))

        def run():
            try:
                import comtypes

                comtypes.CoInitialize()
            except Exception:
                pass
            try:
                applog.make_report(dest, HERE, self.flog.folder, selfcheck(write=False))
                self.q.put(("report", dest))
            except Exception as e:
                self.q.put(("err", f"[report] {type(e).__name__}: {e}"))
        threading.Thread(target=run, daemon=True).start()


    # ---------------------------------------------------------------- closing
    def on_close(self):
        if self.tray and self.close_tray.get():
            self.save_all()
            self.withdraw()
            return
        self.really_exit()

    def really_exit(self):
        self.save_all()
        if self.file_job:
            self.file_job["cancel"].set()
        if self.srt_job:
            self.srt_job.set()
        if self.mic_worker:
            self.mic_worker.stop()
            self.mic_worker.join(timeout=2)
        if self.worker:
            self.worker.stop()
            self.worker.join(timeout=3)  # lets the ducker restore volumes
        if self.hist:
            self.transcript.finish()
            self.hist.close()
        if self.writer:
            self.transcript.finish()
            self.writer.close()
        if self.hotkeys:
            self.hotkeys.stop()
        self._stop_tray()
        self.flog.write("exit", "closed")
        self.destroy()


def selfcheck(write=True):
    """`PersianDubber.exe --selfcheck`: verify every bundled dependency works; writes selfcheck.txt.
    Returns the report text."""
    lines = []

    def step(name, fn):
        try:
            lines.append(f"OK    {name}: {fn()}")
        except Exception as e:
            lines.append(f"FAIL  {name}: {type(e).__name__}: {e}")

    def genai_cfg():
        from google.genai import types
        return str(types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            translation_config=types.TranslationConfig(target_language_code="fa")).translation_config.target_language_code)

    def devices():
        pa = pyaudio.PyAudio()
        try:
            return f"{len(dubber.loopback_devices(pa))} loopback, {len(dubber.output_devices(pa))} outputs"
        finally:
            pa.terminate()

    def soxr_():
        import numpy as np, soxr
        return str(soxr.ResampleStream(48000, 16000, 1, dtype="float32").resample_chunk(np.zeros(4800, np.float32)).shape)

    def sessions():
        return str(len(dubber.running_apps())) + " running apps"

    def proctap_():
        from proctap import ProcessAudioCapture
        return "import ok"

    def resolve():
        r = dubber.resolve_app("explorer")
        return f"explorer pid {r.pid}" if r else "explorer not found"

    def ffmpeg_():
        import filedub
        exe = filedub.ffmpeg_exe()
        r = subprocess.run([exe, "-version"], capture_output=True, text=True, creationflags=filedub.NOWIN)
        return r.stdout.splitlines()[0] if r.stdout else exe

    def tray_():
        import pystray
        from PIL import Image
        return pystray.Icon.__module__

    def sapi_():
        return f"{len(dubber.sapi_speech('test')) // 2} samples"

    def hotkey_():
        from winhotkey import parse
        return str(parse("ctrl+alt+d"))

    def vad_():
        g = vad.SpeechGate(True)
        if g.mode != "vad":
            raise RuntimeError("onnxruntime or models/silero_vad.onnx missing (level gate is used)")
        return f"silero ok ({len(g.model.probs(bytes(3200)))} frames)"

    def ytdlp_():
        import yt_dlp
        return yt_dlp.version.__version__

    def ffsubs_():
        import filedub
        r = subprocess.run([filedub.ffmpeg_exe(), "-hide_banner", "-filters"], capture_output=True, text=True,
                           creationflags=filedub.NOWIN)
        have = [f for f in ("subtitles", "atempo", "sidechaincompress") if f" {f} " in r.stdout]
        return ", ".join(have)

    for n, f in [("google-genai", genai_cfg), ("audio devices", devices), ("soxr", soxr_),
                 ("pycaw sessions", sessions), ("proc-tap", proctap_), ("psutil app lookup", resolve),
                 ("ffmpeg", ffmpeg_), ("tray (pystray)", tray_), ("windows speech", sapi_), ("hotkeys", hotkey_),
                 ("speech detection (VAD)", vad_), ("yt-dlp", ytdlp_), ("ffmpeg filters", ffsubs_)]:
        step(n, f)
    text = "\n".join(lines) + "\n"
    if write:
        with open(os.path.join(HERE, "selfcheck.txt"), "w", encoding="utf-8") as f:
            f.write(text)
    return text


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        selfcheck()
        sys.exit(0)
    inst = winutil.SingleInstance()
    if not inst.ok:  # already running: bring that window up instead of starting a second copy
        inst.signal_other()
        sys.exit(0)
    try:
        App(inst, minimized="--minimized" in sys.argv).mainloop()
    except Exception as e:  # pythonw has no console, so show startup errors in a dialog
        import traceback

        messagebox.showerror("Persian Live Dubber", traceback.format_exc())
