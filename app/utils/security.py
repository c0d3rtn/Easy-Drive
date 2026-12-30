"""Windows DPAPI protection for OAuth tokens (per-user, no password handling)."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_Blob, ctypes.Array]:  # type: ignore[type-arg]
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _call(fn_name: str, data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("DPAPI token protection is only available on Windows.")
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    blob_in, _keep = _blob(data)
    blob_out = _Blob()
    fn = getattr(crypt32, fn_name)
    if fn_name == "CryptProtectData":
        ok = fn(ctypes.byref(blob_in), "DriveFlow", None, None, None, 0, ctypes.byref(blob_out))
    else:
        ok = fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"{fn_name} failed (error {ctypes.GetLastError()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect(data: bytes) -> bytes:
    """Encrypt bytes for the current Windows user."""
    return _call("CryptProtectData", data)


def unprotect(blob: bytes) -> bytes:
    """Decrypt bytes previously produced by :func:`protect` for the same user."""
    return _call("CryptUnprotectData", blob)
