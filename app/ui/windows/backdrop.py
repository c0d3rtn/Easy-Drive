"""Window backdrop (ambient colour light) and the rounded-corner mask."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from app.themes.tokens import RADIUS_WINDOW
from app.ui.widgets.neu import tokens

# (token, centre x, centre y, radius) as fractions of the window
_LIGHTS = (
    ("accent_secondary", 0.22, 0.02, 0.55),
    ("lavender", 0.98, 0.22, 0.48),
    ("cyan", 0.55, 1.05, 0.55),
)

# Midnight blue: a strong blue light behind the brand corner, softer ones further away
_DARK_LIGHTS = (
    ("accent_secondary", 0.04, 0.0, 0.48),
    ("accent_primary", 0.96, 0.62, 0.50),
    ("accent_primary", 0.45, 1.08, 0.45),
)


class WindowRoot(QWidget):
    """Paints the background once per size and theme, then reuses the pixmap."""

    def __init__(self) -> None:
        super().__init__()
        self._cache: tuple[tuple[object, ...], QPixmap] | None = None

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        key = (self.width(), self.height(), t.name, round(dpr, 2))
        if self._cache is None or self._cache[0] != key:
            pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(QColor(t.window_background))
            p = QPainter(pm)
            span = max(self.width(), self.height())
            for token, x, y, radius in _DARK_LIGHTS if t.is_dark else _LIGHTS:
                glow = QRadialGradient(x * self.width(), y * self.height(), radius * span)
                near, far = QColor(getattr(t, token)), QColor(getattr(t, token))
                near.setAlphaF(t.ambient_alpha)
                far.setAlphaF(0.0)
                glow.setColorAt(0.0, near)
                glow.setColorAt(1.0, far)
                p.fillRect(self.rect(), glow)
            p.end()
            self._cache = (key, pm)
        QPainter(self).drawPixmap(0, 0, self._cache[1])


class CornerMask(QWidget):
    """Sits above everything in a translucent window: clears the corners and draws the hairline edge.

    Used where Windows does not round windows itself (Windows 10). Hidden while maximised.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        r = QRectF(self.rect())
        inside = QPainterPath()
        inside.addRoundedRect(r, RADIUS_WINDOW, RADIUS_WINDOW)
        outside = QPainterPath()
        outside.addRect(r)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillPath(outside.subtracted(inside), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setPen(QPen(QColor(tokens().border_subtle), 1))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS_WINDOW - 0.5, RADIUS_WINDOW - 0.5)
