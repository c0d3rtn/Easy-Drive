"""Shared page scaffold: consistent margins, header, and scrolling body."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from app.services.context import AppContext
from app.themes.tokens import CONTENT_MAX_WIDTH
from app.ui.widgets.neu import make_label

PAGE_MARGIN = 32


class Page(QWidget):
    """Base page. Subclasses add widgets to ``self.body`` and implement ``refresh``."""

    request_page = Signal(str)
    notify = Signal(str, str, str)  # level, message, detail

    key = ""
    title = ""
    subtitle = ""

    def __init__(
        self,
        ctx: AppContext,
        parent: QWidget | None = None,
        scroll: bool = True,
        embedded: bool = False,
    ) -> None:
        """``embedded`` pages are sections inside another page: no outer margins, no own scrolling."""
        super().__init__(parent)
        scroll = scroll and not embedded
        self._scrolls = scroll
        self.setObjectName("Page")
        self.ctx = ctx
        outer = self._outer = QVBoxLayout(self)
        if embedded:
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(12)
        else:
            outer.setContentsMargins(PAGE_MARGIN, 8, PAGE_MARGIN - 8 if scroll else PAGE_MARGIN, 8)
            outer.setSpacing(18)
        self.header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.embedded = embedded
        self.title_label = make_label(self.title, "subtitle" if embedded else "title")
        self.subtitle_label = make_label(self.subtitle, "secondary")
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        self.header.addLayout(titles, 1)
        self.header_actions = QHBoxLayout()
        self.header_actions.setSpacing(6)
        self.header.addLayout(self.header_actions)
        outer.addLayout(self.header)
        # Only after the label has a parent: showing a parentless widget opens a window of its own.
        self.subtitle_label.setVisible(bool(self.subtitle))
        self.body = QVBoxLayout()
        self.body.setSpacing(16)
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            inner = QWidget()
            inner.setObjectName("Page")
            self.body.setContentsMargins(0, 0, 14, 24)
            inner.setLayout(self.body)
            area.setWidget(inner)
            outer.addWidget(area, 1)
            self.scroll_area = area
        else:
            outer.addLayout(self.body, 1)

    def resizeEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().resizeEvent(e)
        if self.embedded:
            return
        side = max(PAGE_MARGIN, (self.width() - CONTENT_MAX_WIDTH) // 2)
        m = self._outer.contentsMargins()
        right = side - 8 if self._scrolls else side
        if m.left() != side or m.right() != right:
            self._outer.setContentsMargins(side, m.top(), right, m.bottom())

    def refresh(self) -> None:
        """Reload data from services. Called when shown and when jobs change."""

    def on_show(self) -> None:
        self.refresh()
