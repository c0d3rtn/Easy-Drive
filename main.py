"""DriveFlow entry point."""

from __future__ import annotations

import ctypes
import logging
import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app.core.auth_manager import AuthManager
from app.core.job_manager import JobManager
from app.database.repository import Repository
from app.services.context import AppContext
from app.services.settings_service import SettingsService
from app.themes.theme_manager import ThemeManager
from app.ui.windows.main_window import MainWindow
from app.utils.paths import (
    APP_NAME,
    app_data_dir,
    hide_runtime_folder,
    load_dotenv,
    redirect_system_temp,
    resource_path,
    setup_logging,
)

logger = logging.getLogger("driveflow")


def build_context() -> AppContext:
    repo = Repository(app_data_dir() / "driveflow.db")
    settings = SettingsService(repo)
    auth = AuthManager(repo)
    jobs = JobManager(repo, auth.session_for, settings, auth=auth)
    return AppContext(repo=repo, auth=auth, settings=settings, jobs=jobs)


def main() -> int:
    hide_runtime_folder()
    redirect_system_temp()
    load_dotenv()
    setup_logging()
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DriveFlow.App")  # type: ignore[attr-defined]
        except OSError:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationDisplayName("EasyDrive")  # visible name only; APP_NAME still drives paths
    ico = resource_path("assets/driveflow.ico")
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))

    try:
        ctx = build_context()
    except Exception:
        logger.exception("Failed to start")
        raise
    theme = ThemeManager.instance()
    theme.set_mode(str(ctx.settings.get("theme")))
    window = MainWindow(ctx)
    if "--minimized" in sys.argv:
        window.showMinimized()
    else:
        window.show()
    resumed = ctx.jobs.recover()
    if resumed:
        window.toast("info", f"Resuming {resumed} interrupted transfer(s).", "")
    app.aboutToQuit.connect(ctx.jobs.shutdown)
    code = app.exec()
    ctx.repo.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
