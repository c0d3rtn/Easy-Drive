"""Launch-at-login via the per-user Run registry key (no admin rights)."""

from __future__ import annotations

import os
import sys

_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NAME = "DriveFlow"


def _command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    return f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}" --minimized'


def set_launch_at_startup(enabled: bool) -> bool:
    """Returns True on success. No-op (False) on non-Windows."""
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, _NAME, 0, winreg.REG_SZ, _command())
            else:
                try:
                    winreg.DeleteValue(key, _NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def is_launch_at_startup() -> bool:
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _KEY) as key:
            winreg.QueryValueEx(key, _NAME)
            return True
    except OSError:
        return False
