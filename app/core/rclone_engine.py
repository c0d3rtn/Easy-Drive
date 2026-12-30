"""Optional Rclone-backed uploader for large local trees (used when enabled in Settings)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path

from google.auth.transport.requests import Request

from app.core.auth_manager import AuthManager
from app.core.job_control import JobControl
from app.core.rclone_manager import RcloneManager
from app.core.transfer_engine import METHOD_UPLOAD, JobSnapshot
from app.database.models import (
    CANCELLED,
    COMPLETED,
    DONE,
    FAILED,
    ITEM_FAILED,
    PAUSED,
    PENDING,
    RUNNING,
    Job,
)
from app.database.repository import Repository
from app.utils.errors import CancelledError, DriveFlowError, PausedError

logger = logging.getLogger(__name__)


class RcloneUploadEngine:
    kind = "local_to_drive"

    def __init__(
        self,
        repo: Repository,
        auth: AuthManager,
        rclone: RcloneManager,
        transfers: int,
        on_progress: Callable[[JobSnapshot], None],
    ) -> None:
        self.repo, self.auth, self.rclone = repo, auth, rclone
        self.transfers, self.on_progress = transfers, on_progress

    def cleanup(self, job: Job) -> None:
        return None

    def run(self, job_id: int, control: JobControl) -> str:
        job = self.repo.get_job(job_id)
        if job is None or job.account_id is None:
            return FAILED
        t0 = time.monotonic()
        self.repo.update_job(
            job_id,
            status=RUNNING,
            error="",
            method=f"{METHOD_UPLOAD} (Rclone)",
            started_at=job.started_at or time.time(),
            finished_at=None,
        )
        error = ""
        try:
            self.rclone.require()
            creds = self.auth.credentials_for(job.account_id)
            creds.refresh(Request())
            config = RcloneManager.build_config(
                creds.client_id or "", creds.client_secret or "", creds.to_json()
            )
            with self.rclone.temp_config(config) as conf:
                self._copy_all(job, conf, control)
        except (CancelledError, PausedError):
            pass
        except DriveFlowError as exc:
            error = exc.message
            self.repo.log_error(exc.message, exc.detail, job_id=job_id)
        except Exception as exc:  # google-auth refresh errors etc.
            logger.exception("Rclone upload failed")
            error = "Rclone upload failed."
            self.repo.log_error(error, f"{type(exc).__name__}: {exc}", job_id=job_id)
        done, _, failed = self.repo.recompute_job_counts(job_id)
        fields: dict[str, object] = {"active_seconds": job.active_seconds + time.monotonic() - t0}
        if control.cancelled:
            status = CANCELLED
        elif control.paused:
            status = PAUSED
        elif error or failed:
            status, fields["error"] = FAILED, error or f"{failed} file(s) failed."
        else:
            status = COMPLETED
        if status in (COMPLETED, FAILED, CANCELLED):
            fields["finished_at"] = time.time()
        self.repo.update_job(job_id, status=status, **fields)
        return status

    def _copy_all(self, job: Job, conf: Path, control: JobControl) -> None:
        tops = [
            i for i in self.repo.list_items(job.id, statuses=[PENDING, ITEM_FAILED]) if "/" not in i.rel_path
        ]
        base_done = self.repo.recompute_job_counts(job.id)[1]
        for top in tops:
            control.check()
            src = top.local_path
            dst = f"df:{top.name}"
            args = RcloneManager.copy_args(src, dst, conf, transfers=self.transfers)
            if not top.is_folder:
                args[0], dst = "copyto", f"df:{top.name}"
                args[2] = dst
            if job.delete_local:
                # rclone deletes each source file itself once it is transferred and checksum-verified
                args[0] = "moveto" if not top.is_folder else "move"
                if top.is_folder:
                    args.append("--delete-empty-src-dirs")
            if job.dest_folder_id != "root":
                args.append(f"--drive-root-folder-id={job.dest_folder_id}")
            offset = base_done

            def on_stats(
                done: int, total: int, speed: float, _off: int = offset, _name: str = top.name
            ) -> None:
                self.on_progress(
                    JobSnapshot(job.id, _off + done, job.total_bytes, speed, 0, job.total_files, 0, _name)
                )

            rc = self.rclone.run_copy(args, control, on_stats)
            prefix = top.rel_path + "/"
            members = [
                i
                for i in self.repo.list_items(job.id)
                if i.rel_path == top.rel_path or i.rel_path.startswith(prefix)
            ]
            if rc == 0:
                for m in members:
                    self.repo.update_item(
                        m.id, status=DONE, bytes_done=m.size, method=f"{METHOD_UPLOAD} (Rclone)"
                    )
                base_done = self.repo.recompute_job_counts(job.id)[1]
            else:
                for m in members:
                    if m.status != DONE:
                        self.repo.update_item(
                            m.id, status=ITEM_FAILED, error=f"Rclone exited with code {rc}."
                        )
