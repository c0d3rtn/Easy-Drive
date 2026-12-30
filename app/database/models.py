"""Plain data models mirroring database rows."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, fields
from typing import Any, TypeVar

T = TypeVar("T")

# Job kinds
KIND_DRIVE_COPY = "drive_copy"  # public link -> my Drive
KIND_UPLOAD = "local_to_drive"  # local files/folders -> my Drive
KIND_DOWNLOAD = "drive_to_local"  # Drive link / account -> local folder

# Job statuses
QUEUED, RUNNING, PAUSED, COMPLETED, FAILED, CANCELLED = (
    "queued",
    "running",
    "paused",
    "completed",
    "failed",
    "cancelled",
)
ACTIVE_STATUSES = (QUEUED, RUNNING, PAUSED)
FINISHED_STATUSES = (COMPLETED, FAILED, CANCELLED)

# Item statuses
PENDING, DONE, SKIPPED, ITEM_FAILED, ITEM_RUNNING = "pending", "done", "skipped", "failed", "running"


def _build(cls: type[T], row: sqlite3.Row) -> T:
    names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    columns = row.keys()
    return cls(**{k: row[k] for k in columns if k in names})  # type: ignore[call-arg]


@dataclass
class Account:
    id: int
    email: str
    display_name: str = ""
    token_blob: bytes = b""
    is_default: int = 0
    created_at: float = 0.0

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Account:
        return _build(cls, row)


@dataclass
class Job:
    id: int
    kind: str
    title: str
    status: str
    mode: str = "auto"
    source: str = ""
    source_id: str = ""
    resource_key: str = ""
    account_id: int | None = None
    dest_folder_id: str = "root"
    dest_label: str = ""
    local_dir: str = ""
    total_files: int = 0
    total_bytes: int = 0
    done_files: int = 0
    done_bytes: int = 0
    failed_files: int = 0
    method: str = ""
    error: str = ""
    archived: int = 0
    created_at: float = 0.0
    started_at: float | None = None
    finished_at: float | None = None
    active_seconds: float = 0.0
    delete_local: int = 0

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Job:
        return _build(cls, row)

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def progress(self) -> float:
        if self.total_bytes > 0:
            return min(1.0, self.done_bytes / self.total_bytes)
        if self.total_files > 0:
            return min(1.0, self.done_files / self.total_files)
        return 1.0 if self.status == COMPLETED else 0.0


@dataclass
class JobItem:
    id: int
    job_id: int
    rel_path: str
    name: str
    is_folder: int = 0
    source_id: str = ""
    resource_key: str = ""
    mime: str = ""
    size: int = 0
    md5: str = ""
    local_path: str = ""
    status: str = PENDING
    bytes_done: int = 0
    dest_id: str = ""
    resume_uri: str = ""
    method: str = ""
    error: str = ""
    attempts: int = 0

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> JobItem:
        return _build(cls, row)


@dataclass
class NewItem:
    """Item to insert when a job is created."""

    rel_path: str
    name: str
    is_folder: bool = False
    source_id: str = ""
    resource_key: str = ""
    mime: str = ""
    size: int = 0
    md5: str = ""
    local_path: str = ""
    status: str = PENDING
    error: str = ""

    def as_params(self, job_id: int) -> tuple[Any, ...]:
        return (
            job_id,
            self.rel_path,
            self.name,
            int(self.is_folder),
            self.source_id,
            self.resource_key,
            self.mime,
            self.size,
            self.md5,
            self.local_path,
            self.status,
            self.error,
        )


@dataclass
class ErrorLogEntry:
    id: int
    ts: float
    level: str
    message: str
    detail: str = ""
    job_id: int | None = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> ErrorLogEntry:
        return _build(cls, row)
