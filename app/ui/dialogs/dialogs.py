"""Themed dialogs: error details, confirmation, destination folder picker, OAuth setup, job details."""

from __future__ import annotations

import webbrowser
from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QParallelAnimationGroup, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.drive_client import DriveClient
from app.database.models import ITEM_FAILED, PENDING, Job
from app.database.repository import Repository
from app.services.workers import run_async
from app.themes.theme_manager import ThemeManager
from app.themes.tokens import DUR_BASE, DUR_FAST, ELEVATION_FLYOUT, RADIUS_DIALOG
from app.ui.branding import brand
from app.ui.components.buttons import IconButton
from app.ui.icons import icon
from app.ui.widgets.neu import (
    Collapsible,
    NeuButton,
    Spinner,
    make_label,
    tokens,
)
from app.ui.widgets.painting import raised_pixmap
from app.utils.errors import AuthConfigError, DriveFlowError
from app.utils.format import fmt_size


class NeuDialog(QDialog):
    """Frameless Fluent dialog: rounded card with a soft shadow, fade/slide in and a quick fade out."""

    def __init__(self, title: str, parent: QWidget | None = None, width: int = 460) -> None:
        super().__init__(parent)
        self.setObjectName("NeuDialog")
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(width + 2 * ELEVATION_FLYOUT)
        self._closing = False
        e = ELEVATION_FLYOUT
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(e + 24, e + 16, e + 24, e + 20)
        self.root.setSpacing(14)
        head = QHBoxLayout()
        self.title_label = make_label(title, "subtitle")
        self._close_btn = IconButton("close", "Close", size=28, icon_size=16)
        self._close_btn.clicked.connect(self.reject)
        head.addWidget(self.title_label, 1)
        head.addWidget(self._close_btn)
        self.root.addLayout(head)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(6)
        self.buttons.addStretch(1)
        ThemeManager.instance().theme_changed.connect(lambda *_: self.update())

    def add_buttons(self, *buttons: NeuButton) -> None:
        for b in buttons:
            self.buttons.addWidget(b)
        self.root.addSpacing(6)
        self.root.addLayout(self.buttons)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = ThemeManager.instance().tokens, self.devicePixelRatioF()
        p = QPainter(self)
        p.drawPixmap(
            0, 0, raised_pixmap(
                self.width(), self.height(), RADIUS_DIALOG, ELEVATION_FLYOUT, t, dpr, strength=2.2, glass=False
            )
        )

    def mousePressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        handle = self.windowHandle()
        if e.button() == Qt.MouseButton.LeftButton and handle is not None and e.position().y() < 64:
            handle.startSystemMove()
        super().mousePressEvent(e)

    def _animated(self) -> bool:
        return QGuiApplication.platformName() != "offscreen"

    def showEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().showEvent(e)
        if not self._animated():
            return
        end = self.pos()
        self.setWindowOpacity(0.0)
        self.move(end + QPoint(0, 10))
        group = QParallelAnimationGroup(self)
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(DUR_BASE)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        slide = QPropertyAnimation(self, b"pos", self)
        slide.setDuration(DUR_BASE)
        slide.setStartValue(end + QPoint(0, 10))
        slide.setEndValue(end)
        slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(fade)
        group.addAnimation(slide)
        group.start(QParallelAnimationGroup.DeletionPolicy.DeleteWhenStopped)

    def done(self, r: int) -> None:
        if self._closing or not self.isVisible() or not self._animated():
            super().done(r)
            return
        self._closing = True
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(DUR_FAST)
        fade.setStartValue(self.windowOpacity())
        fade.setEndValue(0.0)
        fade.finished.connect(lambda: super(NeuDialog, self).done(r))
        fade.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)


class ErrorDialog(NeuDialog):
    def __init__(self, message: str, detail: str = "", parent: QWidget | None = None) -> None:
        super().__init__("Something went wrong", parent, 520)
        message, detail = brand(message), brand(detail)
        self.root.addWidget(make_label(message, wrap=True))
        if detail:
            box = QPlainTextEdit(detail)
            box.setReadOnly(True)
            box.setMinimumHeight(110)
            box.setMaximumHeight(200)
            self.root.addWidget(Collapsible("Technical details", box))
            copy = NeuButton("Copy details", "file", compact=True)
            copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(f"{message}\n\n{detail}"))
            self.add_buttons(copy)
        close = NeuButton("Close", variant="primary")
        close.clicked.connect(self.accept)
        close.setFocus()
        self.add_buttons(close)


class ConfirmDialog(NeuDialog):
    def __init__(
        self,
        parent: QWidget,
        title: str,
        text: str,
        confirm_label: str = "Confirm",
        danger: bool = False,
    ) -> None:
        super().__init__(title, parent, 420)
        self.root.addWidget(make_label(text, "secondary", wrap=True))
        cancel = NeuButton("Cancel")
        self.ok = NeuButton(confirm_label, variant="danger" if danger else "primary")
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self.accept)
        self.add_buttons(cancel, self.ok)
        self.ok.setFocus()


def confirm(
    parent: QWidget, title: str, text: str, confirm_label: str = "Confirm", danger: bool = False
) -> bool:
    return ConfirmDialog(parent, title, text, confirm_label, danger).exec() == QDialog.DialogCode.Accepted


class OAuthSetupDialog(NeuDialog):
    """Guides the user to supply their own Google OAuth client (nothing is bundled in the app)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Set up Google sign-in", parent, 560)
        self.root.addWidget(
            make_label(
                "EasyDrive signs in with Google OAuth — it never sees your password. Google requires "
                "each app to have an OAuth client, and EasyDrive doesn't ship one. Create a free one in "
                "about two minutes:",
                "secondary",
                wrap=True,
            )
        )
        steps = make_label(
            "1.  Open Google Cloud Console → APIs & Services → enable the Google Drive API.\n"
            "2.  Credentials → Create credentials → OAuth client ID → Application type: Desktop app.\n"
            "3.  Paste the Client ID and Client secret below (or choose the downloaded JSON file).",
            wrap=True,
        )
        self.root.addWidget(steps)
        self.client_id = QLineEdit()
        self.client_id.setPlaceholderText("Client ID  (…apps.googleusercontent.com)")
        self.client_id.setAccessibleName("Client ID")
        self.client_secret = QLineEdit()
        self.client_secret.setPlaceholderText("Client secret")
        self.client_secret.setAccessibleName("Client secret")
        self.client_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.client_id.returnPressed.connect(self.client_secret.setFocus)
        self.client_secret.returnPressed.connect(self._save)
        self.root.addWidget(self.client_id)
        self.root.addWidget(self.client_secret)
        self.status = make_label("", "error", wrap=True)
        self.status.hide()
        self.root.addWidget(self.status)
        console = NeuButton("Open Cloud Console", "link", variant="ghost")
        console.clicked.connect(lambda: webbrowser.open("https://console.cloud.google.com/apis/credentials"))
        file_btn = NeuButton("Use JSON file…", "folder", variant="ghost")
        file_btn.clicked.connect(self._pick)
        save = NeuButton("Save", "check", variant="primary")
        save.clicked.connect(self._save)
        self.add_buttons(console, file_btn, save)

    def _save(self) -> None:
        from app.core.auth_manager import save_client_credentials

        try:
            save_client_credentials(self.client_id.text(), self.client_secret.text())
        except AuthConfigError as exc:
            self.status.setText(exc.message)
            self.status.show()
            return
        self.accept()

    def _pick(self) -> None:
        from app.core.auth_manager import import_client_secret

        path, _ = QFileDialog.getOpenFileName(self, "Choose OAuth client JSON", "", "JSON (*.json)")
        if not path:
            return
        try:
            import_client_secret(path)
        except AuthConfigError as exc:
            self.status.setText(exc.message)
            self.status.show()
            return
        self.accept()


class FolderPickerDialog(NeuDialog):
    """Browse and create folders in a Drive account (lazy-loaded, never blocks the UI)."""

    def __init__(
        self,
        client_factory: Callable[[], DriveClient],
        parent: QWidget | None = None,
        start_label: str = "My Drive",
    ) -> None:
        super().__init__("Choose destination folder", parent, 520)
        self._factory = client_factory
        self.selected_id, self.selected_path = "root", start_label
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumHeight(300)
        self.tree.setIconSize(self.tree.iconSize() * 1)
        self.tree.setAccessibleName("Drive folders")
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemSelectionChanged.connect(self._sel)
        self.root.addWidget(self.tree)
        row = QHBoxLayout()
        self.spinner = Spinner(18)
        self.spinner.hide()
        self.path_label = make_label("", "caption")
        row.addWidget(self.spinner)
        row.addWidget(self.path_label, 1)
        self.root.addLayout(row)
        new = NeuButton("New folder", "folder-plus")
        new.clicked.connect(self._new_folder)
        cancel = NeuButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = NeuButton("Select folder", "check", variant="primary")
        self.ok.clicked.connect(self.accept)
        self.add_buttons(new, cancel, self.ok)
        self._root_item = self._make_item(None, "root", start_label)
        self.tree.addTopLevelItem(self._root_item)
        self.tree.setCurrentItem(self._root_item)
        self._root_item.setExpanded(True)

    def _make_item(self, parent: QTreeWidgetItem | None, fid: str, name: str) -> QTreeWidgetItem:
        it = QTreeWidgetItem([name])
        it.setData(0, Qt.ItemDataRole.UserRole, fid)
        it.setData(0, Qt.ItemDataRole.UserRole + 1, False)  # loaded?
        it.setIcon(0, icon("folder", tokens().text_secondary, 18))
        it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        path = name if parent is None else f"{parent.data(0, Qt.ItemDataRole.UserRole + 2)} / {name}"
        it.setData(0, Qt.ItemDataRole.UserRole + 2, path)
        if parent is not None:
            parent.addChild(it)
        return it

    def _expand(self, item: QTreeWidgetItem) -> None:
        if item.data(0, Qt.ItemDataRole.UserRole + 1):
            return
        item.setData(0, Qt.ItemDataRole.UserRole + 1, True)
        fid = item.data(0, Qt.ItemDataRole.UserRole)
        self.spinner.start()

        def work() -> list[tuple[str, str]]:
            c = self._factory()
            return sorted(
                ((f["id"], f["name"]) for f in c.list_children(fid, folders_only=True)),
                key=lambda x: x[1].lower(),
            )

        def done(rows: list[tuple[str, str]]) -> None:
            self.spinner.stop()
            for child_id, name in rows:
                self._make_item(item, child_id, name)
            if not rows:
                item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

        def fail(err: DriveFlowError) -> None:
            self.spinner.stop()
            item.setData(0, Qt.ItemDataRole.UserRole + 1, False)
            self.path_label.setText(err.message)

        run_async(work, done, fail)

    def _sel(self) -> None:
        items = self.tree.selectedItems()
        if items:
            self.selected_id = items[0].data(0, Qt.ItemDataRole.UserRole)
            self.selected_path = items[0].data(0, Qt.ItemDataRole.UserRole + 2)
            self.path_label.setText(self.selected_path)

    def _new_folder(self) -> None:
        parent = self.tree.currentItem() or self._root_item
        name, ok = QInputDialog.getText(self, "New folder", "Folder name:", QLineEdit.EchoMode.Normal)
        name = name.strip()
        if not ok or not name:
            return
        pid = parent.data(0, Qt.ItemDataRole.UserRole)
        self.spinner.start()

        def work() -> dict:  # type: ignore[type-arg]
            return self._factory().ensure_folder(name, pid)

        def done(meta: dict) -> None:  # type: ignore[type-arg]
            self.spinner.stop()
            parent.setData(0, Qt.ItemDataRole.UserRole + 1, True)
            child = self._make_item(parent, meta["id"], meta["name"])
            parent.setExpanded(True)
            self.tree.setCurrentItem(child)

        def fail(err: DriveFlowError) -> None:
            self.spinner.stop()
            ErrorDialog(err.message, err.detail, self).exec()

        run_async(work, done, fail)


class JobDetailsDialog(NeuDialog):
    """Per-file view of a job with errors; failed items first."""

    LIMIT = 3000

    def __init__(self, repo: Repository, job: Job, parent: QWidget | None = None) -> None:
        super().__init__(job.title, parent, 760)
        self.resize(820, 520)
        head = make_label(
            f"{job.total_files} files · {fmt_size(job.total_bytes)} · {job.method or 'method pending'}",
            "secondary",
        )
        self.root.addWidget(head)
        if job.error:
            self.root.addWidget(make_label(job.error, wrap=True))
        items = repo.list_items(job.id, folders=False, limit=self.LIMIT)
        items.sort(key=lambda i: 0 if i.status == ITEM_FAILED else 1 if i.status == PENDING else 2)
        table = QTableWidget(len(items), 4)
        table.setHorizontalHeaderLabels(["File", "Size", "Status", "Note"])
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setShowGrid(False)
        hdr = table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for r, it in enumerate(items):
            for c, text in enumerate(
                [it.rel_path, fmt_size(it.size), it.status.title(), it.error or it.method]
            ):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                table.setItem(r, c, cell)
        self.root.addWidget(table, 1)
        total = repo.count_items(job.id)
        if total > self.LIMIT:
            self.root.addWidget(make_label(f"Showing first {self.LIMIT} of {total} files.", "caption"))
        close = NeuButton("Close", variant="primary")
        close.clicked.connect(self.accept)
        self.add_buttons(close)


__all__ = [
    "NeuDialog",
    "ErrorDialog",
    "confirm",
    "OAuthSetupDialog",
    "FolderPickerDialog",
    "JobDetailsDialog",
    "QTimer",
]
