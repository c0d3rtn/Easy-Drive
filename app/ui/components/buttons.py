"""Buttons: PrimaryButton (accent) and IconButton (flat, icon-only, always has a tooltip)."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from app.themes.tokens import DUR_FAST, ICON_MD, RADIUS_CONTROL
from app.ui.icons import icon_pixmap
from app.ui.widgets.neu import NeuButton, _Themed, tokens
from app.ui.widgets.painting import draw_focus_ring


class PrimaryButton(NeuButton):
    """The one obvious action on a screen: filled accent button."""

    def __init__(
        self, text: str = "", icon: str = "", parent: QWidget | None = None, *, compact: bool = False
    ):
        super().__init__(text, icon, "primary", parent, compact=compact)


class IconButton(QAbstractButton, _Themed):
    """Flat icon-only button with hover / pressed / selected / disabled states.

    ``tooltip`` is mandatory: icon-only controls must always explain themselves.
    """

    def __init__(
        self,
        icon_name: str,
        tooltip: str,
        parent: QWidget | None = None,
        *,
        size: int = 32,
        icon_size: int = 16,
        danger: bool = False,
        checkable: bool = False,
        tint_role: str = "",
    ) -> None:
        super().__init__(parent)
        self._icon, self._isize, self._danger = icon_name, icon_size, danger
        self._tint = tint_role  # for buttons on the blue sidebar
        self._hover = 0.0
        self._kbd = False
        self.setCheckable(checkable)
        self.setFixedSize(size, size)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        sp = self.sizePolicy()
        sp.setRetainSizeWhenHidden(True)
        sp.setHorizontalPolicy(QSizePolicy.Policy.Fixed)
        self.setSizePolicy(sp)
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

    def set_icon_name(self, name: str) -> None:
        self._icon = name
        self.update()

    def set_tip(self, text: str) -> None:
        self.setToolTip(text)
        self.setAccessibleName(text)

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

    def focusInEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._kbd = e.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._kbd = False
        super().focusOutEvent(e)
        self.update()

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.click()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        enabled, down, selected = self.isEnabled(), self.isDown(), self.isChecked()
        tint = t.error if self._danger else t.text_primary
        if enabled and (self._hover > 0.01 or down or selected):
            base = self._tint or ("error" if self._danger else "text_primary")
            c = QColor(getattr(t, base))
            c.setAlphaF(min(1.0, 0.07 * self._hover + (0.07 if down else 0.0) + (0.08 if selected else 0.0)))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(body, RADIUS_CONTROL, RADIUS_CONTROL)
        if not enabled:
            color = t.text_disabled
        elif selected:
            color = t.accent_primary
        else:
            color = tint if self._hover > 0.5 or down or self._danger else t.text_secondary
        if self._tint and enabled:
            color = getattr(t, self._tint)
        size = self._isize if self._isize else ICON_MD
        pm = icon_pixmap(self._icon, size, color, dpr, filled=selected or down)
        p.drawPixmap(int((self.width() - size) / 2), int((self.height() - size) / 2), pm)
        if self._kbd and self.hasFocus():
            draw_focus_ring(p, body, RADIUS_CONTROL, t)
