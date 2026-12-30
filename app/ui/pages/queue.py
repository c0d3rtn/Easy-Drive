"""Transfer queue: live per-job progress, speed, ETA and controls."""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.database.models import (
    CANCELLED,
    COMPLETED,
    FAILED,
    PAUSED,
    QUEUED,
    RUNNING,
)
from app.ui.components.transfer import TransferCard
from app.ui.pages.base import Page
from app.ui.widgets.neu import (
    EmptyState,
    NeuButton,
    NeuProgressBar,
    NeuSurface,
    make_label,
)
from app.utils.format import fmt_eta, fmt_size, fmt_speed


class QueuePage(Page):
    key = "queue"
    title = "Active transfers"
    subtitle = ""

    def __init__(self, ctx, parent=None, embedded: bool = False) -> None:  # type: ignore[no-untyped-def]
        super().__init__(ctx, parent, embedded=embedded)
        self.retry_all = NeuButton("Retry failed", "retry", compact=True)
        self.retry_all.clicked.connect(self._retry_all)
        self.clear = NeuButton("Clear finished", "check", compact=True)
        self.clear.clicked.connect(self._clear)
        self.header_actions.addWidget(self.retry_all)
        self.header_actions.addWidget(self.clear)

        self.overall = NeuSurface("inset", radius=14, margin=2, padding=12)
        ol = QVBoxLayout(self.overall)
        ol.setSpacing(6)
        self.overall_label = make_label("Nothing running", "secondary")
        self.overall_bar = NeuProgressBar()
        ol.addWidget(self.overall_label)
        ol.addWidget(self.overall_bar)
        self.body.addWidget(self.overall)

        self.rows: dict[int, TransferCard] = {}
        self.list_layout = QVBoxLayout()
        self.list_layout.setSpacing(2)
        holder = QWidget()
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(self.list_layout)
        self.body.addWidget(holder)
        self.empty = EmptyState(
            "transfer",
            "No transfers yet",
            "Start one above or from the Transfer, Download and Upload pages. "
            "Live speed and time remaining will show up here.",
        )
        self.empty.setMinimumHeight(190)
        self.body.addWidget(self.empty)

    def _retry_all(self) -> None:
        n = self.ctx.jobs.retry_all_failed()
        self.notify.emit("info", f"Retrying {n} failed transfer(s)." if n else "No failed transfers.", "")

    def _clear(self) -> None:
        n = self.ctx.jobs.clear_completed()
        self.refresh()
        self.notify.emit("info", f"Removed {n} finished transfer(s) from the queue.", "")

    def refresh(self) -> None:
        jobs = list(self.ctx.repo.list_jobs(include_archived=False, limit=150))
        live = self.ctx.jobs.live
        ids = {j.id for j in jobs}
        for jid in list(self.rows):
            if jid not in ids:
                row = self.rows.pop(jid)
                self.list_layout.removeWidget(row)
                row.deleteLater()
        for i, job in enumerate(jobs):
            existing = self.rows.get(job.id)
            if existing is None:
                existing = TransferCard(self, job)
                self.rows[job.id] = existing
                self.list_layout.insertWidget(i, existing)
            existing.update_from(job, live.get(job.id))
        self.empty.setVisible(not jobs)
        self.overall.setVisible(any(j.status in (RUNNING, QUEUED, PAUSED) for j in jobs))
        self.retry_all.setEnabled(any(j.status == FAILED for j in jobs))
        self.clear.setEnabled(any(j.status in (COMPLETED, CANCELLED) for j in jobs))
        active = [j for j in jobs if j.status in (RUNNING, QUEUED, PAUSED)]
        if active:
            done = total = 0
            speed = 0.0
            for j in active:
                snap = live.get(j.id)
                done += snap.done_bytes if snap else j.done_bytes
                total += snap.total_bytes if snap else j.total_bytes
                speed += snap.speed if snap else 0.0
            self.overall_bar.set_value(done / total if total else 0.0)
            self.overall_label.setText(
                f"{len(active)} active  ·  {fmt_size(done)} of {fmt_size(total)}  ·  {fmt_speed(speed)}"
                f"  ·  {fmt_eta(max(0, total - done), speed)} left"
            )
        else:
            self.overall_bar.set_value(0.0)
            self.overall_label.setText("Nothing running")
