"""Recursive Drive folder enumeration (iterative, cancellable, handles thousands of items)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.core.drive_client import FOLDER_MIME, SHORTCUT_MIME, DriveClient, is_native
from app.core.job_control import JobControl
from app.core.public_link_resolver import Resolution


@dataclass
class ScanEntry:
    id: str
    name: str
    rel_path: str
    is_folder: bool
    mime: str = ""
    size: int = 0
    md5: str = ""
    resource_key: str = ""
    skip_reason: str = ""

    @property
    def parent(self) -> str:
        return self.rel_path.rpartition("/")[0]

    @property
    def transferable(self) -> bool:
        return not self.skip_reason


@dataclass
class ScanResult:
    entries: list[ScanEntry] = field(default_factory=list)

    @property
    def files(self) -> list[ScanEntry]:
        return [e for e in self.entries if not e.is_folder]

    @property
    def folders(self) -> list[ScanEntry]:
        return [e for e in self.entries if e.is_folder]

    @property
    def total_bytes(self) -> int:
        return sum(e.size for e in self.files if e.transferable)

    @property
    def skipped(self) -> list[ScanEntry]:
        return [e for e in self.entries if e.skip_reason]


def _entry_from_meta(meta: dict[str, Any], rel_path: str) -> ScanEntry:
    mime = meta.get("mimeType", "")
    caps = meta.get("capabilities") or {}
    skip = ""
    if mime == SHORTCUT_MIME:
        skip = "Shortcut (not followed)"
    elif mime != FOLDER_MIME:
        can_copy = bool(caps.get("canCopy", True)) and not meta.get("copyRequiresWriterPermission", False)
        can_dl = bool(caps.get("canDownload", True))
        if not can_copy and not can_dl:
            skip = "Download/copy disabled by owner"
        elif is_native(mime) and not can_copy:
            skip = "Google-native file; copy disabled by owner"
    return ScanEntry(
        id=meta["id"],
        name=meta.get("name", meta["id"]),
        rel_path=rel_path,
        is_folder=mime == FOLDER_MIME,
        mime=mime,
        size=int(meta.get("size") or 0),
        md5=meta.get("md5Checksum", ""),
        resource_key=meta.get("resourceKey", ""),
        skip_reason=skip,
    )


class FolderScanner:
    def __init__(self, client: DriveClient) -> None:
        self.client = client

    def scan(
        self,
        root: Resolution,
        *,
        control: JobControl | None = None,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> ScanResult:
        """Return every entry under ``root`` (parents always precede children)."""
        result = ScanResult()
        root_entry = _entry_from_meta(root.meta, root.name)
        root_entry.id = root.meta["id"]
        result.entries.append(root_entry)
        if not root.is_folder:
            return result
        stack: list[tuple[str, str, str]] = [
            (root_entry.id, root_entry.rel_path, root_entry.resource_key or root.link.resource_key)
        ]
        files = folders = 0
        while stack:
            if control is not None:
                control.check()
            folder_id, base, key = stack.pop(0)
            children = list(self.client.list_children(folder_id, resource_key=key or None))
            for meta in children:
                entry = _entry_from_meta(meta, f"{base}/{meta.get('name', meta['id'])}")
                result.entries.append(entry)
                if entry.is_folder:
                    folders += 1
                    stack.append((entry.id, entry.rel_path, entry.resource_key))
                else:
                    files += 1
            if on_progress:
                on_progress(files, folders)
        return result
