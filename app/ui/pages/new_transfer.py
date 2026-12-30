"""New Transfer: paste link → pick destination → Start. Also local upload and Drive download."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.core.folder_scanner import FolderScanner, ScanEntry, ScanResult
from app.core.job_control import JobControl
from app.core.public_link_resolver import Resolution, parse_drive_url, resolve_link
from app.core.upload_engine import scan_local
from app.database.models import KIND_DOWNLOAD, KIND_DRIVE_COPY, KIND_UPLOAD, NewItem
from app.services.workers import run_async
from app.ui.branding import brand
from app.ui.components.inputs import LinkInput
from app.ui.components.selectors import AccountSelector
from app.ui.components.stepper import Stepper
from app.ui.dialogs.dialogs import ErrorDialog, FolderPickerDialog, OAuthSetupDialog, confirm
from app.ui.icons import icon
from app.ui.pages.base import Page
from app.ui.widgets.neu import (
    Collapsible,
    IconBadge,
    NeuButton,
    NeuSurface,
    SegmentedControl,
    Spinner,
    add_shortcut,
    make_label,
    tokens,
)
from app.utils.errors import (
    AuthConfigError,
    CancelledError,
    DriveFlowError,
    InvalidLinkError,
    UnsupportedLinkError,
)
from app.utils.format import fmt_size

logger = logging.getLogger(__name__)
MODE_LINK, MODE_UPLOAD, MODE_DOWNLOAD = 0, 1, 2
BATCH = 500


class DropZone(NeuSurface):
    pathsDropped = Signal(list)

    def __init__(self) -> None:
        super().__init__("inset", radius=10, margin=2, padding=16)
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(8)
        lay.addWidget(IconBadge("upload", 44), 0, Qt.AlignmentFlag.AlignHCenter)
        t = make_label("Drop files or folders here", "h2")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(t)
        s = make_label("Folder structure is preserved. Interrupted uploads resume automatically.", "caption")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(s)
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.add_files = NeuButton("Add files…", "file")
        self.add_folder = NeuButton("Add folder…", "folder")
        row.addWidget(self.add_files)
        row.addWidget(self.add_folder)
        lay.addLayout(row)
        self.setMinimumHeight(210)

    def dragEnterEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.pathsDropped.emit(paths)
            e.acceptProposedAction()


class NewTransferPage(Page):
    """One transfer workflow. Subclasses fix the mode (Transfer / Download / Upload pages)."""

    key = "new"
    title = "Transfer"
    subtitle = "Paste a link, choose where it goes, press Start."
    fixed_mode: int | None = None

    def __init__(self, ctx, parent=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(ctx, parent)
        self.setAcceptDrops(True)
        self._resolution: Resolution | None = None
        self._scan: ScanResult | None = None
        self._items: dict[str, QTreeWidgetItem] = {}
        self._control: JobControl | None = None
        self._analysis_token = 0
        self._progress = [0, 0]
        self._dest_folder_id = str(ctx.settings.get("default_dest_folder_id"))
        self._dest_folder_label = str(ctx.settings.get("default_dest_folder_name"))
        self._local_dest = ""
        self._local_paths: list[str] = []
        self._building = False

        self.mode = SegmentedControl(
            [("Drive link", "link"), ("From computer", "upload"), ("To computer", "download")]
        )
        self.mode.setToolTip("Choose what you want to transfer")
        self.mode.currentChanged.connect(self._mode_changed)
        self.stepper = Stepper(["Paste link", "Analyze", "Select", "Destination", "Confirm"])
        self.body.addWidget(self.stepper)
        self.body.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignLeft)
        self.mode.setVisible(self.fixed_mode is None)  # after parenting, or it flashes as a window

        self._build_source()
        self._build_local_source()
        self._build_destination()
        self._build_footer()
        self.body.addStretch(1)

        add_shortcut(self, "Ctrl+Return", self._start)
        add_shortcut(self, "Ctrl+L", lambda: self.link_edit.setFocus())
        add_shortcut(self, "Esc", self._escape)
        self._poll = QTimer(self)
        self._poll.setInterval(200)
        self._poll.timeout.connect(self._poll_progress)
        start_mode = MODE_LINK if self.fixed_mode is None else self.fixed_mode
        self.mode.blockSignals(True)
        self.mode.set_current(start_mode)
        self.mode.blockSignals(False)
        self._mode_changed(start_mode)

    # ------------------------------------------------------------------ build UI
    def _build_source(self) -> None:
        self.src_card = NeuSurface("raised", radius=16, margin=6, padding=18)
        lay = QVBoxLayout(self.src_card)
        lay.setSpacing(12)
        lay.addWidget(make_label("SOURCE", "section"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.link_edit = LinkInput("Paste a Google Drive link")
        self.link_edit.textChanged.connect(self._link_changed)
        self.link_edit.returnPressed.connect(self._analyze)
        self.analyze_btn = NeuButton("Analyze", "search", "primary")
        self.analyze_btn.setToolTip("Check the link and list its contents  (Enter)")
        self.analyze_btn.clicked.connect(self._analyze)
        self.cancel_btn = NeuButton("Cancel", "cancel", "ghost")
        self.cancel_btn.clicked.connect(self._cancel_analysis)
        self.cancel_btn.hide()
        row.addWidget(self.link_edit, 1)
        row.addWidget(self.analyze_btn)
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)

        self.status_row = QHBoxLayout()
        self.spinner = Spinner(18)
        self.spinner.hide()
        self.status_label = make_label("", "secondary", wrap=True)
        self.status_label.hide()
        self.status_row.addWidget(self.spinner)
        self.status_row.addWidget(self.status_label, 1)
        lay.addLayout(self.status_row)

        self.summary = QWidget()
        sl = QHBoxLayout(self.summary)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(14)
        self.summary_badge = IconBadge("folder", 30)
        sl.addWidget(self.summary_badge)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.summary_name = make_label("", "h2")
        self.summary_meta = make_label("", "secondary")
        col.addWidget(self.summary_name)
        col.addWidget(self.summary_meta)
        sl.addLayout(col, 1)
        self.summary.hide()
        lay.addWidget(self.summary)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Name", "Size"])
        self.tree.setMinimumHeight(240)
        self.tree.setUniformRowHeights(True)
        self.tree.setAccessibleName("Source contents")
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, self.tree.header().ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(self._selection_changed)
        self.tree.hide()
        lay.addWidget(self.tree)
        self.body.addWidget(self.src_card)

    def _build_local_source(self) -> None:
        self.local_card = NeuSurface("raised", radius=16, margin=6, padding=18)
        lay = QVBoxLayout(self.local_card)
        lay.setSpacing(12)
        lay.addWidget(make_label("SOURCE", "section"))
        self.drop = DropZone()
        self.drop.pathsDropped.connect(self._add_local)
        self.drop.add_files.clicked.connect(self._pick_files)
        self.drop.add_folder.clicked.connect(self._pick_folder)
        lay.addWidget(self.drop)
        self.local_list = QListWidget()
        self.local_list.setMinimumHeight(110)
        self.local_list.setMaximumHeight(200)
        self.local_list.setAccessibleName("Selected local items")
        self.local_list.itemDoubleClicked.connect(self._remove_local)
        self.local_hint = make_label("Double-click an entry to remove it.", "caption")
        lay.addWidget(self.local_list)
        lay.addWidget(self.local_hint)
        self.local_list.hide()
        self.local_hint.hide()
        self.body.addWidget(self.local_card)

    def _build_destination(self) -> None:
        self.dest_card = NeuSurface("raised", radius=16, margin=6, padding=18)
        lay = QVBoxLayout(self.dest_card)
        lay.setSpacing(12)
        self.dest_title = make_label("DESTINATION", "section")
        lay.addWidget(self.dest_title)
        acc_row = QHBoxLayout()
        acc_row.setSpacing(10)
        self.acc_label = make_label("Google account")
        self.acc_label.setMinimumWidth(110)
        self.account_combo = AccountSelector()
        self.account_combo.setMinimumWidth(280)
        self.account_combo.currentIndexChanged.connect(self._update_start_state)
        self.connect_btn = NeuButton("Connect account", "account-add", "ghost", compact=True)
        self.connect_btn.clicked.connect(lambda: self.request_page.emit("settings"))
        acc_row.addWidget(self.acc_label)
        acc_row.addWidget(self.account_combo, 1)
        acc_row.addWidget(self.connect_btn)
        lay.addLayout(acc_row)

        self.folder_row = QWidget()
        fr = QHBoxLayout(self.folder_row)
        fr.setContentsMargins(0, 0, 0, 0)
        fr.setSpacing(10)
        self.folder_title = make_label("Folder")
        self.folder_title.setMinimumWidth(110)
        self.folder_path = make_label("My Drive", "secondary")
        self.folder_btn = NeuButton("Browse…", "folder", compact=True)
        self.folder_btn.clicked.connect(self._browse_dest)
        fr.addWidget(self.folder_title)
        fr.addWidget(self.folder_path, 1)
        fr.addWidget(self.folder_btn)
        lay.addWidget(self.folder_row)

        adv = QWidget()
        al = QVBoxLayout(adv)
        al.setContentsMargins(34, 4, 0, 8)
        al.setSpacing(10)
        self.method_combo = QComboBox()
        self.method_combo.addItem("Automatic (server-side copy when allowed)", "auto")
        self.method_combo.addItem("Server-side copy only", "server")
        self.method_combo.addItem("Local streaming only", "stream")
        self.dup_combo = QComboBox()
        self.dup_combo.addItem("Skip identical files", "skip")
        self.dup_combo.addItem("Keep both (never skip)", "keep_both")
        self.method_row = self._adv_row(
            "Transfer method",
            self.method_combo,
            "Server-side copy never leaves Google. Streaming passes data through this PC.",
        )
        al.addWidget(self.method_row)
        al.addWidget(self._adv_row("Existing files", self.dup_combo, ""))
        self.advanced = Collapsible("Advanced settings", adv)
        lay.addWidget(self.advanced)
        self.body.addWidget(self.dest_card)

    @staticmethod
    def _adv_row(label: str, combo: QComboBox, hint: str) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addWidget(make_label(label))
        lay.addWidget(combo)
        if hint:
            lay.addWidget(make_label(hint, "caption", wrap=True))
        return w

    def _build_footer(self) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)
        self.selection_label = make_label("", "secondary")
        self.clear_btn = NeuButton("Clear", "cancel", "ghost")
        self.clear_btn.clicked.connect(self._clear_all)
        self.start_btn = NeuButton("Start transfer", "transfer", "primary")
        self.start_btn.setToolTip("Start  (Ctrl+Enter)")
        self.start_btn.clicked.connect(self._start)
        self.delete_check = QCheckBox("Delete local files after upload")
        self.delete_check.setToolTip(
            "Each file is deleted from this PC right after Google Drive confirms it (size and checksum "
            "checked). Files that fail to upload or change during upload are kept. Deleted files do NOT "
            "go to the Recycle Bin."
        )
        self.delete_check.hide()
        row.addWidget(self.selection_label, 1)
        row.addWidget(self.delete_check)
        row.addWidget(self.clear_btn)
        row.addWidget(self.start_btn)
        self.body.addLayout(row)

    # ------------------------------------------------------------------ modes / state
    def _mode_changed(self, idx: int) -> None:
        link_mode = idx in (MODE_LINK, MODE_DOWNLOAD)
        self.src_card.setVisible(link_mode)
        self.local_card.setVisible(idx == MODE_UPLOAD)
        self.method_row.setVisible(idx == MODE_LINK)
        self.delete_check.setVisible(idx == MODE_UPLOAD)
        if idx == MODE_DOWNLOAD:
            self.dest_title.setText("DESTINATION ON THIS PC")
            self.acc_label.setText("Read using")
            self.folder_title.setText("Save to")
            self.folder_path.setText(self._local_dest or "Choose a folder…")
            self.start_btn.setText("Start download")
            self.start_btn.set_icon_name("download")
        else:
            self.dest_title.setText("DESTINATION")
            self.acc_label.setText("Google account")
            self.folder_title.setText("Folder")
            self.folder_path.setText(self._dest_folder_label)
            self.start_btn.setText("Start upload" if idx == MODE_UPLOAD else "Start transfer")
            self.start_btn.set_icon_name("upload" if idx == MODE_UPLOAD else "transfer")
        self._update_start_state()

    def refresh(self) -> None:
        current = self.account_combo.currentData()
        self.account_combo.blockSignals(True)
        self.account_combo.clear()
        accounts = self.ctx.repo.list_accounts()
        default = int(self.ctx.settings.get("default_account_id"))
        select = 0
        for i, a in enumerate(accounts):
            self.account_combo.addItem(a.email, a.id)
            if (current and a.id == current) or (not current and (a.id == default or a.is_default)):
                select = i
        if accounts:
            self.account_combo.setCurrentIndex(select)
        self.account_combo.blockSignals(False)
        self.account_combo.setEnabled(bool(accounts))
        self.connect_btn.setVisible(not accounts)
        if not accounts:
            self.account_combo.addItem("No account connected")
        self._dest_folder_id = str(self.ctx.settings.get("default_dest_folder_id")) or "root"
        self._dest_folder_label = str(self.ctx.settings.get("default_dest_folder_name")) or "My Drive"
        if self.mode.current() != MODE_DOWNLOAD:
            self.folder_path.setText(self._dest_folder_label)
        self._update_start_state()

    def _account_id(self) -> int | None:
        data = self.account_combo.currentData()
        return int(data) if data else None

    def _update_start_state(self) -> None:
        mode = self.mode.current()
        has_acc = self._account_id() is not None
        selected = self._selected_count()
        if mode == MODE_UPLOAD:
            ready = has_acc and bool(self._local_paths)
            self.selection_label.setText(
                f"{len(self._local_paths)} item(s) ready" if self._local_paths else ""
            )
        else:
            ready = has_acc and selected > 0 and not self._building and self._control is None
            if mode == MODE_DOWNLOAD:
                ready = ready and bool(self._local_dest)
            if self._scan is not None:
                files = [e for e in self._scan.files if e.transferable]
                size = self._selected_bytes()
                self.selection_label.setText(f"{selected} of {len(files)} files selected · {fmt_size(size)}")
            else:
                self.selection_label.setText("")
        self.start_btn.setEnabled(ready)
        self._update_steps(mode, has_acc, selected, ready)
        self.clear_btn.setEnabled(bool(self.link_edit.text() or self._local_paths))
        self.analyze_btn.setEnabled(bool(self.link_edit.text().strip()) and self._control is None)

    def _update_steps(self, mode: int, has_acc: bool, selected: int, ready: bool) -> None:
        if mode == MODE_UPLOAD:
            self.stepper.set_steps(["Choose files", "Destination", "Confirm"])
            self.stepper.set_current(0 if not self._local_paths else (2 if ready else 1))
            return
        self.stepper.set_steps(
            [
                "Paste link",
                "Analyze",
                "Select",
                "Save to" if mode == MODE_DOWNLOAD else "Destination",
                "Confirm",
            ]
        )
        if not self.link_edit.text().strip():
            step = 0
        elif self._control is not None or self._scan is None:
            step = 1
        elif selected == 0:
            step = 2
        else:
            step = 4 if ready else 3
        self.stepper.set_current(step)

    def start_with_link(self, link: str, account_id: int | None = None) -> None:
        """Entry point for Home's Quick Transfer: fill the link and analyze it."""
        self.refresh()
        if account_id is not None:
            for i in range(self.account_combo.count()):
                if self.account_combo.itemData(i) == account_id:
                    self.account_combo.setCurrentIndex(i)
        self.link_edit.setText(link)
        self._analyze()

    # ------------------------------------------------------------------ link analysis
    def _paste(self) -> None:
        text = QGuiApplication.clipboard().text().strip()
        if text:
            self.link_edit.setText(text)
            self._analyze()

    def _link_changed(self, _text: str) -> None:
        if self._control is None:
            self._reset_result()
        self._update_start_state()

    def _reset_result(self) -> None:
        self._resolution = None
        self._scan = None
        self._items.clear()
        self.tree.clear()
        self.tree.hide()
        self.summary.hide()
        self.status_label.setText("")
        self.status_label.hide()
        self.status_label.setProperty("role", "secondary")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _show_status(self, text: str, error: bool = False, busy: bool = False) -> None:
        text = brand(text)
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))
        self.status_label.setProperty("role", "error" if error else "secondary")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self.spinner.start() if busy else self.spinner.stop()

    def _analyze(self) -> None:
        if self._control is not None or not self.link_edit.text().strip():
            return
        self._reset_result()
        try:
            link = parse_drive_url(self.link_edit.text())
        except (InvalidLinkError, UnsupportedLinkError) as exc:
            self._show_status(exc.message, error=True)
            return
        account_id = self._account_id()
        if account_id is None:
            self._show_status(
                "Connect a Google account first — EasyDrive reads shared links through your own account.",
                error=True,
            )
            return
        self._control = JobControl()
        control = self._control
        self._analysis_token += 1
        token = self._analysis_token
        self._progress = [0, 0]
        self.analyze_btn.hide()
        self.cancel_btn.show()
        self._show_status("Checking link…", busy=True)
        self._poll.start()

        def work() -> tuple[Resolution, ScanResult]:
            client = self.ctx.client_for(account_id, control)
            res = resolve_link(client, link)
            scan = FolderScanner(client).scan(
                res, control=control, on_progress=lambda f, d: self._progress.__setitem__(slice(0, 2), [f, d])
            )
            return res, scan

        def done(result: tuple[Resolution, ScanResult]) -> None:
            if token != self._analysis_token:
                return
            self._finish_analysis()
            self._show_result(*result)

        def fail(err: DriveFlowError) -> None:
            if token != self._analysis_token:
                return
            self._finish_analysis()
            self._show_status(err.message, error=True)
            if err.detail:
                self.notify.emit("warning", err.message, err.detail)

        run_async(work, done, fail, None)

    def _poll_progress(self) -> None:
        if self._control is not None and self.spinner.isVisible():
            f, d = self._progress
            if f or d:
                self._show_status(f"Scanning folders… {f:,} files, {d:,} folders found", busy=True)

    def _finish_analysis(self) -> None:
        self._poll.stop()
        self._control = None
        self.cancel_btn.hide()
        self.analyze_btn.show()
        self.spinner.stop()
        self._update_start_state()

    def _cancel_analysis(self) -> None:
        if self._control is not None:
            self._control.cancel()
            self._analysis_token += 1
            self._finish_analysis()
            self._show_status("Analysis cancelled.")

    def _escape(self) -> None:
        if self._control is not None:
            self._cancel_analysis()

    def _show_result(self, res: Resolution, scan: ScanResult) -> None:
        self._resolution, self._scan = res, scan
        self.status_label.setText("")
        self.status_label.hide()
        self.summary_badge.set_icon("folder" if res.is_folder else "file")
        self.summary_name.setText(res.name)
        files = list(scan.files)
        parts = []
        if res.is_folder:
            parts += ["Folder", f"{len(files):,} files", f"{max(0, len(scan.folders) - 1):,} subfolders"]
        else:
            parts += ["File"]
        parts.append(
            fmt_size(scan.total_bytes) if (files and scan.total_bytes) or res.size else "size unknown"
        )
        if scan.skipped:
            parts.append(f"{len(scan.skipped)} can't be transferred")
        self.summary_meta.setText("  ·  ".join(parts))
        self.summary.show()
        for w in res.warnings:
            self._show_status(w)
        if res.is_folder:
            self.tree.show()
        self._populate_tree(scan)

    def _populate_tree(self, scan: ScanResult) -> None:
        """Build the preview tree in small batches so the UI stays responsive."""
        self.tree.blockSignals(True)
        self.tree.clear()
        self._items.clear()
        self._building = True
        self._update_start_state()
        entries = scan.entries
        pos = [0]
        token = self._analysis_token

        def step() -> None:
            if token != self._analysis_token and self._control is not None:
                return
            end = min(pos[0] + BATCH, len(entries))
            for e in entries[pos[0] : end]:
                self._add_tree_item(e)
            pos[0] = end
            if end < len(entries):
                QTimer.singleShot(0, step)
            else:
                self._building = False
                self.tree.blockSignals(False)
                first = self.tree.topLevelItem(0)
                if first is not None:
                    first.setExpanded(True)
                self._update_start_state()

        step()

    def _add_tree_item(self, e: ScanEntry) -> None:
        parent = self._items.get(e.parent) if e.parent else None
        it = QTreeWidgetItem([e.name, "" if e.is_folder else fmt_size(e.size)])
        it.setData(0, Qt.ItemDataRole.UserRole, e.rel_path)
        it.setIcon(0, icon("folder" if e.is_folder else "file", tokens().text_secondary, 16))
        it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        flags = it.flags() | Qt.ItemFlag.ItemIsUserCheckable
        if e.skip_reason:
            it.setFlags(flags & ~Qt.ItemFlag.ItemIsUserCheckable & ~Qt.ItemFlag.ItemIsEnabled)
            it.setToolTip(0, e.skip_reason)
            it.setText(1, "skipped")
            it.setToolTip(1, e.skip_reason)
        else:
            if e.is_folder:
                flags |= Qt.ItemFlag.ItemIsAutoTristate
            it.setFlags(flags)
            it.setCheckState(0, Qt.CheckState.Checked)
        if parent is None:
            self.tree.addTopLevelItem(it)
        else:
            parent.addChild(it)
        self._items[e.rel_path] = it

    def _selection_changed(self, *_: object) -> None:
        if not self._building:
            self._update_start_state()

    def _selected_entries(self) -> tuple[list[ScanEntry], list[ScanEntry]]:
        assert self._scan is not None
        files, folders = [], []
        for e in self._scan.entries:
            it = self._items.get(e.rel_path)
            if it is None or e.skip_reason:
                continue
            state = it.checkState(0)
            if e.is_folder:
                if state != Qt.CheckState.Unchecked:
                    folders.append(e)
            elif state == Qt.CheckState.Checked:
                files.append(e)
        return files, folders

    def _selected_count(self) -> int:
        if self._scan is None or self._building:
            return 0
        return len(self._selected_entries()[0])

    def _selected_bytes(self) -> int:
        if self._scan is None or self._building:
            return 0
        return sum(e.size for e in self._selected_entries()[0])

    # ------------------------------------------------------------------ local source
    def _pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose files to upload")
        self._add_local(paths)

    def _pick_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to upload")
        if path:
            self._add_local([path])

    def _add_local(self, paths: list[str]) -> None:
        for p in paths:
            if p and p not in self._local_paths:
                self._local_paths.append(p)
        self._refresh_local_list()

    def _remove_local(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path in self._local_paths:
            self._local_paths.remove(path)
        self._refresh_local_list()

    def _refresh_local_list(self) -> None:
        self.local_list.clear()
        for p in self._local_paths:
            it = QListWidgetItem(
                icon("folder" if Path(p).is_dir() else "file", tokens().text_secondary, 16), p
            )
            it.setData(Qt.ItemDataRole.UserRole, p)
            self.local_list.addItem(it)
        self.local_list.setVisible(bool(self._local_paths))
        self.local_hint.setVisible(bool(self._local_paths))
        self._update_start_state()

    def dragEnterEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if self.mode.current() == MODE_UPLOAD and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._add_local([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # ------------------------------------------------------------------ destination
    def _browse_dest(self) -> None:
        if self.mode.current() == MODE_DOWNLOAD:
            path = QFileDialog.getExistingDirectory(self, "Save to folder", self._local_dest or "")
            if path:
                self._local_dest = path
                self.folder_path.setText(path)
                self._update_start_state()
            return
        account_id = self._account_id()
        if account_id is None:
            self.notify.emit("info", "Connect a Google account first.", "")
            return
        dlg = FolderPickerDialog(
            lambda: self.ctx.client_for(account_id), self.window(), start_label="My Drive"
        )
        if dlg.exec():
            self._dest_folder_id, self._dest_folder_label = dlg.selected_id, dlg.selected_path
            self.folder_path.setText(self._dest_folder_label)

    # ------------------------------------------------------------------ actions
    def _clear_all(self) -> None:
        if self._control is not None:
            self._cancel_analysis()
        self.link_edit.clear()
        self._local_paths.clear()
        self._refresh_local_list()
        self._reset_result()
        self._update_start_state()

    def _start(self) -> None:
        if not self.start_btn.isEnabled():
            return
        mode, account_id = self.mode.current(), self._account_id()
        assert account_id is not None
        account = self.ctx.repo.get_account(account_id)
        who = account.email if account else "account"
        self.ctx.settings.set("duplicate_policy", self.dup_combo.currentData())
        if mode == MODE_UPLOAD:
            delete_local = self.delete_check.isChecked()
            if delete_local and not confirm(
                self.window(),
                "Delete local files after upload?",
                f"{len(self._local_paths)} selected item(s) will be permanently deleted from this computer "
                "as soon as each file is uploaded and verified. They will not go to the Recycle Bin.",
                "Upload and delete",
                danger=True,
            ):
                return
            self._start_upload(account_id, who, delete_local)
        else:
            self._start_link_job(mode, account_id, who)

    def _start_link_job(self, mode: int, account_id: int, who: str) -> None:
        assert self._resolution is not None and self._scan is not None
        res = self._resolution
        files, folders = self._selected_entries()
        chosen = [*folders, *files]
        rel_keep = {e.rel_path for e in chosen}
        items = [
            NewItem(
                rel_path=e.rel_path,
                name=e.name,
                is_folder=e.is_folder,
                source_id=e.id,
                resource_key=e.resource_key or (res.link.resource_key if e.id == res.meta["id"] else ""),
                mime=e.mime,
                size=e.size,
                md5=e.md5,
            )
            for e in self._scan.entries
            if e.rel_path in rel_keep
        ]
        if mode == MODE_DOWNLOAD:
            job_id = self.ctx.jobs.create_job(
                kind=KIND_DOWNLOAD,
                title=res.name,
                items=items,
                source=self.link_edit.text().strip(),
                source_id=res.meta["id"],
                resource_key=res.link.resource_key,
                account_id=account_id,
                local_dir=self._local_dest,
                dest_label=self._local_dest,
            )
        else:
            job_id = self.ctx.jobs.create_job(
                kind=KIND_DRIVE_COPY,
                title=res.name,
                items=items,
                source=self.link_edit.text().strip(),
                source_id=res.meta["id"],
                resource_key=res.link.resource_key,
                account_id=account_id,
                dest_folder_id=self._dest_folder_id,
                mode=self.method_combo.currentData(),
                dest_label=f"{who} · {self._dest_folder_label}",
            )
        self.ctx.settings.set("default_dest_folder_id", self._dest_folder_id)
        self.ctx.settings.set("default_dest_folder_name", self._dest_folder_label)
        logger.info("Created job %s (%d items)", job_id, len(items))
        self.notify.emit("success", f"“{res.name}” was added to the queue.", "")
        self._clear_all()
        self.request_page.emit("home")

    def _start_upload(self, account_id: int, who: str, delete_local: bool = False) -> None:
        paths = list(self._local_paths)
        self.start_btn.setEnabled(False)
        self.notify.emit("info", "Reading your files…", "")

        def work() -> list[NewItem]:
            return scan_local(paths)

        def done(items: list[NewItem]) -> None:
            if not any(not i.is_folder for i in items):
                self.notify.emit("warning", "Nothing to upload: the selection has no files.", "")
                self._update_start_state()
                return
            title = Path(paths[0]).name + (f" +{len(paths) - 1} more" if len(paths) > 1 else "")
            self.ctx.jobs.create_job(
                kind=KIND_UPLOAD,
                title=title,
                items=items,
                source="Computer",
                account_id=account_id,
                dest_folder_id=self._dest_folder_id,
                dest_label=f"{who} · {self._dest_folder_label}",
                delete_local=int(delete_local),
            )
            self.delete_check.setChecked(False)
            self.notify.emit("success", f"“{title}” was added to the queue.", "")
            self._clear_all()
            self.request_page.emit("home")

        def fail(err: DriveFlowError) -> None:
            self._update_start_state()
            ErrorDialog(err.message, err.detail, self.window()).exec()

        run_async(work, done, fail)

    def prompt_oauth_setup(self) -> None:
        OAuthSetupDialog(self.window()).exec()


class TransferPage(NewTransferPage):
    key = "transfer"
    title = "Transfer"
    subtitle = "Copy a shared Google Drive link into your own Drive."
    fixed_mode = MODE_LINK


class DownloadPage(NewTransferPage):
    key = "download"
    title = "Download"
    subtitle = "Save a shared Google Drive link to this computer."
    fixed_mode = MODE_DOWNLOAD


class UploadPage(NewTransferPage):
    key = "upload"
    title = "Upload"
    subtitle = "Send files and folders from this computer to Google Drive."
    fixed_mode = MODE_UPLOAD


__all__ = [
    "NewTransferPage",
    "TransferPage",
    "DownloadPage",
    "UploadPage",
    "AuthConfigError",
    "CancelledError",
]
