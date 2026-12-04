#!/usr/bin/env python3
"""
Live Persian dubbing of whatever Windows is playing.

    system audio (WASAPI loopback) -> Gemini 4 Live Translate -> Persian speech out

Usage:
    python dubber.py --list-devices
    python dubber.py                        # default speakers -> default output
    python dubber.py --out-device "Headphones"
    python dubber.py --app chrome          # only Chrome's audio (dub can use the same speakers)
    python dubber.py --selftest             # capture only, no API key needed

IMPORTANT: play the dub on a *different* output device than the one being
captured (or the dub is captured again and re-translated in a loop).
"""
import argparse
import asyncio
import os
import queue
import sys
import threading
import time

import numpy as np
import pyaudiowpatch as pyaudio
import soxr

import keypool
import pronounce

try:
    from dotenv import load_dotenv

    _base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    load_dotenv(os.path.join(_base, ".env"))
except ImportError:
    pass

IN_RATE = 16000    # what the Live API wants
OUT_RATE = 24000   # what the Live API returns
CHUNK_SEC = 0.05   # 50 ms capture chunks (docs recommend ~100 ms; smaller = lower latency)

import collections



def new_stats():
    """Live numbers for UIs: first-word latency (speech start -> first dub audio) and the playback queue."""
    return {"onset": None, "lag": None, "player": None,
            "sent": 0.0,   # seconds of audio sent to the API (this run)
            "recv": 0.0,   # seconds of dub audio received (this run)
            "dub_last": 0.0,  # when the dub last produced sound or text
            "resumed": 0,  # reconnects that kept the conversation context (session resumption)
            "vad": "rms"}  # speech detection in use: "vad" (Silero) or "rms" (level gate)


STATS = new_stats()

DUB_TAIL_QUIET = 1.5  # after speech, keep sending until the dub has been quiet this long...
DUB_TAIL_MAX = 8.0    # ...but at most this many seconds after the speaker stopped

# Prebuilt Gemini voices (empty = the model's own voice replication).
VOICES = ["Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe",
          "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi",
          "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird",
          "Zubenelgenubi", "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat"]

BASE_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
# Originals of ducked app volumes, written while ducked so a crash can be undone on the next start.
DUCK_STATE = os.path.join(BASE_DIR, "duck_restore.json")
# API keys whose daily quota is used up (hashed), so a restart does not retry them before the reset.
keypool.STATE_FILE = os.path.join(BASE_DIR, "key_state.json")


# A GUI can replace these to receive transcripts instead of printing them.
HOOKS = {"src": None, "dst": None, "turn": None, "lag": None}


class Ctx:
    """Everything one dubbing pipeline shares between its sender, receiver and UI: live stats,
    transcript hooks, a log function and the session-resumption handle. The default context uses
    the module-level STATS / HOOKS / print; a second pipeline (microphone translation running next
    to the main dub) gets its own Ctx so the two never mix."""

    def __init__(self, hooks=None, log=None, stats=None):
        self.stats = stats if stats is not None else new_stats()
        self.hooks = hooks if hooks is not None else {"src": None, "dst": None, "turn": None, "lag": None}
        self.log = log or (lambda m: print(m, flush=True))
        self.resume_handle = None  # latest handle from the server; reconnecting with it keeps the context
        self.resume_ok = True      # False once the server rejected the resumption settings


DEFAULT = Ctx(hooks=HOOKS, stats=STATS)


def emit_src(text, ctx=DEFAULT):
    if ctx.hooks.get("src"):
        ctx.hooks["src"](text)
    else:
        print(f"\033[90m{text}\033[0m", end="", flush=True)


def emit_dst(text, ctx=DEFAULT):
    if ctx.hooks.get("dst"):
        ctx.hooks["dst"](text)
    else:
        print(f"\n-> {text}", flush=True)


def emit_turn(ctx=DEFAULT):
    if ctx.hooks.get("turn"):
        ctx.hooks["turn"]()


class Reconnect(Exception):
    """Server asked us to reconnect (GoAway) or the session ended."""


# --------------------------------------------------------------------------
# devices
# --------------------------------------------------------------------------
def loopback_devices(pa):
    return list(pa.get_loopback_device_info_generator())


def output_devices(pa):
    host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    out = []
    for i in range(pa.get_device_count()):
        d = pa.get_device_info_by_index(i)
        if d["hostApi"] == host["index"] and d["maxOutputChannels"] > 0 and not d.get("isLoopbackDevice"):
            out.append(d)
    return out


def input_devices(pa):
    """Microphones and other recording inputs (WASAPI, loopback devices excluded)."""
    host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    out = []
    for i in range(pa.get_device_count()):
        d = pa.get_device_info_by_index(i)
        if d["hostApi"] == host["index"] and d["maxInputChannels"] > 0 and not d.get("isLoopbackDevice"):
            out.append(d)
    return out


def pick(devices, key):
    """Pick a device by index or by case-insensitive name substring."""
    if key is None:
        return None
    if key.isdigit():
        for d in devices:
            if d["index"] == int(key):
                return d
    for d in devices:
        if key.lower() in d["name"].lower():
            return d
    sys.exit(f"No device matches '{key}'. Use --list-devices.")


def list_devices(pa):
    print("Capture sources (loopback of an output device):")
    for d in loopback_devices(pa):
        print(f"  [{d['index']:>3}] {d['name']}  ({int(d['defaultSampleRate'])} Hz, {d['maxInputChannels']} ch)")
    print("\nPlayback targets:")
    for d in output_devices(pa):
        print(f"  [{d['index']:>3}] {d['name']}  ({int(d['defaultSampleRate'])} Hz, {d['maxOutputChannels']} ch)")


# --------------------------------------------------------------------------
# capture: loopback -> mono 16 kHz int16 chunks
# --------------------------------------------------------------------------
class Capture:
    def __init__(self, pa, dev, loop, q):
        self.dev, self.loop, self.q = dev, loop, q
        self.gain = 1.0  # raised while the original is ducked, so the API still hears it at full level
        self.rate = int(dev["defaultSampleRate"])
        self.ch = int(dev["maxInputChannels"])
        self.rs = soxr.ResampleStream(self.rate, IN_RATE, 1, dtype="float32")
        self.stream = pa.open(
            format=pyaudio.paInt16,
            channels=self.ch,
            rate=self.rate,
            input=True,
            input_device_index=dev["index"],
            frames_per_buffer=int(self.rate * CHUNK_SEC),
            stream_callback=self._cb,
        )

    def _push(self, pcm):
        if self.q.full():  # drop oldest rather than build up lag
            try:
                self.q.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self.q.put_nowait(pcm)

    def _cb(self, in_data, frame_count, time_info, status):
        x = np.frombuffer(in_data, np.int16).reshape(-1, self.ch).astype(np.float32).mean(axis=1) * self.gain
        y = self.rs.resample_chunk(x)
        if y.size:
            pcm = np.clip(y, -32768, 32767).astype(np.int16).tobytes()
            self.loop.call_soon_threadsafe(self._push, pcm)
        return (None, pyaudio.paContinue)

    def close(self):
        self.stream.stop_stream()
        self.stream.close()


# --------------------------------------------------------------------------
# per-app capture (Windows process loopback): only the chosen app's audio
# --------------------------------------------------------------------------
def audio_session_pids():
    from pycaw.pycaw import AudioUtilities

    return {s.ProcessId for s in AudioUtilities.GetAllSessions() if s.ProcessId}


def resolve_app(name):
    """Find the root process of an app by name substring (e.g. 'chrome'). The capture
    includes the whole process tree, which matters for browsers whose audio is
    played by a child process. Returns a psutil.Process or None."""
    import psutil

    key = name.lower().removesuffix(".exe")
    procs = [p for p in psutil.process_iter(["name", "ppid"]) if key in (p.info["name"] or "").lower()]
    pids = {p.pid for p in procs}
    roots = [p for p in procs if p.info["ppid"] not in pids]
    if not roots:
        return None
    playing = audio_session_pids()
    for r in roots:  # prefer the tree that actually has an audio session
        try:
            tree = {r.pid} | {c.pid for c in r.children(recursive=True)}
        except Exception:
            tree = {r.pid}
        if tree & playing:
            return r
    return roots[0]


_IGNORED_APPS = {"explorer", "applicationframehost", "textinputhost", "searchhost",
                 "startmenuexperiencehost", "shellexperiencehost", "systemsettings", "python", "pythonw",
                 "persiandubber", "widgets", "lockapp"}


def visible_window_pids():
    """PIDs owning a normal, visible, titled top-level window (what Task Manager calls 'Apps')."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    pids = set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.GetWindowTextLengthW(hwnd) == 0:
                return True
            if user32.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
                return True
            cloaked = ctypes.c_int(0)  # DWMWA_CLOAKED: hidden UWP / other-desktop windows
            ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
            if cloaked.value:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(pid.value)
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, 0)
    return pids


def running_apps():
    """All running apps worth offering as a capture source: apps with a visible window plus
    apps that have an audio session. Returns {name: state}, state = 'playing' | 'audio' | 'idle'
    ('audio' = has an audio session but is silent right now). Names have no '.exe'."""
    import psutil

    apps = {}

    def add(name, state):
        n = name.removesuffix(".exe")
        if n.lower() in _IGNORED_APPS:
            return
        order = {"idle": 0, "audio": 1, "playing": 2}
        if n not in apps or order[state] > order[apps[n]]:
            apps[n] = state

    me = os.getpid()
    try:
        for pid in visible_window_pids():
            if pid != me:
                try:
                    add(psutil.Process(pid).name(), "idle")
                except psutil.Error:
                    pass
    except Exception:
        pass
    try:
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

        for s in AudioUtilities.GetAllSessions():
            if not s.ProcessId or s.ProcessId == me or not s.Process:
                continue
            try:
                root = s.Process
                while root.parent() and root.parent().name() == root.name():
                    root = root.parent()
                peak = s._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue()
            except Exception:
                continue
            add(root.name(), "playing" if peak > 0.002 else "audio")
    except Exception:
        pass
    return apps


def list_apps():
    apps = running_apps()
    print("Running apps (use the name with --app):")
    tag = {"playing": "<- playing now", "audio": "(has audio session)", "idle": ""}
    for n in sorted(apps, key=lambda n: (-["idle", "audio", "playing"].index(apps[n]), n.lower())):
        print(f"  {n:<28} {tag[apps[n]]}")


class AppCapture(Capture):
    """Same interface as Capture, but taps one process tree instead of a device."""

    def __init__(self, pid, loop, q):
        from proctap import ProcessAudioCapture

        self.pid, self.loop, self.q = pid, loop, q
        self.gain = 1.0
        self.rs = soxr.ResampleStream(48000, IN_RATE, 1, dtype="float32")  # proc-tap: 48k stereo float32
        self.tap = ProcessAudioCapture(pid, on_data=self._cb)
        self.tap.start()

    def _cb(self, data, _frames):
        n = len(data) // 8 * 8
        if not n:
            return
        x = np.frombuffer(data[:n], np.float32).reshape(-1, 2).mean(axis=1) * (32768.0 * self.gain)
        y = self.rs.resample_chunk(x.astype(np.float32))
        if y.size:
            pcm = np.clip(y, -32768, 32767).astype(np.int16).tobytes()
            self.loop.call_soon_threadsafe(self._push, pcm)

    def close(self):
        self.tap.close()


# --------------------------------------------------------------------------
# playback: 24 kHz mono int16 -> device rate/channels
# --------------------------------------------------------------------------
class Player:
    def __init__(self, pa, dev, max_speed=1.3):
        self.rate = int(dev["defaultSampleRate"])
        self.ch = min(int(dev["maxOutputChannels"]), 2)
        self.rs = soxr.ResampleStream(OUT_RATE, self.rate, 1, dtype="float32")
        self.q = queue.Queue()
        self.last = 0.0
        self.max_speed = max_speed
        self.speed = 1.0
        self.queued = 0.0  # seconds of dub audio waiting (incl. the chunk being played)
        self.gain = 1.0    # dub volume (0..2)
        self.muted = False  # muted: keep draining the queue silently (no backlog, no ducking)
        self.trimmed = 0.0  # seconds of streamed silence dropped instead of queued
        self._gap = float("inf")  # silence queued since the dub last spoke (inf: none spoken yet)
        self.lock = threading.Lock()
        # replay: the dub split into sentences (a pause of REPLAY_GAP ends one), newest last
        self.history = collections.deque(maxlen=12)
        self._sent_buf = None
        self._sent_last = 0.0
        self._hlock = threading.Lock()  # play() runs on the network thread, replay() on the UI thread
        self.stream = pa.open(
            format=pyaudio.paInt16,
            channels=self.ch,
            rate=self.rate,
            output=True,
            output_device_index=dev["index"],
            frames_per_buffer=int(self.rate * 0.02),  # 20 ms device buffer
        )
        self._run = True
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        while self._run:
            try:
                data = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            secs = len(data) / 2 / OUT_RATE
            self._adapt_speed()
            x = np.frombuffer(data, np.int16).astype(np.float32)
            y = self.rs.resample_chunk(x)
            if y.size == 0:
                continue
            y = y * (0.0 if self.muted else self.gain)
            y = np.clip(y, -32768, 32767).astype(np.int16)
            if self.ch > 1:
                y = np.repeat(y[:, None], self.ch, axis=1).reshape(-1)
            self.stream.write(y.tobytes())
            with self.lock:
                self.queued = max(0.0, self.queued - secs)

    def backlog(self):
        return self.queued

    def _adapt_speed(self):
        """Catch up when the dub falls behind: gently speed playback up while a backlog exists."""
        b = self.queued
        want = self.speed
        if b > 1.5:
            want = 1.3
        elif b > 0.9:
            want = 1.15
        elif b < 0.35:
            want = 1.0
        want = min(want, self.max_speed)
        if want != self.speed:
            self.speed = want
            self.rs = soxr.ResampleStream(OUT_RATE, self.rate / want, 1, dtype="float32")

    REPLAY_GAP = 0.8   # seconds of dub silence that end a sentence (for replay)
    PAUSE_KEEP = 0.25  # silence kept per pause in the dub (natural breathing room between phrases)
    PAUSE_BEHIND = 0.1  # ...when playback is already behind

    def _keep_silence(self, secs):
        """The model streams silence in real time between (and after) sentences. Queued, it pushes
        the next sentence later and later: keep only a short pause and drop the rest, including
        silence before the first word after a pause."""
        keep = self.PAUSE_BEHIND if self.queued > 0.5 else self.PAUSE_KEEP
        if self._gap >= keep:
            self.trimmed += secs
            return False
        self._gap += secs
        return True

    def play(self, data):
        a = np.frombuffer(data, np.int16).astype(np.float32)
        now = time.monotonic()
        audible = a.size and float(np.sqrt(np.mean(a * a))) >= 60  # the model also streams silence
        if audible:
            self._gap = 0.0
        elif not self._keep_silence(len(data) / 2 / OUT_RATE):
            with self._hlock:  # still let a dropped pause end the sentence for replay
                if self._sent_buf is not None and now - self._sent_last > self.REPLAY_GAP:
                    self._close_sentence()
            return
        with self._hlock:
            if audible:
                self.last = now
                if self._sent_buf is None or now - self._sent_last > self.REPLAY_GAP:
                    self._close_sentence()
                    self._sent_buf = bytearray()
                self._sent_last = now
            if self._sent_buf is not None and len(self._sent_buf) < OUT_RATE * 2 * 30:
                self._sent_buf.extend(data)
        with self.lock:
            self.queued += len(data) / 2 / OUT_RATE
        self.q.put(data)

    def _close_sentence(self):
        buf, self._sent_buf = self._sent_buf, None
        if not buf:
            return
        a = np.frombuffer(bytes(buf), np.int16)
        loud = np.flatnonzero(np.abs(a) > 300)  # trim the trailing silence the model streams
        if loud.size:
            self.history.append(a[:loud[-1] + int(OUT_RATE * 0.15)].tobytes())

    def replay(self, back=1):
        """Play a recent dub sentence again: back=1 the last finished one, 2 the one before...
        A sentence still being spoken counts as finished once the dub paused. Returns seconds queued."""
        with self._hlock:
            if self._sent_buf is not None and time.monotonic() - self._sent_last > self.REPLAY_GAP:
                self._close_sentence()
            if not self.history:
                return 0.0
            data = self.history[-min(back, len(self.history))]
        self.last = time.monotonic()
        with self.lock:
            self.queued += len(data) / 2 / OUT_RATE
        self.q.put(data)  # straight into the queue: not recorded as a new sentence
        return len(data) / 2 / OUT_RATE

    def active(self):
        if self.muted or self.gain <= 0:
            return False
        return time.monotonic() - self.last < 0.4 + self.queued

    def flush(self):
        self._gap = float("inf")
        with self.lock:
            self.queued = 0.0
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def close(self):
        self._run = False
        self.stream.stop_stream()
        self.stream.close()


# --------------------------------------------------------------------------
# source detection: follow the default output device, report which apps play
# --------------------------------------------------------------------------
class Source:
    """Owns the active Capture. Detects the current output device (and follows it
    when Windows' default changes, e.g. headphones plugged in) and reports which
    apps are making sound."""

    def __init__(self, pa, dev, loop, q, follow, out_name, app=None):
        self.loop, self.q, self.follow, self.out_name = loop, q, follow, out_name
        self.app = app  # app name substring, or None for whole-device capture
        self.pas = []  # extra PyAudio instances opened after device changes
        if app:
            root = resolve_app(app)
            self.name = f"app:{root.name()} (pid {root.pid})"
            self.cap = AppCapture(root.pid, loop, q)
        else:
            self.name = dev["name"]
            self.cap = Capture(pa, dev, loop, q)
        self._run = True
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _active_apps(self):
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation

        me, apps = os.getpid(), set()
        for s in AudioUtilities.GetAllSessions():
            if not s.ProcessId or s.ProcessId == me or not s.Process:
                continue
            try:
                if s._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue() > 0.002:
                    apps.add(s.Process.name())
            except Exception:
                pass
        return sorted(apps)

    def _check_app(self):
        """Re-attach if the app was restarted (new pid)."""
        import psutil

        if psutil.pid_exists(self.cap.pid):
            return
        root = resolve_app(self.app)
        if not root:
            return
        new = AppCapture(root.pid, self.loop, self.q)
        new.gain = self.cap.gain
        old, self.cap = self.cap, new
        self.name = f"app:{root.name()} (pid {root.pid})"
        try:
            old.close()
        except Exception:
            pass
        print(f"[source] {self.app} restarted -> now capturing {self.name}", flush=True)

    def _check_device(self):
        p2 = pyaudio.PyAudio()  # fresh instance: PortAudio caches the device list
        try:
            d = p2.get_default_wasapi_loopback()
            if d["name"] == self.name:
                p2.terminate()
                return
            new = Capture(p2, d, self.loop, self.q)
        except Exception:
            p2.terminate()
            return
        new.gain = self.cap.gain
        old, self.cap = self.cap, new
        self.pas.append(p2)
        self.name = d["name"]
        try:
            old.close()
        except Exception:
            pass
        print(f"[source] default output changed -> now capturing: {self.name}", flush=True)
        if self.name.replace(" [Loopback]", "") == self.out_name:
            print("[source] WARNING: that is also the dub's output device (feedback loop)", flush=True)

    def _loop(self):
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception:
            pass
        last, tick = [], 0
        while self._run:
            try:
                apps = self._active_apps()
                if apps and apps != last:
                    print(f"[sound from] {', '.join(apps)}", flush=True)
                last = apps
                tick += 1
                if tick % 2 == 0:
                    if self.app:
                        self._check_app()
                    elif self.follow:
                        self._check_device()
            except Exception as e:
                print(f"[source] {type(e).__name__}: {e}", flush=True)
            time.sleep(1)

    def close(self):
        self._run = False
        self._t.join(timeout=2)
        try:
            self.cap.close()
        except Exception:
            pass
        for p in self.pas:
            p.terminate()


class MicSource:
    """A microphone as the source (same interface as Source: .cap, .name, .close())."""

    def __init__(self, pa, dev, loop, q):
        self.name = "mic:" + dev["name"]
        self.cap = Capture(pa, dev, loop, q)

    def close(self):
        try:
            self.cap.close()
        except Exception:
            pass


# --------------------------------------------------------------------------
# ducking: lower other apps' volume while the dub is speaking
# --------------------------------------------------------------------------
def _write_duck_state(journal):
    import json

    try:
        with open(DUCK_STATE, "w", encoding="utf-8") as f:
            json.dump(journal, f)
    except OSError:
        pass


def _clear_duck_state():
    try:
        os.remove(DUCK_STATE)
    except OSError:
        pass


def restore_ducked_volumes():
    """Undo ducking left behind by a crash/kill: puts saved app volumes back. Returns how many
    sessions were restored (0 if there was nothing to do). Windows remembers per-app volume
    across restarts, so sessions are matched by pid and also by exe name."""
    import json

    try:
        with open(DUCK_STATE, encoding="utf-8") as f:
            journal = json.load(f)
    except (OSError, ValueError):
        return 0
    n = 0
    try:
        import comtypes

        comtypes.CoInitialize()
    except Exception:
        pass
    try:
        from pycaw.pycaw import AudioUtilities

        by_name = {}
        for pid, (name, vol) in journal.items():
            if name:
                by_name[name.lower()] = vol
        for s in AudioUtilities.GetAllSessions():
            if not s.ProcessId:
                continue
            want = None
            if str(s.ProcessId) in journal:
                want = journal[str(s.ProcessId)][1]
            elif s.Process and s.Process.name().lower() in by_name:
                want = by_name[s.Process.name().lower()]
            if want is None:
                continue
            try:
                vol = s.SimpleAudioVolume
                if vol.GetMasterVolume() < want:
                    vol.SetMasterVolume(want, None)
                    n += 1
            except Exception:
                pass
    except Exception:
        return 0
    _clear_duck_state()
    return n


class Ducker:
    """Lowers every other app's session volume on the default output device while
    the dub plays, and restores it afterwards. Because loopback captures the
    post-volume mix, the capture gain is raised by 1/level to compensate."""

    def __init__(self, player, src, level, release=0.8):
        self.player, self.src, self.level, self.release = player, src, level, release
        self.saved = {}  # pid -> (SimpleAudioVolume, original volume)
        self._journal = {}  # str(pid) -> [exe name, original volume], mirrored to DUCK_STATE
        self.ducked = False
        self._run = True
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _duck(self):
        from pycaw.pycaw import AudioUtilities

        me = os.getpid()
        for s in AudioUtilities.GetAllSessions():
            pid = s.ProcessId
            if not pid or pid == me or pid in self.saved:
                continue
            try:
                vol = s.SimpleAudioVolume
                cur = vol.GetMasterVolume()
                self.saved[pid] = (vol, cur)
                name = s.Process.name() if s.Process else ""
                self._journal[str(pid)] = [name, cur]
                _write_duck_state(self._journal)
                vol.SetMasterVolume(cur * self.level, None)
            except Exception:
                pass
        self.src.cap.gain = 1.0 / self.level
        self.ducked = True

    def _restore(self):
        self.src.cap.gain = 1.0
        for vol, orig in self.saved.values():
            try:
                vol.SetMasterVolume(orig, None)
            except Exception:
                pass
        self.saved.clear()
        self._journal.clear()
        _clear_duck_state()
        self.ducked = False

    def _loop(self):
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception:
            pass
        quiet_since = time.monotonic()
        while self._run:
            try:
                if self.player.active():
                    quiet_since = time.monotonic()
                    if not self.ducked:
                        self._duck()
                elif self.ducked and time.monotonic() - quiet_since > self.release:
                    self._restore()
            except Exception as e:
                print(f"[duck] {type(e).__name__}: {e}", flush=True)
                self._restore()
                self._run = False
            time.sleep(0.05)

    def close(self):
        self._run = False
        self._t.join(timeout=1)
        self._restore()


# --------------------------------------------------------------------------
# Gemini Live session
# --------------------------------------------------------------------------
# Tone presets for Persian dubbing. They are sent as the session's system_instruction, which
# for the translate model may only guide the translation itself (and should be in the target language).
STYLES = {
    "natural": "ترجمه را به فارسی محاوره‌ای روان و طبیعی انجام بده، همان‌طور که یک ایرانی در گفت‌وگوی روزمره حرف می‌زند. جمله‌ها کوتاه و ساده باشند، از ترجمهٔ تحت‌اللفظی پرهیز کن و اصطلاحات را با معادل رایج فارسی برگردان. نام‌ها و اصطلاحات فنی رایج را همان‌گونه که هست نگه دار.",
    "casual": "ترجمه را به فارسی محاوره‌ای صمیمی و خودمانی انجام بده، مثل صحبت دو دوست با هم. لحن گوینده و احساسش را حفظ کن.",
    "formal": "ترجمه را به فارسی رسمی، معیار و مؤدبانه انجام بده، با جمله‌بندی دقیق و واژگان درست.",
    "documentary": "ترجمه را با لحن روایی و گیرای مستند، به فارسی روان و شیوا انجام بده.",
    "concise": "ترجمه را کوتاه و فشرده انجام بده تا با گوینده هم‌زمان بماند. از حشو و تکرار پرهیز کن و فقط معنی اصلی را برسان.",
}


# Names and technical terms stay in English instead of being "translated" (e.g. Antigravity != "ضدجاذبه").
KEEP_RULE = {
    "fa": "نام برنامه‌ها، محصولات، برندها، شرکت‌ها، افراد و مکان‌ها، نام قابلیت‌ها، دکمه‌ها، منوها و دستورها، و اصطلاحات فنی و برنامه‌نویسی (مثل Antigravity، GitHub، Chrome، API، prompt، commit) را هرگز ترجمه نکن و آن‌ها را به همان شکل انگلیسی و با تلفظ درست انگلیسی بگو. فقط جمله‌ها و توضیحات معمولی را به فارسی ترجمه کن.",
    "other": "Never translate names of apps, products, brands, companies, people, places, features, buttons, menus or commands, nor technical or programming terms. Keep them exactly as spoken in English; translate only the ordinary sentences around them.",
}


def build_config(args, resume=False, handle=None):
    """LiveConnectConfig for args. resume: ask for session-resumption handles (and reconnect with
    `handle`) plus context-window compression, so a reconnect keeps the conversation and long
    sessions are not cut off when the context fills up."""
    from google.genai import types

    kw = dict(
        response_modalities=["AUDIO"],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        translation_config=types.TranslationConfig(
            target_language_code=args.lang,
            echo_target_language=False,  # don't re-voice speech already in the target language
        ),
    )
    fa = args.lang == "fa"
    parts = []
    if getattr(args, "keep_english", True):
        parts.append(KEEP_RULE["fa" if fa else "other"])
    keep = [w.strip() for w in (getattr(args, "keep", None) or "").replace("،", ",").split(",") if w.strip()]
    # glossary: [(term, equivalent)]; empty = never translate, "~..." = pronunciation hint, else a fixed translation
    gkeep, pairs, say = pronounce.split_glossary(getattr(args, "glossary", None))
    keep += [t for t in gkeep if t.lower() not in {k.lower() for k in keep}]
    if keep:
        words = ", ".join(keep)
        parts.append(f"این واژه‌ها را هرگز ترجمه نکن و همین‌طور انگلیسی، با تلفظ درست انگلیسی، بگو: {words}." if fa
                     else f"Never translate these terms, say them exactly as written: {words}.")
    if pairs:
        if fa:
            parts.append("این معادل‌ها را همیشه رعایت کن: " + "؛ ".join(f"«{t}» را «{e}» بگو" for t, e in pairs) + ".")
        else:
            parts.append("Always use these translations: " + "; ".join(f'"{t}" -> "{e}"' for t, e in pairs) + ".")
    parts.append(pronounce.say_rule(say, fa))
    if getattr(args, "pronunciation", True):
        parts.append(pronounce.PRON_RULES["fa" if fa else "other"])
    if fa:
        parts.append(STYLES.get(getattr(args, "style", None) or ""))
    parts.append(getattr(args, "instruction", None))
    text = " ".join(p for p in parts if p).strip()
    if text:
        kw["system_instruction"] = text
    if args.voice:  # otherwise the model's default (voice replication) is used
        kw["speech_config"] = types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=args.voice)
            )
        )
    if resume:
        kw["session_resumption"] = types.SessionResumptionConfig(handle=handle or None)
        kw["context_window_compression"] = types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow())
    return types.LiveConnectConfig(**kw)


def _speech_gate(args):
    """The sender's speech detector: Silero VAD when enabled and available, else the level gate."""
    import vad

    return vad.SpeechGate(use_vad=getattr(args, "vad", True), gate=args.gate or 100.0)


async def sender(session, q, args, ctx=DEFAULT):
    from google.genai import types

    stats = ctx.stats
    last_voice = -1e9
    stream_ended = True
    pre = collections.deque()  # pre-roll: audio just before speech starts, so word onsets aren't clipped
    preroll = getattr(args, "preroll", 0.3)
    gate = _speech_gate(args) if args.gate > 0 else None
    stats["vad"] = gate.mode if gate else "off"

    async def send(pcm):
        await session.send_realtime_input(
            audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={IN_RATE}")
        )
        stats["sent"] += len(pcm) / 2 / IN_RATE

    while True:
        pcm = await q.get()
        now = time.monotonic()
        if gate is None or gate.is_speech(pcm):
            last_voice = now
        quiet = now - last_voice
        # The model finishes a sentence's last words only while audio keeps coming in, and its
        # translation runs a few seconds behind the speaker: so after the speaker stops, keep
        # sending until the dub itself has gone quiet (capped by DUB_TAIL_MAX).
        dub_busy = now - stats["dub_last"] < DUB_TAIL_QUIET and quiet < DUB_TAIL_MAX
        if gate is not None and quiet > args.hangover and not dub_busy:
            # silence / music / noise: stop sending (saves cost), flush once
            pre.append((now, pcm))
            while pre and now - pre[0][0] > preroll:
                pre.popleft()
            if not stream_ended:
                await session.send_realtime_input(audio_stream_end=True)
                stream_ended = True
            continue
        if stream_ended:  # speech starts
            if stats["onset"] is None:
                stats["onset"] = now
            for _, p in pre:
                await send(p)
            pre.clear()
        stream_ended = False
        await send(pcm)


async def receiver(session, player, args, ctx=DEFAULT):
    stats = ctx.stats
    while True:  # receive() ends after each turn; keep re-entering it
        async for msg in session.receive():
            upd = getattr(msg, "session_resumption_update", None)
            if upd and upd.resumable and upd.new_handle:
                ctx.resume_handle = upd.new_handle
            if getattr(msg, "go_away", None):
                raise Reconnect("server GoAway")
            sc = msg.server_content
            if not sc:
                continue
            if sc.interrupted and player is not None:
                player.flush()
            if sc.model_turn:
                for part in sc.model_turn.parts or []:
                    if part.inline_data and part.inline_data.data:
                        a = np.frombuffer(part.inline_data.data, np.int16).astype(np.float32)
                        audible = a.size and float(np.sqrt(np.mean(a * a))) >= 60  # the model also streams silence
                        if audible:
                            stats["dub_last"] = time.monotonic()
                        if audible and stats["onset"] is not None:
                            stats["lag"] = time.monotonic() - stats["onset"]
                            stats["onset"] = None
                            if ctx.hooks.get("lag"):
                                ctx.hooks["lag"](stats["lag"])
                            else:
                                print(f"[lag] first dub audio {stats['lag']:.1f}s after speech start", flush=True)
                        stats["recv"] += len(part.inline_data.data) / 2 / OUT_RATE
                        if player is not None:
                            player.play(part.inline_data.data)
            if args.show_text:
                if sc.input_transcription and sc.input_transcription.text:
                    emit_src(sc.input_transcription.text, ctx)
                if sc.output_transcription and sc.output_transcription.text:
                    stats["dub_last"] = time.monotonic()
                    text = sc.output_transcription.text
                    emit_dst(pronounce.normalize_fa(text, zwnj=False) if args.lang == "fa" else text, ctx)
            if getattr(sc, "turn_complete", False):
                emit_turn(ctx)


class _Connected:
    """Set once the server accepted the session (so a later error is not a config error)."""
    value = False


async def run_session(client, args, q, player, ctx=DEFAULT, state=None):
    use_resume = ctx.resume_ok and getattr(args, "resume", True)
    handle = ctx.resume_handle if use_resume else None
    config = build_config(args, resume=use_resume, handle=handle)
    async with client.aio.live.connect(model=args.model, config=config) as session:
        if state is not None:
            state.value = True
        if handle:
            ctx.stats["resumed"] += 1
        ctx.log(f"[connected] {args.model} -> {args.lang}" + (" (resumed, context kept)" if handle else ""))
        tasks = [
            asyncio.create_task(sender(session, q, args, ctx)),
            asyncio.create_task(receiver(session, player, args, ctx)),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
            for t in done:
                t.result()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def is_config_error(msg):
    return "API key" in msg or "PERMISSION" in msg or "INVALID_ARGUMENT" in msg or "API_KEY" in msg


async def keep_connected(pool, args, q, player, ctx):
    """Run sessions until cancelled: reconnects after GoAway / network errors, resuming the
    conversation when the server gave a resumption handle. If the server rejects the resumption
    settings, they are dropped and the session continues without them.
    pool: a keypool.KeyPool; every (re)connect uses its best key, and a key that hit its rate limit /
    quota or was rejected is rested while the others carry on."""
    backoff = 1.0
    cur = None  # the key of the running conversation: reconnects stay on it while it works
    while True:
        if len(pool) > 1 and pool.wait_time() > 0:  # every key is resting: wait for the first one
            wait = min(pool.wait_time(), 15)
            ctx.log(f"[key] all keys are resting, waiting {wait:.0f}s")
            await asyncio.sleep(wait)
        key = pool.pick(prefer=cur)
        if cur is not None and key != cur:
            # a resumption handle only resumes on the key (project) that made it
            ctx.resume_handle = None
            ctx.log(f"[key] switched to key {keypool.mask(key)} (new session)")
        cur = key
        ctx.stats["key"] = key
        client = client_for(key)
        state = _Connected()
        try:
            await run_session(client, args, q, player, ctx, state)
        except Reconnect as e:
            ctx.log(f"[reconnect] {e}")
            backoff = 1.0
            if state.value:
                pool.ok(key)
                backoff = 0.0
        except Exception as e:  # network drop, connection time limit, etc.
            msg = str(e)
            ctx.log(f"[session ended] {type(e).__name__}: {msg[:300]}")
            kind = pool.fail(key, e, ctx.log)
            if kind == "bad":
                if pool.all_bad():
                    ctx.log("The API key was rejected; not retrying.")
                    return
                continue  # another key is still valid
            if not state.value and ctx.resume_handle:
                ctx.resume_handle = None  # an expired / rejected handle: start fresh next time
                ctx.log("[reconnect] starting a fresh session (could not resume)")
                continue
            if is_config_error(msg):
                if not state.value and ctx.resume_ok and getattr(args, "resume", True):
                    ctx.resume_ok = False
                    ctx.log("[reconnect] retrying without session resumption")
                    continue
                ctx.log("Looks like a config/key error; not retrying.")
                return
            if state.value and kind is None:
                pool.ok(key)  # it worked until now: a network drop, not the key
            if kind and len(pool) > 1 and pool.wait_time() == 0:
                backoff = 0.2  # another key is ready: switch straight away
            await asyncio.sleep(backoff)
            backoff = min(max(backoff, 0.5) * 2, 15)
        finally:
            pool.release(key)


async def main_async(args, pa, cap_dev, out_dev, follow, app=None, ctx=None, mic_dev=None):
    """Run one dubbing pipeline until cancelled. mic_dev: translate this microphone instead of
    the system / app audio (no ducking, no source following)."""
    from google import genai

    ctx = ctx or DEFAULT
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not keypool.parse(key):
        sys.exit("Set GEMINI_API_KEY (env var or .env file). Several keys may be given, separated by commas.")
    pool = keypool.get_pool(key)
    if len(pool) > 1:
        ctx.log(f"Using {len(pool)} API keys (switching when one hits its limit)")

    loop = asyncio.get_running_loop()
    q = asyncio.Queue(maxsize=50)  # ~2.5 s of audio (more while reconnecting is dropped, oldest first)
    player = Player(pa, out_dev, max_speed=getattr(args, "max_speed", 1.3))
    player.gain = getattr(args, "dub_volume", 1.0)
    player.muted = getattr(args, "muted", False)
    subs_only = getattr(args, "subs_only", False)  # text only: the dub audio is received but not played
    ctx.stats.update(player=player, sent=0.0, recv=0.0, onset=None, resumed=0)
    ctx.resume_handle = None
    if mic_dev is not None:
        src = MicSource(pa, mic_dev, loop, q)
        ducker = None
    else:
        src = Source(pa, cap_dev, loop, q, follow, out_dev["name"], app)
        ducker = Ducker(player, src, args.duck) if (0 < args.duck < 1 and not subs_only) else None
    ctx.log(f"Capturing: {src.name}\nPlaying to: {out_dev['name']}\nCtrl+C to stop.\n")

    try:
        await keep_connected(pool, args, q, None if subs_only else player, ctx)
    finally:
        if ducker:
            ducker.close()
        src.close()
        player.close()
        ctx.stats["player"] = None


# --------------------------------------------------------------------------
# helpers for the GUI: API check and voice preview
# --------------------------------------------------------------------------
def make_client(key):
    """A client for one key (if `key` holds several, the first)."""
    from google import genai

    return genai.Client(api_key=keypool.first(key), http_options={"api_version": "v1beta"})


_clients = {}


def client_for(key):
    """make_client(), one per key for the whole process."""
    if key not in _clients:
        _clients[key] = make_client(key)
    return _clients[key]


async def _test_connection(key, model, lang):
    from google.genai import types

    client = make_client(key)
    cfg = types.LiveConnectConfig(response_modalities=["AUDIO"],
                                  translation_config=types.TranslationConfig(target_language_code=lang))
    t0 = time.monotonic()
    async with client.aio.live.connect(model=model, config=cfg):
        return time.monotonic() - t0


def _test_one(key, model, lang, timeout):
    try:
        secs = asyncio.run(asyncio.wait_for(_test_connection(key, model, lang), timeout))
        keypool.tested(key)  # works: clear any rest it was on
        return True, f"connected to {model} in {secs:.1f}s"
    except asyncio.TimeoutError:
        return False, "timed out (network / firewall / VPN?)"
    except Exception as e:
        keypool.tested(key, e)
        msg = str(e)
        if "API key" in msg or "API_KEY" in msg or "401" in msg or "403" in msg:
            return False, "invalid API key or no access: " + msg[:200]
        if "404" in msg or "not found" in msg.lower():
            return False, f"model {model} not available for this key: " + msg[:200]
        return False, f"{type(e).__name__}: {msg[:250]}"


def test_connection(key, model="gemini-4-live-translate", lang="fa", timeout=15):
    """Open (and close) one Live session without sending audio. With several keys every key is
    tested. Returns (ok, message): ok when at least one key works."""
    keys = keypool.parse(key)
    if not keys:
        return False, "no API key"
    if len(keys) == 1:
        return _test_one(keys[0], model, lang, timeout)
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(min(8, len(keys))) as ex:  # all keys at once
        res = list(zip(keys, ex.map(lambda k: _test_one(k, model, lang, timeout), keys)))
    res = [(k, ok, m) for k, (ok, m) in res]
    good = sum(1 for _, ok, _ in res if ok)
    detail = "; ".join(f"{keypool.mask(k)}: {'OK' if ok else m}" for k, ok, m in res)
    return good > 0, f"{good}/{len(keys)} keys work - {detail}"


def sapi_speech(text, rate=IN_RATE):
    """Synthesize `text` with Windows' built-in English voice. Returns 16 kHz mono int16 PCM."""
    import tempfile
    import wave

    import comtypes
    import comtypes.client as cc

    comtypes.CoInitialize()
    path = os.path.join(tempfile.gettempdir(), f"dub_preview_{os.getpid()}.wav")
    voice = cc.CreateObject("SAPI.SpVoice", dynamic=True)
    for v in voice.GetVoices():  # prefer an English voice
        try:
            if "english" in v.GetDescription().lower():
                voice.Voice = v
                break
        except Exception:
            pass
    fmt = cc.CreateObject("SAPI.SpAudioFormat", dynamic=True)
    fmt.Type = 18  # SAFT16kHz16BitMono
    stream = cc.CreateObject("SAPI.SpFileStream", dynamic=True)
    stream.Format = fmt
    stream.Open(path, 3, False)  # SSFMCreateForWrite
    voice.AudioOutputStream = stream
    voice.Speak(text, 0)
    stream.Close()
    with wave.open(path, "rb") as w:
        pcm = w.readframes(w.getnframes())
    try:
        os.remove(path)
    except OSError:
        pass
    return pcm


PREVIEW_TEXT = ("Hello! This is a short preview of the voice that will speak the translation. "
                "I hope you enjoy watching your videos with it.")


async def _preview(key, model, lang, voice, pcm):
    from google.genai import types

    args = argparse.Namespace(lang=lang, voice=voice or None, keep_english=False, keep=None, style=None,
                              instruction=None, glossary=None)
    client = make_client(key)
    out = bytearray()
    async with client.aio.live.connect(model=model, config=build_config(args)) as session:
        step = int(IN_RATE * 0.1) * 2
        for i in range(0, len(pcm), step):
            await session.send_realtime_input(audio=types.Blob(data=pcm[i:i + step], mime_type=f"audio/pcm;rate={IN_RATE}"))
            await asyncio.sleep(0.1)
        silence = bytes(step)
        for _ in range(10):  # a second of silence lets the model finish the sentence
            await session.send_realtime_input(audio=types.Blob(data=silence, mime_type=f"audio/pcm;rate={IN_RATE}"))
            await asyncio.sleep(0.1)
        await session.send_realtime_input(audio_stream_end=True)
        async def collect():
            silent = 0.0  # seconds of streamed silence since the voice last spoke
            while True:  # receive() ends after each turn; keep re-entering it
                async for msg in session.receive():
                    sc = msg.server_content
                    if sc and sc.model_turn:
                        for part in sc.model_turn.parts or []:
                            if part.inline_data and part.inline_data.data:
                                d = part.inline_data.data
                                a = np.frombuffer(d, np.int16).astype(np.float32)
                                if a.size and float(np.sqrt(np.mean(a * a))) >= 60:
                                    out.extend(d)
                                    silent = 0.0
                                elif out:  # the model streams silence after speech: stop after 1.5 s of it
                                    silent += len(d) / 2 / OUT_RATE
                                    if silent > 1.5:
                                        return
                                    out.extend(d)
                    if sc and getattr(sc, "turn_complete", False) and out:
                        return

        try:
            await asyncio.wait_for(collect(), 25)
        except asyncio.TimeoutError:
            pass
    return bytes(out)


def preview_voice(key, voice, lang="fa", model="gemini-4-live-translate", out_device=None, timeout=40):
    """Speak a short English sample through the translate model with `voice` and play the result.
    Uses a few seconds of API audio. Returns (ok, message)."""
    try:
        pcm = sapi_speech(PREVIEW_TEXT)
    except Exception as e:
        return False, f"could not synthesize the sample (Windows speech): {e}"
    try:
        out = asyncio.run(asyncio.wait_for(_preview(key, model, lang, voice, pcm), timeout))
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:250]}"
    if not out:
        return False, "the model returned no audio"
    pa = pyaudio.PyAudio()
    try:
        dev = pick(output_devices(pa), out_device) if out_device else None
        if dev is None:
            host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            dev = pa.get_device_info_by_index(host["defaultOutputDevice"])
        p = Player(pa, dev, max_speed=1.0)
        p.play(out)
        while p.active():
            time.sleep(0.1)
        p.close()
    finally:
        pa.terminate()
    return True, f"played {len(out) / 2 / OUT_RATE:.1f}s preview of voice {voice or '(default)'}"


def selftest(pa, cap_dev, seconds=5):
    """Capture a few seconds of system audio and print levels. No API needed."""
    loop = asyncio.new_event_loop()
    q = asyncio.Queue()
    cap = Capture(pa, cap_dev, loop, q)
    print(f"Capturing {seconds}s from {cap_dev['name']} - play something now...")
    end = time.time() + seconds
    n = 0
    peak = 0.0
    while time.time() < end:
        loop.run_until_complete(asyncio.sleep(0.1))
        while not q.empty():
            a = np.frombuffer(q.get_nowait(), np.int16).astype(np.float32)
            n += a.size
            peak = max(peak, float(np.sqrt(np.mean(a * a))))
    cap.close()
    print(f"Got {n / IN_RATE:.1f}s of 16 kHz mono audio, peak RMS {peak:.0f} "
          f"({'OK' if peak > 50 else 'silent - is something playing on that device?'})")


def resolve_devices(pa, args):
    """Pick capture + playback devices from args (SystemExit on a bad name)."""
    if args.app and not resolve_app(args.app):
        sys.exit(f"No running app matches '{args.app}'. Try --list-apps.")
    cap_dev = pick(loopback_devices(pa), args.source) or pa.get_default_wasapi_loopback()
    out_dev = pick(output_devices(pa), args.out_device)
    if out_dev is None:
        host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        out_dev = pa.get_device_info_by_index(host["defaultOutputDevice"])
    if not args.app and cap_dev["name"].replace(" [Loopback]", "") == out_dev["name"]:
        print("WARNING: the dub is playing on the same device being captured -> feedback loop.\n"
              "         Use --out-device with another device (e.g. headphones) or --source.\n")
    return cap_dev, out_dev


def main():
    ap = argparse.ArgumentParser(description="Live Persian dubbing of system audio with Gemini 4 Live Translate")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="capture 5 s and print levels (no API key)")
    ap.add_argument("--app", help="capture only this app, by name substring (e.g. chrome, vlc, firefox)")
    ap.add_argument("--list-apps", action="store_true", help="show running apps you can capture")
    ap.add_argument("--source", help="capture source: index or name substring (default: default speakers' loopback)")
    ap.add_argument("--out-device", help="where to play the dub: index or name substring (default: default output)")
    ap.add_argument("--model", default="gemini-4-live-translate")
    ap.add_argument("--lang", default="fa", help="target language code (default fa = Persian)")
    ap.add_argument("--style", choices=sorted(STYLES), help="tone preset for Persian: " + ", ".join(sorted(STYLES)))
    ap.add_argument("--instruction", help="extra translation instructions (free text, ideally in the target language)")
    ap.add_argument("--keep", help="comma-separated terms that must never be translated, e.g. Antigravity,GitHub")
    ap.add_argument("--no-pron-rules", dest="pronunciation", action="store_false",
                    help="don't add the pronunciation rules (Persian ezafe/numbers, English names as English speakers say them)")
    ap.add_argument("--no-keep-english", dest="keep_english", action="store_false",
                    help="translate everything, including app/product names and technical terms")
    ap.add_argument("--voice", help="preset voice name, e.g. Kore (default: model's voice replication)")
    ap.add_argument("--gate", type=float, default=100.0,
                    help="RMS below this counts as silence and is not sent (0 = send everything)")
    ap.add_argument("--hangover", type=float, default=1.0,
                    help="seconds to keep sending after speech stops; the model needs this audio to "
                         "finish the last words of a sentence; sending also continues while the dub speaks (default 1)")
    ap.add_argument("--duck", type=float, default=0.2,
                    help="volume of the original while the dub speaks, 0-1 (1 = no ducking, default 0.2)")
    ap.add_argument("--max-speed", type=float, default=1.3,
                    help="max playback speed-up when the dub falls behind (1 = never speed up, default 1.3)")
    ap.add_argument("--preroll", type=float, default=0.3, help="seconds of audio kept before speech starts")
    ap.add_argument("--no-text", dest="show_text", action="store_false", help="hide transcripts")
    ap.add_argument("--volume", dest="dub_volume", type=float, default=1.0, help="dub volume 0-2 (default 1)")
    ap.add_argument("--subs-only", action="store_true", help="show the translation as text only, don't play the dub")
    ap.add_argument("--no-vad", dest="vad", action="store_false",
                    help="detect speech by level only (default: Silero VAD, which skips music and noise)")
    ap.add_argument("--no-resume", dest="resume", action="store_false",
                    help="don't use session resumption (reconnects then lose the conversation context)")
    ap.add_argument("--mic", help="translate this microphone (index or name substring) instead of system audio; "
                                  "play it on --out-device, e.g. a virtual cable for calls")
    ap.add_argument("--list-mics", action="store_true", help="show microphones / recording inputs")
    args = ap.parse_args()

    n = restore_ducked_volumes()
    if n:
        print(f"[duck] restored the volume of {n} app(s) left lowered by a previous run")
    pa = pyaudio.PyAudio()
    try:
        if args.list_devices:
            return list_devices(pa)
        if args.list_apps:
            return list_apps()
        if args.list_mics:
            for d in input_devices(pa):
                print(f"  [{d['index']:>3}] {d['name']}  ({int(d['defaultSampleRate'])} Hz, {d['maxInputChannels']} ch)")
            return
        if args.mic:
            mic = pick(input_devices(pa), args.mic)
            out_dev = pick(output_devices(pa), args.out_device) if args.out_device else None
            if out_dev is None:
                host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                out_dev = pa.get_device_info_by_index(host["defaultOutputDevice"])
            args.duck = 1.0
            return asyncio.run(main_async(args, pa, None, out_dev, follow=False, mic_dev=mic))
        cap_dev, out_dev = resolve_devices(pa, args)
        if args.selftest:
            return selftest(pa, cap_dev)
        asyncio.run(main_async(args, pa, cap_dev, out_dev, follow=args.source is None, app=args.app))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        pa.terminate()


if __name__ == "__main__":
    main()
