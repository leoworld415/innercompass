"""Zen Mode theme tokens.

Soft blues, teals, and generous rounding — evoking calm.
Centralised so every view stays visually consistent.
"""

from __future__ import annotations

import flet as ft


# --- Colour palette -----------------------------------------------------
# A muted, desaturated palette. Background is near-white with a cool cast;
# accents are teal/blue-grey. Nothing should feel sharp or alarming.
BG = "#F3F7F9"          # app background (pale mist)
SURFACE = "#FFFFFF"     # cards / sheets
SURFACE_ALT = "#E8F0F3"  # subtle panels / indicator chips
PRIMARY = "#4A90A4"     # muted teal-blue (primary actions)
PRIMARY_SOFT = "#7FB3C4"
ACCENT = "#6FB3A8"      # sage-teal
TEXT = "#1F3A44"        # deep slate
TEXT_MUTED = "#6B828C"
DIVIDER = "#D6E2E7"
DANGER = "#C97B63"      # warm terracotta (less alarming than red)
SUCCESS = "#6FB3A8"

# --- Shape / spacing ----------------------------------------------------
RADIUS_SM = 8
RADIUS_MD = 14
RADIUS_LG = 20
PAD_SM = 8
PAD_MD = 16
PAD_LG = 24


def build_theme() -> ft.Theme:
    """Return a Flet Theme configured for Zen Mode.

    Note: Material 3 deprecated ``background`` / ``on_background`` in favour
    of the ``surface`` family, and Flet 0.28+ dropped them from
    :class:`ColorScheme`. We rely on the ``surface`` tokens plus
    ``page.bgcolor`` (set in main.py) for the overall canvas tint.
    """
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
        visual_density=ft.VisualDensity.COMFORTABLE,
        use_material3=True,
    )
