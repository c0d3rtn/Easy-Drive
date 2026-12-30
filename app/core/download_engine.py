"""Google Drive → local folder (hierarchy preserving, resumable via ``.dfpart`` files)."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

from app.core.drive_client import EXPORT_FORMATS, DriveClient, is_native
from app.core.job_control import JobControl
from app.core.transfer_engine import METHOD_DOWNLOAD, BaseEngine
from app.core.upload_engine import md5_of
from app.database.models import DONE, SKIPPED, Job, JobItem
from app.utils.errors import DiskSpaceError, DriveFlowError, IntegrityError
from app.utils.format import fmt_size, safe_filename

PART_SUFFIX = ".dfpart"
MIN_FREE = 64 * 1024 * 1024


def local_target(base: Path, rel_path: str) -> Path:
    """Map a Drive relative path to a safe path strictly inside ``base``."""
    parts = [safe_filename(p) for p in rel_path.split("/") if p]
    target = base.joinpath(*parts) if parts else base
    resolved_base = base.resolve()
    if resolved_base not in target.resolve().parents and target.resolve() != resolved_base:
        raise DriveFlowError("Refusing to write outside the destination folder.", detail=str(target))
    return target


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for n in range(1, 10_000):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise DriveFlowError("Could not find a free file name.")


class DownloadEngine(BaseEngine):
    kind = "drive_to_local"

    def default_method(self, job: Job) -> str:
        return METHOD_DOWNLOAD

    def prepare(self, job: Job, client: DriveClient | None) -> None:
        Path(job.local_dir).mkdir(parents=True, exist_ok=True)

    def make_folder(
        self, job: Job, item: JobItem, client: DriveClient | None, folder_map: dict[str, str]
    ) -> None:
        local_target(Path(job.local_dir), item.rel_path).mkdir(parents=True, exist_ok=True)

    def process_item(
        self,
        job: Job,
        item: JobItem,
        client: DriveClient | None,
        folder_map: dict[str, str],
        control: JobControl,
        progress: Callable[[int], None],
    ) -> tuple[str, str]:
        assert client is not None
        base = Path(job.local_dir)
        target = local_target(base, item.rel_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        native = is_native(item.mime)
        if native:
            export = EXPORT_FORMATS.get(item.mime)
            if export is None:
                raise DriveFlowError(f"'{item.name}' is a Google-native type that can't be downloaded.")
            mime, ext = export
            target = target.with_name(target.name + ext)
        elif shutil.disk_usage(target.parent).free < item.size + MIN_FREE:
            raise DiskSpaceError(f"Not enough free disk space for {fmt_size(item.size)}.")

        if target.exists():
            same_size = native or target.stat().st_size == item.size
            if (
                self.ctx.settings.duplicate_policy == "skip"
                and same_size
                and (native or not item.md5 or md5_of(target) == item.md5.lower())
            ):
                progress(item.size)
                return SKIPPED, ""
            target = unique_path(target)

        part = target.with_name(target.name + PART_SUFFIX)
        if native:
            client.export_file(item.source_id, mime, part, item.resource_key or None)
        else:
            client.download_file(
                item.source_id,
                part,
                size=item.size,
                resource_key=item.resource_key or None,
                on_progress=progress,
            )
            if item.md5 and md5_of(part) != item.md5.lower():
                part.unlink(missing_ok=True)
                raise IntegrityError(
                    "Downloaded file failed its checksum; it will be retried.", detail=f"{item.rel_path}"
                )
        os.replace(part, target)
        self.repo.update_item(item.id, dest_id=str(target))
        return DONE, METHOD_DOWNLOAD

    def cleanup(self, job: Job) -> None:
        base = Path(job.local_dir)
        if job.status != "completed" and base.exists():
            for p in base.rglob(f"*{PART_SUFFIX}"):
                p.unlink(missing_ok=True)
