"""Custom title bar for the frameless window: logo, title, theme switch and caption buttons."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QWidget

from app.themes.tokens import CAPTION_HEIGHT, DUR_FAST, TITLEBAR_HEIGHT
from app.ui.branding import DISPLAY_NAME
from app.ui.components.buttons import IconButton
from app.ui.icons import icon_pixmap
from app.ui.widgets.neu import _Themed, tokens
from app.ui.widgets.painting import accent_gradient, draw_focus_ring


class CaptionButton(QAbstractButton, _Themed):
    """Minimize / maximize / restore / close, Windows 11 proportions (46 x 40)."""

    def __init__(self, kind: str, tooltip: str) -> None:
        super().__init__()
        self.kind = kind
        self._hover = 0.0
        self.setFixedSize(46, CAPTION_HEIGHT)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._anim = QPropertyAnimation(self, b"hover", self)
        self._anim.setDuration(DUR_FAST)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._watch_theme()

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, v: float) -> None:
        self._hover = v
        self.update()

    hover = Property(float, _get_hover, _set_hover)  # type: ignore[assignment]

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.update()

    def sizeHint(self) -> QSize:
        return self.size()

    def enterEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._go(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._go(0.0)
        super().leaveEvent(e)

    def _go(self, v: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(v)
        self._anim.start()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        close = self.kind == "close"
        if self._hover > 0.01 or self.isDown():
            c = QColor(t.error if close else t.text_primary)
            c.setAlphaF(
                min(1.0, (1.0 if close else 0.08) * max(self._hover, 0.0) * (0.85 if self.isDown() else 1))
            )
            p.fillRect(self.rect(), c)
        color = t.on_accent if (close and self._hover > 0.5) else t.text_primary
        pm = icon_pixmap(self.kind, 16, color, dpr)
        p.drawPixmap((self.width() - 16) // 2, (self.height() - 16) // 2, pm)
        if self.hasFocus():
            draw_focus_ring(p, QRectF(self.rect()).adjusted(4, 4, -4, -4), 4, t)


class _Logo(QWidget, _Themed):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(34, 34)
        self._watch_theme()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent_gradient(r, t))
        p.drawRoundedRect(r, 11, 11)
        p.drawPixmap(7, 7, icon_pixmap("cloud", 20, t.on_accent, dpr, filled=True))


class CustomTitleBar(QWidget, _Themed):
    """Draggable title bar. Dragging, double-click maximize and edge snapping are handled natively on
    Windows (the window answers HTCAPTION for the empty area); ``mouse*`` handlers are the fallback for
    other platforms."""

    minimize_clicked = Signal()
    maximize_clicked = Signal()
    close_clicked = Signal()
    theme_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(TITLEBAR_HEIGHT)
        self._watch_theme()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 0, 0, 0)
        lay.setSpacing(12)
        self.logo = _Logo()
        self.title = QLabel(DISPLAY_NAME)
        self.title.setProperty("role", "titlebar")
        self.theme_btn = IconButton("theme-light", "Appearance", size=CAPTION_HEIGHT, icon_size=18)
        self.theme_btn.clicked.connect(self.theme_clicked)
        self.btn_min = CaptionButton("minimize", "Minimize")
        self.btn_max = CaptionButton("maximize", "Maximize")
        self.btn_close = CaptionButton("close", "Close")
        self.btn_min.clicked.connect(self.minimize_clicked)
        self.btn_max.clicked.connect(self.maximize_clicked)
        self.btn_close.clicked.connect(self.close_clicked)
        lay.addWidget(self.logo)
        lay.addWidget(self.title)
        lay.addStretch(1)
        lay.addWidget(self.theme_btn, 0, Qt.AlignmentFlag.AlignTop)  # same row as captions
        lay.addSpacing(6)
        for b in (self.btn_min, self.btn_max, self.btn_close):
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        self._interactive = (CaptionButton, IconButton)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        if tokens().is_dark:
            return  # midnight: the backdrop runs straight through the title bar
        color = QColor(tokens().header_background)
        color.setAlphaF(tokens().glass_alpha)  # the ambient light shows through
        QPainter(self).fillRect(self.rect(), color)

    def set_maximized(self, maximized: bool) -> None:
        self.btn_max.set_kind("restore" if maximized else "maximize")
        self.btn_max.setToolTip("Restore down" if maximized else "Maximize")

    def set_theme_mode(self, mode: str) -> None:
        self.theme_btn.set_icon_name("theme-dark" if mode == "dark" else "theme-light")
        self.theme_btn.set_tip("Switch to light theme" if mode == "dark" else "Switch to dark theme")

    def is_caption_at(self, pos: QPoint) -> bool:
        """True if ``pos`` (title-bar coordinates) is free space the user can drag the window by."""
        child = self.childAt(pos)
        while child is not None and child is not self:
            if isinstance(child, self._interactive):
                return False
            child = child.parentWidget()
        return True

    # Fallback behaviour (non-native platforms / offscreen)
    def mousePressEvent(self, e: QMouseEvent) -> None:
        handle = self.window().windowHandle()
        if e.button() == Qt.MouseButton.LeftButton and handle is not None:
            handle.startSystemMove()
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.maximize_clicked.emit()
        super().mouseDoubleClickEvent(e)
