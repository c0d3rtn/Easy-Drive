"""Settings: appearance, transfers, startup, logs; advanced options collapsed by default."""

from __future__ import annotations

import os
import shutil
import zipfile
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.services import startup
from app.services.workers import run_async
from app.themes.theme_manager import ThemeManager
from app.ui.branding import DISPLAY_NAME
from app.ui.components.panels import SettingsPanel, setting_row
from app.ui.dialogs.dialogs import FolderPickerDialog
from app.ui.pages.accounts import AccountsPage
from app.ui.pages.base import Page
from app.ui.widgets.neu import (
    Collapsible,
    NeuButton,
    NeuToggle,
    SegmentedControl,
    make_label,
)
from app.utils.errors import DriveFlowError
from app.utils.paths import APP_VERSION, app_data_dir, log_file, resource_path

THEME_ORDER = ["light", "dark"]


def group(title: str) -> tuple[SettingsPanel, QVBoxLayout]:
    panel = SettingsPanel(title)
    return panel, panel.box


class SettingsPage(Page):
    key = "settings"
    title = "Settings"
    subtitle = "Make EasyDrive yours."

    def __init__(self, ctx, parent=None) -> None:  # type: ignore[no-untyped-def]
        super().__init__(ctx, parent)
        s = ctx.settings
        self._loading = True

        # --- accounts (Google sign-in lives here)
        self.accounts = AccountsPage(ctx, embedded=True)
        self.accounts.request_page.connect(self.request_page)
        self.accounts.notify.connect(self.notify)
        acc_card = SettingsPanel("Google accounts")
        acc_card.title_label.hide()  # AccountsPage brings its own header
        acc_card.add_widget(self.accounts)
        self.body.addWidget(acc_card)

        # --- appearance
        card, lay = group("Appearance")
        self.theme_ctl = SegmentedControl([("Light", "sun"), ("Dark", "moon")])
        self.theme_ctl.currentChanged.connect(self._theme_chosen)
        lay.addWidget(setting_row("Theme", "Switches instantly.", self.theme_ctl))
        self.body.addWidget(card)

        # --- transfers
        card, lay = group("Transfers")
        self.account_combo = QComboBox()
        self.account_combo.setMinimumWidth(240)
        self.account_combo.currentIndexChanged.connect(self._account_changed)
        lay.addWidget(setting_row("Default account", "Preselected on New Transfer.", self.account_combo))
        self.folder_label = make_label(str(s.get("default_dest_folder_name")), "secondary")
        self.folder_btn = NeuButton("Choose…", "folder", compact=True)
        self.folder_btn.clicked.connect(self._pick_folder)
        fw = QWidget()
        fl = QHBoxLayout(fw)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.folder_label)
        fl.addWidget(self.folder_btn)
        lay.addWidget(setting_row("Default destination folder", "", fw))
        self.concurrent = QSpinBox()
        self.concurrent.setRange(1, 16)
        self.concurrent.valueChanged.connect(lambda v: self._set("max_concurrent", v))
        lay.addWidget(
            setting_row(
                "Maximum concurrent transfers",
                "Files copied at the same time across all jobs.",
                self.concurrent,
            )
        )
        self.body.addWidget(card)

        # --- startup
        card, lay = group("Startup")
        self.t_startup = NeuToggle()
        self.t_startup.toggled.connect(self._startup_toggled)
        lay.addWidget(setting_row("Launch EasyDrive when I sign in to Windows", "", self.t_startup))
        self.t_resume = NeuToggle()
        self.t_resume.toggled.connect(lambda v: self._set("resume_on_start", v))
        lay.addWidget(
            setting_row(
                "Resume interrupted transfers on start",
                "Unfinished transfers continue where they stopped.",
                self.t_resume,
            )
        )
        self.body.addWidget(card)

        # --- logs & about
        card, lay = group("Support")
        export = NeuButton("Export logs…", "download", compact=True)
        export.clicked.connect(self._export_logs)
        lay.addWidget(setting_row("Log export", "Secrets and tokens are always redacted.", export))
        open_dir = NeuButton("Open folder", "folder", compact=True)
        open_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_data_dir()))))
        lay.addWidget(setting_row("Data folder", str(app_data_dir()), open_dir))
        notices = NeuButton("View", "open", compact=True)
        notices.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(resource_path("assets/icons/fluent/LICENSE.txt")))
            )
        )
        lay.addWidget(setting_row("Open-source notices", "Fluent UI System Icons (MIT) and others.", notices))
        lay.addWidget(setting_row("Version", "", make_label(f"{DISPLAY_NAME} {APP_VERSION}", "secondary")))
        self.body.addWidget(card)

        # --- advanced (collapsed)
        adv = QWidget()
        al = QVBoxLayout(adv)
        al.setContentsMargins(4, 8, 4, 8)
        al.setSpacing(4)
        self.retries = QSpinBox()
        self.retries.setRange(0, 15)
        self.retries.valueChanged.connect(lambda v: self._set("max_retries", v))
        al.addWidget(setting_row("Retry attempts", "Per request, with exponential backoff.", self.retries))
        self.backoff = QSpinBox()
        self.backoff.setRange(1, 30)
        self.backoff.setSuffix(" s")
        self.backoff.valueChanged.connect(lambda v: self._set("retry_backoff", float(v)))
        al.addWidget(setting_row("Retry base delay", "Doubles on every retry.", self.backoff))
        self.mode_combo = QComboBox()
        for label, val in (
            ("Automatic", "auto"),
            ("Server-side copy only", "server"),
            ("Local streaming only", "stream"),
        ):
            self.mode_combo.addItem(label, val)
        self.mode_combo.currentIndexChanged.connect(
            lambda _i: self._set("transfer_mode", self.mode_combo.currentData())
        )
        al.addWidget(setting_row("Default transfer method", "", self.mode_combo))
        self.strategy = QComboBox()
        self.strategy.addItem("Stream directly (no temp files)", "pipe")
        self.strategy.addItem("Spool through temporary files", "spool")
        self.strategy.currentIndexChanged.connect(
            lambda _i: self._set("stream_strategy", self.strategy.currentData())
        )
        al.addWidget(
            setting_row("Streaming strategy", "Applies to local streaming transfers.", self.strategy)
        )
        self.chunk = QSpinBox()
        self.chunk.setRange(1, 64)
        self.chunk.setSuffix(" MB")
        self.chunk.valueChanged.connect(lambda v: self._set("chunk_mb", v))
        al.addWidget(setting_row("Upload chunk size", "", self.chunk))
        self.temp_label = make_label("", "secondary")
        temp_btn = NeuButton("Change…", "folder", compact=True)
        temp_btn.clicked.connect(self._pick_temp)
        tw = QWidget()
        tl = QHBoxLayout(tw)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.temp_label)
        tl.addWidget(temp_btn)
        al.addWidget(setting_row("Temporary storage", "Used for spooled streaming.", tw))
        self.rclone_edit = QLineEdit()
        self.rclone_edit.setPlaceholderText("Auto-detect (bundled, app folder or PATH)")
        self.rclone_edit.setMinimumWidth(240)
        self.rclone_edit.editingFinished.connect(
            lambda: self._set("rclone_path", self.rclone_edit.text().strip())
        )
        rb = NeuButton("Browse…", "folder", compact=True)
        rb.clicked.connect(self._pick_rclone)
        test = NeuButton("Test", "check", compact=True)
        test.clicked.connect(self._test_rclone)
        rw = QWidget()
        rl = QHBoxLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        for w in (self.rclone_edit, rb, test):
            rl.addWidget(w)
        al.addWidget(setting_row("Rclone executable", "", rw))
        self.rclone_status = make_label("", "caption", wrap=True)
        al.addWidget(self.rclone_status)
        self.t_rclone = NeuToggle()
        self.t_rclone.toggled.connect(lambda v: self._set("use_rclone", v))
        al.addWidget(
            setting_row(
                "Use Rclone for uploads from this PC",
                "Faster for huge folder trees. Falls back to the built-in uploader if Rclone is missing.",
                self.t_rclone,
            )
        )
        self.body.addWidget(Collapsible("Advanced settings", adv))
        self.body.addStretch(1)
        self._loading = False

    def _theme_chosen(self, i: int) -> None:
        if not self._loading and ThemeManager.instance().mode != THEME_ORDER[i]:
            ThemeManager.instance().set_mode(THEME_ORDER[i])

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        s = self.ctx.settings
        self.accounts.refresh()
        self._loading = True
        self.theme_ctl.set_current(THEME_ORDER.index(ThemeManager.instance().mode))
        self.account_combo.clear()
        self.account_combo.addItem("None", 0)
        for a in self.ctx.repo.list_accounts():
            self.account_combo.addItem(a.email, a.id)
        default = self.ctx.repo.default_account()
        idx = self.account_combo.findData(int(s.get("default_account_id")) or (default.id if default else 0))
        self.account_combo.setCurrentIndex(max(0, idx))
        self.folder_label.setText(str(s.get("default_dest_folder_name")))
        self.concurrent.setValue(int(s.get("max_concurrent")))
        self.t_startup.setChecked(startup.is_launch_at_startup())
        self.t_resume.setChecked(bool(s.get("resume_on_start")))
        self.retries.setValue(int(s.get("max_retries")))
        self.backoff.setValue(int(float(s.get("retry_backoff"))))
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(s.get("transfer_mode"))))
        self.strategy.setCurrentIndex(max(0, self.strategy.findData(s.get("stream_strategy"))))
        self.chunk.setValue(int(s.get("chunk_mb")))
        self.temp_label.setText(str(s.temp_dir()))
        self.rclone_edit.setText(str(s.get("rclone_path")))
        self.t_rclone.setChecked(bool(s.get("use_rclone")))
        self._loading = False

    def _set(self, key: str, value: object) -> None:
        if not self._loading:
            self.ctx.settings.set(key, value)

    def _account_changed(self) -> None:
        if not self._loading:
            aid = int(self.account_combo.currentData() or 0)
            self.ctx.settings.set("default_account_id", aid)
            if aid:
                self.ctx.repo.set_default_account(aid)

    def _pick_folder(self) -> None:
        aid = int(self.account_combo.currentData() or 0)
        if not aid:
            self.notify.emit("info", "Choose a default account first.", "")
            return
        dlg = FolderPickerDialog(lambda: self.ctx.client_for(aid), self.window())
        if dlg.exec():
            self.ctx.settings.set("default_dest_folder_id", dlg.selected_id)
            self.ctx.settings.set("default_dest_folder_name", dlg.selected_path)
            self.folder_label.setText(dlg.selected_path)

    def _startup_toggled(self, on: bool) -> None:
        if self._loading:
            return
        if not startup.set_launch_at_startup(on):
            self.notify.emit("warning", "Couldn't change the Windows startup setting.", "")
        self.ctx.settings.set("start_with_windows", on)

    def _pick_temp(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Temporary storage folder")
        if path:
            self.ctx.settings.set("temp_dir", path)
            self.temp_label.setText(path)

    def _pick_rclone(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose rclone executable", "", "rclone (rclone.exe);;All files (*)"
        )
        if path:
            self.rclone_edit.setText(path)
            self.ctx.settings.set("rclone_path", path)
            self._test_rclone()

    def _test_rclone(self) -> None:
        self.ctx.settings.set("rclone_path", self.rclone_edit.text().strip())
        mgr = self.ctx.rclone()
        self.rclone_status.setText("Checking…")

        def done(version: str) -> None:
            self.rclone_status.setText(f"Found: {version}  ({mgr.locate()})")

        def fail(err: DriveFlowError) -> None:
            self.rclone_status.setText(err.message)

        run_async(mgr.version, done, fail)

    def _export_logs(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(self, "Export logs", "driveflow-logs.zip", "Zip (*.zip)")
        if not dest:
            return
        try:
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
                lf = log_file()
                for p in sorted(lf.parent.glob("driveflow.log*")):
                    z.write(p, p.name)
                lines = [
                    f"{e.ts:.0f}\t{e.level}\tjob={e.job_id}\t{e.message}\n{e.detail}"
                    for e in self.ctx.repo.list_errors(1000)
                ]
                z.writestr("error_log.txt", "\n\n".join(lines))
            self.notify.emit("success", "Logs exported.", "")
        except OSError as exc:
            self.notify.emit("error", "Couldn't write the log file.", str(exc))
        _ = (os, shutil, Path)
