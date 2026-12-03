"""Session log files and the diagnostics report.

Every status / error line the GUI shows is also appended to logs/<date>.log (one file per day, the
newest LOG_DAYS kept), together with uncaught exceptions from any thread. Transcript text is NOT
logged. API keys are masked before anything is written.

make_report() zips the recent logs, settings.json (no key is stored there), the self-check output
and some system information, so a problem can be shared without sending the .env file.
"""
import datetime
import json
import os
import platform
import re
import sys
import threading
import traceback
import zipfile

LOG_DAYS = 14
_KEY = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")


def mask(text):
    return _KEY.sub("AIza***", str(text))


class FileLog:
    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.ok = True
        try:
            os.makedirs(folder, exist_ok=True)
            self._prune()
        except OSError:
            self.ok = False

    @property
    def path(self):
        return os.path.join(self.folder, datetime.date.today().isoformat() + ".log")

    def _prune(self):
        logs = sorted(f for f in os.listdir(self.folder) if f.endswith(".log"))
        for f in logs[:-LOG_DAYS]:
            try:
                os.remove(os.path.join(self.folder, f))
            except OSError:
                pass

    def write(self, kind, text):
        if not self.ok:
            return
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        lines = mask(text).rstrip("\n").splitlines() or [""]
        try:
            with self.lock, open(self.path, "a", encoding="utf-8") as f:
                for i, line in enumerate(lines):
                    f.write(f"{stamp} {kind:<5} {line}\n" if i == 0 else f"{'':14}{line}\n")
        except OSError:
            pass

    def exception(self, where, exc_type, exc, tb):
        self.write("CRASH", f"{where}: " + "".join(traceback.format_exception(exc_type, exc, tb)))

    def install_hooks(self, on_error=None):
        """Log uncaught exceptions of the main thread and of worker threads.
        on_error(text) is called as well (e.g. to show the error in the window)."""
        prev = sys.excepthook

        def main_hook(t, e, tb):
            self.exception("main", t, e, tb)
            if on_error:
                on_error(f"{t.__name__}: {e}")
            if prev and prev is not sys.__excepthook__:
                prev(t, e, tb)

        def thread_hook(args):
            if args.exc_type is SystemExit:
                return
            name = args.thread.name if args.thread else "thread"
            self.exception(name, args.exc_type, args.exc_value, args.exc_traceback)
            if on_error:
                on_error(f"{args.exc_type.__name__}: {args.exc_value}")

        sys.excepthook = main_hook
        threading.excepthook = thread_hook


def system_info():
    lines = [f"time: {datetime.datetime.now().isoformat(timespec='seconds')}",
             f"windows: {platform.platform()}",
             f"python: {sys.version.split()[0]} ({'frozen exe' if getattr(sys, 'frozen', False) else 'source'})"]
    try:
        from importlib import metadata

        for pkg in ("google-genai", "PyAudioWPatch", "numpy", "soxr", "pycaw", "proc-tap", "onnxruntime",
                    "yt-dlp", "imageio-ffmpeg", "pystray", "Pillow"):
            try:
                lines.append(f"{pkg}: {metadata.version(pkg)}")
            except Exception:
                lines.append(f"{pkg}: -")
    except Exception:
        pass
    return "\n".join(lines)


def make_report(dest_zip, base_dir, log_folder, selfcheck_text="", days=3):
    """Write a zip for troubleshooting. Never includes .env (the API key)."""
    with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("system.txt", system_info())
        if selfcheck_text:
            z.writestr("selfcheck.txt", selfcheck_text)
        try:
            logs = sorted(f for f in os.listdir(log_folder) if f.endswith(".log"))[-days:]
        except OSError:
            logs = []
        for f in logs:
            try:
                with open(os.path.join(log_folder, f), encoding="utf-8", errors="replace") as fh:
                    z.writestr("logs/" + f, mask(fh.read()))
            except OSError:
                pass
        sp = os.path.join(base_dir, "settings.json")
        try:
            with open(sp, encoding="utf-8") as fh:
                data = json.load(fh)
            z.writestr("settings.json", mask(json.dumps(data, indent=2, ensure_ascii=False)))
        except (OSError, ValueError):
            pass
    return dest_zip
