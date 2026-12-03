"""Download a video from a link (YouTube and the other sites yt-dlp supports) for file dubbing.

YouTube often answers "Sign in to confirm you're not a bot" to scripts, depending on the network.
Then yt-dlp needs the cookies of a browser where you are signed in to YouTube: either read
straight from the browser (cookies_browser = "firefox", "edge", "chrome", "brave"...; Chrome-based
browsers may need to be closed first) or from an exported cookies.txt file.
"""
import os
import re
import shutil

URL = re.compile(r"^\s*https?://", re.I)
BROWSERS = ["", "firefox", "edge", "chrome", "brave", "opera", "vivaldi", "chromium"]


def is_url(text):
    return bool(URL.match(text or ""))


def available():
    try:
        import yt_dlp  # noqa: F401

        return True
    except Exception:
        return False


def js_runtimes():
    """yt-dlp needs a JavaScript runtime for full YouTube support; use one that is installed."""
    for name in ("deno", "node", "bun"):
        path = shutil.which(name)
        if path:
            return {name: {"path": path}}
    return None


class _Log:
    def __init__(self, log):
        self.log = log

    def debug(self, msg):
        if msg.startswith("[download] Destination") or msg.startswith("[Merger]"):
            self.log("[link] " + msg)

    def info(self, msg):
        pass

    def warning(self, msg):
        if "JavaScript runtime" in msg or "impersonat" in msg:
            return
        self.log("[link] " + msg[:200])

    def error(self, msg):
        self.log("[link] " + msg[:300])


def friendly_error(msg):
    m = str(msg)
    if "confirm you" in m and "bot" in m or "Sign in" in m or "cookies" in m.lower():
        return ("the site wants a signed-in browser: choose your browser under 'Cookies from' "
                "(or a cookies.txt file) and try again. " + m[-160:])
    return m[-300:]


def download(url, outdir, ffmpeg=None, log=print, progress=None, cancel=None,
             cookies_browser="", cookies_file="", max_height=1080):
    """Download `url` into outdir. Returns (path, title). Raises RuntimeError with a readable message."""
    import yt_dlp

    os.makedirs(outdir, exist_ok=True)

    def hook(d):
        if cancel is not None and cancel.is_set():
            raise yt_dlp.utils.DownloadCancelled("cancelled")
        if progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            progress(d.get("downloaded_bytes") or 0, total)

    h = int(max_height)
    opts = {
        "format": f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]/b",
        "merge_output_format": "mp4",
        "outtmpl": os.path.join(outdir, "%(title).90B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "noprogress": True,
        "logger": _Log(log),
        "progress_hooks": [hook],
        "retries": 3,
    }
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    if cookies_file:
        opts["cookiefile"] = cookies_file
    elif cookies_browser:
        opts["cookiesfrombrowser"] = (cookies_browser,)
    rt = js_runtimes()
    if rt:
        opts["js_runtimes"] = rt
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info.get("_type") == "playlist" and info.get("entries"):
                info = info["entries"][0]
            path = None
            for d in info.get("requested_downloads") or []:
                path = d.get("filepath") or path
            path = path or ydl.prepare_filename(info)
    except yt_dlp.utils.DownloadCancelled:
        raise RuntimeError("cancelled")
    except Exception as e:
        raise RuntimeError(friendly_error(e)) from None
    if not path or not os.path.isfile(path):
        raise RuntimeError("download finished but the file was not found")
    return path, info.get("title") or os.path.basename(path)
