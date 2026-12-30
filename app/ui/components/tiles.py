"""QuickTile: folder-shaped shortcut card (the signature element of the blue design)."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from app.themes.tokens import DUR_BASE, RADIUS_SURFACE
from app.ui.icons import icon_pixmap
from app.ui.widgets.neu import _Themed, tokens
from app.ui.widgets.painting import accent_gradient, draw_focus_ring


class QuickTile(QAbstractButton, _Themed):
    """A clickable folder card that navigates somewhere. ``featured`` fills it with the accent colour."""

    def __init__(
        self, title: str, caption: str, icon_name: str, featured: bool = False, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._title, self._caption, self._icon, self._featured = title, caption, icon_name, featured
        self._lift = 0.0
        self.setFixedHeight(104)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(f"Open {title}")
        self.setAccessibleName(f"{title}: {caption}")
        self._anim = QPropertyAnimation(self, b"lift", self)
        self._anim.setDuration(DUR_BASE)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._watch_theme()

    def _get_lift(self) -> float:
        return self._lift

    def _set_lift(self, v: float) -> None:
        self._lift = v
        self.update()

    lift = Property(float, _get_lift, _set_lift)  # type: ignore[assignment]

    def sizeHint(self) -> QSize:
        return QSize(220, 104)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, 104)

    def enterEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._go(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._go(0.0)
        super().leaveEvent(e)

    def _go(self, v: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._lift)
        self._anim.setEndValue(v)
        self._anim.start()

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.click()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        dy = 3.0 * (1.0 - self._lift)
        r = QRectF(6, 2 + dy, self.width() - 12, self.height() - 10)
        rad, tab, tab_w = float(RADIUS_SURFACE), 12.0, r.width() * 0.34
        body = QPainterPath()
        body.addRoundedRect(r.adjusted(0, tab, 0, 0), rad, rad)
        top = QPainterPath()
        top.addRoundedRect(QRectF(r.left(), r.top(), tab_w, tab + 2 * rad), rad, rad)
        shape = body.united(top).simplified()
        shadow = QColor(t.shadow_dark)
        shadow.setAlphaF(0.10 + 0.08 * self._lift)
        p.setPen(Qt.PenStyle.NoPen)
        p.fillPath(shape.translated(0, 3 + 2 * self._lift), shadow)
        if self._featured:
            p.fillPath(shape, accent_gradient(r, t))
            title, sub = QColor(t.on_accent), QColor(t.on_accent)
            chip = QColor(t.on_accent)
            chip.setAlphaF(0.18)
            glyph = t.on_accent
        else:
            p.fillPath(shape, QColor(t.surface_raised))
            title, sub = QColor(t.accent_primary), QColor(t.text_secondary)
            chip = QColor(t.accent_soft)
            glyph = t.accent_primary
        box = QRectF(r.left() + 18, r.top() + tab + 20, 40, 40)
        p.setBrush(chip)
        p.drawRoundedRect(box, 12, 12)
        p.drawPixmap(
            int(box.left() + 10), int(box.top() + 10), icon_pixmap(self._icon, 20, glyph, dpr, filled=True)
        )
        x, w = box.right() + 14, r.right() - box.right() - 24
        f = QFont(self.font())
        f.setPixelSize(15)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(title)
        p.drawText(QRectF(x, box.top(), w, 20), Qt.AlignmentFlag.AlignVCenter, self._title)
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.Normal)
        p.setFont(f)
        p.setPen(sub)
        text = p.fontMetrics().elidedText(self._caption, Qt.TextElideMode.ElideRight, int(w))
        p.drawText(QRectF(x, box.top() + 21, w, 18), Qt.AlignmentFlag.AlignVCenter, text)
        if self.hasFocus():
            draw_focus_ring(p, r.adjusted(2, tab + 2, -2, -2), rad, t)
