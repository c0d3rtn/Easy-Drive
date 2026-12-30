"""Shared job runner plus the Drive→Drive engine (server-side copy / local streaming)."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from app.core.drive_client import DriveClient, is_native, verify_upload
from app.core.job_control import JobControl, Limiter, ProgressTracker
from app.database.models import (
    CANCELLED,
    COMPLETED,
    DONE,
    FAILED,
    ITEM_FAILED,
    ITEM_RUNNING,
    PAUSED,
    PENDING,
    RUNNING,
    SKIPPED,
    Job,
    JobItem,
)
from app.database.repository import Repository
from app.utils.errors import (
    AuthExpiredError,
    CancelledError,
    DiskSpaceError,
    DriveFlowError,
    PausedError,
    PermissionDeniedError,
    QuotaExceededError,
    UploadSessionExpired,
)
from app.utils.format import fmt_size

logger = logging.getLogger(__name__)

METHOD_COPY = "Server-side copy"
METHOD_STREAM = "Local streaming"
METHOD_UPLOAD = "Local upload"
METHOD_DOWNLOAD = "Local download"
METHOD_MIXED = "Mixed"


@dataclass
class EngineSettings:
    max_retries: int = 5
    backoff_base: float = 1.0
    duplicate_policy: str = "skip"  # skip | keep_both
    stream_strategy: str = "pipe"  # pipe | spool
    temp_dir: Path = field(default_factory=lambda: Path.cwd() / "tmp")


@dataclass
class JobSnapshot:
    job_id: int
    done_bytes: int
    total_bytes: int
    speed: float
    done_files: int
    total_files: int
    failed_files: int
    current: str = ""


ClientFactory = Callable[[int | None, JobControl], DriveClient]


@dataclass
class EngineContext:
    repo: Repository
    client_factory: ClientFactory
    limiter: Limiter
    settings: EngineSettings
    on_progress: Callable[[JobSnapshot], None] = lambda snap: None


class BaseEngine:
    """Runs one job: folders first (sequential), then files concurrently."""

    kind = ""

    def __init__(self, ctx: EngineContext) -> None:
        self.ctx = ctx
        self.repo = ctx.repo
        self._methods: set[str] = set()
        self._fatal: DriveFlowError | None = None
        self._lock = threading.Lock()
        self._done_files = 0
        self._failed_files = 0
        self._current = ""

    # ---- hooks -----------------------------------------------------------------
    def prepare(self, job: Job, client: DriveClient | None) -> None:
        """Called once before processing (create destination root, check disk...)."""

    def make_folder(
        self, job: Job, item: JobItem, client: DriveClient | None, folder_map: dict[str, str]
    ) -> None:
        raise NotImplementedError

    def process_item(
        self,
        job: Job,
        item: JobItem,
        client: DriveClient | None,
        folder_map: dict[str, str],
        control: JobControl,
        progress: Callable[[int], None],
    ) -> tuple[str, str]:
        """Return (status, method). status is DONE or SKIPPED."""
        raise NotImplementedError

    def cleanup(self, job: Job) -> None:
        """Remove temporary files after cancel/complete."""

    def default_method(self, job: Job) -> str:
        return ""

    # ---- orchestration -----------------------------------------------------------
    def run(self, job_id: int, control: JobControl) -> str:
        job = self.repo.get_job(job_id)
        if job is None:
            return FAILED
        t0 = time.monotonic()
        self.repo.reset_running_items(job_id)
        self.repo.update_job(
            job_id,
            status=RUNNING,
            error="",
            method=job.method or self.default_method(job),
            started_at=job.started_at or time.time(),
            finished_at=None,
        )
        job = self.repo.get_job(job_id) or job
        try:
            client = self.ctx.client_factory(job.account_id, control)
            self.prepare(job, client)
            self._execute(job, client, control)
        except CancelledError:
            pass
        except PausedError:
            pass
        except DriveFlowError as exc:
            self._fatal = exc
            self.repo.log_error(exc.message, exc.detail, job_id=job_id)
        except Exception as exc:  # unexpected: never swallow silently
            logger.exception("Job %s crashed", job_id)
            self._fatal = DriveFlowError(
                "Unexpected error while running the transfer.", detail=f"{type(exc).__name__}: {exc}"
            )
            self.repo.log_error(self._fatal.message, self._fatal.detail, job_id=job_id)
        return self._finish(job, control, time.monotonic() - t0)

    def _execute(self, job: Job, client: DriveClient | None, control: JobControl) -> None:
        folder_map = self.repo.get_folder_map(job.id)
        folder_map.setdefault("", job.dest_folder_id)
        for folder in self.repo.list_items(job.id, folders=True, statuses=[PENDING, ITEM_FAILED]):
            control.check()
            self.make_folder(job, folder, client, folder_map)
            self.repo.update_item(folder.id, status=DONE, error="")

        files = self.repo.list_items(job.id, folders=False, statuses=[PENDING])
        done_items = self.repo.list_items(job.id, folders=False, statuses=[DONE, SKIPPED])
        tracker = ProgressTracker(base_bytes=sum(i.size for i in done_items))
        self._done_files = len(done_items)
        self._failed_files = self.repo.count_items(job.id, ITEM_FAILED)
        total_files, total_bytes = job.total_files, job.total_bytes
        workers = max(2, min(16, self.ctx.limiter.size * 2))
        last_emit = last_flush = 0.0
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=f"job{job.id}") as pool:
            pending: set[Future[None]] = {
                pool.submit(self._run_item, job, it, client, folder_map, control, tracker) for it in files
            }
            while pending:
                done, pending = wait(pending, timeout=0.4, return_when=FIRST_COMPLETED)
                for fut in done:
                    if not fut.cancelled():
                        fut.result()
                now = time.monotonic()
                if now - last_emit >= 0.4:
                    last_emit = now
                    self.ctx.on_progress(
                        JobSnapshot(
                            job.id,
                            tracker.done_bytes,
                            total_bytes,
                            tracker.speed,
                            self._done_files,
                            total_files,
                            self._failed_files,
                            self._current,
                        )
                    )
                if now - last_flush >= 2.0:
                    last_flush = now
                    self.repo.update_job(
                        job.id,
                        done_bytes=tracker.done_bytes,
                        done_files=self._done_files,
                        failed_files=self._failed_files,
                    )
                if self._fatal is not None or control.stopped:
                    for f in pending:
                        f.cancel()
        self.ctx.on_progress(
            JobSnapshot(
                job.id,
                tracker.done_bytes,
                total_bytes,
                0.0,
                self._done_files,
                total_files,
                self._failed_files,
            )
        )

    def _run_item(
        self,
        job: Job,
        item: JobItem,
        client: DriveClient | None,
        folder_map: dict[str, str],
        control: JobControl,
        tracker: ProgressTracker,
    ) -> None:
        try:
            self.ctx.limiter.acquire(control)
        except (CancelledError, PausedError):
            return
        try:
            if control.stopped or self._fatal is not None:
                return
            self._current = item.name
            self.repo.update_item(item.id, status=ITEM_RUNNING)
            attempts = 0
            while True:
                try:
                    status, method = self.process_item(
                        job,
                        item,
                        client,
                        folder_map,
                        control,
                        self._progress_cb(tracker, item),
                    )
                    tracker.finish_item(item.id, item.size)
                    with self._lock:
                        self._done_files += 1
                        if method:
                            self._methods.add(method)
                    self.repo.update_item(
                        item.id, status=status, bytes_done=item.size, method=method, error=""
                    )
                    return
                except (CancelledError, PausedError):
                    tracker.drop_item(item.id)
                    self.repo.update_item(item.id, status=PENDING)
                    return
                except DriveFlowError as exc:
                    attempts += 1
                    if exc.retryable and attempts <= self.ctx.settings.max_retries:
                        self.repo.update_item(item.id, attempts=attempts)
                        control.wait(min(30.0, self.ctx.settings.backoff_base * 2 ** (attempts - 1)))
                        continue
                    self._fail_item(job, item, exc, tracker)
                    return
                except OSError as exc:
                    self._fail_item(
                        job,
                        item,
                        DriveFlowError(f"File system error: {exc.strerror or exc}", detail=repr(exc)),
                        tracker,
                    )
                    return
                except Exception as exc:
                    logger.exception("Item %s crashed", item.rel_path)
                    self._fail_item(
                        job,
                        item,
                        DriveFlowError("Unexpected error.", detail=f"{type(exc).__name__}: {exc}"),
                        tracker,
                    )
                    return
        finally:
            self.ctx.limiter.release()

    @staticmethod
    def _progress_cb(tracker: ProgressTracker, item: JobItem) -> Callable[[int], None]:
        def report(nbytes: int) -> None:
            tracker.set_item(item.id, min(nbytes, item.size) if item.size else nbytes)

        return report

    def _fail_item(self, job: Job, item: JobItem, exc: DriveFlowError, tracker: ProgressTracker) -> None:
        tracker.drop_item(item.id)
        with self._lock:
            self._failed_files += 1
        self.repo.update_item(item.id, status=ITEM_FAILED, error=exc.message)
        self.repo.log_error(f"{item.rel_path}: {exc.message}", exc.detail, job_id=job.id)
        if isinstance(exc, (QuotaExceededError, AuthExpiredError, DiskSpaceError)):
            self._fatal = exc  # no point continuing: every other file would fail the same way

    def _finish(self, job: Job, control: JobControl, elapsed: float) -> str:
        done, nbytes, failed = self.repo.recompute_job_counts(job.id)
        if len(self._methods) == 1:
            method = next(iter(self._methods))
        elif self._methods:
            method = METHOD_MIXED
        else:
            method = job.method or self.default_method(job)
        fields: dict[str, object] = {
            "method": method,
            "active_seconds": job.active_seconds + elapsed,
        }
        if control.cancelled:
            status = CANCELLED
            self.cleanup(job)
        elif control.paused:
            status = PAUSED
        elif self._fatal is not None:
            status, fields["error"] = FAILED, self._fatal.message
        elif failed:
            status, fields["error"] = FAILED, f"{failed} file(s) failed. Open details, then retry."
        else:
            status = COMPLETED
            self.cleanup(job)
        if status in (COMPLETED, FAILED, CANCELLED):
            fields["finished_at"] = time.time()
        self.repo.update_job(job.id, status=status, **fields)
        logger.info(
            "Job %s finished: %s (%d done, %d failed, %s)", job.id, status, done, failed, fmt_size(nbytes)
        )
        return status


# ------------------------------------------------------------------------------------------
def parent_of(rel_path: str) -> str:
    return rel_path.rpartition("/")[0]


def _existing_match(
    client: DriveClient, parent_id: str, name: str, size: int, md5: str, mime: str, native: bool
) -> dict[str, object] | None:
    for f in client.find_children(parent_id, name):
        if f.get("mimeType") == "application/vnd.google-apps.folder":
            continue
        if native:
            if f.get("mimeType") == mime:
                return f
            continue
        if md5 and f.get("md5Checksum"):
            if str(f["md5Checksum"]).lower() == md5.lower():
                return f
        elif f.get("size") is not None and int(f["size"]) == size:
            return f
    return None


class DriveCopyEngine(BaseEngine):
    """Public link → destination account."""

    kind = "drive_copy"

    def default_method(self, job: Job) -> str:
        return {"server": METHOD_COPY, "stream": METHOD_STREAM}.get(job.mode, "Auto")

    def make_folder(
        self, job: Job, item: JobItem, client: DriveClient | None, folder_map: dict[str, str]
    ) -> None:
        assert client is not None
        if item.rel_path in folder_map:
            return
        parent = folder_map[parent_of(item.rel_path)]
        created = client.ensure_folder(item.name, parent)
        folder_map[item.rel_path] = created["id"]
        self.repo.set_folder_map(job.id, item.rel_path, created["id"])

    def process_item(self, job, item, client, folder_map, control, progress):  # type: ignore[no-untyped-def]
        assert client is not None
        parent = folder_map[parent_of(item.rel_path)]
        native = is_native(item.mime)
        policy = self.ctx.settings.duplicate_policy
        if policy == "skip" and _existing_match(
            client, parent, item.name, item.size, item.md5, item.mime, native
        ):
            progress(item.size)
            return SKIPPED, ""
        key = item.resource_key or None
        mode = job.mode
        if mode in ("auto", "server"):
            try:
                result = client.copy_file(item.source_id, parent, item.name, key)
                verify_upload(result, item.size, item.md5)
                self.repo.update_item(item.id, dest_id=result["id"])
                progress(item.size)
                return DONE, METHOD_COPY
            except PermissionDeniedError:
                if mode == "server" or native:
                    raise
                logger.info("Server-side copy refused for %s; falling back to streaming", item.name)
        if native:
            raise DriveFlowError(
                "This Google-native file can only be copied server-side, and that isn't allowed."
            )
        result = self._stream(job, item, client, parent, control, progress)
        self.repo.update_item(item.id, dest_id=result["id"], resume_uri="")
        return DONE, METHOD_STREAM

    def _stream(
        self,
        job: Job,
        item: JobItem,
        client: DriveClient,
        parent: str,
        control: JobControl,
        progress: Callable[[int], None],
    ) -> dict[str, object]:
        key = item.resource_key or None
        size = item.size
        mime = item.mime or "application/octet-stream"

        def save_session(uri: str) -> None:
            self.repo.update_item(item.id, resume_uri=uri)

        for _ in range(2):
            try:
                if self.ctx.settings.stream_strategy == "spool":
                    return self._stream_spool(job, item, client, parent, progress, save_session)
                result = client.upload_resumable(
                    name=item.name,
                    parent_id=parent,
                    size=size,
                    mime=mime,
                    read=lambda off, ln: client.read_range(item.source_id, off, ln, key),
                    resume_uri=item.resume_uri,
                    on_session=save_session,
                    on_progress=progress,
                )
                verify_upload(result, size, item.md5)
                return result
            except UploadSessionExpired:
                item.resume_uri = ""
                self.repo.update_item(item.id, resume_uri="", bytes_done=0)
        raise UploadSessionExpired("The upload session kept expiring.")

    def _stream_spool(
        self,
        job: Job,
        item: JobItem,
        client: DriveClient,
        parent: str,
        progress: Callable[[int], None],
        save_session: Callable[[str], None],
    ) -> dict[str, object]:
        tmp_dir = self.ctx.settings.temp_dir / f"job_{job.id}"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(tmp_dir).free < item.size + 64 * 1024 * 1024:
            raise DiskSpaceError(
                f"Not enough free disk space in the temporary folder for {fmt_size(item.size)}."
            )
        part = tmp_dir / f"item_{item.id}.part"
        half = max(1, item.size // 2)
        client.download_file(
            item.source_id,
            part,
            size=item.size,
            resource_key=item.resource_key or None,
            on_progress=lambda b: progress(b // 2),
        )

        def read(off: int, ln: int) -> bytes:
            with open(part, "rb") as fh:
                fh.seek(off)
                return fh.read(ln)

        result = client.upload_resumable(
            name=item.name,
            parent_id=parent,
            size=item.size,
            mime=item.mime or "application/octet-stream",
            read=read,
            resume_uri=item.resume_uri,
            on_session=save_session,
            on_progress=lambda b: progress(half + b // 2),
        )
        part.unlink(missing_ok=True)
        verify_upload(result, item.size, item.md5)
        return result

    def cleanup(self, job: Job) -> None:
        shutil.rmtree(self.ctx.settings.temp_dir / f"job_{job.id}", ignore_errors=True)
