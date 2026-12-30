"""Central icon manager.

All icons are Microsoft Fluent UI System Icons (MIT), stored locally in ``assets/icons/fluent`` and
pinned by ``assets/icons/VERSIONS.txt``. UI code only ever uses *semantic names* (``"upload"``,
``"folder-open"`` ...); file names live in this module only. Icons are recoloured per theme by
substituting the SVG fill, rendered with QSvgRenderer (crisp at any DPI) and cached.

Variants: ``regular`` for normal controls, ``filled`` for selected / emphasised states.
Native sizes exist for 16 / 20 / 24 px; other sizes snap to the closest one.
"""

from __future__ import annotations

import logging
import re

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from app.utils.paths import resource_path

logger = logging.getLogger(__name__)

# semantic name -> Fluent file stem ("Arrow Swap" folder -> arrow_swap)
REGISTRY: dict[str, str] = {
    "home": "home",
    "transfer": "arrow_swap",
    "upload": "arrow_upload",
    "download": "arrow_download",
    "cloud": "cloud",
    "folder": "folder",
    "folder-open": "folder_open",
    "folder-add": "folder_add",
    "link": "link",
    "account": "person",
    "account-add": "person_add",
    "history": "history",
    "settings": "settings",
    "search": "search",
    "refresh": "arrow_clockwise",
    "sync": "arrow_sync",
    "pause": "pause",
    "resume": "play",
    "cancel": "dismiss",
    "retry": "arrow_counterclockwise",
    "success": "checkmark_circle",
    "warning": "warning",
    "error": "error_circle",
    "info": "info",
    "minimize": "subtract",
    "maximize": "maximize",
    "restore": "square_multiple",
    "close": "dismiss",
    "more": "more_horizontal",
    "theme-light": "weather_sunny",
    "theme-dark": "weather_moon",
    "theme-system": "desktop",
    "add": "add",
    "check": "checkmark",
    "delete": "delete",
    "file": "document",
    "chevron-right": "chevron_right",
    "chevron-down": "chevron_down",
    "computer": "laptop",
    "sign-out": "sign_out",
    "queue": "text_bullet_list",
    "drive": "hard_drive",
    "flash": "flash",
    "menu": "navigation",
    "open": "open",
    "copy": "copy",
    "paste": "clipboard_paste",
}

# Names used by older code paths -> semantic names
ALIASES: dict[str, str] = {
    "overview": "home",
    "accounts": "account",
    "x": "close",
    "alert": "warning",
    "play": "resume",
    "plus": "add",
    "trash": "delete",
    "sun": "theme-light",
    "moon": "theme-dark",
    "monitor": "theme-system",
    "laptop": "computer",
    "logout": "sign-out",
    "folder-plus": "folder-add",
    "zap": "flash",
    "star": "flash",
}

_SIZES = (16, 20, 24)
_FILLED_SIZES = (20, 24)
_FILL_RE = re.compile(r'fill="(?!none)[^"]*"')
_svg_cache: dict[str, str | None] = {}
_pixmap_cache: dict[tuple[str, int, str, int, bool], QPixmap] = {}


def available_icons() -> list[str]:
    return sorted(REGISTRY)


def _snap(size: int, options: tuple[int, ...]) -> int:
    return min(options, key=lambda s: (abs(s - size), -s))


def _load_svg(stem: str, size: int, filled: bool) -> str | None:
    variant = "filled" if filled else "regular"
    native = _snap(size, _FILLED_SIZES if filled else _SIZES)
    for candidate in (native, 20, 24, 16):
        name = f"ic_fluent_{stem}_{candidate}_{variant}.svg"
        if name in _svg_cache:
            if _svg_cache[name]:
                return _svg_cache[name]
            continue
        path = resource_path(f"assets/icons/fluent/{name}")
        try:
            _svg_cache[name] = path.read_text(encoding="utf-8")
        except OSError:
            _svg_cache[name] = None
            continue
        return _svg_cache[name]
    return None


def _resolve(name: str) -> str:
    name = ALIASES.get(name, name)
    if name not in REGISTRY:
        logger.warning("Unknown icon %r, using 'info'", name)
        name = "info"
    return REGISTRY[name]


def icon_pixmap(
    name: str, size: int, color: str, dpr: float = 1.0, *, filled: bool = False, stroke: float = 0.0
) -> QPixmap:
    """Render ``name`` at ``size`` logical px, tinted ``color``. (``stroke`` is accepted for old callers.)"""
    key = (name, size, color, int(dpr * 100), filled)
    cached = _pixmap_cache.get(key)
    if cached is not None:
        return cached
    svg = _load_svg(_resolve(name), size, filled)
    px = max(1, int(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    if svg:
        tinted = _FILL_RE.sub(f'fill="{color}"', svg)
        renderer = QSvgRenderer(QByteArray(tinted.encode("utf-8")))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, px, px))
        painter.end()
    pm.setDevicePixelRatio(dpr)
    if len(_pixmap_cache) > 600:
        _pixmap_cache.clear()
    _pixmap_cache[key] = pm
    return pm


def icon(name: str, color: str, size: int = 20, *, filled: bool = False) -> QIcon:
    return QIcon(icon_pixmap(name, size, color, 2.0, filled=filled))
