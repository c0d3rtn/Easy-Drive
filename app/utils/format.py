"""Human-readable formatting helpers."""

from __future__ import annotations

import re
import time

_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def fmt_size(n: float | None) -> str:
    if n is None or n < 0:
        return "—"
    value = float(n)
    for unit in _UNITS:
        if value < 1024 or unit == _UNITS[-1]:
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} PB"


def fmt_speed(bps: float) -> str:
    return "—" if bps <= 0 else f"{fmt_size(bps)}/s"


def fmt_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {sec:02d}s"
    return f"{sec}s"


def fmt_eta(remaining_bytes: float, bps: float) -> str:
    if bps <= 0 or remaining_bytes <= 0:
        return "—"
    return fmt_duration(remaining_bytes / bps)


def fmt_datetime(ts: float | None) -> str:
    if not ts:
        return "—"
    return time.strftime("%b %d, %Y  %H:%M", time.localtime(ts))


_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def safe_filename(name: str) -> str:
    """Make a single path component safe on Windows (no traversal, reserved names, bad chars)."""
    cleaned = _BAD_CHARS.sub("_", name).strip().rstrip(". ")
    if cleaned in ("", ".", ".."):
        cleaned = "_"
    if cleaned.split(".")[0].upper() in _RESERVED:
        cleaned = "_" + cleaned
    return cleaned[:200]


def plural(n: int, word: str) -> str:
    return f"{n:,} {word}" + ("" if n == 1 else "s")
