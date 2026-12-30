"""Non-blocking toast notifications anchored to the bottom-right of the window."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QVBoxLayout, QWidget

from app.ui.icons import icon_pixmap
from app.ui.widgets.neu import NeuButton, NeuSurface, make_label, tokens

_ICON = {
    "success": ("success", "success"),
    "error": ("error", "error"),
    "warning": ("warning", "warning"),
    "info": ("info", "accent_primary"),
}


class _Dot(QWidget):
    def __init__(self, level: str) -> None:
        super().__init__()
        self.level = level
        self.setFixedSize(30, 30)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t = tokens()
        name, token = _ICON.get(self.level, _ICON["info"])
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(getattr(t, token)).name()
        p.drawPixmap(5, 5, icon_pixmap(name, 20, color, self.devicePixelRatioF(), filled=True))


class Toast(NeuSurface):
    def __init__(
        self,
        level: str,
        message: str,
        on_details: Callable[[], None] | None,
        on_close: Callable[["Toast"], None],
    ) -> None:
        super().__init__("raised", radius=8, margin=12, padding=10)
        self._on_close = on_close
        lay = QHBoxLayout(self)
        lay.setSpacing(12)
        lay.addWidget(_Dot(level), 0, Qt.AlignmentFlag.AlignVCenter)
        text = make_label(message, wrap=True)
        text.setMinimumWidth(190)
        lay.addWidget(text, 1)
        if on_details is not None:
            b = NeuButton("Details", variant="ghost", compact=True)
            b.clicked.connect(on_details)
            lay.addWidget(b)
        x = NeuButton("", "close", variant="ghost", compact=True)
        x.setToolTip("Dismiss")
        x.setAccessibleName("Dismiss notification")
        x.clicked.connect(lambda: on_close(self))
        lay.addWidget(x)
        self.setAccessibleName(message)
        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._effect.setOpacity(0.0)
        self._fade(1.0, 180)

    def _fade(self, to: float, ms: int, done: Callable[[], None] | None = None) -> None:
        anim = QPropertyAnimation(self._effect, b"opacity", self)
        anim.setDuration(ms)
        anim.setStartValue(self._effect.opacity())
        anim.setEndValue(to)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        if done:
            anim.finished.connect(done)
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def dismiss(self) -> None:
        self._fade(0.0, 160, lambda: self._on_close(self))


class ToastHost(QObject):
    """Owns the toast stack; attach to a top-level window."""

    WIDTH = 430

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._box = QWidget(window)
        self._box.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._lay = QVBoxLayout(self._box)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._toasts: list[Toast] = []
        window.installEventFilter(self)
        self._box.show()
        self._place()

    def show_toast(
        self,
        level: str,
        message: str,
        detail: str = "",
        on_details: Callable[[], None] | None = None,
        timeout_ms: int | None = None,
    ) -> None:
        if detail and on_details is None:
            from app.ui.dialogs.dialogs import ErrorDialog

            def on_details() -> None:  # type: ignore[misc]
                ErrorDialog(message, detail, self._window).exec()

        toast = Toast(level, message, on_details, self._remove)
        self._toasts.append(toast)
        self._lay.addWidget(toast)
        while len(self._toasts) > 4:
            self._remove(self._toasts[0])
        timeout = timeout_ms if timeout_ms is not None else (9000 if level in ("error", "warning") else 4500)
        QTimer.singleShot(timeout, lambda t=toast: t.dismiss() if t in self._toasts else None)
        self._place()
        QTimer.singleShot(0, self._place)  # again once the new toast has been polished

    def _remove(self, toast: Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
            self._lay.removeWidget(toast)
            toast.hide()
            toast.deleteLater()
            self._place()

    def _place(self) -> None:
        """Size the stack to its content and anchor it to the bottom-right corner."""
        w = self._window
        width = self.WIDTH
        height = max(0, self._lay.totalHeightForWidth(width)) if self._toasts else 0
        self._box.setGeometry(w.width() - width - 14, w.height() - height - 10, width, height)
        self._box.setVisible(bool(self._toasts))
        self._box.raise_()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self._window and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._place()
        return False
