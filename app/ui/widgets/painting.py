"""Neumorphic painting primitives: soft raised and inset surfaces, cached as pixmaps."""

from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from app.themes.tokens import ThemeTokens

_CACHE: OrderedDict[tuple, QPixmap] = OrderedDict()
_CACHE_MAX = 300


def _remember(key: tuple, pm: QPixmap) -> QPixmap:
    _CACHE[key] = pm
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)
    return pm


def clear_cache() -> None:
    _CACHE.clear()


def _rrect_path(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def _shade(color: QColor, factor: float) -> QColor:
    return color.lighter(int(100 * factor)) if factor > 1 else color.darker(int(100 / factor))


def _alpha(color: str, a: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def raised_pixmap(
    w: int,
    h: int,
    radius: float,
    margin: int,
    t: ThemeTokens,
    dpr: float,
    fill: str | None = None,
    strength: float = 1.0,
    glass: bool = True,
    tint: tuple[str, str] | None = None,
) -> QPixmap:
    """A card with a soft ambient shadow inside ``margin``.

    Without ``fill`` it is a glass surface: translucent (``glass``), lit from the top, with a thin edge.
    ``tint`` washes two accent colours across it. No blur is computed, so it stays cheap to paint.
    """
    key = ("raised", w, h, radius, margin, t.name, round(dpr, 2), fill, round(strength, 2), glass, tint)
    cached = _CACHE.get(key)
    if cached is not None:
        _CACHE.move_to_end(key)
        return cached
    pm = QPixmap(int(w * dpr), int(h * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    body = QRectF(margin, margin, w - 2 * margin, h - 2 * margin)
    if body.width() > 0 and body.height() > 0:
        layers = max(1, margin)
        base_a = (0.20 if t.is_dark else 0.12) * strength
        for i in range(layers):
            grow = i * (margin / layers) * 0.9
            a = base_a * (1.0 - i / layers) ** 1.6 / max(1.0, layers * 0.45)
            p.setBrush(_alpha(t.shadow_dark, a))
            r = body.adjusted(-grow, -grow, grow, grow).translated(0, 0.6 + grow * 0.35)
            p.drawPath(_rrect_path(r, radius + grow))
        path = _rrect_path(body, radius)
        if fill is not None:
            p.setBrush(QColor(fill))
            p.drawPath(path)
        else:
            # Punch out the shadow under the card so that only the backdrop shows through the glass.
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            a = t.glass_alpha if glass else 1.0
            sheen = QLinearGradient(body.topLeft(), body.bottomLeft())
            sheen.setColorAt(0.0, _alpha(t.surface_raised, a + 0.10 if glass else 1.0))
            sheen.setColorAt(1.0, _alpha(t.surface_raised, a))
            p.setBrush(sheen)
            p.drawPath(path)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            if tint is not None:
                wash = QLinearGradient(body.topLeft(), body.bottomRight())
                wash.setColorAt(0.0, _alpha(tint[0], 0.20))
                wash.setColorAt(0.55, _alpha(tint[0], 0.04))
                wash.setColorAt(1.0, _alpha(tint[1], 0.20))
                p.setBrush(wash)
                p.drawPath(path)
            # Edge: a highlight where the light falls, the theme border lower down.
            edge = QLinearGradient(body.topLeft(), body.bottomLeft())
            edge.setColorAt(0.0, _alpha(t.shadow_light, 0.95))
            edge.setColorAt(0.35, _alpha(t.border_subtle, 0.9))
            edge.setColorAt(1.0, _alpha(t.border_subtle, 0.9))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QBrush(edge), 1))
            p.drawPath(_rrect_path(body.adjusted(0.5, 0.5, -0.5, -0.5), radius - 0.5))
    p.end()
    return _remember(key, pm)


def inset_pixmap(
    w: int,
    h: int,
    radius: float,
    margin: int,
    t: ThemeTokens,
    dpr: float,
    depth: int = 5,
    fill: str | None = None,
) -> QPixmap:
    """A soft well (inputs, tracks, pressed state): tinted fill with a hairline border."""
    key = ("inset", w, h, radius, margin, t.name, round(dpr, 2), depth, fill)
    cached = _CACHE.get(key)
    if cached is not None:
        _CACHE.move_to_end(key)
        return cached
    pm = QPixmap(int(w * dpr), int(h * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    body = QRectF(margin, margin, w - 2 * margin, h - 2 * margin)
    if body.width() > 0 and body.height() > 0:
        p.setBrush(QColor(fill or t.surface_inset))
        p.drawPath(_rrect_path(body, radius))
        if fill is None:
            p.setBrush(Qt.BrushStyle.NoBrush)
            edge = _alpha(t.border_subtle, 0.9)
            p.setPen(QPen(edge, 1))
            p.drawPath(_rrect_path(body.adjusted(0.5, 0.5, -0.5, -0.5), radius - 0.5))
    p.end()
    return _remember(key, pm)


def accent_gradient(rect: QRectF, t: ThemeTokens, strength: float = 1.0) -> QLinearGradient:
    """Accent fill running from blue towards indigo; ``strength`` shortens the colour shift."""
    base = QColor(t.accent_primary)
    end = QColor(t.accent_end)
    far = QColor(
        int(base.red() * (1 - strength) + end.red() * strength),
        int(base.green() * (1 - strength) + end.green() * strength),
        int(base.blue() * (1 - strength) + end.blue() * strength),
    )
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0.0, base)
    g.setColorAt(1.0, far)
    return g


def draw_focus_ring(p: QPainter, rect: QRectF, radius: float, t: ThemeTokens) -> None:
    pen = QPen(QColor(t.focus_ring), 1.6)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)


__all__ = ["raised_pixmap", "inset_pixmap", "accent_gradient", "draw_focus_ring", "clear_cache", "QPointF"]
