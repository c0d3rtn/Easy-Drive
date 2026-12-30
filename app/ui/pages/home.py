"""Home: Quick Transfer, active transfers and recent activity."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.database.models import CANCELLED, COMPLETED, FAILED, Job
from app.ui.branding import TAGLINE
from app.ui.components.buttons import PrimaryButton
from app.ui.components.inputs import LinkInput
from app.ui.components.selectors import AccountSelector, FolderSelector
from app.ui.components.tiles import QuickTile
from app.ui.components.transfer import StatusBadge, kind_icon
from app.ui.dialogs.dialogs import FolderPickerDialog
from app.ui.pages.base import Page
from app.ui.pages.queue import QueuePage
from app.ui.widgets.neu import IconBadge, NeuButton, NeuSurface, make_label
from app.utils.format import fmt_datetime, fmt_size, plural


class ActivityRow(QWidget):
    def __init__(self, job: Job) -> None:
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 6, 2, 6)
        lay.setSpacing(12)
        lay.addWidget(IconBadge(kind_icon(job), 22))
        col = QVBoxLayout()
        col.setSpacing(1)
        title = make_label(job.title)
        title.setToolTip(job.title)
        col.addWidget(title)
        dest = job.dest_label or job.local_dir or "—"
        col.addWidget(make_label(f"{dest}  ·  {fmt_datetime(job.finished_at or job.created_at)}", "caption"))
        lay.addLayout(col, 1)
        lay.addWidget(
            make_label(f"{plural(job.total_files, 'file')} · {fmt_size(job.total_bytes)}", "caption")
        )
        lay.addWidget(StatusBadge(job.status))


def greeting(hour: int) -> str:
    if 5 <= hour < 12:
        return "Good morning!"
    if 12 <= hour < 18:
        return "Good afternoon!"
    return "Good evening!"


class HomePage(Page):
    key = "home"
    title = "Home"
    subtitle = TAGLINE

    analyze_requested = Signal(str, object)  # link, account id (or None)

    def __init__(self, ctx, parent=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(ctx, parent)
        self._folder_id = "root"
        self._folder_label = "My Drive"

        card = NeuSurface("raised", radius=16, margin=6, padding=18)
        lay = QVBoxLayout(card)
        lay.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("flash", 28, accent=True))
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.addWidget(make_label("Quick Transfer", "subtitle"))
        titles.addWidget(
            make_label("Paste a public Google Drive link to copy it into your Drive.", "secondary")
        )
        head.addLayout(titles, 1)
        lay.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.link_edit = LinkInput()
        self.link_edit.returnPressed.connect(self._analyze)
        self.link_edit.textChanged.connect(self._sync)
        self.go_btn = PrimaryButton("Analyze", "search")
        self.go_btn.setToolTip("Check the link and choose what to copy  (Enter)")
        self.go_btn.clicked.connect(self._analyze)
        row.addWidget(self.link_edit, 1)
        row.addWidget(self.go_btn)
        lay.addLayout(row)

        dest = QHBoxLayout()
        dest.setSpacing(10)
        dest.addWidget(make_label("To", "secondary"))
        self.account = AccountSelector()
        self.account.currentIndexChanged.connect(self._sync)
        self.connect_btn = NeuButton("Connect account", "account-add", "ghost", compact=True)
        self.connect_btn.clicked.connect(lambda: self.request_page.emit("settings"))
        self.folder = FolderSelector()
        self.folder.browse_requested.connect(self._browse)
        dest.addWidget(self.account, 2)
        dest.addWidget(self.connect_btn)
        dest.addWidget(make_label("in", "secondary"))
        dest.addWidget(self.folder, 3)
        lay.addLayout(dest)
        self.body.addWidget(card)

        tiles = QHBoxLayout()
        tiles.setSpacing(6)
        for key, name, caption, ic, featured in (
            ("transfer", "Transfer", "Copy a shared link", "transfer", True),
            ("download", "Download", "Save to this PC", "download", False),
            ("upload", "Upload", "Send files to Drive", "upload", False),
        ):
            tile = QuickTile(name, caption, ic, featured)
            tile.clicked.connect(lambda _=False, k=key: self.request_page.emit(k))
            tiles.addWidget(tile, 1)
        self.body.addLayout(tiles)

        self.queue = QueuePage(ctx, embedded=True)
        self.queue.request_page.connect(self.request_page)
        self.queue.notify.connect(self.notify)
        self.body.addWidget(self.queue)

        self.recent_title = make_label("Recent activity", "subtitle")
        self.body.addWidget(self.recent_title)
        self.recent_card = NeuSurface("raised", radius=16, margin=6, padding=10)
        self.activity = QVBoxLayout(self.recent_card)
        self.activity.setSpacing(0)
        self.body.addWidget(self.recent_card)
        self.recent_empty = make_label("Finished transfers will be listed here.", "secondary")
        self.body.addWidget(self.recent_empty)
        self.body.addStretch(1)

    # ------------------------------------------------------------------ quick transfer
    def _sync(self, *_: object) -> None:
        has_account = self.account.account_id() is not None
        self.go_btn.setEnabled(bool(self.link_edit.text().strip()) and has_account)
        self.connect_btn.setVisible(not has_account)

    def _analyze(self) -> None:
        text = self.link_edit.text().strip()
        if not text or not self.go_btn.isEnabled():
            return
        self.analyze_requested.emit(text, self.account.account_id())

    def _browse(self) -> None:
        account_id = self.account.account_id()
        if account_id is None:
            self.notify.emit("info", "Connect a Google account first.", "")
            return
        dlg = FolderPickerDialog(lambda: self.ctx.client_for(account_id), self.window())
        if dlg.exec():
            self._folder_id, self._folder_label = dlg.selected_id, dlg.selected_path
            self.ctx.settings.set("default_dest_folder_id", self._folder_id)
            self.ctx.settings.set("default_dest_folder_name", self._folder_label)
            self.folder.set_path(self._folder_label)

    def clear_link(self) -> None:
        self.link_edit.clear()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        self.title_label.setText(greeting(datetime.now().hour))
        self.account.reload(
            self.ctx.repo.list_accounts(), int(self.ctx.settings.get("default_account_id")) or None
        )
        self._folder_id = str(self.ctx.settings.get("default_dest_folder_id")) or "root"
        self._folder_label = str(self.ctx.settings.get("default_dest_folder_name")) or "My Drive"
        self.folder.set_path(self._folder_label)
        self._sync()
        self.queue.refresh()
        while self.activity.count():
            taken = self.activity.takeAt(0)
            w = taken.widget() if taken is not None else None
            if w is not None:
                w.deleteLater()
        finished = [
            j for j in self.ctx.repo.list_jobs(limit=30) if j.status in (COMPLETED, FAILED, CANCELLED)
        ]
        for job in finished[:5]:
            self.activity.addWidget(ActivityRow(job))
        self.recent_empty.setVisible(not finished)
        self.recent_card.setVisible(bool(finished))
