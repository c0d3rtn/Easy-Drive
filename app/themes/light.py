from __future__ import annotations

from .tokens import ThemeTokens

# Accent and secondary text are a shade deeper than the brief's palette so they meet WCAG AA (4.5:1).
LIGHT = ThemeTokens(
    name="light",
    is_dark=False,
    window_background="#F3F7FF",
    surface_background="#F3F7FF",
    surface_raised="#FFFFFF",
    surface_inset="#EAF1FF",
    text_primary="#172B55",
    text_secondary="#566A90",
    text_disabled="#9AA9C6",
    accent_primary="#1F6FE0",
    accent_secondary="#4C96F5",
    on_accent="#FFFFFF",
    success="#57C98A",
    warning="#F2B95D",
    error="#D9485A",
    border_subtle="#E3EAF5",
    shadow_light="#FFFFFF",
    shadow_dark="#6F8CC9",
    focus_ring="#1F6FE0",
    header_background="#FFFFFF",
    accent_soft="#DCEAFF",
    sidebar_start="#2270DF",
    sidebar_end="#1A55B8",
    sidebar_text="#FFFFFF",
    sidebar_muted="#D3E3FF",
    sidebar_active="#FFFFFF",
    sidebar_active_text="#1A5FCB",
)
