"""Windows helpers: start with Windows (HKCU Run key) and a single running instance.

A second start of the app does not open a second window (which would fight the first one over the
hotkeys and settings.json): it signals the running instance to show its window, then exits.
"""
import ctypes
import os
import subprocess
import sys
import threading

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "PersianLiveDubber"
_MUTEX = "Local\\PersianLiveDubber.SingleInstance"
_EVENT = "Local\\PersianLiveDubber.Show"
ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0

_k32 = ctypes.windll.kernel32
_k32.CreateMutexW.restype = ctypes.c_void_p
_k32.CreateEventW.restype = ctypes.c_void_p
_k32.OpenEventW.restype = ctypes.c_void_p


def launch_command(minimized=True):
    """Command line that starts this app (the .exe, or pythonw + gui.py when run from source)."""
    if getattr(sys, "frozen", False):
        cmd = f'"{sys.executable}"'
    else:
        exe = sys.executable
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        gui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui.py")
        cmd = f'"{w if os.path.isfile(w) else exe}" "{gui}"'
    return cmd + (" --minimized" if minimized else "")


def autostart_enabled(name=APP_NAME):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, name)
            return True
    except OSError:
        return False


def set_autostart(on, minimized=True, name=APP_NAME):
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, launch_command(minimized))
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass


class SingleInstance:
    """first = SingleInstance(); if not first.ok: first.signal_other() and exit.
    The first instance calls listen(callback) to be told when someone else started."""

    def __init__(self):
        self.mutex = _k32.CreateMutexW(None, False, _MUTEX)
        self.ok = ctypes.GetLastError() != ERROR_ALREADY_EXISTS
        self.event = None

    def signal_other(self):
        h = _k32.OpenEventW(0x0002, False, _EVENT)  # EVENT_MODIFY_STATE
        if h:
            _k32.SetEvent(ctypes.c_void_p(h))
            _k32.CloseHandle(ctypes.c_void_p(h))
            return True
        return False

    def listen(self, callback):
        self.event = _k32.CreateEventW(None, False, False, _EVENT)  # auto-reset

        def loop():
            while True:
                if _k32.WaitForSingleObject(ctypes.c_void_p(self.event), 0xFFFFFFFF) == WAIT_OBJECT_0:
                    try:
                        callback()
                    except Exception:
                        pass

        threading.Thread(target=loop, daemon=True, name="single-instance").start()


def open_path(path):
    try:
        os.startfile(path)
    except OSError:
        pass


def reveal(path):
    """Open Explorer with the file selected."""
    try:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    except OSError:
        pass
