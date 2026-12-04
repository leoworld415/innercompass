"""1-Year History view — calendar & searchable timeline for the past 12 months.

Lets the user browse every day across the past 365 days (12 calendar months),
inspect mood, sleep, medication status, and notes, filter by mood state or
search notes, and jump straight into the Daily Log to add or edit any date.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Callable, Optional

import flet as ft

from utils import side_effects, theme
from utils.analytics import (
    SHORT_SLEEP_THRESHOLD,
    BucketPoint,
    DayRecord,
    load_year_monthly_summaries,
    trailing_months,
)
from utils.i18n import t
from utils.mood import LEVELS, by_score, label_for


def _mood_color(score: Optional[float]) -> str:
    if score is None:
        return theme.DIVIDER
    lvl = by_score(int(round(score)))
    return lvl.color if lvl else theme.PRIMARY_SOFT


def build(
    page: ft.Page,
    on_edit_date: Optional[Callable[[date], None]] = None,
    initial_month: Optional[tuple[int, int]] = None,
    initial_mode: str = "calendar",
) -> ft.Control:
    """Build the 1-Year History view."""
    today = date.today()
    earliest_allowed = today - timedelta(days=365)
    months_12 = trailing_months(12, ref=today)
    summary, monthly_buckets = load_year_monthly_summaries(ref=today)
    bucket_by_ym: dict[tuple[int, int], BucketPoint] = {
        (y, m): b for (y, m), b in zip(months_12, monthly_buckets)
    }

    default_ym = initial_month if initial_month in bucket_by_ym else months_12[-1]
    # Pick a sensible initially selected date in default_ym: today if current month,
    # otherwise the latest logged day in that month, else the 1st.
    def _default_date_for_month(ym: tuple[int, int]) -> date:
        y, m = ym
        if (y, m) == (today.year, today.month):
            return today
        logged_in_m = [
            d for d in summary.day_map
            if d.year == y and d.month == m and summary.day_map[d].mood_score is not None
        ]
        if logged_in_m:
            return max(logged_in_m)
        return date(y, m, 1)

    state = {
        "mode": initial_mode if initial_mode in ("calendar", "timeline") else "calendar",
        "ym": default_ym,
        "selected_date": _default_date_for_month(default_ym),
        "filter": "all",
        "query": "",
        "limit": 30,
    }

    body_host = ft.Container(expand=True)
    mode_row = ft.Row(spacing=theme.PAD_SM)

    def _refresh_all() -> None:
        _render_mode_pills()
        if state["mode"] == "calendar":
            body_host.content = _build_calendar_mode()
        else:
            body_host.content = _build_timeline_mode()
        try:
            mode_row.update()
            body_host.update()
        except RuntimeError:
            pass

    def _set_mode(m: str) -> None:
        if state["mode"] == m:
            return
        state["mode"] = m
        _refresh_all()

    def _render_mode_pills() -> None:
        mode_row.controls.clear()
        for key, label_key, icon in (
            ("calendar", "history.mode.calendar", ft.Icons.CALENDAR_MONTH_OUTLINED),
            ("timeline", "history.mode.timeline", ft.Icons.VIEW_AGENDA_OUTLINED),
        ):
            active = state["mode"] == key
            mode_row.controls.append(
                ft.Container(
                    expand=True,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE,
                    border=ft.Border.all(1, theme.PRIMARY if active else theme.DIVIDER),
                    border_radius=theme.RADIUS_MD,
                    padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                    ink=True,
                    on_click=lambda _e, k=key: _set_mode(k),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Icon(icon, size=16,
                                    color="#FFFFFF" if active else theme.PRIMARY),
                            ft.Text(
                                t(label_key), size=13,
                                weight=ft.FontWeight.W_600,
                                color="#FFFFFF" if active else theme.TEXT,
                            ),
                        ],
                    ),
                )
            )

    # =====================================================================
    # CALENDAR MODE
    # =====================================================================
    def _select_month(ym: tuple[int, int]) -> None:
        state["ym"] = ym
        # Move selected date into the chosen month if it's outside it
        if (state["selected_date"].year, state["selected_date"].month) != ym:
            state["selected_date"] = _default_date_for_month(ym)
        _refresh_all()

    def _select_date(d: date) -> None:
        state["selected_date"] = d
        _refresh_all()

    def _build_12_month_strip() -> ft.Control:
        pills: list[ft.Control] = []
        for ym in months_12:
            y, m = ym
            b = bucket_by_ym[ym]
            selected = state["ym"] == ym
            dot_color = _mood_color(b.avg_mood) if b.days_logged > 0 else theme.DIVIDER
            pills.append(
                ft.Container(
                    width=56,
                    padding=ft.Padding.symmetric(horizontal=6, vertical=8),
                    border_radius=theme.RADIUS_MD,
                    bgcolor=theme.PRIMARY if selected else theme.SURFACE,
                    border=ft.Border.all(
                        1.5 if selected else 1,
                        theme.PRIMARY if selected else theme.DIVIDER,
                    ),
                    ink=True,
                    on_click=lambda _e, _ym=ym: _select_month(_ym),
                    content=ft.Column(
                        spacing=3,
                        tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                date(y, m, 1).strftime("%b"),
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color="#FFFFFF" if selected else theme.TEXT,
                            ),
                            ft.Container(
                                width=10, height=10, border_radius=5,
                                bgcolor=dot_color,
                                border=(ft.Border.all(1, "#FFFFFF") if selected else None),
                            ),
                            ft.Text(
                                str(b.days_logged),
                                size=10,
                                color="#E6F2F6" if selected else theme.TEXT_MUTED,
                            ),
                        ],
                    ),
                )
            )
        return ft.Row(
            spacing=6,
            scroll=ft.ScrollMode.AUTO,
            controls=pills,
        )

    def _build_calendar_card() -> ft.Control:
        y, m = state["ym"]
        idx = months_12.index(state["ym"])
        b = bucket_by_ym[state["ym"]]

        month_title = date(y, m, 1).strftime("%B %Y")
        if b.days_logged > 0:
            mood_str = f"{b.avg_mood:.1f}" if b.avg_mood is not None else "—"
            sleep_str = f"{b.avg_sleep:.1f}h" if b.avg_sleep is not None else "—"
            month_sub = t("history.month.summary",
                          logged=b.days_logged, mood=mood_str, sleep=sleep_str)
        else:
            month_sub = t("history.month.empty")

        prev_m_btn = ft.IconButton(
            icon=ft.Icons.CHEVRON_LEFT,
            icon_color=theme.PRIMARY,
            tooltip=t("history.month.prev"),
            disabled=(idx <= 0),
            on_click=lambda _e: _select_month(months_12[idx - 1]) if idx > 0 else None,
        )
        next_m_btn = ft.IconButton(
            icon=ft.Icons.CHEVRON_RIGHT,
            icon_color=theme.PRIMARY,
            tooltip=t("history.month.next"),
            disabled=(idx >= len(months_12) - 1),
            on_click=lambda _e: (
                _select_month(months_12[idx + 1]) if idx < len(months_12) - 1 else None
            ),
        )

        # Weekday header row (Monday = 0)
        wk_labels = t("history.weekdays").split(",")
        wk_row = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(lbl.strip(), size=11,
                                    weight=ft.FontWeight.W_600,
                                    color=theme.TEXT_MUTED),
                )
                for lbl in wk_labels
            ],
        )

        # Calendar matrix (weeks starting Monday)
        cal = calendar.Calendar(firstweekday=0)
        weeks = cal.monthdatescalendar(y, m)
        week_rows: list[ft.Control] = []

        for wk in weeks:
            cells: list[ft.Control] = []
            for d in wk:
                in_month = (d.month == m and d.year == y)
                in_window = (earliest_allowed <= d <= today)
                rec = summary.day_map.get(d) if in_month else None
                has_mood = rec is not None and rec.mood_score is not None
                has_note = bool(rec and rec.notes and rec.notes.strip())
                is_short_sleep = bool(
                    rec and rec.sleep_hours is not None
                    and rec.sleep_hours < SHORT_SLEEP_THRESHOLD
                )
                is_selected = (d == state["selected_date"] and in_month)

                if not in_month:
                    cells.append(ft.Container(expand=True, height=40))
                    continue

                if has_mood:
                    bg = _mood_color(rec.mood_score)
                    fg = "#FFFFFF"
                elif in_window:
                    bg = theme.SURFACE_ALT
                    fg = theme.TEXT
                else:
                    bg = theme.BG
                    fg = theme.DIVIDER

                border = (
                    ft.Border.all(2.5, theme.TEXT)
                    if is_selected
                    else (
                        ft.Border.all(1.5, theme.PRIMARY)
                        if d == today
                        else None
                    )
                )

                dots: list[ft.Control] = []
                if has_note:
                    dots.append(ft.Container(
                        width=4, height=4, border_radius=2,
                        bgcolor="#FFFFFF" if has_mood else theme.PRIMARY,
                    ))
                if is_short_sleep:
                    dots.append(ft.Container(
                        width=4, height=4, border_radius=2,
                        bgcolor="#FFE082" if has_mood else theme.DANGER,
                    ))

                cell_content = ft.Column(
                    spacing=1,
                    tight=True,
                    alignment=ft.MainAxisAlignment.CENTER,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            str(d.day),
                            size=12,
                            weight=(ft.FontWeight.W_600 if (has_mood or d == today)
                                    else ft.FontWeight.W_400),
                            color=fg,
                        ),
                        ft.Row(
                            spacing=2,
                            tight=True,
                            alignment=ft.MainAxisAlignment.CENTER,
                            controls=dots,
                        ) if dots else ft.Container(height=4),
                    ],
                )

                cells.append(
                    ft.Container(
                        expand=True,
                        height=40,
                        margin=2,
                        border_radius=theme.RADIUS_SM,
                        bgcolor=bg,
                        border=border,
                        alignment=ft.Alignment.CENTER,
                        ink=in_window,
                        on_click=(lambda _e, _d=d: _select_date(_d)) if in_window else None,
                        content=cell_content,
                    )
                )
            week_rows.append(ft.Row(spacing=0, controls=cells))

        # Legend row
        legend_items: list[ft.Control] = []
        for lvl in LEVELS:
            legend_items.append(
                ft.Row(
                    spacing=3,
                    tight=True,
                    controls=[
                        ft.Container(width=9, height=9, border_radius=3, bgcolor=lvl.color),
                        ft.Text(str(lvl.score), size=10, color=theme.TEXT_MUTED),
                    ],
                )
            )
        legend_items.append(
            ft.Text("• " + t("history.legend.note_dot"), size=10, color=theme.TEXT_MUTED)
        )

        return ft.Container(
            bgcolor=theme.SURFACE,
            border_radius=theme.RADIUS_LG,
            padding=theme.PAD_MD,
            content=ft.Column(
                spacing=theme.PAD_SM,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            prev_m_btn,
                            ft.Column(
                                spacing=2,
                                tight=True,
                                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(month_title, size=15,
                                            weight=ft.FontWeight.W_600,
                                            color=theme.TEXT),
                                    ft.Text(month_sub, size=11,
                                            color=theme.TEXT_MUTED),
                                ],
                            ),
                            next_m_btn,
                        ],
                    ),
                    wk_row,
                    *week_rows,
                    ft.Container(height=2),
                    ft.Row(
                        wrap=True,
                        spacing=10,
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=legend_items,
                    ),
                ],
            ),
        )

    def _build_day_detail_card() -> ft.Control:
        d = state["selected_date"]
        rec = summary.day_map.get(d)
        date_str = d.strftime("%A, %d %B %Y")

        body_controls: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(date_str, size=14, weight=ft.FontWeight.W_600,
                            color=theme.TEXT, expand=True),
                ],
            )
        ]

        if rec is None or rec.mood_score is None:
            body_controls.append(
                ft.Text(t("history.detail.no_entry"), size=12,
                        color=theme.TEXT_MUTED, italic=True)
            )
            action_label = t("history.detail.log_btn")
        else:
            lvl = by_score(rec.mood_score)
            mood_chip = ft.Container(
                padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                border_radius=999,
                bgcolor=lvl.color if lvl else theme.PRIMARY,
                content=ft.Text(
                    f"{lvl.emoji} {label_for(lvl)} ({rec.mood_score}/5)"
                    if lvl else str(rec.mood_score),
                    size=12, weight=ft.FontWeight.W_600, color="#FFFFFF",
                ),
            )
            sleep_txt = (
                f"{rec.sleep_hours:.1f}h" if rec.sleep_hours is not None else "—"
            )
            sleep_is_low = (
                rec.sleep_hours is not None
                and rec.sleep_hours < SHORT_SLEEP_THRESHOLD
            )
            sleep_chip = ft.Container(
                padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                border_radius=999,
                bgcolor="#FDECEA" if sleep_is_low else theme.SURFACE_ALT,
                content=ft.Text(
                    t("history.detail.sleep", val=sleep_txt),
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=theme.DANGER if sleep_is_low else theme.TEXT,
                ),
            )
            body_controls.append(ft.Row(wrap=True, spacing=8, controls=[mood_chip, sleep_chip]))

            if rec.has_intraday:
                slot_chips: list[ft.Control] = []
                for sicon, slbl, sval in (
                    ("🌅", t("log.mood.slot.morning"), rec.mood_morning),
                    ("☀️", t("log.mood.slot.afternoon"), rec.mood_afternoon),
                    ("🌙", t("log.mood.slot.evening"), rec.mood_evening),
                ):
                    if sval is not None:
                        slvl = by_score(sval)
                        slot_chips.append(
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                                border_radius=999,
                                bgcolor=theme.SURFACE_ALT,
                                border=ft.Border.all(
                                    1, slvl.color if slvl else theme.DIVIDER
                                ),
                                content=ft.Text(
                                    f"{sicon} {slbl}: {slvl.emoji if slvl else ''} {sval}/5",
                                    size=11,
                                    weight=ft.FontWeight.W_600,
                                    color=theme.TEXT,
                                ),
                            )
                        )
                body_controls.append(ft.Row(wrap=True, spacing=6, controls=slot_chips))

            if rec.meds:
                med_lines = [
                    ft.Text(
                        t("history.detail.meds",
                          taken=rec.meds_taken, total=rec.meds_total),
                        size=12, weight=ft.FontWeight.W_600, color=theme.PRIMARY,
                    )
                ]
                for ms in rec.meds:
                    med_lines.append(
                        ft.Row(
                            spacing=6,
                            controls=[
                                ft.Icon(
                                    ft.Icons.CHECK_CIRCLE if ms.taken
                                    else ft.Icons.RADIO_BUTTON_UNCHECKED,
                                    size=14,
                                    color=theme.SUCCESS if ms.taken else theme.TEXT_MUTED,
                                ),
                                ft.Text(
                                    f"{ms.name} ({ms.dosage}"
                                    + (f", {t('med.badge.prn')}" if ms.is_prn else f", {ms.schedule_time}")
                                    + ")"
                                    + (f" [{t('settings.med.inactive')}]" if not ms.is_active else ""),
                                    size=12,
                                    color=theme.TEXT if ms.taken else theme.TEXT_MUTED,
                                ),
                            ],
                        )
                    )
                body_controls.append(
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=theme.PAD_SM,
                        content=ft.Column(spacing=4, tight=True, controls=med_lines),
                    )
                )

            if rec.notes and rec.notes.strip():
                body_controls.append(
                    ft.Column(
                        spacing=2,
                        tight=True,
                        controls=[
                            ft.Text(t("history.detail.notes_label"), size=11,
                                    weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                            ft.Text(rec.notes, size=13, color=theme.TEXT, selectable=True),
                        ],
                    )
                )
            action_label = t("history.detail.edit_btn")

        if rec is not None and rec.side_effects:
            se_chips = []
            for item in rec.side_effects:
                bg, fg = side_effects.severity_colors(item.severity)
                med_p = f"{item.medication_name}: " if item.medication_name else ""
                txt = (
                    f"{med_p}{side_effects.label_for_symptom(item.symptom)} "
                    f"({side_effects.severity_label(item.severity)})"
                )
                if item.notes:
                    txt += f" — {item.notes}"
                se_chips.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=8, vertical=4),
                        border_radius=theme.RADIUS_SM,
                        bgcolor=bg,
                        content=ft.Text(txt, size=11, weight=ft.FontWeight.W_500, color=fg),
                    )
                )
            body_controls.append(
                ft.Column(
                    spacing=4, tight=True,
                    controls=[
                        ft.Text(t("history.detail.se_label"), size=11,
                                weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                        ft.Column(spacing=4, tight=True, controls=se_chips),
                    ],
                )
            )

        if on_edit_date is not None and earliest_allowed <= d <= today:
            body_controls.append(
                ft.Container(
                    padding=ft.Padding.only(top=4),
                    content=ft.FilledButton(
                        content=ft.Text(action_label, weight=ft.FontWeight.W_600),
                        icon=ft.Icons.EDIT_NOTE,
                        on_click=lambda _e, _d=d: on_edit_date(_d),
                        style=ft.ButtonStyle(
                            bgcolor=theme.PRIMARY,
                            shape=ft.RoundedRectangleBorder(radius=theme.RADIUS_MD),
                        ),
                    ),
                )
            )

        return ft.Container(
            bgcolor=theme.SURFACE,
            border_radius=theme.RADIUS_LG,
            padding=theme.PAD_MD,
            content=ft.Column(spacing=theme.PAD_SM, controls=body_controls),
        )

    def _build_calendar_mode() -> ft.Control:
        return ft.Column(
            spacing=theme.PAD_MD,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            controls=[
                _build_12_month_strip(),
                _build_calendar_card(),
                _build_day_detail_card(),
                ft.Container(height=theme.PAD_LG),
            ],
        )

    # =====================================================================
    # TIMELINE MODE
    # =====================================================================
    timeline_list = ft.Column(spacing=theme.PAD_SM, scroll=ft.ScrollMode.AUTO, expand=True)
    timeline_count_lbl = ft.Text("", size=11, color=theme.TEXT_MUTED)
    filter_row = ft.Row(spacing=6, scroll=ft.ScrollMode.AUTO)

    def _filtered_records() -> list[DayRecord]:
        q = state["query"].strip().lower()
        flt = state["filter"]
        source = (
            [summary.day_map[d] for d in sorted(summary.day_map.keys(), reverse=True)]
            if flt == "se"
            else list(reversed(summary.records))
        )
        out: list[DayRecord] = []
        for rec in source:
            sc = rec.mood_score
            if flt == "low" and not (sc is not None and sc <= 2):
                continue
            if flt == "neutral" and sc != 3:
                continue
            if flt == "high" and not (sc is not None and sc >= 4):
                continue
            if flt == "notes" and not (rec.notes and rec.notes.strip()):
                continue
            if flt == "se" and not rec.side_effects:
                continue
            if q:
                se_text = " ".join(
                    f"{side_effects.label_for_symptom(i.symptom)} {i.medication_name or ''} {i.notes or ''}"
                    for i in rec.side_effects
                ).lower()
                hay = f"{rec.log_date.isoformat()} {(rec.notes or '').lower()} {se_text}"
                if q not in hay:
                    continue
            out.append(rec)
        return out

    def _timeline_card(rec: DayRecord) -> ft.Control:
        lvl = by_score(rec.mood_score) if rec.mood_score is not None else None
        sleep_txt = f"{rec.sleep_hours:.1f}h" if rec.sleep_hours is not None else "—"
        sleep_low = (
            rec.sleep_hours is not None
            and rec.sleep_hours < SHORT_SLEEP_THRESHOLD
        )

        meta_chips: list[ft.Control] = [
            ft.Container(
                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                border_radius=999,
                bgcolor=lvl.color if lvl else theme.DIVIDER,
                content=ft.Text(
                    f"{lvl.emoji} {label_for(lvl)} ({rec.mood_score})"
                    if lvl else "—",
                    size=11, weight=ft.FontWeight.W_600, color="#FFFFFF",
                ),
            ),
            ft.Container(
                padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                border_radius=999,
                bgcolor="#FDECEA" if sleep_low else theme.SURFACE_ALT,
                content=ft.Text(
                    f"🛏 {sleep_txt}",
                    size=11,
                    color=theme.DANGER if sleep_low else theme.TEXT,
                ),
            ),
        ]
        if rec.meds_total > 0:
            all_taken = rec.meds_taken == rec.meds_total
            meta_chips.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                    border_radius=999,
                    bgcolor=theme.SURFACE_ALT,
                    content=ft.Text(
                        f"💊 {rec.meds_taken}/{rec.meds_total}",
                        size=11,
                        color=theme.SUCCESS if all_taken else theme.DANGER,
                        weight=ft.FontWeight.W_600,
                    ),
                )
            )

        card_controls: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        rec.log_date.strftime("%a, %d %b %Y"),
                        size=13, weight=ft.FontWeight.W_600, color=theme.TEXT,
                    ),
                    ft.Icon(ft.Icons.CHEVRON_RIGHT, size=18, color=theme.TEXT_MUTED)
                    if on_edit_date else ft.Container(),
                ],
            ),
            ft.Row(wrap=True, spacing=6, controls=meta_chips),
        ]
        if rec.has_intraday:
            parts = []
            for sicon, slbl, sval in (
                ("🌅", t("log.mood.slot.morning"), rec.mood_morning),
                ("☀️", t("log.mood.slot.afternoon"), rec.mood_afternoon),
                ("🌙", t("log.mood.slot.evening"), rec.mood_evening),
            ):
                if sval is not None:
                    parts.append(f"{sicon} {slbl} {sval}")
            if parts:
                span = rec.intraday_span
                txt = "  →  ".join(parts)
                if span >= 2:
                    txt += f"  ({t('log.mood.intraday_swing', delta=span)})"
                card_controls.append(
                    ft.Text(
                        txt,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=theme.DANGER if span >= 2 else theme.PRIMARY,
                    )
                )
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
            card_controls.append(ft.Row(wrap=True, spacing=4, controls=se_pills))
        if rec.notes and rec.notes.strip():
            card_controls.append(
                ft.Text(rec.notes, size=12, color=theme.TEXT, selectable=True)
            )

        return ft.Container(
            bgcolor=theme.SURFACE,
            border_radius=theme.RADIUS_MD,
            padding=theme.PAD_MD,
            ink=on_edit_date is not None,
            on_click=(
                (lambda _e, _d=rec.log_date: on_edit_date(_d))
                if on_edit_date else None
            ),
            content=ft.Column(spacing=6, tight=True, controls=card_controls),
        )

    def _populate_timeline() -> None:
        # Render filter chips
        filter_row.controls.clear()
        for fkey, lkey in (
            ("all", "history.filter.all"),
            ("se", "history.filter.se"),
            ("low", "history.filter.low"),
            ("neutral", "history.filter.neutral"),
            ("high", "history.filter.high"),
            ("notes", "history.filter.notes"),
        ):
            active = state["filter"] == fkey
            filter_row.controls.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    border_radius=999,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE,
                    border=ft.Border.all(1, theme.PRIMARY if active else theme.DIVIDER),
                    ink=True,
                    on_click=lambda _e, k=fkey: _set_filter(k),
                    content=ft.Text(
                        t(lkey), size=11, weight=ft.FontWeight.W_500,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )

        matches = _filtered_records()
        shown = matches[: state["limit"]]
        timeline_count_lbl.value = t(
            "history.timeline.count", shown=len(shown), total=len(matches)
        )

        timeline_list.controls.clear()
        if not shown:
            timeline_list.controls.append(
                ft.Container(
                    bgcolor=theme.SURFACE,
                    border_radius=theme.RADIUS_MD,
                    padding=theme.PAD_LG,
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(
                        t("history.timeline.empty"),
                        size=12, color=theme.TEXT_MUTED, italic=True,
                        text_align=ft.TextAlign.CENTER,
                    ),
                )
            )
        else:
            for rec in shown:
                timeline_list.controls.append(_timeline_card(rec))
            if len(matches) > len(shown):
                def _load_more(_e):
                    state["limit"] += 30
                    _populate_timeline()
                    try:
                        timeline_list.update()
                        timeline_count_lbl.update()
                    except RuntimeError:
                        pass

                timeline_list.controls.append(
                    ft.Container(
                        alignment=ft.Alignment.CENTER,
                        padding=ft.Padding.symmetric(vertical=8),
                        content=ft.OutlinedButton(
                            content=ft.Text(t("history.timeline.load_more")),
                            on_click=_load_more,
                        ),
                    )
                )
            timeline_list.controls.append(ft.Container(height=theme.PAD_LG))

    def _set_filter(k: str) -> None:
        state["filter"] = k
        state["limit"] = 30
        _populate_timeline()
        try:
            filter_row.update()
            timeline_count_lbl.update()
            timeline_list.update()
        except RuntimeError:
            pass

    def _on_search_change(e: ft.ControlEvent) -> None:
        state["query"] = e.control.value or ""
        state["limit"] = 30
        _populate_timeline()
        try:
            timeline_count_lbl.update()
            timeline_list.update()
        except RuntimeError:
            pass

    def _build_timeline_mode() -> ft.Control:
        search_field = ft.TextField(
            value=state["query"],
            hint_text=t("history.search.hint"),
            prefix_icon=ft.Icons.SEARCH,
            border_radius=theme.RADIUS_MD,
            filled=True,
            fill_color=theme.SURFACE,
            on_change=_on_search_change,
        )
        _populate_timeline()
        return ft.Column(
            spacing=theme.PAD_SM,
            expand=True,
            controls=[
                search_field,
                filter_row,
                timeline_count_lbl,
                ft.Container(expand=True, content=timeline_list),
            ],
        )

    # Initial mount
    _render_mode_pills()
    body_host.content = (
        _build_calendar_mode() if state["mode"] == "calendar"
        else _build_timeline_mode()
    )

    subtitle_txt = ft.Text(
        t("history.subtitle", logged=summary.days_logged),
        size=12, color=theme.TEXT_MUTED,
    )

    def _reload_history_data() -> None:
        nonlocal summary, monthly_buckets, bucket_by_ym
        summary, monthly_buckets = load_year_monthly_summaries(ref=today)
        bucket_by_ym = {
            (y, m): b for (y, m), b in zip(months_12, monthly_buckets)
        }
        subtitle_txt.value = t("history.subtitle", logged=summary.days_logged)
        try:
            subtitle_txt.update()
        except RuntimeError:
            pass
        _refresh_all()

    def _open_backfill_from_history(_e: ft.ControlEvent) -> None:
        from views import log_view as lv
        lv.open_backfill_dialog(
            page=page,
            on_pick_full_date=(on_edit_date or (lambda _d: None)),
            on_quick_saved=_reload_history_data,
        )

    backfill_pill = ft.Container(
        bgcolor=theme.SURFACE,
        border=ft.Border.all(1, theme.PRIMARY_SOFT),
        border_radius=999,
        padding=ft.Padding.symmetric(horizontal=12, vertical=7),
        ink=True,
        on_click=_open_backfill_from_history,
        content=ft.Row(
            spacing=5, tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.HISTORY_EDU, size=15, color=theme.PRIMARY),
                ft.Text(t("backfill.btn"), size=12, weight=ft.FontWeight.W_600,
                        color=theme.PRIMARY),
            ],
        ),
    )

    return ft.Container(
        padding=theme.PAD_LG,
        expand=True,
        content=ft.Column(
            spacing=theme.PAD_MD,
            expand=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Column(
                            spacing=2,
                            tight=True,
                            expand=True,
                            controls=[
                                ft.Text(t("history.title"), size=26,
                                        weight=ft.FontWeight.W_600, color=theme.TEXT),
                                subtitle_txt,
                            ],
                        ),
                        backfill_pill,
                    ],
                ),
                mode_row,
                body_host,
            ],
        ),
    )
