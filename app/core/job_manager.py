"""Queue orchestration: persists jobs, runs them on a bounded thread pool, exposes Qt signals."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from app.core.auth_manager import AuthManager
from app.core.download_engine import DownloadEngine
from app.core.drive_client import DriveClient
from app.core.job_control import JobControl, Limiter
from app.core.rclone_engine import RcloneUploadEngine
from app.core.rclone_manager import RcloneManager
from app.core.transfer_engine import (
    BaseEngine,
    DriveCopyEngine,
    EngineContext,
    EngineSettings,
    JobSnapshot,
)
from app.core.upload_engine import UploadEngine
from app.database.models import (
    CANCELLED,
    COMPLETED,
    FAILED,
    KIND_DOWNLOAD,
    KIND_DRIVE_COPY,
    KIND_UPLOAD,
    PAUSED,
    QUEUED,
    RUNNING,
    Job,
    NewItem,
)
from app.database.repository import Repository
from app.services.settings_service import SettingsService

logger = logging.getLogger(__name__)
MAX_ACTIVE_JOBS = 3

SessionFactory = Callable[[int], Any]


class _JobRunnable(QRunnable):
    def __init__(self, manager: JobManager, job_id: int, control: JobControl) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._manager, self._job_id, self._control = manager, job_id, control

    def run(self) -> None:
        status = FAILED
        try:
            status = self._manager._run_engine(self._job_id, self._control)
        except Exception:  # last line of defence; the engine already logs and records errors
            logger.exception("Job %s runner crashed", self._job_id)
            self._manager.repo.update_job(
                self._job_id, status=FAILED, error="The transfer stopped unexpectedly."
            )
        finally:
            self._manager._job_done(self._job_id, status)


class JobManager(QObject):
    jobs_changed = Signal()
    job_finished = Signal(int, str)
    notice = Signal(str, str, str)  # level, message, detail

    def __init__(
        self,
        repo: Repository,
        session_factory: SessionFactory,
        settings: SettingsService,
        parent: QObject | None = None,
        auth: AuthManager | None = None,
    ) -> None:
        super().__init__(parent)
        self.auth = auth
        self.repo = repo
        self.settings = settings
        self._session_factory = session_factory
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(MAX_ACTIVE_JOBS)
        self._controls: dict[int, JobControl] = {}
        self._lock = threading.RLock()
        self.live: dict[int, JobSnapshot] = {}
        self._dirty = False
        self._shutting_down = False
        self.limiter = Limiter(int(settings.get("max_concurrent")))
        settings.changed.connect(self._on_setting)
        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ---- settings --------------------------------------------------------------
    def _on_setting(self, key: str) -> None:
        if key == "max_concurrent":
            self.limiter.resize(int(self.settings.get("max_concurrent")))

    def _engine_settings(self) -> EngineSettings:
        s = self.settings
        return EngineSettings(
            max_retries=int(s.get("max_retries")),
            backoff_base=float(s.get("retry_backoff")),
            duplicate_policy=str(s.get("duplicate_policy")),
            stream_strategy=str(s.get("stream_strategy")),
            temp_dir=s.temp_dir(),
        )

    def _client(self, account_id: int | None, control: JobControl) -> DriveClient:
        if account_id is None:
            raise ValueError("A Google account is required.")
        return DriveClient(
            self._session_factory(account_id),
            max_retries=int(self.settings.get("max_retries")),
            backoff_base=float(self.settings.get("retry_backoff")),
            control=control,
            chunk_size=int(self.settings.get("chunk_mb")) * 1024 * 1024,
        )

    # ---- job lifecycle ---------------------------------------------------------
    def create_job(self, *, kind: str, title: str, items: list[NewItem], **fields: Any) -> int:
        fields.setdefault("mode", str(self.settings.get("transfer_mode")))
        job_id = self.repo.create_job(kind=kind, title=title, items=items, **fields)
        self._dirty = True
        self._pump()
        return job_id

    def recover(self) -> int:
        """After a restart: running jobs were interrupted. Resume or park them."""
        resume = bool(self.settings.get("resume_on_start"))
        count = 0
        for job in self.repo.list_jobs([RUNNING]):
            self.repo.reset_running_items(job.id)
            self.repo.update_job(
                job.id,
                status=QUEUED if resume else PAUSED,
                error="" if resume else "Interrupted — press Resume to continue.",
            )
            count += 1
        self._dirty = True
        self._pump()
        return count

    def _pump(self) -> None:
        with self._lock:
            if self._shutting_down or len(self._controls) >= MAX_ACTIVE_JOBS:
                return
            queued = sorted(self.repo.list_jobs([QUEUED]), key=lambda j: j.id)
            for job in queued:
                if len(self._controls) >= MAX_ACTIVE_JOBS:
                    break
                if job.id in self._controls:
                    continue
                control = JobControl()
                self._controls[job.id] = control
                self.repo.update_job(job.id, status=RUNNING)
                self._pool.start(_JobRunnable(self, job.id, control))

    def _engine_for(self, job: Job) -> BaseEngine | RcloneUploadEngine:
        if job.kind == KIND_UPLOAD and self.auth is not None and bool(self.settings.get("use_rclone")):
            mgr = RcloneManager(str(self.settings.get("rclone_path")))
            if mgr.locate() is not None:
                return RcloneUploadEngine(self.repo, self.auth, mgr, self.limiter.size, self._on_progress)
            self.notice.emit("warning", "Rclone wasn't found, so the built-in uploader is used.", "")
        ctx = EngineContext(
            repo=self.repo,
            client_factory=self._client,
            limiter=self.limiter,
            settings=self._engine_settings(),
            on_progress=self._on_progress,
        )
        engines: dict[str, type[BaseEngine]] = {
            KIND_DRIVE_COPY: DriveCopyEngine,
            KIND_UPLOAD: UploadEngine,
            KIND_DOWNLOAD: DownloadEngine,
        }
        return engines[job.kind](ctx)

    def _run_engine(self, job_id: int, control: JobControl) -> str:
        job = self.repo.get_job(job_id)
        if job is None:
            return FAILED
        return self._engine_for(job).run(job_id, control)

    def _on_progress(self, snap: JobSnapshot) -> None:
        self.live[snap.job_id] = snap
        self._dirty = True

    def _job_done(self, job_id: int, status: str) -> None:
        with self._lock:
            self._controls.pop(job_id, None)
        self.live.pop(job_id, None)
        if self._shutting_down and status == PAUSED:  # paused by app exit, not by the user
            resume = bool(self.settings.get("resume_on_start"))
            self.repo.update_job(
                job_id,
                status=QUEUED if resume else PAUSED,
                error="" if resume else "Interrupted — press Resume to continue.",
            )
        self._dirty = True
        self.job_finished.emit(job_id, status)
        self._pump()

    def _tick(self) -> None:
        if self._dirty:
            self._dirty = False
            self.jobs_changed.emit()

    # ---- user actions ----------------------------------------------------------
    def pause(self, job_id: int) -> None:
        with self._lock:
            control = self._controls.get(job_id)
        if control is not None:
            control.pause()
        else:
            job = self.repo.get_job(job_id)
            if job and job.status == QUEUED:
                self.repo.update_job(job_id, status=PAUSED)
        self._dirty = True

    def resume(self, job_id: int) -> None:
        job = self.repo.get_job(job_id)
        if job and job.status == PAUSED:
            self.repo.update_job(job_id, status=QUEUED, error="")
            self._dirty = True
            self._pump()

    def cancel(self, job_id: int) -> None:
        with self._lock:
            control = self._controls.get(job_id)
        if control is not None:
            control.cancel()
            return
        job = self.repo.get_job(job_id)
        if job and job.status in (QUEUED, PAUSED, FAILED):
            self.repo.update_job(job_id, status=CANCELLED, finished_at=time.time())
            self._engine_for(job).cleanup(job)
            self._dirty = True

    def retry(self, job_id: int) -> None:
        job = self.repo.get_job(job_id)
        if job and job.status in (FAILED, CANCELLED):
            self.repo.reset_failed_items(job_id)
            if job.status == CANCELLED:
                self.repo.reset_all_items(job_id)
            self.repo.update_job(job_id, status=QUEUED, error="", archived=0, finished_at=None)
            self._dirty = True
            self._pump()

    def retry_all_failed(self) -> int:
        failed = self.repo.list_jobs([FAILED])
        for job in failed:
            self.retry(job.id)
        return len(failed)

    def clear_completed(self) -> int:
        n = self.repo.archive_finished()
        self._dirty = True
        return n

    def delete(self, job_id: int) -> None:
        with self._lock:
            if job_id in self._controls:
                return
        self.repo.delete_job(job_id)
        self._dirty = True

    def has_running(self) -> bool:
        with self._lock:
            return bool(self._controls)

    def shutdown(self, timeout_ms: int = 8000) -> None:
        """Pause everything running (state is persisted) and wait for workers to stop."""
        self._timer.stop()
        with self._lock:
            self._shutting_down = True
            for control in self._controls.values():
                control.pause()
        self._pool.waitForDone(timeout_ms)
        for job in self.repo.list_jobs([RUNNING]):
            self.repo.update_job(job.id, status=PAUSED, error="Interrupted — press Resume to continue.")


__all__ = ["JobManager", "COMPLETED"]
