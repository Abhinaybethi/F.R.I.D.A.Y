"""Read only the foreground Windows window metadata on explicit request."""
from __future__ import annotations

import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class ForegroundWindow:
    title: str
    application: str = ""


def get_foreground_window() -> ForegroundWindow | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        import psutil
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, len(buf))
        title = " ".join(buf.value.split())[:160]
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        try:
            app = psutil.Process(pid.value).name() if pid.value else ""
        except (psutil.Error, OSError):
            app = ""
        return ForegroundWindow(title, app) if title or app else None
    except (OSError, AttributeError, ValueError):
        return None
