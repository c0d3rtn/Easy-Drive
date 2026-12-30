"""Theme and page transition: the new view flows out in a circle from where the user clicked."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QBrush, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget


class Reveal(QWidget):
    """Shows a snapshot of the old view over ``parent`` and opens a growing hole in it."""

    def __init__(self, parent: QWidget, snapshot: QPixmap, origin: QPointF) -> None:
        super().__init__(parent)
        self.started = False
        self._snapshot, self._origin, self._progress = snapshot, origin, 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(parent.rect())
        self.show()
        self.raise_()

    def start(self, duration: int, finished: Callable[[], None]) -> None:
        self.started = True
        anim = QVariantAnimation(self)
        anim.setDuration(duration)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        anim.valueChanged.connect(self._set_progress)
        anim.finished.connect(finished)
        anim.start()

    def _set_progress(self, value: float) -> None:
        self._progress = float(value)
        self.update()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        o = self._origin
        reach = math.hypot(max(o.x(), self.width() - o.x()), max(o.y(), self.height() - o.y()))
        radius = reach * self._progress
        old = QPainterPath()
        old.addRect(QRectF(self.rect()))
        hole = QPainterPath()
        hole.addEllipse(o, radius, radius)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillPath(old.subtracted(hole), QBrush(self._snapshot))
