"""Daily Log secondary dialogs — Backfill Missed Days & Side-Effect Logger."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Optional

import flet as ft

from components.ui_helpers import safe_update as _safe_update
from database import get_session
from models import Medication, MedicationLog, MoodLog
from utils import analytics, side_effects, theme
from utils.i18n import t
from utils.mood import LEVELS, label_for

HISTORY_DAYS = 365


def open_backfill_dialog(
    page: ft.Page,
    on_pick_full_date: Callable[[date], None],
    on_quick_saved: Optional[Callable[[], None]] = None,
) -> None:
    """Open the Backfill Missed Days dialog (7D/14D/30D quick fill or pick any date in 1Y)."""
    bf_state: dict = {
        "days": 14,
        "auto_meds": False,
    }

    range_row = ft.Row(spacing=6)
    list_col = ft.Column(spacing=6, scroll=ft.ScrollMode.AUTO, expand=True)
    feedback = ft.Text("", size=11, color=theme.SUCCESS)

    def _close(_e=None) -> None:
        dlg.open = False
        page.update()

    def _open_any_date_picker(_e: ft.ControlEvent) -> None:
        today_d = date.today()
        earliest_dt = datetime.combine(
            today_d - timedelta(days=HISTORY_DAYS), datetime.min.time()
        )
        yesterday_dt = datetime.combine(
            today_d - timedelta(days=1), datetime.min.time()
        )

        def _picked(ev: ft.ControlEvent) -> None:
            v = ev.control.value
            if v is None:
                return
            d = v.date() if isinstance(v, datetime) else v
            _close()
            on_pick_full_date(d)

        dp = ft.DatePicker(
            first_date=earliest_dt,
            last_date=datetime.combine(today_d, datetime.min.time()),
            current_date=yesterday_dt,
            value=yesterday_dt,
            help_text=t("backfill.pick_any"),
            cancel_text=t("log.date.cancel"),
            confirm_text=t("log.date.confirm"),
            on_change=_picked,
        )
        page.show_dialog(dp)

    def _quick_save(d: date, score: int) -> None:
        analytics.quick_backfill_day(
            target_date=d,
            mood_score=score,
            mark_active_meds_taken=bool(bf_state["auto_meds"]),
        )
        feedback.value = t("backfill.saved_quick", date=d.isoformat())
        _render_list()
        _safe_update(feedback)
        if on_quick_saved is not None:
            on_quick_saved()

    def _render_ranges() -> None:
        range_row.controls.clear()
        for rdays, lkey in (
            (7,  "backfill.range.7d"),
            (14, "backfill.range.14d"),
            (30, "backfill.range.30d"),
        ):
            active = bf_state["days"] == rdays

            def _pick(_e, _d=rdays) -> None:
                bf_state["days"] = _d
                _render_ranges()
                _render_list()

            range_row.controls.append(
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding.symmetric(horizontal=6, vertical=6),
                    border_radius=999,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE_ALT,
                    ink=True,
                    on_click=_pick,
                    content=ft.Text(
                        t(lkey), size=11, weight=ft.FontWeight.W_600,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )
        _safe_update(range_row)

    def _render_list() -> None:
        list_col.controls.clear()
        missed = analytics.get_missed_dates(days=bf_state["days"])
        if not missed:
            list_col.controls.append(
                ft.Container(
                    bgcolor=theme.SURFACE_ALT,
                    border_radius=theme.RADIUS_MD,
                    padding=theme.PAD_MD,
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(
                        t("backfill.all_caught_up"),
                        size=12, color=theme.SUCCESS, weight=ft.FontWeight.W_600,
                        text_align=ft.TextAlign.CENTER,
                    ),
                )
            )
        else:
            for d in missed:
                mood_btns = [
                    ft.Container(
                        width=32, height=32,
                        border_radius=theme.RADIUS_SM,
                        bgcolor=theme.SURFACE,
                        border=ft.Border.all(1, theme.DIVIDER),
                        alignment=ft.Alignment.CENTER,
                        ink=True,
                        tooltip=f"{label_for(lvl)} ({lvl.score})",
                        on_click=lambda _e, _d=d, _sc=lvl.score: _quick_save(_d, _sc),
                        content=ft.Text(lvl.emoji, size=16),
                    )
                    for lvl in LEVELS
                ]
                list_col.controls.append(
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Column(
                            spacing=6, tight=True,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text(
                                            d.strftime("%Y-%m-%d (%a)"),
                                            size=12, weight=ft.FontWeight.W_600,
                                            color=theme.TEXT,
                                        ),
                                        ft.TextButton(
                                            content=ft.Text(t("backfill.full_btn"),
                                                            size=11,
                                                            weight=ft.FontWeight.W_600),
                                            icon=ft.Icons.EDIT_NOTE,
                                            on_click=lambda _e, _d=d: (
                                                _close(),
                                                on_pick_full_date(_d),
                                            ),
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=mood_btns,
                                ),
                            ],
                        ),
                    )
                )
        _safe_update(list_col)

    auto_meds_checkbox = ft.Checkbox(
        value=False,
        fill_color=theme.PRIMARY,
        on_change=lambda e: bf_state.__setitem__("auto_meds", bool(e.control.value)),
    )
    auto_meds_cb = ft.Row(
        spacing=4,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            auto_meds_checkbox,
            ft.Text(t("backfill.auto_meds"), size=12, color=theme.TEXT, expand=True),
        ],
    )

    _render_ranges()
    _render_list()

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("backfill.title")),
        content=ft.Container(
            width=400,
            height=470,
            content=ft.Column(
                spacing=theme.PAD_SM,
                controls=[
                    ft.Text(t("backfill.subtitle"), size=11, color=theme.TEXT_MUTED),
                    range_row,
                    auto_meds_cb,
                    feedback,
                    ft.Container(expand=True, content=list_col),
                    ft.OutlinedButton(
                        content=ft.Text(t("backfill.pick_any"), size=12,
                                        weight=ft.FontWeight.W_600),
                        icon=ft.Icons.CALENDAR_TODAY,
                        on_click=_open_any_date_picker,
                    ),
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("settings.dialog.medications.close"), on_click=_close),
        ],
    )
    page.show_dialog(dlg)


def open_side_effect_dialog(
    page: ft.Page,
    log_date: date,
    meds_cache: list,
    preselected_med_id: Optional[int],
    on_saved: Callable[[int], None],
) -> None:
    """Quick 2-tap dialog to record one or more medication side effects."""
    dlg_state: dict = {
        "med_id": preselected_med_id,
        "selected": set(),    # preset keys
        "severity": 1,        # 1=mild, 2=moderate, 3=severe
    }

    med_row = ft.Row(spacing=6, wrap=True)
    chips_row = ft.Row(spacing=6, wrap=True)
    sev_row = ft.Row(spacing=6)
    warn_box = ft.Container(visible=False)
    custom_field = ft.TextField(
        label=t("se.dialog.custom_label"),
        hint_text=t("se.dialog.custom_hint"),
        border_radius=theme.RADIUS_MD,
    )
    notes_field = ft.TextField(
        label=t("se.dialog.notes_label"),
        hint_text=t("se.dialog.notes_hint"),
        multiline=True, min_lines=2, max_lines=4,
        border_radius=theme.RADIUS_MD,
    )
    err = ft.Text("", color=theme.DANGER, size=12)

    def _update_warning() -> None:
        has_rash = "rash" in dlg_state["selected"]
        is_severe = dlg_state["severity"] >= 3
        if not (has_rash or is_severe):
            warn_box.visible = False
            warn_box.content = None
        else:
            msg = t("se.dialog.urgent_rash") if has_rash else t("se.dialog.severe_warn")
            warn_box.visible = True
            warn_box.bgcolor = "#FDECEA"
            warn_box.border_radius = theme.RADIUS_MD
            warn_box.padding = ft.Padding.symmetric(horizontal=10, vertical=8)
            warn_box.content = ft.Row(
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.START,
                controls=[
                    ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=16, color=theme.DANGER),
                    ft.Text(msg, size=11, color=theme.DANGER,
                            weight=ft.FontWeight.W_600, expand=True),
                ],
            )
        try:
            warn_box.update()
        except RuntimeError:
            pass

    def _render_med_chips() -> None:
        med_row.controls.clear()
        options: list[tuple[Optional[int], str]] = [
            (row[0], f"{row[1]} ({row[3]})")
            for row in meds_cache
        ]
        options.append((None, t("se.dialog.med_general")))

        def _pick(mid_val: Optional[int]) -> None:
            dlg_state["med_id"] = mid_val
            _render_med_chips()
            try:
                med_row.update()
            except RuntimeError:
                pass

        for mid_val, lbl in options:
            active = dlg_state["med_id"] == mid_val
            med_row.controls.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=9, vertical=5),
                    border_radius=999,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE_ALT,
                    ink=True,
                    on_click=lambda _e, _v=mid_val: _pick(_v),
                    content=ft.Text(
                        lbl, size=11, weight=ft.FontWeight.W_500,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )

    def _render_symptom_chips() -> None:
        chips_row.controls.clear()

        def _toggle(key: str) -> None:
            if key in dlg_state["selected"]:
                dlg_state["selected"].remove(key)
            else:
                dlg_state["selected"].add(key)
            _render_symptom_chips()
            _update_warning()
            try:
                chips_row.update()
            except RuntimeError:
                pass

        for p in side_effects.PRESETS:
            active = p.key in dlg_state["selected"]
            bg = (
                theme.DANGER if (active and p.urgent)
                else (theme.PRIMARY if active else theme.SURFACE_ALT)
            )
            fg = "#FFFFFF" if active else (theme.DANGER if p.urgent else theme.TEXT)
            chips_row.controls.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    border_radius=999,
                    bgcolor=bg,
                    border=(
                        ft.Border.all(1, theme.DANGER)
                        if (p.urgent and not active) else None
                    ),
                    ink=True,
                    on_click=lambda _e, _k=p.key: _toggle(_k),
                    content=ft.Text(t(p.label_key), size=11,
                                    weight=ft.FontWeight.W_500, color=fg),
                )
            )

    def _render_severity_pills() -> None:
        sev_row.controls.clear()

        def _pick_sev(s_val: int) -> None:
            dlg_state["severity"] = s_val
            _render_severity_pills()
            _update_warning()
            try:
                sev_row.update()
            except RuntimeError:
                pass

        for s_val in (1, 2, 3):
            active = dlg_state["severity"] == s_val
            bg_soft, fg_soft = side_effects.severity_colors(s_val)
            sev_row.controls.append(
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=8),
                    border_radius=theme.RADIUS_MD,
                    bgcolor=fg_soft if active else bg_soft,
                    ink=True,
                    on_click=lambda _e, _s=s_val: _pick_sev(_s),
                    content=ft.Text(
                        side_effects.severity_label(s_val),
                        size=12, weight=ft.FontWeight.W_600,
                        color="#FFFFFF" if active else fg_soft,
                    ),
                )
            )

    _render_med_chips()
    _render_symptom_chips()
    _render_severity_pills()
    _update_warning()

    def _close(_e=None) -> None:
        dlg.open = False
        page.update()

    def _save(_e: ft.ControlEvent) -> None:
        chosen = list(dlg_state["selected"])
        custom_val = (custom_field.value or "").strip()
        if custom_val:
            chosen.append(custom_val)
        if not chosen:
            err.value = t("se.dialog.error_empty")
            err.update()
            return
        added = side_effects.add_side_effects(
            log_date=log_date,
            medication_id=dlg_state["med_id"],
            symptoms=chosen,
            severity=dlg_state["severity"],
            notes=notes_field.value,
        )
        _close()
        if added > 0:
            on_saved(added)

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text(f"{t('se.dialog.title')} ({log_date.isoformat()})", size=16),
        content=ft.Container(
            width=400,
            height=460,
            content=ft.Column(
                spacing=theme.PAD_SM,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    ft.Text(t("se.dialog.med_label"), size=12,
                            weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                    med_row,
                    ft.Text(t("se.dialog.symptoms_label"), size=12,
                            weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                    chips_row,
                    custom_field,
                    ft.Text(t("se.dialog.severity_label"), size=12,
                            weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                    sev_row,
                    warn_box,
                    notes_field,
                    err,
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("wisdom.cancel"), on_click=_close),
            ft.FilledButton(t("wisdom.save"), on_click=_save,
                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY)),
        ],
    )
    page.show_dialog(dlg)
