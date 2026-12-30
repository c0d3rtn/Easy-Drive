"""Semantic design tokens. Widgets consume these; they never hardcode colours."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    is_dark: bool
    window_background: str
    surface_background: str
    surface_raised: str
    surface_inset: str
    text_primary: str
    text_secondary: str
    text_disabled: str
    accent_primary: str
    accent_secondary: str
    on_accent: str  # text/icons drawn on accent fills (AA contrast)
    success: str
    warning: str
    error: str
    border_subtle: str
    shadow_light: str  # highlight cast to the top-left
    shadow_dark: str  # shadow cast to the bottom-right
    focus_ring: str
    header_background: str  # title bar / brand area
    accent_soft: str  # light blue fills (hover, selection)
    sidebar_start: str
    sidebar_end: str
    sidebar_text: str
    sidebar_muted: str
    sidebar_active: str
    sidebar_active_text: str
    accent_end: str  # far end of accent gradients
    cyan: str
    lavender: str
    glass_alpha: float  # opacity of cards over the ambient background
    ambient_alpha: float  # strength of the coloured light behind the content

    def color(self, token: str, alpha: float = 1.0) -> QColor:
        c = QColor(getattr(self, token))
        if alpha < 1.0:
            c.setAlphaF(alpha)
        return c


# Spacing scale (4px base)
SP_1, SP_2, SP_3, SP_4, SP_5, SP_6, SP_8 = 4, 8, 12, 16, 20, 24, 32
# Radii: soft, consistent geometry
RADIUS_CONTROL, RADIUS_SURFACE, RADIUS_PILL = 12, 20, 999
RADIUS_WINDOW, RADIUS_DIALOG = 20, 22
RADIUS_SIDEBAR = 28  # the large rounded corner of the blue navigation panel
# Elevation: px of soft ambient shadow painted around cards and menus
ELEVATION_CARD, ELEVATION_FLYOUT = 6, 12
# Animation durations (ms): fast = hover/press, base = selection/pages, slow = dialogs/themes
DUR_FAST, DUR_BASE, DUR_SLOW = 120, 180, 260
DUR_PAGE, DUR_REVEAL = 380, 480  # page switch, theme switch
# Icon sizes (px)
ICON_SM, ICON_MD, ICON_LG = 16, 20, 24
# Window chrome
TITLEBAR_HEIGHT = 58
CAPTION_HEIGHT = 36
SIDEBAR_COLLAPSED, SIDEBAR_EXPANDED = 76, 222
CONTENT_MAX_WIDTH = 1240
# Type scale (pixels)
FS_CAPTION, FS_BODY, FS_LABEL, FS_SUBTITLE, FS_TITLE, FS_DISPLAY = 12, 13, 13, 16, 24, 30
FONT_FAMILY = "Segoe UI Variable Text, Segoe UI, Inter, Arial"
