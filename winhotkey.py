"""System-wide hotkeys via RegisterHotKey, on a dedicated thread with its own message loop
(hotkeys belong to the thread that registered them). Callbacks run on that thread, so the GUI
must hand them over to Tk (e.g. through a queue)."""
import ctypes
import threading
from ctypes import wintypes

MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
NAMED = {"space": 0x20, "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "pause": 0x13, "home": 0x24, "end": 0x23,
         "pgup": 0x21, "pgdn": 0x22, "insert": 0x2D, "delete": 0x2E, "up": 0x26, "down": 0x28,
         "left": 0x25, "right": 0x27}


def parse(combo):
    """'ctrl+alt+d' -> (mods, vk). Raises ValueError on a bad combo."""
    mods, vk = 0, None
    for part in [p.strip().lower() for p in combo.split("+") if p.strip()]:
        if part in MODS:
            mods |= MODS[part]
        elif part in NAMED:
            vk = NAMED[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x6F + int(part[1:])
        else:
            raise ValueError(f"unknown key '{part}'")
    if vk is None:
        raise ValueError("no key")
    return mods, vk


class Hotkeys(threading.Thread):
    def __init__(self, combos, callback, on_error=None):
        """combos: {name: 'ctrl+alt+d'}; callback(name) on press; on_error(name, message)."""
        super().__init__(daemon=True)
        self.combos, self.callback, self.on_error = combos, callback, on_error
        self.tid = None
        self.ready = threading.Event()

    def run(self):
        u = ctypes.windll.user32
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        ids = {}
        for i, (name, combo) in enumerate(self.combos.items(), start=1):
            if not combo:
                continue
            try:
                mods, vk = parse(combo)
            except ValueError as e:
                self.on_error and self.on_error(name, f"{combo}: {e}")
                continue
            if u.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                ids[i] = name
            else:
                self.on_error and self.on_error(name, f"{combo} is already used by another program")
        self.ready.set()
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in ids:
                try:
                    self.callback(ids[msg.wParam])
                except Exception:
                    pass
        for i in ids:
            u.UnregisterHotKey(None, i)

    def stop(self):
        self.ready.wait(1)
        if self.tid:
            ctypes.windll.user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)
        self.join(timeout=1)
