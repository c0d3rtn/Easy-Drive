"""History: completed/failed transfers with search, filter and retry."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
)

from app.database.models import FAILED, Job
from app.ui.components.inputs import SearchInput
from app.ui.components.table import RowDelegate
from app.ui.dialogs.dialogs import JobDetailsDialog
from app.ui.pages.base import Page
from app.ui.widgets.neu import EmptyState, NeuButton, make_label
from app.utils.format import fmt_datetime, fmt_duration, fmt_size

COLUMNS = ["Source", "Destination", "Date", "Files", "Size", "Duration", "Status"]


class HistoryPage(Page):
    key = "history"
    title = "History"
    subtitle = "Everything that finished, failed or was cancelled."

    def __init__(self, ctx, parent=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(ctx, parent, scroll=False)
        self._jobs: list[Job] = []
        self.retry_btn = NeuButton("Retry failed", "retry")
        self.retry_btn.clicked.connect(self._retry)
        self.details_btn = NeuButton("Details", "file")
        self.details_btn.clicked.connect(self._details)
        self.delete_btn = NeuButton("Remove entry", "trash", "ghost")
        self.delete_btn.clicked.connect(self._delete)
        for b in (self.retry_btn, self.details_btn, self.delete_btn):
            self.header_actions.addWidget(b)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.search = SearchInput("Search by name, source or destination")
        self.search.setAccessibleName("Search history")
        self.filter = QComboBox()
        for label, val in (
            ("All statuses", ""),
            ("Completed", "completed"),
            ("Failed", "failed"),
            ("Cancelled", "cancelled"),
        ):
            self.filter.addItem(label, val)
        self.filter.currentIndexChanged.connect(lambda _i: self.refresh())
        bar.addWidget(self.search, 1)
        bar.addWidget(self.filter)
        self.body.addLayout(bar)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _t: self._debounce.start())

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAccessibleName("Transfer history")
        hdr = self.table.horizontalHeader()
        hdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in range(2, len(COLUMNS)):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setItemDelegate(RowDelegate(self.table, len(COLUMNS) - 1))
        self.table.itemSelectionChanged.connect(self._sel)
        self.table.doubleClicked.connect(lambda _i: self._details())
        self.body.addWidget(self.table, 1)
        self.empty = EmptyState(
            "history",
            "Nothing here yet",
            "Finished transfers are listed here so you can review or retry them.",
        )
        self.body.addWidget(self.empty, 1)
        self.count_label = make_label("", "caption")
        self.body.addWidget(self.count_label)
        self._sel()

    def refresh(self) -> None:
        self._jobs = self.ctx.repo.search_history(
            self.search.text().strip(), self.filter.currentData() or None
        )
        self.table.setRowCount(len(self._jobs))
        for r, j in enumerate(self._jobs):
            dest = j.local_dir or j.dest_label or "—"
            cells = [
                j.title,
                dest,
                fmt_datetime(j.finished_at or j.created_at),
                f"{j.done_files}/{j.total_files}",
                fmt_size(j.done_bytes or j.total_bytes),
                fmt_duration(j.active_seconds or None),
                j.status.title(),
            ]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setToolTip(j.error if (c == 6 and j.error) else text)
                if c in (3, 4, 5):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(r, c, it)
        has = bool(self._jobs)
        self.table.setVisible(has)
        self.empty.setVisible(not has)
        if not has and (self.search.text() or self.filter.currentData()):
            self.empty.title.setText("No matches")
            self.empty.body.setText("Try a different search or filter.")
        else:
            self.empty.title.setText("Nothing here yet")
            self.empty.body.setText("Finished transfers are listed here so you can review or retry them.")
        self.count_label.setText(f"{len(self._jobs)} transfer(s)" if has else "")
        self._sel()

    def _current(self) -> Job | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return self._jobs[rows[0].row()] if rows and rows[0].row() < len(self._jobs) else None

    def _sel(self) -> None:
        job = self._current()
        self.retry_btn.setEnabled(bool(job and job.status in (FAILED, "cancelled")))
        self.details_btn.setEnabled(job is not None)
        self.delete_btn.setEnabled(job is not None)

    def _retry(self) -> None:
        job = self._current()
        if job:
            self.ctx.jobs.retry(job.id)
            self.notify.emit("info", f"Retrying “{job.title}”.", "")
            self.request_page.emit("queue")

    def _details(self) -> None:
        job = self._current()
        if job:
            JobDetailsDialog(self.ctx.repo, job, self.window()).exec()

    def _delete(self) -> None:
        job = self._current()
        if job:
            self.ctx.jobs.delete(job.id)
            self.refresh()
