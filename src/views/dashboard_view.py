"""Dashboard view — multi-range (7D/30D/90D/1Y) overview & Doctor Review mode.

Supports two complementary lenses over the same local database:
* **Overview** — calm patient-facing mood/sleep trends, 1-year heatmap,
  mood distribution, medication adherence, and recent notes.
* **Doctor Review** — structured psychiatric consultation view with clinical
  KPIs, polarity & streak analysis, automated objective pattern flags,
  per-medication adherence breakdown, periodic summary table, filterable
  flagged/annotated entries, and one-tap printable HTML Doctor Report export.
"""
from __future__ import annotations

import calendar
from datetime import date
from pathlib import Path
from typing import Callable, Optional

import flet as ft

from utils import exporter, side_effects, theme
from utils.analytics import (
    ADHERENCE_ALERT_PCT,
    SHORT_SLEEP_THRESHOLD,
    BucketPoint,
    DayRecord,
    PeriodSummary,
    build_chart_buckets,
    load_period_summary,
    trailing_months,
)
from utils.i18n import t
from utils.mood import LEVELS, by_score, label_for


RANGES: list[tuple[int, str]] = [
    (7, "dashboard.range.7d"),
    (30, "dashboard.range.30d"),
    (90, "dashboard.range.90d"),
    (365, "dashboard.range.1y"),
]


def _mood_color(score: Optional[float]) -> str:
    if score is None:
        return theme.DIVIDER
    lvl = by_score(int(round(score)))
    return lvl.color if lvl else theme.PRIMARY_SOFT


def _get_or_create_file_picker(page: ft.Page) -> ft.FilePicker:
    for svc in page.services:
        if isinstance(svc, ft.FilePicker):
            return svc
    picker = ft.FilePicker()
    page.services.append(picker)
    return picker


def _toast(page: ft.Page, msg: str, error: bool = False) -> None:
    sb = ft.SnackBar(
        content=ft.Text(msg, color="#FFFFFF"),
        bgcolor=theme.DANGER if error else theme.SUCCESS,
    )
    page.show_dialog(sb)


def build(
    page: ft.Page,
    on_open_history: Optional[Callable[[Optional[tuple[int, int]], str], None]] = None,
    on_edit_date: Optional[Callable[[date], None]] = None,
    initial_mode: str = "overview",
    initial_range: int = 30,
) -> ft.Control:
    """Build the multi-range Dashboard + Doctor Review view."""
    state: dict = {
        "mode": initial_mode if initial_mode in ("overview", "doctor") else "overview",
        "range_days": initial_range if initial_range in (7, 30, 90, 365) else 30,
        "doctor_filter": "notes",
        "doctor_entry_limit": 15,
    }

    mode_row = ft.Row(spacing=theme.PAD_SM)
    range_row = ft.Row(spacing=6)
    content_col = ft.Column(spacing=theme.PAD_MD, expand=True)

    # =====================================================================
    # Export Doctor Report (HTML)
    # =====================================================================
    async def _export_doctor_report(_e: ft.ControlEvent) -> None:
        picker = _get_or_create_file_picker(page)
        days = state["range_days"]
        try:
            data = exporter.build_doctor_report_html(period_days=days)
            path = await picker.save_file(
                dialog_title=t("doctor.export.dialog_title"),
                file_name=exporter.default_report_filename(period_days=days),
                allowed_extensions=["html"],
                src_bytes=data,
            )
        except Exception as exc:  # noqa: BLE001
            _toast(page, t("doctor.export.failed", err=exc), error=True)
            return
        if not path:
            return
        try:
            Path(path).write_bytes(data)
        except Exception:  # noqa: BLE001
            pass
        _toast(page, t("doctor.export.success", path=path))

    # =====================================================================
    # Shared UI builders
    # =====================================================================
    def _stat_card(
        label: str,
        value: str,
        sub: Optional[str] = None,
        accent: Optional[str] = None,
    ) -> ft.Control:
        items: list[ft.Control] = [
            ft.Text(
                value, size=21, weight=ft.FontWeight.W_700,
                color=accent or theme.TEXT,
            ),
            ft.Text(
                label, size=12, weight=ft.FontWeight.W_600,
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

    def _section_card(
        title: str,
        subtitle: str,
        child: ft.Control,
        trailing: Optional[ft.Control] = None,
    ) -> ft.Control:
        header_left = ft.Column(
            spacing=2, tight=True, expand=True,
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

    def _adaptive_bar_chart(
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
        for idx, b in enumerate(buckets):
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

        # Clean, non-overlapping x-axis labels aligned below the baseline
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
                            ft.Text(b.label, size=10, weight=ft.FontWeight.W_600,
                                    color=theme.TEXT_MUTED),
                            ft.Text(b.sublabel, size=10, weight=ft.FontWeight.W_500,
                                    color=theme.TEXT_MUTED),
                        ],
                    ),
                )
                for b in buckets
            ]
            axis_row = ft.Row(spacing=0, controls=axis_controls)
        elif range_days <= 30 and n >= 5:
            # 5 evenly spaced date ticks from oldest to today (always shows right edge!)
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

        return ft.Column(
            spacing=4,
            tight=True,
            controls=[bars_row, axis_row],
        )

    def _mood_subtitle(range_days: int) -> str:
        if range_days <= 30:
            return t("dashboard.section.mood.subtitle.daily")
        if range_days <= 100:
            return t("dashboard.section.mood.subtitle.weekly")
        return t("dashboard.section.mood.subtitle.monthly")

    def _sleep_bar_color(v: float) -> str:
        if v < SHORT_SLEEP_THRESHOLD:
            return theme.DANGER
        return theme.PRIMARY_SOFT

    def _build_mood_distribution_widget(summary: PeriodSummary) -> ft.Control:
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
                            content=ft.Text(
                                f"{lvl.emoji} {label_for(lvl)}",
                                size=11, color=theme.TEXT,
                            ),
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
                            ) if ratio > 0 else ft.Container(),
                        ),
                        ft.Container(
                            width=54,
                            alignment=ft.Alignment.CENTER_RIGHT,
                            content=ft.Text(
                                f"{cnt} ({pct}%)",
                                size=11, color=theme.TEXT_MUTED,
                            ),
                        ),
                    ],
                )
            )
        return ft.Column(spacing=6, tight=True, controls=rows)

    def _build_med_adherence_rows(summary: PeriodSummary) -> ft.Control:
        if not summary.med_adherence:
            return ft.Text(
                t("dashboard.section.adherence.none"),
                size=12, color=theme.TEXT_MUTED, italic=True,
            )

        rows: list[ft.Control] = []
        scheduled = [m for m in summary.med_adherence if not m.is_prn]
        prns = [m for m in summary.med_adherence if m.is_prn]

        for m in scheduled:
            low_flag = m.is_active and m.expected_days >= 3 and m.adherence_pct < ADHERENCE_ALERT_PCT
            bar_color = theme.DANGER if low_flag else theme.SUCCESS
            status_tag = (
                f" [{t('settings.med.inactive')}]" if not m.is_active else ""
            )
            sub_txt = m.instructions if m.instructions else f"{m.dosage} • {m.schedule_time}"
            rows.append(
                ft.Container(
                    bgcolor=theme.SURFACE_ALT,
                    border_radius=theme.RADIUS_MD,
                    padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                    content=ft.Column(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Column(
                                        spacing=1, tight=True, expand=True,
                                        controls=[
                                            ft.Text(
                                                f"{m.name}{status_tag}",
                                                size=13, weight=ft.FontWeight.W_600,
                                                color=theme.TEXT,
                                            ),
                                            ft.Text(sub_txt, size=11, color=theme.TEXT_MUTED),
                                        ],
                                    ),
                                    ft.Column(
                                        spacing=1, tight=True,
                                        horizontal_alignment=ft.CrossAxisAlignment.END,
                                        controls=[
                                            ft.Text(
                                                f"{m.adherence_pct}%",
                                                size=14, weight=ft.FontWeight.W_600,
                                                color=bar_color,
                                            ),
                                            ft.Text(
                                                t("doctor.meds.doses",
                                                  taken=m.taken_days,
                                                  expected=m.expected_days),
                                                size=10, color=theme.TEXT_MUTED,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.ProgressBar(
                                value=min(1.0, m.adherence_pct / 100.0),
                                color=bar_color,
                                bgcolor=theme.DIVIDER,
                                height=6,
                                border_radius=3,
                            ),
                        ],
                    ),
                )
            )

        if prns:
            rows.append(
                ft.Container(
                    padding=ft.Padding.only(top=4),
                    content=ft.Text(
                        t("doctor.meds.prn_heading"),
                        size=11, weight=ft.FontWeight.W_600, color=theme.PRIMARY,
                    ),
                )
            )
            for m in prns:
                sub_txt = m.instructions if m.instructions else m.dosage
                rows.append(
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=1, tight=True, expand=True,
                                    controls=[
                                        ft.Row(
                                            spacing=6, wrap=True,
                                            controls=[
                                                ft.Text(m.name, size=12,
                                                        weight=ft.FontWeight.W_600,
                                                        color=theme.TEXT),
                                                ft.Container(
                                                    padding=ft.Padding.symmetric(horizontal=6, vertical=1),
                                                    border_radius=999,
                                                    bgcolor="#E4F0F4",
                                                    content=ft.Text(
                                                        t("med.badge.prn"),
                                                        size=9, weight=ft.FontWeight.W_600,
                                                        color=theme.PRIMARY,
                                                    ),
                                                ),
                                            ],
                                        ),
                                        ft.Text(sub_txt, size=11, color=theme.TEXT_MUTED),
                                    ],
                                ),
                                ft.Text(
                                    t("doctor.meds.prn_used",
                                      used=m.taken_days, total=m.expected_days),
                                    size=12, weight=ft.FontWeight.W_600,
                                    color=theme.PRIMARY,
                                ),
                            ],
                        ),
                    )
                )
        return ft.Column(spacing=6, tight=True, controls=rows)

    def _build_year_heatmap(summary: PeriodSummary) -> ft.Control:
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
                sq_color = _mood_color(sc) if sc is not None else theme.SURFACE_ALT
                squares.append(
                    ft.Container(
                        width=7, height=11, border_radius=2,
                        bgcolor=sq_color,
                        tooltip=(
                            f"{d.isoformat()}: {sc}/5"
                            if sc is not None else d.isoformat()
                        ),
                    )
                )

            month_row = ft.Container(
                border_radius=theme.RADIUS_SM,
                padding=ft.Padding.symmetric(horizontal=4, vertical=3),
                ink=on_open_history is not None,
                on_click=(
                    (lambda _e, _ym=(y, m): on_open_history(_ym, "calendar"))
                    if on_open_history else None
                ),
                content=ft.Row(
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=30,
                            content=ft.Text(
                                date(y, m, 1).strftime("%b"),
                                size=10, weight=ft.FontWeight.W_600,
                                color=theme.TEXT_MUTED,
                            ),
                        ),
                        ft.Row(spacing=2, controls=squares, scroll=ft.ScrollMode.AUTO, expand=True),
                    ],
                ),
            )
            rows.append(month_row)

        return ft.Column(spacing=2, tight=True, controls=rows)

    def _build_empty_state(summary: PeriodSummary) -> ft.Control:
        controls: list[ft.Control] = [
            ft.Icon(ft.Icons.INSIGHTS, size=40, color=theme.PRIMARY_SOFT),
            ft.Text(
                t("dashboard.empty.heading"),
                color=theme.TEXT, size=14, weight=ft.FontWeight.W_600,
            ),
            ft.Text(
                t("dashboard.empty.has_older") if summary.has_any_history_ever
                else t("dashboard.empty.subtitle"),
                text_align=ft.TextAlign.CENTER,
                color=theme.TEXT_MUTED, size=12,
            ),
        ]
        if summary.has_any_history_ever and state["range_days"] != 365:
            controls.append(
                ft.FilledButton(
                    content=ft.Text(t("dashboard.empty.switch_1y"),
                                    weight=ft.FontWeight.W_600),
                    on_click=lambda _e: _set_range(365),
                    style=ft.ButtonStyle(
                        bgcolor=theme.PRIMARY,
                        shape=ft.RoundedRectangleBorder(radius=theme.RADIUS_MD),
                    ),
                )
            )
        return ft.Container(
            bgcolor=theme.SURFACE,
            border_radius=theme.RADIUS_LG,
            padding=theme.PAD_LG,
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=theme.PAD_SM,
                controls=controls,
            ),
        )

    # =====================================================================
    # OVERVIEW MODE CONTENT
    # =====================================================================
    def _build_overview_controls(summary: PeriodSummary) -> list[ft.Control]:
        days = state["range_days"]
        if summary.days_logged == 0:
            return [_build_empty_state(summary)]

        buckets = build_chart_buckets(summary, days)
        avg_mood = f"{summary.avg_mood:.1f}" if summary.avg_mood is not None else "—"
        avg_sleep = f"{summary.avg_sleep:.1f}h" if summary.avg_sleep is not None else "—"
        logged_str = f"{summary.days_logged}/{summary.total_days}"
        adherence_str = (
            f"{summary.overall_adherence_pct}%"
            if summary.overall_adherence_pct is not None else "—"
        )

        controls: list[ft.Control] = [
            ft.Row(
                spacing=theme.PAD_SM,
                controls=[
                    _stat_card(t("dashboard.stat.avg_mood"), avg_mood),
                    _stat_card(t("dashboard.stat.avg_sleep"), avg_sleep),
                ],
            ),
            ft.Row(
                spacing=theme.PAD_SM,
                controls=[
                    _stat_card(t("dashboard.stat.days_logged"), logged_str,
                               sub=f"{summary.coverage_pct}%"),
                    _stat_card(t("dashboard.stat.adherence"), adherence_str),
                ],
            ),
            _section_card(
                t("dashboard.section.mood.title"),
                _mood_subtitle(days),
                _adaptive_bar_chart(buckets, lambda b: b.avg_mood, 5.0, _mood_color, days),
            ),
            _section_card(
                t("dashboard.section.sleep.title"),
                t("dashboard.section.sleep.subtitle"),
                _adaptive_bar_chart(buckets, lambda b: b.avg_sleep, 12.0, _sleep_bar_color, days),
            ),
            _section_card(
                t("dashboard.section.distribution.title"),
                t("dashboard.section.distribution.subtitle"),
                _build_mood_distribution_widget(summary),
            ),
        ]

        if days >= 365:
            controls.append(
                _section_card(
                    t("dashboard.section.heatmap.title"),
                    t("dashboard.section.heatmap.subtitle"),
                    _build_year_heatmap(summary),
                )
            )

        if summary.med_adherence:
            ad_sub = t(
                "dashboard.section.adherence.subtitle",
                taken=summary.total_doses_taken,
                expected=summary.total_doses_expected,
                pct=adherence_str,
            )
            controls.append(
                _section_card(
                    t("dashboard.section.adherence.title"),
                    ad_sub,
                    _build_med_adherence_rows(summary),
                )
            )

        notes_recs = [r for r in reversed(summary.records) if r.notes and r.notes.strip()]
        if notes_recs:
            shown = notes_recs[:4]
            note_items: list[ft.Control] = []
            for rec in shown:
                lvl = by_score(rec.mood_score) if rec.mood_score is not None else None
                badge = f" • {lvl.emoji} {label_for(lvl)}" if lvl else ""
                note_items.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(vertical=6),
                        border=ft.Border.only(bottom=ft.BorderSide(1, theme.SURFACE_ALT)),
                        content=ft.Column(
                            spacing=2, tight=True,
                            controls=[
                                ft.Text(
                                    f"{rec.log_date.strftime('%a, %d %b %Y')}{badge}",
                                    size=11, weight=ft.FontWeight.W_600,
                                    color=theme.PRIMARY,
                                ),
                                ft.Text(rec.notes or "", size=12, color=theme.TEXT,
                                        selectable=True),
                            ],
                        ),
                    )
                )
            view_all_btn = (
                ft.TextButton(
                    content=ft.Text(t("dashboard.section.notes.view_all"), size=11),
                    on_click=lambda _e: on_open_history(None, "timeline"),
                )
                if on_open_history else None
            )
            controls.append(
                _section_card(
                    t("dashboard.section.notes.title"),
                    t("dashboard.section.notes.subtitle",
                      shown=len(shown), total=len(notes_recs)),
                    ft.Column(spacing=0, controls=note_items),
                    trailing=view_all_btn,
                )
            )

        return controls

    # =====================================================================
    # DOCTOR REVIEW MODE CONTENT
    # =====================================================================
    def _build_doctor_controls(summary: PeriodSummary) -> list[ft.Control]:
        days = state["range_days"]

        # Clinical header banner with Export Report CTA
        banner = ft.Container(
            bgcolor="#E4F0F4",
            border=ft.Border.all(1, theme.PRIMARY_SOFT),
            border_radius=theme.RADIUS_LG,
            padding=theme.PAD_MD,
            content=ft.Column(
                spacing=8,
                tight=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=8, expand=True,
                                controls=[
                                    ft.Icon(ft.Icons.MEDICAL_INFORMATION_OUTLINED,
                                            color=theme.PRIMARY, size=22),
                                    ft.Text(
                                        t("doctor.banner.title"),
                                        size=15, weight=ft.FontWeight.W_600,
                                        color=theme.TEXT, expand=True,
                                    ),
                                ],
                            ),
                            ft.FilledButton(
                                content=ft.Text(t("doctor.export.button"),
                                                size=12, weight=ft.FontWeight.W_600),
                                icon=ft.Icons.DESCRIPTION_OUTLINED,
                                on_click=_export_doctor_report,
                                style=ft.ButtonStyle(
                                    bgcolor=theme.PRIMARY,
                                    padding=ft.Padding.symmetric(horizontal=12, vertical=8),
                                    shape=ft.RoundedRectangleBorder(radius=theme.RADIUS_MD),
                                ),
                            ),
                        ],
                    ),
                    ft.Text(
                        t("doctor.banner.subtitle",
                          start=summary.start_date.isoformat(),
                          end=summary.end_date.isoformat()),
                        size=11, color=theme.TEXT_MUTED,
                    ),
                    ft.Text(
                        t("doctor.kpi.coverage",
                          logged=summary.days_logged,
                          total=summary.total_days,
                          pct=summary.coverage_pct),
                        size=11, weight=ft.FontWeight.W_600, color=theme.PRIMARY,
                    ),
                ],
            ),
        )

        if summary.days_logged == 0:
            return [banner, _build_empty_state(summary)]

        avg_mood_str = f"{summary.avg_mood:.2f}" if summary.avg_mood is not None else "—"
        range_str = (
            f"{summary.min_mood}–{summary.max_mood}"
            if summary.min_mood is not None and summary.max_mood is not None
            else "—"
        )
        sd_str = f"{summary.mood_std:.2f}" if summary.mood_std is not None else "—"
        avg_sleep_str = f"{summary.avg_sleep:.1f}h" if summary.avg_sleep is not None else "—"
        adherence_str = (
            f"{summary.overall_adherence_pct}%"
            if summary.overall_adherence_pct is not None else "—"
        )

        kpi_grid = ft.Column(
            spacing=theme.PAD_SM,
            controls=[
                ft.Row(
                    spacing=theme.PAD_SM,
                    controls=[
                        _stat_card(
                            t("doctor.kpi.mood_range"),
                            avg_mood_str,
                            sub=f"{range_str} / 5",
                        ),
                        _stat_card(
                            t("doctor.kpi.volatility"),
                            str(summary.rapid_swings),
                            sub=t("doctor.kpi.volatility.sub",
                                  sd=sd_str, swings=summary.rapid_swings),
                            accent=theme.DANGER if summary.rapid_swings >= 3 else None,
                        ),
                    ],
                ),
                ft.Row(
                    spacing=theme.PAD_SM,
                    controls=[
                        _stat_card(
                            t("doctor.kpi.sleep_profile"),
                            avg_sleep_str,
                            sub=t("doctor.kpi.sleep_sub",
                                  short=summary.short_sleep_days,
                                  long=summary.long_sleep_days),
                            accent=theme.DANGER if summary.short_sleep_days >= 2 else None,
                        ),
                        _stat_card(
                            t("doctor.kpi.adherence"),
                            adherence_str,
                            sub=t("doctor.meds.doses",
                                  taken=summary.total_doses_taken,
                                  expected=summary.total_doses_expected)
                            if summary.total_doses_expected > 0 else "—",
                        ),
                    ],
                ),
            ],
        )

        # Clinical Pattern Observations card
        flag_controls: list[ft.Control] = []
        severity_style = {
            "warning":  ("#FDECEA", theme.DANGER,  ft.Icons.WARNING_AMBER_ROUNDED),
            "caution":  ("#FFF6E5", "#C48A28",     ft.Icons.INFO_OUTLINE),
            "positive": ("#E9F6F2", theme.SUCCESS, ft.Icons.CHECK_CIRCLE_OUTLINE),
            "info":     (theme.SURFACE_ALT, theme.PRIMARY, ft.Icons.NOTES_OUTLINED),
        }
        if summary.flags:
            for fl in summary.flags:
                bg, fg, icon = severity_style.get(fl.severity, severity_style["info"])
                flag_controls.append(
                    ft.Container(
                        bgcolor=bg,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Row(
                            spacing=8,
                            vertical_alignment=ft.CrossAxisAlignment.START,
                            controls=[
                                ft.Icon(icon, size=16, color=fg),
                                ft.Text(
                                    t(fl.key, **fl.params),
                                    size=12, color=theme.TEXT, expand=True,
                                ),
                            ],
                        ),
                    )
                )
        else:
            flag_controls.append(
                ft.Text(t("doctor.flags.empty"), size=12,
                        color=theme.TEXT_MUTED, italic=True)
            )
        flag_controls.append(
            ft.Text(t("doctor.disclaimer"), size=10,
                    color=theme.TEXT_MUTED, italic=True)
        )

        # Polarity & Streaks card
        logged = summary.days_logged or 1
        low_pct = round(100 * summary.low_days / logged)
        stable_pct = round(100 * summary.stable_days / logged)
        high_pct = round(100 * summary.high_days / logged)

        polarity_bar = ft.Container(
            height=14,
            border_radius=7,
            bgcolor=theme.SURFACE_ALT,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            content=ft.Row(
                spacing=0,
                controls=[
                    ft.Container(expand=max(1, low_pct), bgcolor="#6B7FA6",
                                 visible=summary.low_days > 0),
                    ft.Container(expand=max(1, stable_pct), bgcolor="#9FB9AA",
                                 visible=summary.stable_days > 0),
                    ft.Container(expand=max(1, high_pct), bgcolor="#D98B5F",
                                 visible=summary.high_days > 0),
                ],
            ),
        )

        def _polarity_chip(color: str, lbl: str, cnt: int, pct: int) -> ft.Control:
            return ft.Row(
                spacing=4, tight=True,
                controls=[
                    ft.Container(width=9, height=9, border_radius=5, bgcolor=color),
                    ft.Text(f"{lbl}: {cnt} ({pct}%)", size=11, color=theme.TEXT),
                ],
            )

        streak_lines: list[ft.Control] = []
        if summary.longest_low_streak.length >= 2:
            st = summary.longest_low_streak
            rng = f"{st.start_date.strftime('%m/%d')}–{st.end_date.strftime('%m/%d')}" if st.start_date and st.end_date else ""
            streak_lines.append(
                ft.Text(t("doctor.streak.low", n=st.length, range=rng),
                        size=11, color="#566B91", weight=ft.FontWeight.W_500)
            )
        if summary.longest_high_streak.length >= 2:
            st = summary.longest_high_streak
            rng = f"{st.start_date.strftime('%m/%d')}–{st.end_date.strftime('%m/%d')}" if st.start_date and st.end_date else ""
            streak_lines.append(
                ft.Text(t("doctor.streak.high", n=st.length, range=rng),
                        size=11, color="#C26F43", weight=ft.FontWeight.W_500)
            )
        if not streak_lines:
            streak_lines.append(
                ft.Text(t("doctor.streak.none"), size=11,
                        color=theme.TEXT_MUTED, italic=True)
            )

        polarity_body = ft.Column(
            spacing=8,
            tight=True,
            controls=[
                polarity_bar,
                ft.Row(
                    wrap=True, spacing=12,
                    controls=[
                        _polarity_chip("#6B7FA6", t("doctor.polarity.low"),
                                       summary.low_days, low_pct),
                        _polarity_chip("#9FB9AA", t("doctor.polarity.stable"),
                                       summary.stable_days, stable_pct),
                        _polarity_chip("#D98B5F", t("doctor.polarity.high"),
                                       summary.high_days, high_pct),
                    ],
                ),
                ft.Divider(height=1, color=theme.DIVIDER),
                *streak_lines,
            ],
        )

        # Charts
        buckets = build_chart_buckets(summary, days)

        # Periodic clinical table (monthly for 1Y, weekly for <=90D)
        table_buckets = (
            build_chart_buckets(summary, 365) if days >= 180
            else build_chart_buckets(summary, 90)
        )
        # Filter empty weeks for shorter ranges so table stays crisp
        if days < 180:
            table_buckets = [b for b in table_buckets if b.days_logged > 0]
        table_rows: list[ft.Control] = [
            ft.Container(
                bgcolor=theme.SURFACE_ALT,
                border_radius=theme.RADIUS_SM,
                padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                content=ft.Row(
                    controls=[
                        ft.Text(t("doctor.table.col.period"), size=10,
                                weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED,
                                expand=2),
                        ft.Text(t("doctor.table.col.logged"), size=10,
                                weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED,
                                width=38, text_align=ft.TextAlign.RIGHT),
                        ft.Text(t("doctor.table.col.mood"), size=10,
                                weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED,
                                expand=2, text_align=ft.TextAlign.RIGHT),
                        ft.Text(t("doctor.table.col.sleep"), size=10,
                                weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED,
                                width=42, text_align=ft.TextAlign.RIGHT),
                        ft.Text(t("doctor.table.col.meds"), size=10,
                                weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED,
                                width=40, text_align=ft.TextAlign.RIGHT),
                    ],
                ),
            )
        ]
        for b in reversed(table_buckets):
            m_txt = (
                f"{b.avg_mood:.1f} ({b.min_mood}–{b.max_mood})"
                if b.avg_mood is not None else "—"
            )
            sl_txt = f"{b.avg_sleep:.1f}h" if b.avg_sleep is not None else "—"
            ad_txt = f"{b.adherence_pct}%" if b.adherence_pct is not None else "—"
            table_rows.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                    border=ft.Border.only(bottom=ft.BorderSide(1, theme.SURFACE_ALT)),
                    content=ft.Row(
                        controls=[
                            ft.Text(b.sublabel, size=11, color=theme.TEXT, expand=2),
                            ft.Text(f"{b.days_logged}", size=11, color=theme.TEXT_MUTED,
                                    width=38, text_align=ft.TextAlign.RIGHT),
                            ft.Text(m_txt, size=11, weight=ft.FontWeight.W_500,
                                    color=theme.TEXT, expand=2,
                                    text_align=ft.TextAlign.RIGHT),
                            ft.Text(sl_txt, size=11, color=theme.TEXT_MUTED,
                                    width=42, text_align=ft.TextAlign.RIGHT),
                            ft.Text(ad_txt, size=11, color=theme.PRIMARY,
                                    width=40, text_align=ft.TextAlign.RIGHT),
                        ],
                    ),
                )
            )

        # Reported side effects card
        if summary.side_effect_summary:
            se_rows: list[ft.Control] = []
            for ses in summary.side_effect_summary:
                bg, fg = side_effects.severity_colors(ses.max_severity)
                meds_txt = ", ".join(ses.medications) if ses.medications else t("se.dialog.med_general")
                se_rows.append(
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Row(
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=1, tight=True, expand=True,
                                    controls=[
                                        ft.Text(
                                            side_effects.label_for_symptom(ses.symptom),
                                            size=12, weight=ft.FontWeight.W_600,
                                            color=theme.DANGER if ses.urgent else theme.TEXT,
                                        ),
                                        ft.Text(meds_txt, size=10, color=theme.TEXT_MUTED),
                                    ],
                                ),
                                ft.Container(
                                    padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                                    border_radius=999,
                                    bgcolor=bg,
                                    content=ft.Text(
                                        t("doctor.se.count_meta",
                                          n=ses.count,
                                          sev=side_effects.severity_label(ses.max_severity)),
                                        size=10, weight=ft.FontWeight.W_600, color=fg,
                                    ),
                                ),
                            ],
                        ),
                    )
                )
            se_card_body: ft.Control = ft.Column(spacing=6, tight=True, controls=se_rows)
            se_card_sub = t(
                "doctor.se.subtitle",
                total=len(summary.side_effects),
                days=summary.side_effect_days,
            )
        else:
            se_card_body = ft.Text(t("doctor.se.empty"), size=12,
                                   color=theme.TEXT_MUTED, italic=True)
            se_card_sub = t("doctor.se.subtitle", total=0, days=0)

        # Notable & Flagged Entries section with filter chips
        entries_section = _build_doctor_entries_card(summary)

        controls: list[ft.Control] = [
            banner,
            kpi_grid,
            _section_card(
                t("doctor.flags.title"),
                t("doctor.flags.subtitle"),
                ft.Column(spacing=6, tight=True, controls=flag_controls),
            ),
            _section_card(
                t("doctor.polarity.title"),
                t("doctor.polarity.subtitle"),
                polarity_body,
            ),
            _section_card(
                t("dashboard.section.mood.title"),
                _mood_subtitle(days),
                _adaptive_bar_chart(buckets, lambda b: b.avg_mood, 5.0, _mood_color, days),
            ),
            _section_card(
                t("dashboard.section.sleep.title"),
                t("dashboard.section.sleep.subtitle"),
                _adaptive_bar_chart(buckets, lambda b: b.avg_sleep, 12.0, _sleep_bar_color, days),
            ),
            _section_card(
                t("doctor.meds.title"),
                t("doctor.meds.subtitle"),
                _build_med_adherence_rows(summary),
            ),
            _section_card(
                t("doctor.se.title"),
                se_card_sub,
                se_card_body,
            ),
            _section_card(
                t("doctor.table.title"),
                t("doctor.table.subtitle.monthly") if days >= 180
                else t("doctor.table.subtitle.weekly"),
                ft.Column(spacing=0, tight=True, controls=table_rows),
            ),
            entries_section,
        ]
        return controls

    def _build_doctor_entries_card(summary: PeriodSummary) -> ft.Control:
        flt = state["doctor_filter"]
        chip_specs = [
            ("notes", "doctor.entries.filter.notes"),
            ("se",    "doctor.entries.filter.se"),
            ("low",   "doctor.entries.filter.low"),
            ("high",  "doctor.entries.filter.high"),
            ("sleep", "doctor.entries.filter.sleep"),
            ("all",   "doctor.entries.filter.all"),
        ]

        def _set_doc_filter(k: str) -> None:
            state["doctor_filter"] = k
            state["doctor_entry_limit"] = 15
            _refresh()

        chips = ft.Row(
            spacing=6,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                    border_radius=999,
                    bgcolor=theme.PRIMARY if flt == key else theme.SURFACE_ALT,
                    ink=True,
                    on_click=lambda _e, k=key: _set_doc_filter(k),
                    content=ft.Text(
                        t(lkey), size=11, weight=ft.FontWeight.W_500,
                        color="#FFFFFF" if flt == key else theme.TEXT,
                    ),
                )
                for key, lkey in chip_specs
            ],
        )

        # Pull from day_map when filtering side effects so even side-effect-only days appear
        source_recs = (
            [summary.day_map[d] for d in sorted(summary.day_map.keys(), reverse=True)]
            if flt == "se"
            else list(reversed(summary.records))
        )

        matched: list[DayRecord] = []
        for rec in source_recs:
            if flt == "notes" and not (rec.notes and rec.notes.strip()):
                continue
            if flt == "se" and not rec.side_effects:
                continue
            if flt == "low" and not (rec.mood_score is not None and rec.mood_score <= 2):
                continue
            if flt == "high" and not (rec.mood_score is not None and rec.mood_score >= 4):
                continue
            if flt == "sleep" and not (
                rec.sleep_hours is not None and rec.sleep_hours < SHORT_SLEEP_THRESHOLD
            ):
                continue
            matched.append(rec)

        shown = matched[: state["doctor_entry_limit"]]
        items: list[ft.Control] = [chips]

        if not shown:
            items.append(
                ft.Text(t("doctor.entries.empty"), size=12,
                        color=theme.TEXT_MUTED, italic=True)
            )
        else:
            for rec in shown:
                lvl = by_score(rec.mood_score) if rec.mood_score is not None else None
                sleep_txt = f"{rec.sleep_hours:.1f}h" if rec.sleep_hours is not None else "—"
                sleep_low = (
                    rec.sleep_hours is not None
                    and rec.sleep_hours < SHORT_SLEEP_THRESHOLD
                )
                med_txt = f" • 💊 {rec.meds_taken}/{rec.meds_total}" if rec.meds_total else ""
                row_items: list[ft.Control] = [
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(
                                rec.log_date.strftime("%Y-%m-%d (%a)"),
                                size=12, weight=ft.FontWeight.W_600, color=theme.TEXT,
                            ),
                            ft.TextButton(
                                content=ft.Text(t("doctor.entries.edit_btn"), size=11),
                                on_click=lambda _e, _d=rec.log_date: on_edit_date(_d),
                            ) if on_edit_date else ft.Container(),
                        ],
                    ),
                    ft.Row(
                        wrap=True, spacing=8,
                        controls=[
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                                border_radius=999,
                                bgcolor=lvl.color if lvl else theme.DIVIDER,
                                content=ft.Text(
                                    f"{lvl.emoji} {label_for(lvl)} ({rec.mood_score})"
                                    if lvl else "—",
                                    size=10, weight=ft.FontWeight.W_600, color="#FFFFFF",
                                ),
                            ),
                            ft.Text(
                                f"🛏 {sleep_txt}{med_txt}",
                                size=11,
                                color=theme.DANGER if sleep_low else theme.TEXT_MUTED,
                                weight=ft.FontWeight.W_600 if sleep_low else ft.FontWeight.W_400,
                            ),
                        ],
                    ),
                ]
                if rec.side_effects:
                    se_pills = []
                    for item in rec.side_effects:
                        bg, fg = side_effects.severity_colors(item.severity)
                        med_p = f"{item.medication_name}: " if item.medication_name else ""
                        se_pills.append(
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                                border_radius=999,
                                bgcolor=bg,
                                content=ft.Text(
                                    f"{med_p}{side_effects.label_for_symptom(item.symptom)} "
                                    f"({side_effects.severity_label(item.severity)})",
                                    size=10, weight=ft.FontWeight.W_600, color=fg,
                                ),
                            )
                        )
                    row_items.append(ft.Row(wrap=True, spacing=4, controls=se_pills))
                if rec.notes and rec.notes.strip():
                    row_items.append(
                        ft.Text(rec.notes, size=12, color=theme.TEXT, selectable=True)
                    )
                items.append(
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Column(spacing=4, tight=True, controls=row_items),
                    )
                )

            if len(matched) > len(shown):
                def _show_more(_e):
                    state["doctor_entry_limit"] += 20
                    _refresh()

                items.append(
                    ft.Container(
                        alignment=ft.Alignment.CENTER,
                        content=ft.OutlinedButton(
                            content=ft.Text(t("history.timeline.load_more")),
                            on_click=_show_more,
                        ),
                    )
                )

        return _section_card(
            t("doctor.entries.title"),
            t("doctor.entries.subtitle"),
            ft.Column(spacing=8, tight=True, controls=items),
        )

    # =====================================================================
    # Top controls & refresh wiring
    # =====================================================================
    def _set_mode(m: str) -> None:
        if state["mode"] == m:
            return
        state["mode"] = m
        _refresh()

    def _set_range(d: int) -> None:
        if state["range_days"] == d:
            return
        state["range_days"] = d
        state["doctor_entry_limit"] = 15
        _refresh()

    def _render_selectors() -> None:
        mode_row.controls.clear()
        for key, lkey, icon in (
            ("overview", "dashboard.mode.overview", ft.Icons.INSIGHTS),
            ("doctor",   "dashboard.mode.doctor",   ft.Icons.MEDICAL_SERVICES_OUTLINED),
        ):
            active = state["mode"] == key
            mode_row.controls.append(
                ft.Container(
                    expand=True,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE,
                    border=ft.Border.all(1, theme.PRIMARY if active else theme.DIVIDER),
                    border_radius=theme.RADIUS_MD,
                    padding=ft.Padding.symmetric(horizontal=10, vertical=10),
                    ink=True,
                    on_click=lambda _e, k=key: _set_mode(k),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Icon(icon, size=16,
                                    color="#FFFFFF" if active else theme.PRIMARY),
                            ft.Text(
                                t(lkey), size=13, weight=ft.FontWeight.W_600,
                                color="#FFFFFF" if active else theme.TEXT,
                            ),
                        ],
                    ),
                )
            )

        range_row.controls.clear()
        for rdays, lkey in RANGES:
            active = state["range_days"] == rdays
            range_row.controls.append(
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=7),
                    border_radius=999,
                    bgcolor=theme.TEXT if active else theme.SURFACE,
                    border=ft.Border.all(1, theme.TEXT if active else theme.DIVIDER),
                    ink=True,
                    on_click=lambda _e, d=rdays: _set_range(d),
                    content=ft.Text(
                        t(lkey), size=12, weight=ft.FontWeight.W_600,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )

    period_subtitle = ft.Text("", size=11, color=theme.TEXT_MUTED)

    def _refresh() -> None:
        _render_selectors()
        summary = load_period_summary(days=state["range_days"])
        period_subtitle.value = t(
            "dashboard.period_label",
            start=summary.start_date.strftime("%Y-%m-%d"),
            end=summary.end_date.strftime("%Y-%m-%d"),
        )
        content_col.controls.clear()
        if state["mode"] == "doctor":
            content_col.controls.extend(_build_doctor_controls(summary))
        else:
            content_col.controls.extend(_build_overview_controls(summary))
        content_col.controls.append(ft.Container(height=theme.PAD_LG))

        for ctl in (mode_row, range_row, period_subtitle, content_col):
            try:
                ctl.update()
            except RuntimeError:
                pass

    # Initial render
    _refresh()

    return ft.Container(
        padding=theme.PAD_LG,
        expand=True,
        content=ft.Column(
            spacing=theme.PAD_MD,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            controls=[
                ft.Column(
                    spacing=2, tight=True,
                    controls=[
                        ft.Text(t("dashboard.title"), size=26,
                                weight=ft.FontWeight.W_600, color=theme.TEXT),
                        period_subtitle,
                    ],
                ),
                mode_row,
                range_row,
                content_col,
            ],
        ),
    )
