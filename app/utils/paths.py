"""Application paths, logging setup and secret redaction."""

from __future__ import annotations

import logging
import os
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

APP_NAME = "DriveFlow"
APP_VERSION = "1.1.0"


def install_dir() -> Path:
    """Folder containing DriveFlow.exe (or the project root when run from source)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_test"
        probe.write_text("ok")
        probe.unlink()
        return True
    except OSError:
        return False


def app_data_dir() -> Path:
    """Portable data folder: ``<folder of DriveFlow.exe>\\data``.

    Everything (database, logs, temp, cache) stays beside the program, nothing is written to the
    C: drive. Override with DRIVEFLOW_DATA_DIR. If the install folder is read-only (e.g. Program
    Files) it falls back to %APPDATA%\\DriveFlow.
    """
    override = os.environ.get("DRIVEFLOW_DATA_DIR")
    if override:
        base = Path(override)
        base.mkdir(parents=True, exist_ok=True)
        return base
    portable = install_dir() / "data"
    if _writable(portable):
        return portable
    base = Path(os.environ.get("APPDATA") or Path.home()) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def temp_dir() -> Path:
    d = app_data_dir() / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def redirect_system_temp() -> None:
    """Make Python/Qt temp files go to <data>/tmp instead of %TEMP% on C:."""
    import tempfile

    d = str(temp_dir())
    tempfile.tempdir = d
    for var in ("TEMP", "TMP", "TMPDIR"):
        os.environ[var] = d


def resource_path(relative: str) -> Path:
    """Locate a bundled resource both from source and from a PyInstaller bundle."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / relative


_SECRET_PATTERNS = [
    re.compile(r"ya29\.[\w\-.]+"),
    re.compile(r"1//[\w\-]{20,}"),
    re.compile(
        r"(?i)(access_token|refresh_token|client_secret|id_token|authorization)(['\"]?\s*[:=]\s*['\"]?)([^'\"\s,}&]+)"
    ),
    re.compile(r"(?i)(bearer\s+)[\w\-.]+"),
    re.compile(r"GOCSPX-[\w\-]+"),
]


def redact(text: str) -> str:
    """Remove token-like substrings from a string."""
    out = _SECRET_PATTERNS[0].sub("[redacted]", text)
    out = _SECRET_PATTERNS[1].sub("[redacted]", out)
    out = _SECRET_PATTERNS[2].sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", out)
    out = _SECRET_PATTERNS[3].sub(lambda m: f"{m.group(1)}[redacted]", out)
    return _SECRET_PATTERNS[4].sub("[redacted]", out)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def log_file() -> Path:
    d = app_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d / "driveflow.log"


def setup_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if any(getattr(h, "_driveflow", False) for h in root.handlers):
        return
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    handlers: list[logging.Handler] = [
        RotatingFileHandler(log_file(), maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(RedactingFilter())
        h._driveflow = True  # type: ignore[attr-defined]
        root.addHandler(h)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("google").setLevel(logging.WARNING)


def load_dotenv() -> None:
    """Minimal .env loader (cwd and app data dir). Existing environment wins."""
    for candidate in (Path.cwd() / ".env", app_data_dir() / ".env"):
        try:
            if not candidate.is_file():
                continue
            for line in candidate.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))
        except OSError:
            continue


def hide_runtime_folder() -> None:
    """Mark PyInstaller's unpack folder (_MEIxxxx, onefile builds) as hidden in Explorer."""
    base = getattr(sys, "_MEIPASS", None)
    if not base or os.name != "nt":
        return
    import ctypes

    attrs = ctypes.windll.kernel32.GetFileAttributesW(str(base))  # type: ignore[attr-defined]
    if attrs != -1:
        # HIDDEN (0x2) | SYSTEM (0x4) keeps it out of sight even with "show hidden files"
        ctypes.windll.kernel32.SetFileAttributesW(str(base), attrs | 0x2 | 0x4)  # type: ignore[attr-defined]
