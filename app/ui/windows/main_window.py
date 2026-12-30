"""Main window: frameless Fluent shell (title bar, navigation rail, page stack), toasts, reveal transitions."""

from __future__ import annotations

import logging
from functools import partial

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QCloseEvent, QCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.database.models import COMPLETED, FAILED, PAUSED, QUEUED, RUNNING
from app.services.context import AppContext
from app.themes.theme_manager import MODES, ThemeManager
from app.themes.tokens import DUR_PAGE, DUR_REVEAL
from app.ui.branding import DISPLAY_NAME, brand
from app.ui.components.sidebar import NAV_ITEMS, FluentSidebar
from app.ui.components.title_bar import CustomTitleBar
from app.ui.dialogs.dialogs import confirm
from app.ui.pages.base import Page
from app.ui.pages.history import HistoryPage
from app.ui.pages.home import HomePage
from app.ui.pages.new_transfer import DownloadPage, TransferPage, UploadPage
from app.ui.pages.settings import SettingsPage
from app.ui.widgets.neu import add_shortcut
from app.ui.widgets.toast import ToastHost
from app.ui.windows.backdrop import CornerMask, WindowRoot
from app.ui.windows.frameless import FramelessMixin, needs_painted_corners
from app.ui.windows.reveal import Reveal

logger = logging.getLogger(__name__)

# Keys used by older code paths / links between pages
PAGE_ALIASES = {"new": "transfer", "overview": "home", "queue": "home", "accounts": "settings"}


class MainWindow(FramelessMixin, QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(DISPLAY_NAME)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        painted = needs_painted_corners()
        if painted:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(980, 660)
        self.resize(1200, 780)
        self.theme = ThemeManager.instance()
        self.theme.set_target(self)

        root = WindowRoot()
        self._root = root
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.titlebar: CustomTitleBar = CustomTitleBar()
        outer.addWidget(self.titlebar)
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        outer.addWidget(body, 1)
        # Expanded on first run; afterwards the saved choice wins.
        unset = ctx.repo.get_setting("sidebar_expanded") is None
        self.sidebar = FluentSidebar(unset or bool(ctx.settings.get("sidebar_expanded")))
        row.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        row.addWidget(self.stack, 1)

        self.pages: dict[str, Page] = {}
        for cls in (HomePage, TransferPage, DownloadPage, UploadPage, HistoryPage, SettingsPage):
            page = cls(ctx)
            page.request_page.connect(self.navigate)
            page.notify.connect(self.toast)
            self.pages[page.key] = page
            self.stack.addWidget(page)
        home = self.pages["home"]
        assert isinstance(home, HomePage)
        home.analyze_requested.connect(self._quick_transfer)
        self.pages["queue"] = home.queue  # reachable for tests/tools; not a navigation target

        self.toasts = ToastHost(self)
        self._corners = CornerMask(self) if painted else None
        self.sidebar.navigated.connect(self.navigate)
        self.sidebar.expanded_changed.connect(lambda on: ctx.settings.set("sidebar_expanded", on))
        self.titlebar.theme_clicked.connect(self._cycle_theme)
        self.titlebar.minimize_clicked.connect(self.showMinimized)
        self.titlebar.maximize_clicked.connect(self._toggle_maximize)
        self.titlebar.close_clicked.connect(self.close)
        ctx.jobs.jobs_changed.connect(self._jobs_changed)
        ctx.jobs.job_finished.connect(self._job_finished)
        ctx.jobs.notice.connect(self.toast)
        self.theme.about_to_change.connect(self._snapshot_for_reveal)
        self.theme.theme_changed.connect(self._reveal_theme)
        self.theme.mode_changed.connect(self._persist_theme)
        self.titlebar.set_theme_mode(self.theme.mode)

        for i, (key, *_rest) in enumerate(NAV_ITEMS, start=1):
            add_shortcut(self, f"Ctrl+{i}", partial(self.navigate, key))
        add_shortcut(self, "Ctrl+N", lambda: self.navigate("transfer"))
        add_shortcut(self, "F5", lambda: self.current_page().refresh())
        add_shortcut(self, "Ctrl+B", lambda: self.sidebar.set_expanded(not self.sidebar.is_expanded()))
        self._overlay: Reveal | None = None
        self._page_reveal: Reveal | None = None
        self.navigate("home", animate=False)
        self.sidebar.snap()

    # ------------------------------------------------------------------ native frame
    def showEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().showEvent(e)
        self.install_native_frame()

    def changeEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().changeEvent(e)
        if e.type().name == "WindowStateChange":
            self.titlebar.set_maximized(self.isMaximized())
            self._place_corners()
            self._root.update()

    def _place_corners(self) -> None:
        corners = getattr(self, "_corners", None)
        if corners is not None:
            corners.setGeometry(self.rect())
            corners.setVisible(not self.isMaximized())
            corners.raise_()

    def _toggle_maximize(self) -> None:
        self.showNormal() if self.isMaximized() else self.showMaximized()

    # ------------------------------------------------------------------ navigation
    def current_page(self) -> Page:
        return self.stack.currentWidget()  # type: ignore[return-value]

    def navigate(self, key: str, animate: bool = True) -> None:
        key = PAGE_ALIASES.get(key, key)
        page = self.pages[key]
        snapshot = None
        if animate and self.isVisible() and page is not self.stack.currentWidget():
            # Grabbed through the root: the pages are transparent and need its background.
            # This also includes a reveal still in progress.
            area = QRect(self.stack.mapTo(self._root, QPoint()), self.stack.size())
            snapshot = self._root.grab(area)
        self._drop_page_reveal()
        self.stack.setCurrentWidget(page)
        self.sidebar.select(key)
        page.on_show()
        if snapshot is not None:
            origin = self._click_origin(self.stack, self.sidebar.items[key])
            reveal = self._page_reveal = Reveal(self.stack, snapshot, origin)
            reveal.start(DUR_PAGE, self._drop_page_reveal)
        if key in ("transfer", "download"):
            page.link_edit.setFocus()  # type: ignore[attr-defined]

    def _drop_page_reveal(self) -> None:
        if self._page_reveal is not None:
            self._page_reveal.hide()
            self._page_reveal.deleteLater()
            self._page_reveal = None

    def _click_origin(self, area: QWidget, button: QWidget) -> QPointF:
        """Where a transition starts, in ``area`` coordinates: the pointer if it is over the window,
        otherwise (keyboard) the matching button."""
        cursor = QCursor.pos()
        if not self.rect().contains(self.mapFromGlobal(cursor)):
            cursor = button.mapToGlobal(button.rect().center())
        local = area.mapFromGlobal(cursor)
        # A click left of the area (sidebar) starts the circle on its edge.
        return QPointF(max(0, min(local.x(), area.width())), max(0, min(local.y(), area.height())))

    def _quick_transfer(self, link: str, account_id: object) -> None:
        self.navigate("transfer")
        page = self.pages["transfer"]
        assert isinstance(page, TransferPage)
        page.start_with_link(link, account_id if isinstance(account_id, int) else None)
        home = self.pages["home"]
        assert isinstance(home, HomePage)
        home.clear_link()

    def _jobs_changed(self) -> None:
        page = self.current_page()
        if page.key in ("home", "history"):
            page.refresh()
        active = sum(1 for j in self.ctx.repo.list_jobs([QUEUED, RUNNING, PAUSED]))
        self.sidebar.set_home_badge(active)

    def _job_finished(self, job_id: int, status: str) -> None:
        job = self.ctx.repo.get_job(job_id)
        if job is None:
            return
        if status == COMPLETED:
            self.toast("success", f"“{job.title}” finished — {job.done_files} files.", "")
        elif status == FAILED:
            self.toast("error", f"“{job.title}” finished with problems. {job.error}", job.error)
        self._jobs_changed()

    def toast(self, level: str, message: str, detail: str = "") -> None:
        self.toasts.show_toast(level, brand(message), brand(detail))

    # ------------------------------------------------------------------ theme
    def _cycle_theme(self) -> None:
        nxt = MODES[(MODES.index(self.theme.mode) + 1) % len(MODES)]
        self.theme.set_mode(nxt)
        self.toast("info", f"Appearance: {nxt.title()}", "")

    def _persist_theme(self, mode: str) -> None:
        self.ctx.settings.set("theme", mode)
        self.titlebar.set_theme_mode(mode)
        settings_page = self.pages.get("settings")
        if isinstance(settings_page, SettingsPage) and self.current_page() is settings_page:
            settings_page.refresh()

    def _snapshot_for_reveal(self) -> None:
        if not self.isVisible():
            return
        old = self._overlay
        snapshot = self.grab()  # includes a reveal still in progress, so rapid clicks do not jump
        if old is not None:
            old.hide()
            old.deleteLater()
        origin = self._click_origin(self, self.titlebar.theme_btn)
        self._overlay = Reveal(self, snapshot, origin)

    def _reveal_theme(self, _tokens: object) -> None:
        overlay = self._overlay
        if overlay is None or overlay.started:
            return

        def done() -> None:
            overlay.hide()
            overlay.deleteLater()
            if self._overlay is overlay:
                self._overlay = None

        overlay.start(DUR_REVEAL, done)
        self.toasts._box.raise_()

    def resizeEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().resizeEvent(e)
        self._place_corners()
        if self._overlay is not None:
            self._overlay.setGeometry(self.rect())

    # ------------------------------------------------------------------ lifecycle
    def closeEvent(self, e: QCloseEvent) -> None:  # noqa: N802
        if self.ctx.jobs.has_running() and not confirm(
            self,
            f"Quit {DISPLAY_NAME}?",
            f"Running transfers will pause and continue next time you open {DISPLAY_NAME}.",
            "Quit",
        ):
            e.ignore()
            return
        self.ctx.jobs.shutdown()
        e.accept()
