"""Typed application settings persisted in SQLite."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import QObject, Signal

from app.database.repository import Repository
from app.utils.paths import app_data_dir

DEFAULTS: dict[str, Any] = {
    "theme": "system",  # light | dark | system
    "sidebar_expanded": False,
    "default_account_id": 0,
    "default_dest_folder_id": "root",
    "default_dest_folder_name": "My Drive",
    "max_concurrent": 4,
    "max_retries": 5,
    "retry_backoff": 1.0,
    "temp_dir": "",
    "rclone_path": "",
    "use_rclone": False,
    "start_with_windows": False,
    "resume_on_start": True,
    "duplicate_policy": "skip",  # skip | keep_both
    "stream_strategy": "pipe",  # pipe | spool
    "transfer_mode": "auto",  # auto | server | stream
    "chunk_mb": 8,
}


class SettingsService(QObject):
    changed = Signal(str)

    def __init__(self, repo: Repository) -> None:
        super().__init__()
        self._repo = repo

    def get(self, key: str) -> Any:
        default = DEFAULTS[key]
        raw = self._repo.get_setting(key)
        if raw is None:
            return default
        try:
            value = json.loads(raw)
        except ValueError:
            return default
        return type(default)(value) if isinstance(default, (bool, int, float, str)) else value

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        self._repo.set_setting(key, json.dumps(value))
        self.changed.emit(key)

    def temp_dir(self):  # type: ignore[no-untyped-def]
        from pathlib import Path

        custom = self.get("temp_dir")
        path = Path(custom) if custom else app_data_dir() / "tmp"
        path.mkdir(parents=True, exist_ok=True)
        return path
