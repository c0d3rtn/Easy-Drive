"""Fluent navigation: compact icon rail that expands to show labels."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QVBoxLayout, QWidget

from app.themes.tokens import (
    DUR_BASE,
    DUR_FAST,
    DUR_PAGE,
    RADIUS_CONTROL,
    RADIUS_SIDEBAR,
    SIDEBAR_COLLAPSED,
    SIDEBAR_EXPANDED,
)
from app.ui.branding import TAGLINE
from app.ui.components.buttons import IconButton
from app.ui.icons import icon_pixmap
from app.ui.widgets.neu import _Themed, tokens
from app.ui.widgets.painting import draw_focus_ring

# key, label, icon, shortcut
NAV_ITEMS = [
    ("home", "Home", "home", "Ctrl+1"),
    ("transfer", "Transfer", "transfer", "Ctrl+2"),
    ("download", "Download", "download", "Ctrl+3"),
    ("upload", "Upload", "upload", "Ctrl+4"),
    ("history", "History", "history", "Ctrl+5"),
    ("settings", "Settings", "settings", "Ctrl+6"),
]
ITEM_HEIGHT = 48


class NavigationItem(QAbstractButton, _Themed):
    """One destination: icon + label. The sidebar slides one shared pill behind the items; the part of
    an item under the pill is redrawn in the active colour."""

    def __init__(self, key: str, label: str, icon_name: str, shortcut: str) -> None:
        super().__init__()
        self.key, self._label, self._icon = key, label, icon_name
        self._badge = 0
        self._hover = 0.0
        self.pill: Callable[[], QRectF] = QRectF  # pill in item coordinates, set by the sidebar
        self._kbd = False
        self._tip = f"{label}  ({shortcut})"
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFixedHeight(ITEM_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip(self._tip)
        self.setAccessibleName(label)
        self._anim_h = QPropertyAnimation(self, b"hover", self)
        self._anim_h.setDuration(DUR_FAST)
        self._watch_theme()

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, v: float) -> None:
        self._hover = v
        self.update()

    hover = Property(float, _get_hover, _set_hover)  # type: ignore[assignment]

    def set_badge(self, n: int) -> None:
        self._badge = n
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(SIDEBAR_COLLAPSED, ITEM_HEIGHT)

    def enterEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._go(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._go(0.0)
        super().leaveEvent(e)

    def _go(self, v: float) -> None:
        self._anim_h.stop()
        self._anim_h.setStartValue(self._hover)
        self._anim_h.setEndValue(v)
        self._anim_h.start()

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

    def body(self) -> QRectF:
        return QRectF(self.rect()).adjusted(14, 2, -14, -2)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = self.body()
        rad = RADIUS_CONTROL + 4
        if self._hover > 0.01 and not self.isChecked():
            c = QColor(t.sidebar_text)
            c.setAlphaF(0.14 * self._hover)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(body, rad, rad)
        pill = self.pill()
        covered = QPainterPath()
        if pill.intersects(body):
            covered.addRoundedRect(pill, rad, rad)
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        p.save()
        p.setClipPath(outside.subtracted(covered))
        self._paint_content(p, body, t.sidebar_text, False)
        p.restore()
        if not covered.isEmpty():
            p.save()
            p.setClipPath(covered)
            self._paint_content(p, body, t.sidebar_active_text, True)
            p.restore()
        if self._kbd and self.hasFocus():
            draw_focus_ring(p, body, rad, t)

    def _paint_content(self, p: QPainter, body: QRectF, color: str, active: bool) -> None:
        t, dpr = tokens(), self.devicePixelRatioF()
        icon_x = int(body.left() + 14)
        p.drawPixmap(
            icon_x, int(body.center().y() - 10), icon_pixmap(self._icon, 20, color, dpr, filled=active)
        )
        if self._badge:
            r = QRectF(icon_x + 11, body.center().y() - 17, 17, 17)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.warning))
            p.drawEllipse(r)
            bf = QFont(self.font())
            bf.setPixelSize(10)
            bf.setWeight(QFont.Weight.Bold)
            p.setFont(bf)
            p.setPen(QColor(t.sidebar_end))
            text = str(min(self._badge, 9)) + ("+" if self._badge > 9 else "")
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        if self.width() > SIDEBAR_COLLAPSED + 20:
            f = QFont(self.font())
            f.setPixelSize(14)
            f.setWeight(QFont.Weight.DemiBold if self.isChecked() else QFont.Weight.Medium)
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(
                QRectF(icon_x + 34, body.top(), body.width() - 50, body.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._label,
            )


class _Tagline(QWidget, _Themed):
    """Small brand note at the foot of the expanded sidebar."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(128)
        self.setAccessibleName(TAGLINE)
        self._watch_theme()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        if self.width() < SIDEBAR_EXPANDED - 20:
            return
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        halo = QColor(t.sidebar_text)
        halo.setAlphaF(0.24 if t.is_dark else 0.12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QRectF(28, 4, 58, 58))
        p.drawEllipse(QRectF(72, 30, 30, 30))
        p.drawPixmap(41, 17, icon_pixmap("cloud", 32, t.sidebar_text, dpr, filled=True))
        p.setPen(QColor(t.sidebar_muted))
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(
            QRectF(28, 74, self.width() - 48, 44),
            Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
            TAGLINE,
        )


class FluentSidebar(QWidget, _Themed):
    navigated = Signal(str)
    expanded_changed = Signal(bool)

    def __init__(self, expanded: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self._expanded = expanded
        self._width = SIDEBAR_EXPANDED if expanded else SIDEBAR_COLLAPSED
        self.setFixedWidth(self._width)
        self._watch_theme()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 18, 0, 12)
        lay.setSpacing(6)
        self.toggle_btn = IconButton(
            "menu", "Expand navigation", size=40, icon_size=20, tint_role="sidebar_text"
        )
        self.toggle_btn.clicked.connect(lambda: self.set_expanded(not self._expanded))
        head = QWidget()
        head_lay = QHBoxLayout(head)
        head_lay.setContentsMargins(18, 0, 0, 0)
        head_lay.addWidget(self.toggle_btn)
        head_lay.addStretch(1)
        lay.addWidget(head)
        lay.addSpacing(6)
        self.items: dict[str, NavigationItem] = {}
        for key, label, ic, sc in NAV_ITEMS:
            item = NavigationItem(key, label, ic, sc)
            item.clicked.connect(lambda _=False, k=key: self.navigated.emit(k))
            item.pill = partial(self._pill_in, item)
            self.items[key] = item
            lay.addWidget(item)
        lay.addStretch(1)
        lay.addWidget(_Tagline())
        self._selected: str | None = None
        self._pill_pos = 0.0  # position of the selection pill, in items
        self._pill_anim = QPropertyAnimation(self, b"pillPosition", self)
        self._pill_anim.setDuration(DUR_PAGE)
        self._pill_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._sync_toggle()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        rad = float(RADIUS_SIDEBAR)
        path = QPainterPath()
        if t.is_dark:  # a floating card, rounded on every side
            r = r.adjusted(6, 0, -4, -8)
            path.addRoundedRect(r, rad, rad)
        else:
            path.moveTo(r.left(), r.top())
            path.lineTo(r.right() - rad, r.top())
            path.arcTo(QRectF(r.right() - 2 * rad, r.top(), 2 * rad, 2 * rad), 90, -90)
            path.lineTo(r.right(), r.bottom())
            path.lineTo(r.left(), r.bottom())
            path.closeSubpath()
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0.0, QColor(t.sidebar_start))
        grad.setColorAt(1.0, QColor(t.sidebar_end))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawPath(path)
        if t.is_dark:
            self._paint_waves(p, path, r)
        if self._selected is not None:
            pill = self._pill_rect()
            fill, edge = QColor(t.sidebar_text), QColor(t.sidebar_text)
            fill.setAlphaF(0.22)
            edge.setAlphaF(0.45)
            p.setPen(QPen(edge, 1))
            p.setBrush(fill)
            p.drawRoundedRect(pill.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS_CONTROL + 4, RADIUS_CONTROL + 4)

    def _paint_waves(self, p: QPainter, card: QPainterPath, r: QRectF) -> None:
        """Two soft swells of light across the lower part of the dark sidebar."""
        p.save()
        p.setClipPath(card)
        t = tokens()
        light = QColor(t.sidebar_text)
        light.setAlphaF(0.07)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(light)
        w, bottom = r.width(), r.bottom()
        for height, lean in ((300.0, 90.0), (210.0, -50.0)):
            wave = QPainterPath()
            wave.moveTo(r.left(), bottom - height + lean)
            wave.cubicTo(
                r.left() + w * 0.35, bottom - height - 40, r.left() + w * 0.6, bottom - height + 80, r.right(), bottom - height - lean / 2
            )
            wave.lineTo(r.right(), bottom)
            wave.lineTo(r.left(), bottom)
            wave.closeSubpath()
            p.drawPath(wave)
        p.restore()

    def _pill_rect(self) -> QRectF:
        """The selection pill in sidebar coordinates, between two items while it slides."""
        if self._selected is None:
            return QRectF()
        items = list(self.items.values())
        i = max(0, min(int(self._pill_pos), len(items) - 2))
        a, b = items[i], items[i + 1]
        y = a.y() + (b.y() - a.y()) * (self._pill_pos - i)
        return a.body().translated(a.x(), y)

    def _pill_in(self, item: NavigationItem) -> QRectF:
        return self._pill_rect().translated(-item.x(), -item.y())

    def _get_pill(self) -> float:
        return self._pill_pos

    def _set_pill(self, v: float) -> None:
        self._pill_pos = v
        self.update()
        for item in self.items.values():
            item.update()

    pillPosition = Property(float, _get_pill, _set_pill)  # type: ignore[assignment]

    def _get_w(self) -> int:
        return self._width

    def _set_w(self, w: int) -> None:
        self._width = w
        self.setFixedWidth(w)

    sidebarWidth = Property(int, _get_w, _set_w)  # type: ignore[assignment]

    def _sync_toggle(self) -> None:
        self.toggle_btn.set_tip("Collapse navigation" if self._expanded else "Expand navigation")

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool, animate: bool = True) -> None:
        if expanded == self._expanded:
            return
        self._expanded = expanded
        self._sync_toggle()
        target = SIDEBAR_EXPANDED if expanded else SIDEBAR_COLLAPSED
        if animate and self.isVisible():
            anim = QPropertyAnimation(self, b"sidebarWidth", self)
            anim.setDuration(DUR_BASE)
            anim.setStartValue(self._width)
            anim.setEndValue(target)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        else:
            self._set_w(target)
        self.expanded_changed.emit(expanded)

    def select(self, key: str) -> None:
        self.items[key].setChecked(True)
        first, self._selected = self._selected is None, key
        target = float(list(self.items).index(key))
        self._pill_anim.stop()
        if self.isVisible() and not first:
            self._pill_anim.setStartValue(self._pill_pos)
            self._pill_anim.setEndValue(target)
            self._pill_anim.start()
        else:
            self._set_pill(target)

    def snap(self) -> None:
        """Jump to the selected item without sliding."""
        if self._selected is not None:
            self._pill_anim.stop()
            self._set_pill(float(list(self.items).index(self._selected)))

    def set_home_badge(self, n: int) -> None:
        self.items["home"].set_badge(n)
