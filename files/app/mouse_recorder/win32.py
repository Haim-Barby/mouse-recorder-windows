"""Thin ctypes wrapper around the few Win32 calls the recorder needs.

Import-safe on every platform: nothing touches ``ctypes.WinDLL`` until
:func:`load_api` is called, and that raises ``RuntimeError`` off Windows.  Tests
inject mock DLL objects into :class:`Win32Api` directly.

Deliberately NOT used: keyboard hooks, low-level mouse hooks, window-title or
process queries, screen capture.  The only pointer call is ``GetCursorPos``.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
PROCESS_PER_MONITOR_DPI_AWARE = 2
MONITOR_DEFAULTTONEAREST = 2
MDT_EFFECTIVE_DPI = 0
SPI_GETMOUSE = 0x0003
SPI_GETMOUSESPEED = 0x0070
SPI_GETWHEELSCROLLLINES = 0x0068
SM_SWAPBUTTON = 23
CSIDL_STARTUP = 0x0007
CSIDL_DESKTOPDIRECTORY = 0x0010
ERROR_ALREADY_EXISTS = 183
MONITORINFOF_PRIMARY = 1


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                ("dwFlags", wintypes.DWORD)]


class Win32Api:
    """All Win32 access goes through an instance of this class (mockable)."""

    def __init__(self, user32, shcore=None, kernel32=None, winmm=None, shell32=None):
        self.user32, self.shcore, self.kernel32 = user32, shcore, kernel32
        self.winmm, self.shell32 = winmm, shell32
        self.awareness = "unaware"
        self._mutex = None

    # -- DPI ----------------------------------------------------------------------
    def set_dpi_awareness(self) -> str:
        """Per-monitor v2 if possible, so GetCursorPos returns physical pixels everywhere."""
        try:
            if self.user32.SetProcessDpiAwarenessContext(
                    ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)):
                self.awareness = "per_monitor_v2"
                return self.awareness
        except (AttributeError, OSError):
            pass
        try:
            if self.shcore is not None and self.shcore.SetProcessDpiAwareness(
                    PROCESS_PER_MONITOR_DPI_AWARE) == 0:
                self.awareness = "per_monitor"
                return self.awareness
        except (AttributeError, OSError):
            pass
        current = self._query_awareness()      # e.g. already set by an exe manifest
        if current:
            self.awareness = current
            return self.awareness
        try:
            if self.user32.SetProcessDPIAware():
                self.awareness = "system"
        except (AttributeError, OSError):
            pass
        return self.awareness

    def _query_awareness(self):
        """Awareness actually in effect for this thread, or None if it cannot be read."""
        try:
            ctx = self.user32.GetThreadDpiAwarenessContext()
            value = self.user32.GetAwarenessFromDpiAwarenessContext(ctx)
        except (AttributeError, OSError):
            return None
        return {2: "per_monitor", 1: "system"}.get(value if isinstance(value, int) else None)

    def system_scale(self) -> float:
        try:
            return self.user32.GetDpiForSystem() / 96.0
        except (AttributeError, OSError):
            return 1.0

    def monitor_dpi(self, hmon) -> int:
        if self.shcore is not None:
            dx, dy = ctypes.c_uint(), ctypes.c_uint()
            try:
                if self.shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, ctypes.byref(dx),
                                                ctypes.byref(dy)) == 0 and dx.value:
                    return int(dx.value)
            except (AttributeError, OSError):
                pass
        return int(round(96 * self.system_scale()))

    def scale_for_monitor(self, hmon) -> float:
        """Physical-pixel -> DIP divisor for coordinates returned by GetCursorPos."""
        if self.awareness.startswith("per_monitor"):
            return self.monitor_dpi(hmon) / 96.0
        if self.awareness == "system":
            return self.system_scale()
        return 1.0

    # -- pointer ------------------------------------------------------------------
    def get_cursor_pos(self):
        """(x, y) in physical pixels, or None (e.g. secure desktop / locked screen)."""
        pt = POINT()
        if not self.user32.GetCursorPos(ctypes.byref(pt)):
            return None
        return pt.x, pt.y

    def monitor_from_point(self, x: int, y: int):
        return self.user32.MonitorFromPoint(POINT(x, y), MONITOR_DEFAULTTONEAREST)

    # -- metadata (no positions) ----------------------------------------------------
    def monitors(self) -> list[dict]:
        """Size / scale of each display.  Monitor *positions* are intentionally dropped."""
        handles = []
        proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.POINTER(RECT), ctypes.c_void_p) if IS_WINDOWS else None

        def _cb(hmon, hdc, rect, data):
            handles.append(hmon)
            return 1

        try:
            if proto is not None:
                self.user32.EnumDisplayMonitors(None, None, proto(_cb), 0)
            else:   # tests
                self.user32.EnumDisplayMonitors(None, None, _cb, 0)
        except (AttributeError, OSError):
            return []
        out = []
        for i, h in enumerate(handles):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            try:
                self.user32.GetMonitorInfoW(h, ctypes.byref(info))
            except (AttributeError, OSError):
                continue
            w = info.rcMonitor.right - info.rcMonitor.left
            hgt = info.rcMonitor.bottom - info.rcMonitor.top
            dpi = self.monitor_dpi(h)
            out.append({"index": i, "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
                        "dpi": dpi, "scale": round(dpi / 96.0, 4),
                        "physical_width": w, "physical_height": hgt,
                        "logical_width": round(w / (dpi / 96.0), 1),
                        "logical_height": round(hgt / (dpi / 96.0), 1)})
        return out

    def pointer_settings(self) -> dict:
        speed = ctypes.c_int(0)
        mouse = (ctypes.c_int * 3)()
        lines = ctypes.c_uint(0)
        res = {}
        try:
            if self.user32.SystemParametersInfoW(SPI_GETMOUSESPEED, 0, ctypes.byref(speed), 0):
                res["mouse_speed"] = int(speed.value)          # 1..20, Windows default 10
            if self.user32.SystemParametersInfoW(SPI_GETMOUSE, 0, mouse, 0):
                res["mouse_thresholds"] = [int(mouse[0]), int(mouse[1])]
                res["enhance_pointer_precision"] = bool(mouse[2])   # acceleration on/off
            if self.user32.SystemParametersInfoW(SPI_GETWHEELSCROLLLINES, 0, ctypes.byref(lines), 0):
                res["wheel_scroll_lines"] = int(lines.value)
            res["swap_buttons"] = bool(self.user32.GetSystemMetrics(SM_SWAPBUTTON))
            res["double_click_ms"] = int(self.user32.GetDoubleClickTime())
        except (AttributeError, OSError):
            pass
        return res

    # -- process helpers -----------------------------------------------------------
    def begin_timer_resolution(self, ms: int = 1) -> bool:
        try:
            return self.winmm is not None and self.winmm.timeBeginPeriod(ms) == 0
        except (AttributeError, OSError):
            return False

    def end_timer_resolution(self, ms: int = 1) -> None:
        try:
            if self.winmm is not None:
                self.winmm.timeEndPeriod(ms)
        except (AttributeError, OSError):
            pass

    def acquire_single_instance(self, name: str = "Local\\MouseRecorderResearch") -> bool:
        if self.kernel32 is None:
            return True
        self._mutex = self.kernel32.CreateMutexW(None, False, name)
        err = ctypes.get_last_error() if IS_WINDOWS else self.kernel32.GetLastError()
        return err != ERROR_ALREADY_EXISTS

    def special_folder(self, csidl: int):
        if self.shell32 is None:
            return None
        buf = ctypes.create_unicode_buffer(260)
        if self.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
        return None


def load_api() -> Win32Api:
    """Real Win32 API (Windows only)."""
    if not IS_WINDOWS:
        raise RuntimeError("the recorder's Win32 backend only runs on Windows")
    user32 = ctypes.WinDLL("user32", use_last_error=False)
    user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        user32.GetAwarenessFromDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    except AttributeError:
        pass

    def opt(name):
        try:
            return ctypes.WinDLL(name)
        except OSError:
            return None

    shcore = opt("shcore")
    if shcore is not None:
        shcore.GetDpiForMonitor.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                            ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    return Win32Api(user32, shcore, kernel32, opt("winmm"), opt("shell32"))
