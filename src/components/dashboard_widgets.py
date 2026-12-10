"""Reusable visual cards, charts, and heatmap widgets for the Dashboard."""
from __future__ import annotations

import calendar
from datetime import date
from typing import Callable, Optional

import flet as ft

from utils import theme
from utils.analytics import (
    SHORT_SLEEP_THRESHOLD,
    BucketPoint,
    PeriodSummary,
    trailing_months,
)
from utils.i18n import t
from utils.mood import LEVELS, by_score, label_for


def mood_color(score: float) -> str:
    lvl = by_score(int(round(score)))
    return lvl.color if lvl else theme.PRIMARY


def stat_card(
    label: str,
    value: str,
    sub: Optional[str] = None,
    accent: Optional[str] = None,
) -> ft.Control:
    items: list[ft.Control] = [
        ft.Text(
            value,
            size=21,
            weight=ft.FontWeight.W_700,
            color=accent or theme.TEXT,
        ),
        ft.Text(
            label,
            size=12,
            weight=ft.FontWeight.W_600,
            color=theme.TEXT_MUTED,
        ),
        ft.Text(
            sub or " ",
            size=11,
            color=theme.PRIMARY,
            weight=ft.FontWeight.W_600,
        ),
    ]
    return ft.Container(
        expand=True,
        bgcolor=theme.SURFACE,
        border_radius=theme.RADIUS_MD,
        padding=ft.Padding.symmetric(horizontal=14, vertical=12),
        content=ft.Column(spacing=2, tight=True, controls=items),
    )


def section_card(
    title: str,
    subtitle: str,
    child: ft.Control,
    trailing: Optional[ft.Control] = None,
) -> ft.Control:
    header_left = ft.Column(
        spacing=2,
        tight=True,
        expand=True,
        controls=[
            ft.Text(title, size=16, weight=ft.FontWeight.W_700, color=theme.TEXT),
            ft.Text(subtitle, size=12, weight=ft.FontWeight.W_500, color=theme.TEXT_MUTED),
        ],
    )
    header = (
        ft.Row(
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[header_left, trailing],
        )
        if trailing is not None
        else header_left
    )
    return ft.Container(
        bgcolor=theme.SURFACE,
        border_radius=theme.RADIUS_LG,
        padding=theme.PAD_MD,
        content=ft.Column(
            spacing=theme.PAD_SM,
            controls=[header, ft.Container(height=2), child],
        ),
    )


def adaptive_bar_chart(
    buckets: list[BucketPoint],
    value_fn: Callable[[BucketPoint], Optional[float]],
    ymax: float,
    color_fn: Callable[[float], str],
    range_days: int,
) -> ft.Control:
    """Responsive bar chart that ALWAYS fits 100% inside mobile card width."""
    chart_h = 112
    n = len(buckets)
    is_dense = n > 14  # 30D daily bars
    bar_w = 5 if is_dense else (12 if n > 8 else 22)

    bar_slots: list[ft.Control] = []
    for b in buckets:
        v = value_fn(b)
        if v is None:
            bar = ft.Container(
                width=bar_w,
                height=4,
                bgcolor=theme.DIVIDER,
                border_radius=2,
            )
        else:
            h = max(10, int((min(v, ymax) / ymax) * chart_h))
            bar = ft.Container(
                width=bar_w,
                height=h,
                bgcolor=color_fn(v),
                border_radius=3 if is_dense else 6,
            )

        tip_val = f"{v:.1f}" if v is not None else "—"
        tooltip_txt = f"{b.start_date.strftime('%m/%d')}: {tip_val}"
        if b.min_mood is not None and b.max_mood is not None and b.min_mood != b.max_mood:
            tooltip_txt += f" ({b.min_mood}–{b.max_mood})"

        bar_slots.append(
            ft.Container(
                expand=1,
                height=chart_h,
                alignment=ft.Alignment.BOTTOM_CENTER,
                tooltip=tooltip_txt,
                content=bar,
            )
        )

    bars_row = ft.Container(
        border=ft.Border.only(bottom=ft.BorderSide(1, theme.DIVIDER)),
        padding=ft.Padding.only(bottom=4),
        content=ft.Row(
            spacing=0,
            vertical_alignment=ft.CrossAxisAlignment.END,
            controls=bar_slots,
        ),
    )

    if range_days <= 7:
        axis_controls = [
            ft.Container(
                expand=1,
                alignment=ft.Alignment.CENTER,
                content=ft.Column(
                    spacing=1,
                    tight=True,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(b.label, size=10, weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                        ft.Text(b.sublabel, size=10, weight=ft.FontWeight.W_500, color=theme.TEXT_MUTED),
                    ],
                ),
            )
            for b in buckets
        ]
        axis_row = ft.Row(spacing=0, controls=axis_controls)
    elif range_days <= 30 and n >= 5:
        tick_idxs = [0, n // 4, n // 2, (3 * n) // 4, n - 1]
        axis_row = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Text(
                    buckets[ti].start_date.strftime("%m/%d"),
                    size=10,
                    weight=ft.FontWeight.W_600,
                    color=theme.PRIMARY if ti == n - 1 else theme.TEXT_MUTED,
                )
                for ti in tick_idxs
            ],
        )
    elif range_days <= 100 and n >= 4:
        tick_idxs = sorted({0, n // 3, (2 * n) // 3, n - 1})
        axis_row = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Text(
                    buckets[ti].label,
                    size=10,
                    weight=ft.FontWeight.W_600,
                    color=theme.PRIMARY if ti == n - 1 else theme.TEXT_MUTED,
                )
                for ti in tick_idxs
            ],
        )
    else:
        axis_row = ft.Row(
            spacing=0,
            controls=[
                ft.Container(
                    expand=1,
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(
                        b.label[:3] if (idx % 2 == 0 or idx == n - 1) else "",
                        size=9,
                        weight=ft.FontWeight.W_600,
                        color=theme.TEXT_MUTED,
                    ),
                )
                for idx, b in enumerate(buckets)
            ],
        )

    return ft.Column(spacing=4, tight=True, controls=[bars_row, axis_row])


def mood_subtitle(range_days: int) -> str:
    if range_days <= 30:
        return t("dashboard.section.mood.subtitle.daily")
    if range_days <= 100:
        return t("dashboard.section.mood.subtitle.weekly")
    return t("dashboard.section.mood.subtitle.monthly")


def sleep_bar_color(v: float) -> str:
    if v < SHORT_SLEEP_THRESHOLD:
        return theme.DANGER
    return theme.PRIMARY_SOFT


def build_mood_distribution_widget(summary: PeriodSummary) -> ft.Control:
    rows: list[ft.Control] = []
    logged = summary.days_logged
    for lvl in LEVELS:
        cnt = summary.mood_counts.get(lvl.score, 0)
        pct = round(100 * cnt / logged) if logged else 0
        ratio = (cnt / logged) if logged else 0.0
        rows.append(
            ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=78,
                        content=ft.Text(f"{lvl.emoji} {label_for(lvl)}", size=11, color=theme.TEXT),
                    ),
                    ft.Container(
                        expand=True,
                        height=10,
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=5,
                        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                        content=ft.Row(
                            spacing=0,
                            controls=[
                                ft.Container(
                                    expand=max(1, pct) if pct > 0 else 0,
                                    bgcolor=lvl.color,
                                    visible=pct > 0,
                                ),
                                ft.Container(
                                    expand=max(0, 100 - pct),
                                    visible=pct < 100,
                                ),
                            ],
                        )
                        if ratio > 0
                        else ft.Container(),
                    ),
                    ft.Container(
                        width=54,
                        alignment=ft.Alignment.CENTER_RIGHT,
                        content=ft.Text(f"{cnt} ({pct}%)", size=11, color=theme.TEXT_MUTED),
                    ),
                ],
            )
        )
    return ft.Column(spacing=6, tight=True, controls=rows)


def build_year_heatmap(
    summary: PeriodSummary,
    on_open_history: Optional[Callable[[tuple[int, int], str], None]] = None,
) -> ft.Control:
    """Compact 12-month mood heatmap; tapping a month opens it in History."""
    months = trailing_months(12, ref=summary.end_date)
    rows: list[ft.Control] = []
    for y, m in months:
        last_dom = calendar.monthrange(y, m)[1]
        squares: list[ft.Control] = []
        for dom in range(1, last_dom + 1):
            d = date(y, m, dom)
            rec = summary.day_map.get(d)
            sc = rec.mood_score if rec else None
            sq_color = mood_color(sc) if sc is not None else theme.SURFACE_ALT
            squares.append(
                ft.Container(
                    width=7,
                    height=11,
                    border_radius=2,
                    bgcolor=sq_color,
                    tooltip=(f"{d.isoformat()}: {sc}/5" if sc is not None else d.isoformat()),
                )
            )

        month_row = ft.Container(
            border_radius=theme.RADIUS_SM,
            padding=ft.Padding.symmetric(horizontal=4, vertical=3),
            ink=on_open_history is not None,
            on_click=(
                (lambda _e, _ym=(y, m): on_open_history(_ym, "calendar"))
                if on_open_history
                else None
            ),
            content=ft.Row(
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=30,
                        content=ft.Text(
                            date(y, m, 1).strftime("%b"),
                            size=10,
                            weight=ft.FontWeight.W_600,
                            color=theme.TEXT_MUTED,
                        ),
                    ),
                    ft.Row(spacing=2, controls=squares, scroll=ft.ScrollMode.AUTO, expand=True),
                ],
            ),
        )
        rows.append(month_row)

    return ft.Column(spacing=2, tight=True, controls=rows)
