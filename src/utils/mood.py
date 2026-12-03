"""Mood scale: five labelled levels, matching the Log view's buttons.

Stored as an integer (1..5) in ``MoodLog.mood_score``. Labels are
localised via ``utils.i18n.t`` — call ``label_for(level)`` from the view
rather than reading ``level.label`` directly.
"""
from __future__ import annotations
from typing import NamedTuple


class MoodLevel(NamedTuple):
    score: int
    label_key: str   # i18n key, e.g. "mood.very_low"
    label: str       # English fallback (kept for back-compat / debug)
    emoji: str
    color: str       # muted, Zen-palette-compatible


# Ordered low -> high so the Log view can render them in a row.
LEVELS: list[MoodLevel] = [
    MoodLevel(1, "mood.very_low",  "Very Low",  "\U0001F311", "#6B7FA6"),
    MoodLevel(2, "mood.low",       "Low",       "\U0001F318", "#7FA8B8"),
    MoodLevel(3, "mood.neutral",   "Neutral",   "\U0001F317", "#9FB9AA"),
    MoodLevel(4, "mood.high",      "High",      "\U0001F316", "#E0B566"),
    MoodLevel(5, "mood.very_high", "Very High", "\U0001F315", "#D98B5F"),
]


def by_score(score: int) -> MoodLevel | None:
    for lvl in LEVELS:
        if lvl.score == score:
            return lvl
    return None


def label_for(level: MoodLevel) -> str:
    """Return the localised label for ``level`` (avoids a circular import
    at module load by importing i18n lazily)."""
    from utils.i18n import t
    return t(level.label_key)
