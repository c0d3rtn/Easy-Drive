"""Local files/folders → Google Drive (resumable, hierarchy preserving)."""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import os
import stat
from collections.abc import Callable, Iterable
from pathlib import Path

from app.core.drive_client import DriveClient, verify_upload
from app.core.job_control import JobControl
from app.core.transfer_engine import METHOD_UPLOAD, BaseEngine, _existing_match, parent_of
from app.database.models import DONE, SKIPPED, Job, JobItem, NewItem
from app.utils.errors import DriveFlowError, NotFoundError, UploadSessionExpired

logger = logging.getLogger(__name__)


def delete_local_file(path: Path) -> bool:
    """Fastest safe delete: one ``unlink`` (no Recycle Bin, no tree walk). Clears read-only and retries."""
    try:
        os.unlink(path)
        return True
    except FileNotFoundError:
        return True
    except PermissionError:
        try:
            os.chmod(path, stat.S_IWRITE)
            os.unlink(path)
            return True
        except OSError as exc:
            logger.warning("Could not delete %s: %s", path, exc)
    except OSError as exc:
        logger.warning("Could not delete %s: %s", path, exc)
    return False


def prune_empty_dirs(dirs: Iterable[str | Path]) -> int:
    """Remove the (already known) source folders that are now empty, deepest first.

    ``os.rmdir`` only succeeds on empty folders, so anything that was not uploaded is never touched, and
    no directory tree is walked again.
    """
    removed = 0
    for d in sorted({str(x) for x in dirs}, key=lambda s: s.count(os.sep) + s.count("/"), reverse=True):
        try:
            os.rmdir(d)
            removed += 1
        except OSError:
            pass
    return removed


def md5_of(path: Path) -> str:
    h = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def scan_local(paths: Iterable[str | Path]) -> list[NewItem]:
    """Expand dropped files/folders into job items; parents precede children."""
    items: list[NewItem] = []
    seen: set[str] = set()
    for raw in paths:
        p = Path(raw)
        if p.is_file():
            if str(p) not in seen:
                seen.add(str(p))
                items.append(_file_item(p, p.name))
        elif p.is_dir():
            items.append(NewItem(rel_path=p.name, name=p.name, is_folder=True, local_path=str(p)))
            for root, dirs, files in os.walk(p):
                dirs.sort()
                rel_root = Path(root).relative_to(p.parent).as_posix()
                for d in dirs:
                    items.append(
                        NewItem(
                            rel_path=f"{rel_root}/{d}", name=d, is_folder=True, local_path=str(Path(root) / d)
                        )
                    )
                for f in sorted(files):
                    fp = Path(root) / f
                    if fp.is_file() and not fp.is_symlink():
                        items.append(_file_item(fp, f"{rel_root}/{f}"))
    return items


def _file_item(path: Path, rel: str) -> NewItem:
    return NewItem(
        rel_path=rel,
        name=path.name,
        local_path=str(path),
        size=path.stat().st_size,
        mime=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
    )


class UploadEngine(BaseEngine):
    kind = "local_to_drive"

    def default_method(self, job: Job) -> str:
        return METHOD_UPLOAD

    def make_folder(
        self, job: Job, item: JobItem, client: DriveClient | None, folder_map: dict[str, str]
    ) -> None:
        assert client is not None
        if item.rel_path in folder_map:
            return
        created = client.ensure_folder(item.name, folder_map[parent_of(item.rel_path)])
        folder_map[item.rel_path] = created["id"]
        self.repo.set_folder_map(job.id, item.rel_path, created["id"])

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
        path = Path(item.local_path)
        if not path.is_file():
            if job.delete_local and item.dest_id:
                return DONE, METHOD_UPLOAD  # uploaded and deleted before an interruption
            raise NotFoundError(f"Local file is missing: {path.name}")
        before = path.stat()
        size = before.st_size
        item.size = size
        parent = folder_map[parent_of(item.rel_path)]
        if self.ctx.settings.duplicate_policy == "skip":
            match = _existing_match(client, parent, item.name, size, "", item.mime, False)
            if match is not None:
                remote_md5 = str(match.get("md5Checksum") or "")
                if not remote_md5 or remote_md5.lower() == md5_of(path):
                    progress(size)
                    if job.delete_local and remote_md5:  # only when the checksum proved it is identical
                        delete_local_file(path)
                    return SKIPPED, ""
        local_md5 = md5_of(path) if size and size < 512 * 1024 * 1024 else ""
        for _ in range(2):
            try:
                with open(path, "rb") as fh:

                    def read(off: int, ln: int) -> bytes:
                        fh.seek(off)
                        return fh.read(ln)

                    result = client.upload_resumable(
                        name=item.name,
                        parent_id=parent,
                        size=size,
                        mime=item.mime,
                        read=read,
                        resume_uri=item.resume_uri,
                        on_session=lambda uri: self.repo.update_item(item.id, resume_uri=uri),
                        on_progress=progress,
                    )
                verify_upload(result, size, local_md5)
                self.repo.update_item(item.id, dest_id=result["id"], resume_uri="")
                if job.delete_local:
                    self._delete_verified(path, before)
                return DONE, METHOD_UPLOAD
            except UploadSessionExpired:
                item.resume_uri = ""
                self.repo.update_item(item.id, resume_uri="")
        raise DriveFlowError("The upload session kept expiring. Try again.")

    # ---- delete after upload ----------------------------------------------------------
    def _delete_verified(self, path: Path, before: os.stat_result) -> None:
        """Delete the local copy, but only if the file did not change while it was uploading."""
        try:
            after = path.stat()
        except OSError:
            return
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            logger.warning("%s changed during upload; keeping the local copy", path)
            return
        delete_local_file(path)

    def _execute(self, job: Job, client: DriveClient | None, control: JobControl) -> None:
        try:
            super()._execute(job, client, control)
        finally:
            if job.delete_local:
                folders = self.repo.list_items(job.id, folders=True)
                prune_empty_dirs(f.local_path for f in folders if f.local_path)
