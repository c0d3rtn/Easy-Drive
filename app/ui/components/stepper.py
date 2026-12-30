"""Stepper: shows where the user is in a multi-step workflow (done / current / upcoming)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.ui.icons import icon_pixmap
from app.ui.widgets.neu import _Themed, tokens


class Stepper(QWidget, _Themed):
    def __init__(self, steps: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._steps, self._current = list(steps), 0
        self.setFixedHeight(30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Progress through the steps")
        self._watch_theme()

    def set_steps(self, steps: list[str]) -> None:
        if steps != self._steps:
            self._steps = list(steps)
            self._current = min(self._current, len(steps) - 1)
            self.update()

    def set_current(self, index: int) -> None:
        index = max(0, min(index, len(self._steps) - 1))
        if index != self._current:
            self._current = index
            self.setToolTip(f"Step {index + 1} of {len(self._steps)}: {self._steps[index]}")
            self.update()

    def current(self) -> int:
        return self._current

    def sizeHint(self) -> QSize:
        return QSize(520, 30)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = len(self._steps)
        if not n:
            return
        f = QFont(self.font())
        f.setPixelSize(12)
        fm = QFontMetrics(f)
        d = 20.0
        slot = min(self.width() / n, 190.0)
        cy = self.height() / 2
        show_labels = slot > 110
        for i, label in enumerate(self._steps):
            x = i * slot + 2
            circle = QRectF(x, cy - d / 2, d, d)
            done, cur = i < self._current, i == self._current
            if done or cur:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t.accent_primary) if done else QColor(t.surface_raised))
                p.drawEllipse(circle)
            if cur:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(t.accent_primary), 1.6))
                p.drawEllipse(circle.adjusted(0.8, 0.8, -0.8, -0.8))
            elif not done:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(t.text_disabled), 1.2))
                p.drawEllipse(circle.adjusted(0.6, 0.6, -0.6, -0.6))
            if done:
                p.drawPixmap(int(x + 3), int(cy - 7), icon_pixmap("check", 14, t.on_accent, dpr))
            else:
                f2 = QFont(f)
                f2.setWeight(QFont.Weight.DemiBold)
                p.setFont(f2)
                p.setPen(QColor(t.accent_primary if cur else t.text_secondary))
                p.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(i + 1))
            if show_labels or cur:
                f3 = QFont(f)
                f3.setWeight(QFont.Weight.DemiBold if cur else QFont.Weight.Normal)
                p.setFont(f3)
                p.setPen(QColor(t.text_primary if cur else t.text_secondary))
                lx = x + d + 8
                text = fm.elidedText(label, Qt.TextElideMode.ElideRight, int(max(40, slot - d - 24)))
                p.drawText(
                    QRectF(lx, 0, slot - d - 12, self.height()),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    text,
                )
