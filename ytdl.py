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
        if needs_login(msg):  # handled by the automatic retries; the final error is reported once
            return
        self.log("[link] " + msg[:300])


def installed_browsers():
    """Browsers that have a profile on this PC, best first. Firefox reads its cookies without trouble
    even while it is open; Chrome-based ones often lock the cookie file."""
    la, ra = os.environ.get("LOCALAPPDATA", ""), os.environ.get("APPDATA", "")
    paths = {
        "firefox": os.path.join(ra, "Mozilla", "Firefox", "Profiles"),
        "edge": os.path.join(la, "Microsoft", "Edge", "User Data"),
        "chrome": os.path.join(la, "Google", "Chrome", "User Data"),
        "brave": os.path.join(la, "BraveSoftware", "Brave-Browser", "User Data"),
        "opera": os.path.join(ra, "Opera Software", "Opera Stable"),
        "vivaldi": os.path.join(la, "Vivaldi", "User Data"),
    }
    return [b for b, p in paths.items() if p and os.path.isdir(p)]


def cookie_unreadable(msg):
    """True when a browser's cookies could not be read (locked file, Chrome/Edge app-bound encryption...)."""
    m = str(msg).lower()
    return any(k in m for k in ("dpapi", "decrypt", "could not copy", "cookie database", "cookies database",
                                "could not find", "failed to read", "keyring", "no such file"))


def needs_login(msg):
    """True when the error means 'sign in / bot check / cookies unreadable' (cookies may fix it)."""
    m = str(msg).lower()
    return cookie_unreadable(m) or any(k in m for k in (
        "confirm you", "not a bot", "sign in", "log in", "login required", "cookie",
        "age-restricted", "age restricted", "members-only"))


def friendly_error(msg):
    m = str(msg)
    if needs_login(m):
        return ("this site wants a signed-in browser, and Chrome/Edge no longer let other programs read their "
                "cookies. Easiest fix: install Firefox, sign in to YouTube there once, and try again "
                "(automatic after that). Or export cookies.txt (extension 'Get cookies.txt LOCALLY') and pick "
                "it under 'or a cookies.txt file'.")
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
    base = {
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
        base["ffmpeg_location"] = ffmpeg
    rt = js_runtimes()
    if rt:
        base["js_runtimes"] = rt

    # Automatic: no cookies first (most links work); if the site asks for a sign-in, use the user's
    # choice, then every installed browser (a locked or unreadable one is skipped silently).
    attempts = []
    if cookies_file:
        attempts.append(("cookies.txt", {"cookiefile": cookies_file}))
    elif cookies_browser:
        attempts.append((cookies_browser, {"cookiesfrombrowser": (cookies_browser,)}))
    else:
        attempts.append((None, {}))
    if not cookies_file:
        tried = {cookies_browser} if cookies_browser else set()
        for b in installed_browsers():
            if b not in tried:
                attempts.append((b, {"cookiesfrombrowser": (b,)}))
    if cookies_file or cookies_browser:
        attempts.append((None, {}))  # the chosen cookies failed: a plain try can still work

    path = info = None
    last = None
    for i, (label, extra) in enumerate(attempts):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("cancelled")
        if label:
            log(f"[link] trying with cookies from {label}...")
        try:
            with yt_dlp.YoutubeDL({**base, **extra}) as ydl:
                info = ydl.extract_info(url, download=True)
                if info.get("_type") == "playlist" and info.get("entries"):
                    info = info["entries"][0]
                for d in info.get("requested_downloads") or []:
                    path = d.get("filepath") or path
                path = path or ydl.prepare_filename(info)
            break
        except yt_dlp.utils.DownloadCancelled:
            raise RuntimeError("cancelled")
        except Exception as e:
            last = e
            if label and cookie_unreadable(e):
                log(f"[link] {label}: its cookies cannot be read (the browser protects them)")
            if not needs_login(e):
                raise RuntimeError(friendly_error(e)) from None
    else:
        raise RuntimeError(friendly_error(last))
    if not path or not os.path.isfile(path):
        raise RuntimeError("download finished but the file was not found")
    return path, info.get("title") or os.path.basename(path)
