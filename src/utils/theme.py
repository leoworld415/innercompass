"""Zen Mode theme tokens.

Soft blues, teals, and generous rounding — evoking calm.
Centralised so every view stays visually consistent.
"""

from __future__ import annotations

import flet as ft


# --- Colour palette -----------------------------------------------------
# A calm, clear palette with strong CJK stroke legibility on mobile screens.
BG = "#F3F7F9"          # app background (pale mist)
SURFACE = "#FFFFFF"     # cards / sheets
SURFACE_ALT = "#E8F0F3"  # subtle panels / indicator chips
PRIMARY = "#3B8196"     # clear teal-blue (primary actions)
PRIMARY_SOFT = "#7FB3C4"
ACCENT = "#5AA397"      # sage-teal
TEXT = "#12252D"        # high-contrast deep slate for crisp Chinese rendering
TEXT_MUTED = "#425863"  # darker muted slate so secondary Chinese labels stay clear
DIVIDER = "#D0DFE5"
DANGER = "#C56B52"      # warm terracotta
SUCCESS = "#4F9A8E"

# --- Shape / spacing ----------------------------------------------------
RADIUS_SM = 8
RADIUS_MD = 14
RADIUS_LG = 20
PAD_SM = 8
PAD_MD = 16
PAD_LG = 24


def build_theme() -> ft.Theme:
    """Return a Flet Theme configured for Zen Mode with crisp CJK typography.

    Android's variable CJK font renders Regular (W_400) strokes very thin on
    high-DPI displays (e.g. Samsung S25+). Setting Medium (W_500) as the base
    body/label weight and SemiBold/Bold (W_600/W_700) for headings and nav
    labels makes Traditional Chinese effortlessly legible without changing
    the calm Zen aesthetic.
    """
    body_style = ft.TextStyle(weight=ft.FontWeight.W_500, color=TEXT, height=1.35)
    label_style = ft.TextStyle(weight=ft.FontWeight.W_600, color=TEXT)
    title_style = ft.TextStyle(weight=ft.FontWeight.W_700, color=TEXT)

    return ft.Theme(
        color_scheme_seed=PRIMARY,
        color_scheme=ft.ColorScheme(
            primary=PRIMARY,
            on_primary="#FFFFFF",
            primary_container=PRIMARY_SOFT,
            on_primary_container=TEXT,
            secondary=ACCENT,
            on_secondary="#FFFFFF",
            surface=SURFACE,
            on_surface=TEXT,
            on_surface_variant=TEXT_MUTED,
            outline=DIVIDER,
            error=DANGER,
            on_error="#FFFFFF",
        ),
        text_theme=ft.TextTheme(
            display_large=title_style,
            display_medium=title_style,
            display_small=title_style,
            headline_large=title_style,
            headline_medium=title_style,
            headline_small=title_style,
            title_large=title_style,
            title_medium=title_style,
            title_small=label_style,
            body_large=body_style,
            body_medium=body_style,
            body_small=body_style,
            label_large=label_style,
            label_medium=label_style,
            label_small=label_style,
        ),
        navigation_bar_theme=ft.NavigationBarTheme(
            label_text_style=ft.TextStyle(
                size=12,
                weight=ft.FontWeight.W_600,
                color=TEXT,
            ),
        ),
        visual_density=ft.VisualDensity.COMFORTABLE,
        use_material3=True,
    )
