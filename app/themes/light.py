from __future__ import annotations

from .tokens import ThemeTokens

# Accent and secondary text are a shade deeper than the brief's palette so they meet WCAG AA (4.5:1).
LIGHT = ThemeTokens(
    name="light",
    is_dark=False,
    window_background="#F1F6FF",
    surface_background="#F1F6FF",
    surface_raised="#FFFFFF",
    surface_inset="#EAF1FF",
    text_primary="#1B2B4B",
    text_secondary="#536585",
    text_disabled="#9AA9C6",
    accent_primary="#2467DE",
    accent_secondary="#5599FF",
    on_accent="#FFFFFF",
    success="#80DDB7",
    warning="#F2B95D",
    error="#D9485A",
    border_subtle="#DCE7F7",
    shadow_light="#FFFFFF",
    shadow_dark="#6F8CC9",
    focus_ring="#2467DE",
    header_background="#FFFFFF",
    accent_soft="#DEEBFF",
    sidebar_start="#2D6DE8",
    sidebar_end="#5A4FC8",
    sidebar_text="#FFFFFF",
    sidebar_muted="#E3ECFF",
    sidebar_active="#4A62CF",
    sidebar_active_text="#FFFFFF",
    accent_end="#5257D6",
    cyan="#77D5F5",
    lavender="#A99BFF",
    glass_alpha=0.78,
    ambient_alpha=0.30,
)
