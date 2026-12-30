"""Native Windows integration for the frameless main window.

The window keeps the real Win32 frame styles (WS_THICKFRAME / WS_CAPTION) but removes the visible
non-client area in WM_NCCALCSIZE. That way Windows still provides: edge/corner resizing, aero snap
(drag to edge, Win+Arrows), minimise/maximise animations, the system menu and the drop shadow, while
DriveFlow draws its own title bar. Resizing and caption hit-testing are answered in WM_NCHITTEST.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication

if TYPE_CHECKING:
    from app.ui.components.title_bar import CustomTitleBar

logger = logging.getLogger(__name__)

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
HTCLIENT, HTCAPTION = 1, 2
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT = 10, 11, 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
GWL_STYLE = -16
WS_CAPTION, WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00C00000, 0x00040000, 0x00020000, 0x00010000
SWP_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020  # NOSIZE NOMOVE NOZORDER NOACTIVATE FRAMECHANGED
SM_CXSIZEFRAME, SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 32, 33, 92
RESIZE_BORDER = 6  # logical px
CORNER = 12


class _NcCalcSizeParams(ctypes.Structure):
    _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]


class _Margins(ctypes.Structure):
    _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]


def is_native_windows() -> bool:
    return sys.platform == "win32" and QGuiApplication.platformName() == "windows"


def needs_painted_corners() -> bool:
    """Windows 11 rounds windows natively; older Windows needs a translucent window that we clip."""
    return is_native_windows() and sys.getwindowsversion().build < 22000  # type: ignore[attr-defined]


class FramelessMixin:
    """Mix into a QMainWindow that has a ``titlebar`` attribute exposing ``is_caption_at`` and height."""

    titlebar: CustomTitleBar
    _native_ready = False

    # -- setup -----------------------------------------------------------------------------
    def install_native_frame(self) -> None:
        """Call once after the native window exists (e.g. from showEvent)."""
        if self._native_ready or not is_native_windows():
            return
        try:
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            hwnd = wintypes.HWND(int(self.winId()))  # type: ignore[attr-defined]
            user32.GetWindowLongPtrW.restype = ctypes.c_longlong
            user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.SetWindowLongPtrW.restype = ctypes.c_longlong
            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
            style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
            user32.SetWindowLongPtrW(
                hwnd, GWL_STYLE, style | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
            )
            user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FLAGS)
            dwm = ctypes.windll.dwmapi  # type: ignore[attr-defined]
            if not needs_painted_corners():  # the DWM frame would fill the clipped corners
                dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(_Margins(1, 1, 1, 1)))  # drop shadow
            round_corners = ctypes.c_int(2)  # DWMWCP_ROUND (Windows 11; ignored elsewhere)
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(round_corners), 4)
            self._native_ready = True
        except Exception:
            logger.exception("Could not install the native window frame; falling back to Qt behaviour")

    # -- messages --------------------------------------------------------------------------
    def nativeEvent(self, eventType, message):  # type: ignore[no-untyped-def]  # noqa: N802
        if self._native_ready and bytes(eventType) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_NCCALCSIZE and msg.wParam:
                self._on_nccalcsize(msg)
                return True, 0
            if msg.message == WM_NCHITTEST:
                return True, self._hit_test(msg)
        return super().nativeEvent(eventType, message)  # type: ignore[misc]

    def _frame_thickness(self, hwnd: int) -> int:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        try:
            dpi = user32.GetDpiForWindow(wintypes.HWND(hwnd))
            return int(
                user32.GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi)
                + user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
            )
        except (AttributeError, OSError):
            return int(user32.GetSystemMetrics(SM_CXSIZEFRAME) + user32.GetSystemMetrics(SM_CXPADDEDBORDER))

    def _on_nccalcsize(self, msg: wintypes.MSG) -> None:
        """Client area = whole window; when maximised, trim the off-screen resize frame."""
        if not ctypes.windll.user32.IsZoomed(wintypes.HWND(msg.hWnd)):  # type: ignore[attr-defined]
            return
        params = _NcCalcSizeParams.from_address(msg.lParam)
        f = self._frame_thickness(int(msg.hWnd or 0))
        rect = params.rgrc[0]
        rect.left += f
        rect.right -= f
        rect.top += f
        rect.bottom -= f

    def _hit_test(self, msg: wintypes.MSG) -> int:
        x = ctypes.c_short(msg.lParam & 0xFFFF).value
        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        rect = wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(msg.hWnd), ctypes.byref(rect))
        dpr = float(self.devicePixelRatioF())  # type: ignore[attr-defined]
        lx, ly = (x - rect.left) / dpr, (y - rect.top) / dpr
        w, h = (rect.right - rect.left) / dpr, (rect.bottom - rect.top) / dpr
        if not user32.IsZoomed(wintypes.HWND(msg.hWnd)):
            left, right = lx < RESIZE_BORDER, lx >= w - RESIZE_BORDER
            top, bottom = ly < RESIZE_BORDER, ly >= h - RESIZE_BORDER
            c = CORNER
            if (left and ly < c) or (top and lx < c):
                return HTTOPLEFT
            if (right and ly < c) or (top and lx >= w - c):
                return HTTOPRIGHT
            if (left and ly >= h - c) or (bottom and lx < c):
                return HTBOTTOMLEFT
            if (right and ly >= h - c) or (bottom and lx >= w - c):
                return HTBOTTOMRIGHT
            if left:
                return HTLEFT
            if right:
                return HTRIGHT
            if top:
                return HTTOP
            if bottom:
                return HTBOTTOM
        tb = self.titlebar
        if ly < tb.height() and tb.is_caption_at(QPoint(int(lx), int(ly))):
            return HTCAPTION
        return HTCLIENT
