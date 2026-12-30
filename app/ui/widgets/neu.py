"""Reusable neumorphic widgets. Every colour comes from the active theme tokens."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.themes.theme_manager import ThemeManager
from app.themes.tokens import DUR_SLOW, RADIUS_CONTROL, RADIUS_SURFACE
from app.ui.icons import icon_pixmap
from app.ui.widgets.painting import (
    accent_gradient,
    draw_focus_ring,
    inset_pixmap,
    raised_pixmap,
)

SHADOW = 3  # px reserved around controls for the ambient shadow


def tokens():  # type: ignore[no-untyped-def]
    return ThemeManager.instance().tokens


def make_label(text: str = "", role: str = "", *, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    return lab


class _Themed:
    """Mixin: repaint when the theme changes."""

    def _watch_theme(self) -> None:
        ThemeManager.instance().theme_changed.connect(self._on_theme)  # type: ignore[attr-defined]

    def _on_theme(self, *_: object) -> None:
        self.update()  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------------- surface
class NeuSurface(QFrame, _Themed):
    """Glass card or inset well. kind: raised | hero (tinted) | solid (opaque) | inset."""

    def __init__(
        self,
        kind: str = "raised",
        radius: int = RADIUS_SURFACE,
        margin: int = 6,
        padding: int = 16,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.kind, self.radius, self.margin, self.padding_px = kind, radius, margin, padding
        m = margin + padding
        self.setContentsMargins(m, m, m, m)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._watch_theme()

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.update()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        if self.kind == "inset":
            pm = inset_pixmap(self.width(), self.height(), self.radius, self.margin, t, dpr)
        else:
            pm = raised_pixmap(
                self.width(),
                self.height(),
                self.radius,
                self.margin,
                t,
                dpr,
                glass=self.kind != "solid",
                tint=(t.accent_secondary, t.accent_secondary if t.is_dark else t.lavender) if self.kind == "hero" else None,
            )
        p.drawPixmap(0, 0, pm)


# ---------------------------------------------------------------------------------- button
class NeuButton(QAbstractButton, _Themed):
    """Raised button. variants: primary | secondary | ghost | danger"""

    def __init__(
        self,
        text: str = "",
        icon: str = "",
        variant: str = "secondary",
        parent: QWidget | None = None,
        *,
        compact: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setText(text)
        self._icon, self._variant, self._compact = icon, variant, compact
        self._hover = 0.0
        self._kbd_focus = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._anim = QPropertyAnimation(self, b"hover", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._watch_theme()

    # animated property
    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, v: float) -> None:
        self._hover = v
        self.update()

    hover = Property(float, _get_hover, _set_hover)  # type: ignore[assignment]

    def set_icon_name(self, name: str) -> None:
        self._icon = name
        self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.setAccessibleName(text.replace("&", ""))
        self.updateGeometry()

    def _height_px(self) -> int:
        return 32 if self._compact else 42

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self._font())
        w = fm.horizontalAdvance(self.text()) if self.text() else 0
        icon_w = 18 if self._icon else 0
        gap = 8 if (self._icon and self.text()) else 0
        pad = 14 if self._compact else 20
        if not self.text():
            return QSize(self._height_px() + 2 * SHADOW, self._height_px() + 2 * SHADOW)
        return QSize(w + icon_w + gap + 2 * pad + 2 * SHADOW, self._height_px() + 2 * SHADOW)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def _font(self) -> QFont:
        f = QFont(self.font())
        f.setWeight(QFont.Weight.DemiBold if self._variant == "primary" else QFont.Weight.Medium)
        return f

    def enterEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._animate(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._animate(0.0)
        super().leaveEvent(e)

    def _animate(self, target: float) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._hover)
        self._anim.setEndValue(target)
        self._anim.start()

    def focusInEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._kbd_focus = e.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        self._kbd_focus = False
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
        body = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        radius = RADIUS_CONTROL
        enabled, down, v = self.isEnabled(), self.isDown(), self._variant
        w, h = self.width(), self.height()
        text_color = QColor(t.text_primary)
        icon_color = t.text_primary

        if v == "ghost":
            if enabled and (self._hover > 0.01 or down):
                c = QColor(t.surface_inset)
                c.setAlphaF(min(1.0, self._hover + (0.4 if down else 0)))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawRoundedRect(body, radius, radius)
            icon_color = t.text_secondary if enabled else t.text_disabled
        elif not enabled and v == "primary" and t.is_dark:
            p.setOpacity(0.55)  # still reads as the blue action, just not ready yet
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent_gradient(body, t))
            p.drawRoundedRect(body, radius, radius)
            p.setOpacity(1.0)
            text_color = QColor(t.text_secondary)
            icon_color = t.text_secondary
        elif not enabled:
            p.drawPixmap(0, 0, inset_pixmap(w, h, radius, SHADOW, t, dpr, depth=3))
            text_color = QColor(t.text_disabled)
            icon_color = t.text_disabled
        elif v in ("primary", "danger"):
            fill = t.accent_primary if v == "primary" else t.error
            if down:
                p.drawPixmap(0, 0, inset_pixmap(w, h, radius, SHADOW, t, dpr, depth=4, fill=fill))
            else:
                p.drawPixmap(0, 0, raised_pixmap(w, h, radius, SHADOW, t, dpr, fill=fill))
                if v == "primary":
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(accent_gradient(body, t))
                    p.drawRoundedRect(body, radius, radius)
            if self._hover > 0.01 and not down:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, int(40 * self._hover)))
                p.drawRoundedRect(body, radius, radius)
            text_color = QColor(t.on_accent)
            icon_color = t.on_accent
        else:
            if down:
                p.drawPixmap(0, 0, inset_pixmap(w, h, radius, SHADOW, t, dpr, depth=4))
            else:
                p.drawPixmap(0, 0, raised_pixmap(w, h, radius, SHADOW, t, dpr))
                if self._hover > 0.01:
                    c = QColor(t.accent_primary)
                    c.setAlphaF(0.10 * self._hover)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(c)
                    p.drawRoundedRect(body, radius, radius)

        # content
        shift = 1 if down else 0
        p.setFont(self._font())
        fm = p.fontMetrics()
        text = fm.elidedText(self.text(), Qt.TextElideMode.ElideRight, int(body.width() - 16))
        icon_w = 18 if self._icon else 0
        gap = 8 if (self._icon and text) else 0
        content_w = icon_w + gap + (fm.horizontalAdvance(text) if text else 0)
        x = body.left() + (body.width() - content_w) / 2 + shift
        cy = body.center().y() + shift
        if self._icon:
            pm = icon_pixmap(self._icon, 18, icon_color, dpr)
            p.drawPixmap(int(x), int(cy - 9), pm)
            x += icon_w + gap
        if text:
            p.setPen(text_color)
            p.drawText(
                QRectF(x, body.top() + shift, body.width(), body.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                text,
            )
        if self._kbd_focus:
            draw_focus_ring(p, body, radius, t)


# ---------------------------------------------------------------------------------- progress
def _progress_gradient(rect: QRectF, t):  # type: ignore[no-untyped-def]
    g = QLinearGradient(rect.topLeft(), rect.topRight())
    g.setColorAt(0.0, QColor(t.accent_primary))
    g.setColorAt(1.0, QColor(t.cyan))
    return g


class NeuProgressBar(QWidget, _Themed):
    """Inset track with an accent fill. ``state``: normal | success | error | warning | paused"""

    def __init__(self, parent: QWidget | None = None, height: int = 10) -> None:
        super().__init__(parent)
        self._value = 0.0
        self._display = 0.0
        self._state = "normal"
        self._indeterminate = False
        self._phase = 0.0
        self.setFixedHeight(height + 4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._anim = QPropertyAnimation(self, b"shown", self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self._watch_theme()

    def _get_shown(self) -> float:
        return self._display

    def _set_shown(self, v: float) -> None:
        self._display = v
        self.update()

    shown = Property(float, _get_shown, _set_shown)  # type: ignore[assignment]

    def value(self) -> float:
        return self._value

    def set_value(self, v: float, animate: bool = True) -> None:
        v = max(0.0, min(1.0, v))
        self._value = v
        if animate and self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self._display)
            self._anim.setEndValue(v)
            self._anim.start()
        else:
            self._display = v
            self.update()

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.update()

    def set_indeterminate(self, on: bool) -> None:
        self._indeterminate = on
        if on and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().showEvent(e)
        self._display = self._value
        if self._indeterminate:
            self._timer.start()

    def hideEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        super().hideEvent(e)
        self._timer.stop()

    def _tick(self) -> None:
        self._phase = (self._phase + 0.025) % 1.0
        self.update()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        rad = r.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.surface_inset))
        p.drawRoundedRect(r, rad, rad)
        edge = QColor(t.shadow_dark)
        edge.setAlphaF(0.35)
        p.setPen(QPen(edge, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        colors = {
            "normal": t.accent_primary,
            "success": t.success,
            "error": t.error,
            "warning": t.warning,
            "paused": t.text_disabled,
        }
        fill = QColor(colors.get(self._state, t.accent_primary))
        p.setPen(Qt.PenStyle.NoPen)
        clip = QPainterPath()
        clip.addRoundedRect(r, rad, rad)
        p.setClipPath(clip)
        if self._indeterminate:
            w = r.width() * 0.3
            x = r.left() - w + (r.width() + w) * self._phase
            p.setBrush(fill)
            p.drawRoundedRect(QRectF(x, r.top(), w, r.height()), rad, rad)
            return
        if self._display > 0.001:
            w = max(r.height(), r.width() * self._display)
            fr = QRectF(r.left(), r.top(), w, r.height())
            p.setBrush(_progress_gradient(fr, t) if self._state == "normal" else fill)
            p.drawRoundedRect(fr, rad, rad)


# ---------------------------------------------------------------------------------- toggle
class NeuToggle(QAbstractButton, _Themed):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self._pos = 0.0
        self.setFixedSize(52 + 2 * 4, 28 + 2 * 4)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)
        self._watch_theme()

    def _get_knob(self) -> float:
        return self._pos

    def _set_knob(self, v: float) -> None:
        self._pos = v
        self.update()

    knob = Property(float, _get_knob, _set_knob)  # type: ignore[assignment]

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        super().setChecked(checked)
        self._pos = 1.0 if checked else 0.0
        self.update()

    def _animate(self, on: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.toggle()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        p.drawPixmap(0, 0, inset_pixmap(self.width(), self.height(), track.height() / 2, 4, t, dpr, depth=3))
        if self._pos > 0.01:
            c = QColor(t.accent_primary)
            c.setAlphaF(0.85 * self._pos)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(track.adjusted(2, 2, -2, -2), track.height() / 2 - 2, track.height() / 2 - 2)
        d = track.height() - 6
        x = track.left() + 3 + (track.width() - d - 6) * self._pos
        knob = QRectF(x, track.top() + 3, d, d)
        shadow = QColor(t.shadow_dark)
        shadow.setAlphaF(0.55)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shadow)
        p.drawEllipse(knob.translated(1, 1.5))
        p.setBrush(QColor(t.surface_raised if not t.is_dark else "#39445A"))
        if not t.is_dark:
            p.setBrush(QColor("#F6F8FC"))
        p.drawEllipse(knob)
        if self.hasFocus():
            draw_focus_ring(p, track, track.height() / 2, t)


# ---------------------------------------------------------------------------------- segmented
class SegmentedControl(QWidget, _Themed):
    currentChanged = Signal(int)

    def __init__(self, items: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        """items: (label, icon_name)."""
        super().__init__(parent)
        self._items, self._index = items, 0
        self._thumb = 0.0  # animated position of the selected pill, in segments
        self._anim = QPropertyAnimation(self, b"thumb", self)
        self._anim.setDuration(DUR_SLOW)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._watch_theme()

    def _get_thumb(self) -> float:
        return self._thumb

    def _set_thumb(self, v: float) -> None:
        self._thumb = v
        self.update()

    thumb = Property(float, _get_thumb, _set_thumb)  # type: ignore[assignment]

    def current(self) -> int:
        return self._index

    def set_current(self, i: int) -> None:
        if 0 <= i < len(self._items) and i != self._index:
            self._index = i
            self._anim.stop()
            if self.isVisible():
                self._anim.setStartValue(self._thumb)
                self._anim.setEndValue(float(i))
                self._anim.start()
            else:
                self._thumb = float(i)
            self.currentChanged.emit(i)
            self.update()

    def _seg_width(self) -> int:
        fm = QFontMetrics(self.font())
        return max(fm.horizontalAdvance(lbl) for lbl, _ in self._items) + 18 + 8 + 36

    def sizeHint(self) -> QSize:
        return QSize(self._seg_width() * len(self._items) + 12 + 2 * SHADOW, 44 + 2 * SHADOW)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def mousePressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        x = e.position().x() - SHADOW - 6
        self.set_current(int(max(0, min(len(self._items) - 1, x // self._seg_width()))))

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            self.set_current(self._index - 1)
        elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            self.set_current(self._index + 1)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.drawPixmap(0, 0, inset_pixmap(self.width(), self.height(), 16, SHADOW, t, dpr, depth=4))
        sw = self._seg_width()
        top = SHADOW + 5
        h = self.height() - 2 * SHADOW - 10
        pill = raised_pixmap(int(sw) + 12, int(h) + 12, 11, 6, t, dpr)
        p.drawPixmap(QPointF(SHADOW + self._thumb * sw, top - 6), pill)
        for i, (label, ic) in enumerate(self._items):
            seg = QRectF(SHADOW + 6 + i * sw, top, sw, h)
            selected = i == self._index
            color = t.text_primary if selected else t.text_secondary
            icon_color = t.focus_ring if selected else t.text_secondary
            fm = p.fontMetrics()
            content = 18 + 8 + fm.horizontalAdvance(label)
            x = seg.left() + (seg.width() - content) / 2
            p.drawPixmap(int(x), int(seg.center().y() - 9), icon_pixmap(ic, 18, icon_color, dpr))
            f = QFont(self.font())
            f.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(
                QRectF(x + 26, seg.top(), seg.width(), seg.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                label,
            )
        if self.hasFocus():
            draw_focus_ring(p, QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW), 16, t)


# ---------------------------------------------------------------------------------- misc
class StatusPill(QWidget, _Themed):
    _COLORS = {
        "running": "accent_primary",
        "queued": "text_secondary",
        "paused": "warning",
        "completed": "success",
        "failed": "error",
        "cancelled": "text_disabled",
        "skipped": "text_disabled",
        "pending": "text_secondary",
        "done": "success",
    }
    _LABELS = {
        "running": "Running",
        "queued": "Queued",
        "paused": "Paused",
        "completed": "Completed",
        "failed": "Failed",
        "cancelled": "Cancelled",
    }

    def __init__(self, status: str = "queued", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._status = status
        self._text = self._LABELS.get(status, status.title())
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._watch_theme()

    def set_status(self, status: str) -> None:
        self._status = status
        self._text = self._LABELS.get(status, status.title())
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(QFontMetrics(self.font()).horizontalAdvance(self._text) + 40, 26)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        tint = QColor(getattr(t, self._COLORS.get(self._status, "text_secondary")))
        fill = QColor(tint)
        fill.setAlphaF(0.20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setBrush(tint)
        p.drawEllipse(QRectF(r.left() + 11, r.center().y() - 3.5, 7, 7))
        p.setPen(tint.lighter(112) if t.is_dark else QColor(t.text_primary))
        p.drawText(
            QRectF(r.left() + 24, r.top(), r.width() - 24, r.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._text,
        )


class Spinner(QWidget, _Themed):
    def __init__(self, size: int = 20, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)
        self._watch_theme()

    def start(self) -> None:
        self.show()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def _tick(self) -> None:
        self._angle = (self._angle + 12) % 360
        self.update()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t = tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        track = QColor(t.text_disabled)
        track.setAlphaF(0.35)
        p.setPen(QPen(track, 2.4))
        p.drawEllipse(r)
        pen = QPen(QColor(t.accent_primary), 2.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(r, -self._angle * 16, 100 * 16)


class IconBadge(QWidget, _Themed):
    """Round inset medallion holding an icon (used in empty states and rows)."""

    def __init__(
        self, icon: str, size: int = 72, parent: QWidget | None = None, accent: bool = False
    ) -> None:
        super().__init__(parent)
        self._icon, self._size, self._accent = icon, size, accent
        self.setFixedSize(size + 16, size + 16)
        self._watch_theme()

    def set_icon(self, name: str) -> None:
        self._icon = name
        self.update()

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        solid = self._accent and t.is_dark  # midnight: the accent badge is a blue chip
        if solid:
            box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent_gradient(box, t))
            p.drawRoundedRect(box, 13, 13)
        else:
            p.drawPixmap(0, 0, inset_pixmap(self.width(), self.height(), self._size / 2, 8, t, dpr, depth=5))
        isz = int(self._size * (0.72 if solid else 0.42))
        color = t.on_accent if solid else t.focus_ring if self._accent else t.text_secondary
        p.drawPixmap(
            (self.width() - isz) // 2, (self.height() - isz) // 2, icon_pixmap(self._icon, isz, color, dpr)
        )


class EmptyState(QWidget):
    def __init__(
        self, icon: str, title: str, body: str, action: NeuButton | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(12)
        badge = IconBadge(icon)
        lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addSpacing(8)
        self.title = make_label(title, "h2")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body = make_label(body, "secondary", wrap=True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.setFixedWidth(380)
        self.body.setMinimumHeight(self.body.heightForWidth(380) + 6)
        lay.addWidget(self.title)
        lay.addWidget(self.body, 0, Qt.AlignmentFlag.AlignHCenter)
        if action is not None:
            lay.addSpacing(8)
            lay.addWidget(action, 0, Qt.AlignmentFlag.AlignHCenter)


class Collapsible(QWidget, _Themed):
    """Header + body that expands with a short height animation (progressive disclosure)."""

    def __init__(self, title: str, body: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title, self._body, self._open = title, body, False
        self._hover = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self._header = _CollapsibleHeader(title)
        self._header.clicked.connect(self.toggle)
        lay.addWidget(self._header)
        lay.addWidget(body)
        body.setMaximumHeight(0)
        body.hide()
        self._anim = QPropertyAnimation(body, b"maximumHeight", self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._after)

    def is_open(self) -> bool:
        return self._open

    def toggle(self) -> None:
        self._open = not self._open
        self._header.set_open(self._open)
        self._anim.stop()
        if self._open:
            self._body.show()
            self._anim.setStartValue(self._body.maximumHeight())
            self._anim.setEndValue(max(self._body.sizeHint().height(), 40))
        else:
            self._anim.setStartValue(self._body.height())
            self._anim.setEndValue(0)
        self._anim.start()

    def _after(self) -> None:
        if self._open:
            self._body.setMaximumHeight(16777215)
        else:
            self._body.hide()


class _CollapsibleHeader(QAbstractButton, _Themed):
    def __init__(self, title: str) -> None:
        super().__init__()
        self._text, self._open = title, False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(40)
        self.setAccessibleName(title)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._watch_theme()

    def set_open(self, v: bool) -> None:
        self._open = v
        self.update()

    def keyPressEvent(self, e) -> None:  # type: ignore[no-untyped-def]
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e) -> None:  # type: ignore[no-untyped-def]
        t, dpr = tokens(), self.devicePixelRatioF()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.underMouse():
            c = QColor(t.surface_inset)
            c.setAlphaF(0.6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        name = "chevron-down" if self._open else "chevron-right"
        p.drawPixmap(10, (self.height() - 16) // 2, icon_pixmap(name, 16, t.text_secondary, dpr))
        f = QFont(self.font())
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(t.text_primary))
        p.drawText(
            QRectF(34, 0, self.width() - 40, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._text,
        )
        if self.hasFocus():
            draw_focus_ring(p, QRectF(self.rect()).adjusted(2, 2, -2, -2), 10, t)


def add_shortcut(parent: QWidget, keys: str, handler: Callable[[], object]) -> QShortcut:
    """Window-level keyboard shortcut."""
    sc = QShortcut(QKeySequence(keys), parent)
    sc.activated.connect(handler)
    return sc


def hbox(*widgets: QWidget | int, spacing: int = 8) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(0, 0, 0, 0)
    for w in widgets:
        if isinstance(w, int):
            lay.addSpacing(w) if w > 0 else lay.addStretch(1)
        else:
            lay.addWidget(w)
    return lay
