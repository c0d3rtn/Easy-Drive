"""Transfer widgets: TransferProgress (real numbers only) and TransferCard (one job with its controls)."""

from __future__ import annotations

from typing import Protocol

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.core.transfer_engine import JobSnapshot
from app.database.models import (
    CANCELLED,
    COMPLETED,
    FAILED,
    KIND_DOWNLOAD,
    KIND_UPLOAD,
    PAUSED,
    QUEUED,
    RUNNING,
    Job,
)
from app.services.context import AppContext
from app.ui.branding import brand
from app.ui.components.buttons import IconButton
from app.ui.dialogs.dialogs import JobDetailsDialog, confirm
from app.ui.widgets.neu import IconBadge, NeuProgressBar, NeuSurface, StatusPill, make_label
from app.utils.format import fmt_eta, fmt_size, fmt_speed, plural

StatusBadge = StatusPill


class TransferHost(Protocol):
    ctx: AppContext

    def refresh(self) -> None: ...


def kind_icon(job: Job) -> str:
    return {KIND_UPLOAD: "upload", KIND_DOWNLOAD: "download"}.get(job.kind, "cloud")


class TransferProgress(QWidget):
    """Progress bar + the numbers people care about: size, files, speed, ETA and the current file."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.bar = NeuProgressBar(height=6)
        self.stats = make_label("", "caption")
        self.current = make_label("", "caption")
        lay.addWidget(self.bar)
        lay.addWidget(self.stats)
        lay.addWidget(self.current)

    def update_stats(self, job: Job, snap: JobSnapshot | None) -> None:
        s = job.status
        total = snap.total_bytes if snap else job.total_bytes
        done = snap.done_bytes if snap else job.done_bytes
        files_done = snap.done_files if snap else job.done_files
        frac = (done / total) if total else (1.0 if s == COMPLETED else 0.0)
        self.bar.set_value(frac)
        self.bar.set_indeterminate(s == RUNNING and total == 0 and files_done == 0)
        self.bar.set_state(
            {COMPLETED: "success", FAILED: "error", PAUSED: "paused", CANCELLED: "paused"}.get(s, "normal")
        )
        files = f"{files_done:,} of {plural(job.total_files, 'file')}"
        if s == RUNNING and snap:
            self.stats.setText(
                f"{frac * 100:.0f}%  ·  {fmt_size(done)} of {fmt_size(total)}  ·  {files}  ·  "
                f"{fmt_speed(snap.speed)}  ·  {fmt_eta(max(0, total - done), snap.speed)} left"
            )
            self.current.setText(f"Now: {snap.current}" if snap.current else "")
        elif s == RUNNING:
            self.stats.setText("Starting…")
            self.current.setText("")
        elif s == QUEUED:
            self.stats.setText("Waiting for a free slot…")
            self.current.setText("")
        elif s == COMPLETED:
            self.stats.setText(f"Done  ·  {plural(job.done_files, 'file')}, {fmt_size(job.done_bytes)}")
            self.current.setText("")
        elif s == FAILED:
            self.stats.setText(brand(job.error) or f"{plural(job.failed_files, 'file')} failed")
            self.current.setText(f"{files}  ·  {fmt_size(done)} of {fmt_size(total)}")
        elif s == PAUSED:
            self.stats.setText(brand(job.error) or f"Paused at {frac * 100:.0f}%")
            self.current.setText(f"{files}  ·  {fmt_size(done)} of {fmt_size(total)}")
        else:
            self.stats.setText("Cancelled")
            self.current.setText("")
        self.stats.setToolTip(self.stats.text())
        self.current.setVisible(bool(self.current.text()))


class TransferCard(NeuSurface):
    """A job with live progress and Pause / Resume / Cancel / Retry / Details / Remove."""

    def __init__(self, host: TransferHost, job: Job) -> None:
        super().__init__("raised", radius=16, margin=6, padding=12)
        self.page, self.job_id = host, job.id
        outer = QHBoxLayout(self)
        outer.setSpacing(12)
        self.badge = IconBadge(kind_icon(job), 24)
        outer.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(3)
        top = QHBoxLayout()
        self.title = make_label(job.title, "h2")
        self.size_label = make_label("", "caption")
        self.pill = StatusBadge(job.status)
        top.addWidget(self.title, 1)
        top.addWidget(self.size_label)
        top.addWidget(self.pill)
        col.addLayout(top)
        self.route = make_label("", "caption")
        col.addWidget(self.route)
        self.progress = TransferProgress()
        col.addWidget(self.progress)
        outer.addLayout(col, 1)
        btns = QHBoxLayout()
        btns.setSpacing(0)
        self.b_toggle = IconButton("pause", "Pause")
        self.b_retry = IconButton("retry", "Retry failed files")
        self.b_info = IconButton("file", "Show files and errors")
        self.b_cancel = IconButton("cancel", "Cancel transfer")
        self.b_remove = IconButton("delete", "Remove from list")
        for b in (self.b_toggle, self.b_retry, self.b_info, self.b_cancel, self.b_remove):
            btns.addWidget(b)
        outer.addLayout(btns)
        self.b_toggle.clicked.connect(self._toggle)
        self.b_cancel.clicked.connect(self._cancel)
        self.b_retry.clicked.connect(lambda: host.ctx.jobs.retry(self.job_id))
        self.b_info.clicked.connect(self._details)
        self.b_remove.clicked.connect(self._remove)
        self.job = job
        self.update_from(job, None)

    # kept for callers/tests that read the old attribute names
    @property
    def bar(self) -> NeuProgressBar:
        return self.progress.bar

    @property
    def meta(self):  # type: ignore[no-untyped-def]
        return self.progress.stats

    def _toggle(self) -> None:
        if self.job.status in (RUNNING, QUEUED):
            self.page.ctx.jobs.pause(self.job_id)
        elif self.job.status == PAUSED:
            self.page.ctx.jobs.resume(self.job_id)

    def _cancel(self) -> None:
        if confirm(
            self.window(),
            "Cancel this transfer?",
            "Files already copied stay in the destination. You can retry later.",
            "Cancel transfer",
            danger=True,
        ):
            self.page.ctx.jobs.cancel(self.job_id)

    def _remove(self) -> None:
        self.page.ctx.repo.update_job(self.job_id, archived=1)
        self.page.refresh()

    def _details(self) -> None:
        job = self.page.ctx.repo.get_job(self.job_id)
        if job:
            JobDetailsDialog(self.page.ctx.repo, job, self.window()).exec()

    def update_from(self, job: Job, snap: JobSnapshot | None) -> None:
        self.job = job
        s = job.status
        self.title.setText(job.title)
        self.pill.set_status(s)
        self.progress.update_stats(job, snap)
        self.size_label.setText(f"{plural(job.total_files, 'file')} · {fmt_size(job.total_bytes)}")
        src = job.source or ("Computer" if job.kind == KIND_UPLOAD else "Google Drive")
        dst = job.local_dir if job.kind == KIND_DOWNLOAD else (job.dest_label or "Google Drive")
        method = f"   ·   {job.method}" if job.method else ""
        if job.delete_local:
            method += "   ·   deletes local files"
        self.route.setText(f"{self._short(src)}  →  {self._short(dst)}{method}")
        self.route.setToolTip(f"{src}\n→ {dst}")
        active = s in (RUNNING, QUEUED, PAUSED)
        self.b_toggle.setVisible(active)
        self.b_toggle.set_icon_name("resume" if s == PAUSED else "pause")
        self.b_toggle.set_tip("Resume" if s == PAUSED else "Pause")
        self.b_cancel.setVisible(active)
        self.b_retry.setVisible(s in (FAILED, CANCELLED))
        self.b_remove.setVisible(not active)

    @staticmethod
    def _short(text: str, n: int = 52) -> str:
        return text if len(text) <= n else text[: n - 1] + "…"
