"""Daily Log — date-selectable mood, sleep, notes, and instant medication tracker.

Key ergonomics:
* **1-tap instant medication check-off**: tapping any medication (or "Mark all
  taken") saves immediately to SQLite — no need to select a mood or press Save.
* **Live dose schedule & reminder status**: when viewing Today, each active
  medication shows whether it is due/overdue, snoozed, upcoming (with countdown),
  or taken (with exact time), plus quick Snooze and Manage shortcuts.
* **1-year date navigation**: jump to any day in the last 365 days to review or
  backfill entries.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Optional

import flet as ft

from database import get_session
from models import Medication, MedicationLog, MoodLog
from utils import analytics, native_bridge, reminders, side_effects, theme
from utils.i18n import get_language, t
from utils.mood import LEVELS, MoodLevel, label_for


HISTORY_DAYS = 365


def build(
    page: ft.Page,
    initial_date: Optional[date] = None,
    on_med_changed: Optional[Callable[[], None]] = None,
    on_manage_meds: Optional[Callable[[], None]] = None,
) -> ft.Control:
    today = date.today()
    earliest_date = today - timedelta(days=HISTORY_DAYS)

    start_date = initial_date if initial_date is not None else today
    if start_date > today:
        start_date = today
    if start_date < earliest_date:
        start_date = earliest_date

    state: dict = {
        "date": start_date,
        "mood": None,
        "mood_morning": None,
        "mood_afternoon": None,
        "mood_evening": None,
        "mood_manual": False,
        "sleep": None,
        "notes": "",
        "meds": {},          # mid -> taken
        "meds_cache": [],    # (mid, name, dosage, schedule_time, is_active, taken_at)
        "side_effects": [],  # list[side_effects.SideEffectItem]
    }

    # --- Date bar widgets ---------------------------------------------
    date_label = ft.Text("", size=14, weight=ft.FontWeight.W_600,
                         color=theme.TEXT)
    today_chip = ft.Container(
        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
        border_radius=999,
        bgcolor=theme.SUCCESS,
        visible=True,
        content=ft.Text(t("log.date.today_badge"), size=10,
                        weight=ft.FontWeight.W_600, color="#FFFFFF"),
    )

    jump_today_btn = ft.TextButton(
        content=ft.Text(t("log.date.jump_today"), size=11,
                        weight=ft.FontWeight.W_600),
    )

    past_notice = ft.Container(
        bgcolor=theme.SURFACE_ALT,
        border_radius=theme.RADIUS_MD,
        padding=ft.Padding.symmetric(horizontal=12, vertical=6),
        visible=False,
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.HISTORY, size=16, color=theme.TEXT_MUTED),
                ft.Text(t("log.date.viewing_past"), size=11,
                        color=theme.TEXT_MUTED, italic=True, expand=True),
                jump_today_btn,
            ],
        ),
    )
    prev_btn = ft.IconButton(
        icon=ft.Icons.CHEVRON_LEFT,
        icon_color=theme.PRIMARY,
        tooltip=t("log.date.prev_tooltip"),
    )
    next_btn = ft.IconButton(
        icon=ft.Icons.CHEVRON_RIGHT,
        icon_color=theme.PRIMARY,
        tooltip=t("log.date.next_tooltip"),
    )

    form_container = ft.Container()

    # --- Data loading -------------------------------------------------
    def load_state_for(d: date) -> None:
        with get_session() as s:
            existing_mood = (
                s.query(MoodLog)
                .filter(MoodLog.log_date == d)
                .one_or_none()
            )
            all_meds = (
                s.query(Medication)
                .order_by(Medication.is_active.desc(),
                          Medication.is_prn.asc(),
                          Medication.schedule_time,
                          Medication.name)
                .all()
            )
            logs_for_day = {
                ml.medication_id: (bool(ml.taken), ml.taken_at)
                for ml in s.query(MedicationLog)
                .filter(MedicationLog.log_date == d)
                .all()
            }
            shown_meds = [
                m for m in all_meds
                if m.is_active or (m.id in logs_for_day)
            ]
            med_states: dict[int, bool] = {
                m.id: logs_for_day.get(m.id, (False, None))[0] for m in shown_meds
            }
            meds_cache = [
                (
                    m.id,
                    m.name,
                    m.dosage,
                    m.schedule_time,
                    bool(m.is_active),
                    logs_for_day.get(m.id, (False, None))[1],
                    bool(m.is_prn),
                    m.instructions or "",
                )
                for m in shown_meds
            ]
        state["date"] = d
        state["mood"] = existing_mood.mood_score if existing_mood else None
        state["mood_morning"] = existing_mood.mood_morning if existing_mood else None
        state["mood_afternoon"] = existing_mood.mood_afternoon if existing_mood else None
        state["mood_evening"] = existing_mood.mood_evening if existing_mood else None
        state["mood_manual"] = existing_mood is not None and not any(
            v is not None
            for v in (
                state["mood_morning"],
                state["mood_afternoon"],
                state["mood_evening"],
            )
        )
        state["sleep"] = existing_mood.sleep_hours if existing_mood else None
        state["notes"] = existing_mood.notes if existing_mood else ""
        state["meds"] = dict(med_states)
        state["meds_cache"] = meds_cache
        state["side_effects"] = side_effects.get_side_effects_for_date(d)

    def reload_meds_only() -> None:
        """Reload medication rows without overwriting unsaved mood/sleep/notes."""
        d = state["date"]
        with get_session() as s:
            all_meds = (
                s.query(Medication)
                .order_by(Medication.is_active.desc(),
                          Medication.is_prn.asc(),
                          Medication.schedule_time,
                          Medication.name)
                .all()
            )
            logs_for_day = {
                ml.medication_id: (bool(ml.taken), ml.taken_at)
                for ml in s.query(MedicationLog)
                .filter(MedicationLog.log_date == d)
                .all()
            }
            shown_meds = [
                m for m in all_meds
                if m.is_active or (m.id in logs_for_day)
            ]
            state["meds"] = {
                m.id: logs_for_day.get(m.id, (False, None))[0] for m in shown_meds
            }
            state["meds_cache"] = [
                (
                    m.id,
                    m.name,
                    m.dosage,
                    m.schedule_time,
                    bool(m.is_active),
                    logs_for_day.get(m.id, (False, None))[1],
                    bool(m.is_prn),
                    m.instructions or "",
                )
                for m in shown_meds
            ]

    # --- Render helpers -----------------------------------------------
    def render_date_bar() -> None:
        today_d = date.today()
        earliest = today_d - timedelta(days=HISTORY_DAYS)
        is_today = state["date"] == today_d
        today_chip.visible = is_today
        next_btn.disabled = is_today
        prev_btn.disabled = state["date"] <= earliest
        past_notice.visible = not is_today
        date_label.value = state["date"].strftime("%A, %d %B %Y")
        for ctl in (date_label, today_chip, prev_btn, next_btn, past_notice):
            try:
                ctl.update()
            except RuntimeError:
                pass

    def _dose_status_badge(ds: reminders.DoseStatus, lang: str) -> tuple[str, str, str]:
        """Return ``(text, bg_color, fg_color)`` for a live today dose status."""
        if ds.status == "taken":
            if ds.taken_at is not None:
                lbl = t("reminder.status.taken_at", time=ds.taken_at.strftime("%H:%M"))
            else:
                lbl = t("reminder.status.taken")
            return lbl, "#E9F6F2", "#2E7D6F"
        if ds.status == "prn_idle":
            return t("med.prn.tap_if_needed"), "#E4F0F4", theme.PRIMARY
        if ds.status == "due":
            if ds.minutes_delta > 0:
                dur = reminders.format_duration_short(ds.minutes_delta, lang)
                lbl = t("reminder.status.overdue", dur=dur, time=ds.schedule_time)
            else:
                lbl = t("reminder.status.due_now", time=ds.schedule_time)
            return lbl, "#FDECEA", theme.DANGER
        if ds.status == "snoozed" and ds.snooze_until is not None:
            lbl = t("reminder.status.snoozed", until=ds.snooze_until.strftime("%H:%M"))
            return lbl, "#FFF6E5", "#A66E1B"
        dur = reminders.format_duration_short(ds.minutes_delta, lang)
        lbl = t("reminder.status.upcoming", time=ds.schedule_time, dur=dur)
        return lbl, theme.SURFACE_ALT, theme.PRIMARY

    def render_form() -> ft.Control:
        is_today = state["date"] == date.today()
        lang = get_language()

        # --- Instant Medication Block (re-renderable without touching inputs) ---
        med_feedback = ft.Text("", size=11, color=theme.SUCCESS)
        med_section_host = ft.Container()
        se_section_host = ft.Container()

        def _refresh_side_effects() -> None:
            state["side_effects"] = side_effects.get_side_effects_for_date(state["date"])
            se_section_host.content = _build_se_section()
            try:
                se_section_host.update()
            except RuntimeError:
                pass

        def _open_se_modal(preselected_med_id: Optional[int] = None) -> None:
            _open_side_effect_dialog(
                page=page,
                log_date=state["date"],
                meds_cache=state.get("meds_cache", []),
                preselected_med_id=preselected_med_id,
                on_saved=lambda n: (
                    _refresh_side_effects(),
                    _set_med_feedback(t("se.saved_toast", n=n), theme.SUCCESS),
                ),
            )

        def _set_med_feedback(msg: str, color: str) -> None:
            med_feedback.value = msg
            med_feedback.color = color
            try:
                med_feedback.update()
            except RuntimeError:
                pass

        def _build_se_section() -> ft.Control:
            items: list[side_effects.SideEffectItem] = state.get("side_effects", [])
            header = ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        t("se.section.title"),
                        size=13, weight=ft.FontWeight.W_600,
                        color=theme.TEXT_MUTED, expand=True,
                    ),
                    ft.TextButton(
                        content=ft.Text(t("se.section.add_btn"), size=11,
                                        weight=ft.FontWeight.W_600),
                        icon=ft.Icons.HEALING_OUTLINED,
                        on_click=lambda _e: _open_se_modal(None),
                    ),
                ],
            )
            if not items:
                return ft.Column(
                    spacing=2, tight=True,
                    controls=[
                        header,
                        ft.Text(t("se.section.empty"), size=11,
                                color=theme.TEXT_MUTED, italic=True),
                    ],
                )

            def _remove_se(se_id: int) -> None:
                side_effects.delete_side_effect(se_id)
                _refresh_side_effects()

            rows: list[ft.Control] = []
            for item in items:
                bg, fg = side_effects.severity_colors(item.severity)
                sym_lbl = side_effects.label_for_symptom(item.symptom)
                sev_lbl = side_effects.severity_label(item.severity)
                med_prefix = f"{item.medication_name} • " if item.medication_name else ""
                left_lines: list[ft.Control] = [
                    ft.Row(
                        spacing=6, wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                f"{med_prefix}{sym_lbl}",
                                size=12, weight=ft.FontWeight.W_600, color=theme.TEXT,
                            ),
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                                border_radius=999,
                                bgcolor=bg,
                                content=ft.Text(sev_lbl, size=10,
                                                weight=ft.FontWeight.W_600, color=fg),
                            ),
                        ],
                    )
                ]
                if item.notes:
                    left_lines.append(
                        ft.Text(item.notes, size=11, color=theme.TEXT_MUTED, selectable=True)
                    )
                rows.append(
                    ft.Container(
                        bgcolor=theme.SURFACE,
                        border_radius=theme.RADIUS_MD,
                        border=ft.Border.all(1, theme.DIVIDER),
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Row(
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(spacing=2, tight=True, expand=True,
                                          controls=left_lines),
                                ft.IconButton(
                                    icon=ft.Icons.CLOSE,
                                    icon_size=16,
                                    icon_color=theme.TEXT_MUTED,
                                    tooltip=t("se.delete_tooltip"),
                                    on_click=lambda _e, _id=item.id: _remove_se(_id),
                                ),
                            ],
                        ),
                    )
                )

            return ft.Column(spacing=6, tight=True, controls=[header, *rows])

        def _build_med_section() -> ft.Control:
            meds_cache = state.get("meds_cache", [])
            live_by_id = (
                {ds.medication_id: ds for ds in reminders.get_today_dose_statuses()}
                if is_today else {}
            )
            cfg = reminders.get_config()

            def _toggle_med(mid: int, mname: str, new_val: bool) -> None:
                reminders.mark_dose_taken(mid, taken=new_val, target_date=state["date"])
                reload_meds_only()
                med_feedback.value = (
                    t("log.meds.taken_toast", name=mname) if new_val
                    else t("log.meds.untaken_toast", name=mname)
                )
                med_feedback.color = theme.SUCCESS if new_val else theme.TEXT_MUTED
                med_section_host.content = _build_med_section()
                try:
                    med_section_host.update()
                    med_feedback.update()
                except RuntimeError:
                    pass
                if on_med_changed is not None:
                    on_med_changed()

            def _snooze(mid: int) -> None:
                reminders.snooze_med(mid)
                med_section_host.content = _build_med_section()
                try:
                    med_section_host.update()
                except RuntimeError:
                    pass
                if on_med_changed is not None:
                    on_med_changed()

            def _mark_all(_e: ft.ControlEvent) -> None:
                reminders.mark_all_active_taken(target_date=state["date"], only_due=False)
                reload_meds_only()
                med_feedback.value = t("reminder.status.all_done")
                med_feedback.color = theme.SUCCESS
                med_section_host.content = _build_med_section()
                try:
                    med_section_host.update()
                    med_feedback.update()
                except RuntimeError:
                    pass
                if on_med_changed is not None:
                    on_med_changed()

            has_untaken = any(
                not state["meds"].get(mid, False)
                for mid, _, _, _, is_active, _, is_prn, _ in meds_cache
                if is_active and (not is_prn)
            )

            header_actions: list[ft.Control] = []
            if has_untaken:
                header_actions.append(
                    ft.TextButton(
                        content=ft.Text(t("log.meds.mark_all"), size=11,
                                        weight=ft.FontWeight.W_600),
                        on_click=_mark_all,
                    )
                )
            if on_manage_meds is not None:
                header_actions.append(
                    ft.TextButton(
                        content=ft.Text(t("log.meds.manage"), size=11,
                                        weight=ft.FontWeight.W_600),
                        icon=ft.Icons.TUNE,
                        on_click=lambda _e: on_manage_meds(),
                    )
                )

            header_row = ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        t("log.meds.heading") if is_today else t("log.meds.heading_past"),
                        size=13, weight=ft.FontWeight.W_600,
                        color=theme.TEXT_MUTED, expand=True,
                    ),
                    *header_actions,
                ],
            )

            if not meds_cache:
                body = ft.Container(
                    bgcolor=theme.SURFACE_ALT,
                    border_radius=theme.RADIUS_MD,
                    padding=theme.PAD_MD,
                    content=ft.Column(
                        spacing=8, tight=True,
                        controls=[
                            ft.Text(t("log.meds.empty"),
                                    color=theme.TEXT_MUTED, italic=True, size=12),
                            ft.FilledButton(
                                content=ft.Text(t("log.meds.manage"), size=12),
                                icon=ft.Icons.ADD_ALARM,
                                on_click=lambda _e: on_manage_meds(),
                                style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                            ) if on_manage_meds else ft.Container(),
                        ],
                    ),
                )
                return ft.Column(spacing=4, tight=True, controls=[header_row, body])

            cards: list[ft.Control] = []
            for mid, mname, dosage, sched, is_active, taken_at, is_prn, instr in meds_cache:
                taken = state["meds"].get(mid, False)
                inactive_tag = "" if is_active else f" [{t('settings.med.inactive')}]"
                ds = live_by_id.get(mid)

                status_pill: Optional[ft.Control] = None
                is_due_today = False
                if is_today and ds is not None:
                    is_due_today = (ds.status == "due") and (not is_prn)
                    st_lbl, st_bg, st_fg = _dose_status_badge(ds, lang)
                    if is_prn:
                        bell_icon = ft.Icons.MEDICATION_OUTLINED
                    elif ds.reminder_enabled:
                        bell_icon = ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED
                    else:
                        bell_icon = ft.Icons.NOTIFICATIONS_OFF_OUTLINED
                    status_pill = ft.Container(
                        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                        border_radius=999,
                        bgcolor=st_bg,
                        content=ft.Row(
                            spacing=4, tight=True,
                            controls=[
                                ft.Icon(bell_icon, size=11, color=st_fg),
                                ft.Text(st_lbl, size=10, weight=ft.FontWeight.W_600,
                                        color=st_fg),
                            ],
                        ),
                    )
                elif not is_today and taken and taken_at is not None:
                    status_pill = ft.Text(
                        t("reminder.status.taken_at", time=taken_at.strftime("%H:%M")),
                        size=10, color=theme.SUCCESS,
                    )
                elif is_prn and not taken:
                    status_pill = ft.Container(
                        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
                        border_radius=999,
                        bgcolor="#E4F0F4",
                        content=ft.Text(t("med.badge.prn"), size=10,
                                        weight=ft.FontWeight.W_600, color=theme.PRIMARY),
                    )

                trailing_controls: list[ft.Control] = []
                trailing_controls.append(
                    ft.IconButton(
                        icon=ft.Icons.HEALING_OUTLINED,
                        icon_size=18,
                        icon_color=theme.PRIMARY,
                        tooltip=t("se.med_btn"),
                        on_click=lambda _e, _id=mid: _open_se_modal(_id),
                    )
                )
                if is_due_today and ds is not None and ds.reminder_enabled:
                    trailing_controls.append(
                        ft.IconButton(
                            icon=ft.Icons.SNOOZE,
                            icon_size=18,
                            icon_color=theme.TEXT_MUTED,
                            tooltip=t("reminder.banner.snooze_btn", m=cfg.snooze_minutes),
                            on_click=lambda _e, _id=mid: _snooze(_id),
                        )
                    )

                trailing_controls.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                        border_radius=999,
                        bgcolor=theme.SUCCESS if taken else (
                            theme.DANGER if is_due_today else theme.SURFACE_ALT
                        ),
                        content=ft.Row(
                            spacing=4, tight=True,
                            controls=[
                                ft.Icon(
                                    ft.Icons.CHECK_CIRCLE if taken
                                    else ft.Icons.RADIO_BUTTON_UNCHECKED,
                                    size=14,
                                    color="#FFFFFF" if (taken or is_due_today) else theme.PRIMARY,
                                ),
                                ft.Text(
                                    t("reminder.status.taken") if taken
                                    else t("reminder.banner.take_btn"),
                                    size=11,
                                    weight=ft.FontWeight.W_600,
                                    color="#FFFFFF" if (taken or is_due_today) else theme.TEXT,
                                ),
                            ],
                        ),
                    )
                )

                sub_line = instr if instr else f"{dosage} • {sched}"
                left_items: list[ft.Control] = [
                    ft.Row(
                        spacing=6, wrap=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                f"{mname}{inactive_tag}",
                                size=12, weight=ft.FontWeight.W_600,
                                color=theme.TEXT,
                            ),
                            ft.Container(
                                visible=is_prn,
                                padding=ft.Padding.symmetric(horizontal=6, vertical=1),
                                border_radius=999,
                                bgcolor="#E4F0F4",
                                content=ft.Text(t("med.badge.prn"), size=9,
                                                weight=ft.FontWeight.W_600,
                                                color=theme.PRIMARY),
                            ),
                        ],
                    ),
                    ft.Text(sub_line, size=11, color=theme.TEXT_MUTED),
                ]
                if status_pill is not None:
                    left_items.append(status_pill)

                cards.append(
                    ft.Container(
                        bgcolor=theme.SURFACE,
                        border_radius=theme.RADIUS_MD,
                        border=ft.Border.all(
                            1.5 if is_due_today else 1,
                            theme.DANGER if is_due_today else (
                                theme.SUCCESS if taken else theme.DIVIDER
                            ),
                        ),
                        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                        ink=True,
                        on_click=lambda _e, _id=mid, _n=mname, _t=taken: _toggle_med(_id, _n, not _t),
                        content=ft.Row(
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(spacing=3, tight=True, expand=True,
                                          controls=left_items),
                                *trailing_controls,
                            ],
                        ),
                    )
                )

            return ft.Column(
                spacing=6,
                tight=True,
                controls=[
                    header_row,
                    ft.Text(t("log.meds.autosave_hint"), size=10,
                            color=theme.TEXT_MUTED, italic=True),
                    *cards,
                    med_feedback,
                ],
            )

        med_section_host.content = _build_med_section()
        se_section_host.content = _build_se_section()

        # --- Mood selector (Whole-day + Morning / Afternoon / Evening) ---
        def render_mood_button(level: MoodLevel) -> ft.Container:
            selected = state["mood"] == level.score
            return ft.Container(
                padding=ft.Padding.symmetric(horizontal=6, vertical=12),
                border_radius=theme.RADIUS_MD,
                ink=True,
                on_click=lambda e, lvl=level: select_mood(lvl.score),
                bgcolor=level.color if selected else theme.SURFACE,
                border=ft.Border.all(
                    2 if selected else 1,
                    level.color if selected else theme.DIVIDER,
                ),
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=4, tight=True,
                    controls=[
                        ft.Text(level.emoji, size=22),
                        ft.Text(label_for(level), size=11,
                                weight=ft.FontWeight.W_600,
                                color="#FFFFFF" if selected else theme.TEXT),
                        ft.Text(f"({level.score})", size=10,
                                weight=ft.FontWeight.W_500,
                                color="#FFFFFF" if selected else theme.TEXT_MUTED),
                    ],
                ),
            )

        mood_row = ft.Row(alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                          spacing=6)
        for lvl in LEVELS:
            mood_row.controls.append(
                ft.Container(expand=True, content=render_mood_button(lvl)))

        def _refresh_mood_row() -> None:
            mood_row.controls.clear()
            for lvl in LEVELS:
                mood_row.controls.append(
                    ft.Container(expand=True, content=render_mood_button(lvl)))
            try:
                mood_row.update()
            except RuntimeError:
                pass

        def select_mood(score: int) -> None:
            state["mood"] = score
            state["mood_manual"] = True
            _refresh_mood_row()

        # Intra-day slots: Morning / Afternoon / Evening (上午／下午／晚上)
        intraday_host = ft.Container()

        def _select_slot_mood(slot_key: str, score: int) -> None:
            # Tapping the active score clears that slot
            state[slot_key] = None if state.get(slot_key) == score else score
            filled = [
                v for v in (
                    state.get("mood_morning"),
                    state.get("mood_afternoon"),
                    state.get("mood_evening"),
                )
                if v is not None
            ]
            if filled and (not state.get("mood_manual") or state.get("mood") is None):
                state["mood"] = max(1, min(5, int(round(sum(filled) / len(filled)))))
                _refresh_mood_row()
            intraday_host.content = _build_intraday_card()
            try:
                intraday_host.update()
            except RuntimeError:
                pass

        def _build_intraday_card() -> ft.Control:
            slots = [
                ("mood_morning",   "🌅", t("log.mood.slot.morning")),
                ("mood_afternoon", "☀️", t("log.mood.slot.afternoon")),
                ("mood_evening",   "🌙", t("log.mood.slot.evening")),
            ]
            slot_rows: list[ft.Control] = []
            for skey, sicon, slabel in slots:
                cur_val = state.get(skey)
                pills: list[ft.Control] = []
                for lvl in LEVELS:
                    active = (cur_val == lvl.score)
                    pills.append(
                        ft.Container(
                            expand=1,
                            height=36,
                            alignment=ft.Alignment.CENTER,
                            border_radius=theme.RADIUS_SM,
                            bgcolor=lvl.color if active else theme.BG,
                            border=ft.Border.all(
                                1.5 if active else 1,
                                lvl.color if active else theme.DIVIDER,
                            ),
                            ink=True,
                            on_click=lambda _e, _k=skey, _sc=lvl.score: _select_slot_mood(_k, _sc),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.CENTER,
                                spacing=2,
                                tight=True,
                                controls=[
                                    ft.Text(lvl.emoji, size=13),
                                    ft.Text(
                                        str(lvl.score),
                                        size=11,
                                        weight=ft.FontWeight.W_700,
                                        color="#FFFFFF" if active else theme.TEXT,
                                    ),
                                ],
                            ),
                        )
                    )
                slot_rows.append(
                    ft.Row(
                        spacing=5,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=64,
                                content=ft.Text(
                                    f"{sicon} {slabel}",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=theme.TEXT,
                                ),
                            ),
                            *pills,
                        ],
                    )
                )

            # Summary pill when at least 1 time-of-day slot is recorded
            filled_parts = []
            filled_vals = []
            for skey, sicon, _ in slots:
                v = state.get(skey)
                if v is not None:
                    filled_parts.append(f"{sicon} {v}")
                    filled_vals.append(v)

            footer_controls: list[ft.Control] = []
            if filled_parts:
                span = (max(filled_vals) - min(filled_vals)) if len(filled_vals) >= 2 else 0
                summary_txt = "  →  ".join(filled_parts)
                if span >= 2:
                    summary_txt += f"  ({t('log.mood.intraday_swing', delta=span)})"
                footer_controls.append(
                    ft.Container(
                        padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                        border_radius=theme.RADIUS_SM,
                        bgcolor="#FFF4E5" if span >= 2 else theme.SURFACE_ALT,
                        content=ft.Text(
                            summary_txt,
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=theme.DANGER if span >= 2 else theme.PRIMARY,
                        ),
                    )
                )

            return ft.Container(
                bgcolor=theme.SURFACE,
                border_radius=theme.RADIUS_MD,
                border=ft.Border.all(1, theme.DIVIDER),
                padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                content=ft.Column(
                    spacing=8,
                    tight=True,
                    controls=[
                        ft.Column(
                            spacing=2,
                            tight=True,
                            controls=[
                                ft.Text(
                                    t("log.mood.intraday_title"),
                                    size=13,
                                    weight=ft.FontWeight.W_600,
                                    color=theme.TEXT,
                                ),
                                ft.Text(
                                    t("log.mood.intraday_hint"),
                                    size=11,
                                    color=theme.TEXT_MUTED,
                                ),
                            ],
                        ),
                        *slot_rows,
                        *footer_controls,
                    ],
                ),
            )

        intraday_host.content = _build_intraday_card()

        sleep_field = ft.TextField(
            value=("" if state["sleep"] is None else str(state["sleep"])),
            hint_text=t("log.sleep.hint"),
            keyboard_type=ft.KeyboardType.NUMBER,
            border_radius=theme.RADIUS_MD,
            filled=True, fill_color=theme.SURFACE,
            suffix=ft.Text(t("log.sleep.suffix"),
                           color=theme.TEXT_MUTED, size=12),
        )
        notes_field = ft.TextField(
            value=state["notes"] or "",
            hint_text=t("log.notes.hint"),
            multiline=True, min_lines=3, max_lines=6,
            border_radius=theme.RADIUS_MD,
            filled=True, fill_color=theme.SURFACE,
        )

        status = ft.Text("", color=theme.SUCCESS, size=12, expand=True)

        def _commit_current_entry() -> bool:
            d = state["date"]
            if state["mood"] is None:
                status.value = t("log.error.no_mood")
                status.color = theme.DANGER
                status.update()
                return False
            try:
                sleep_raw = (sleep_field.value or "").strip()
                sleep_val = float(sleep_raw) if sleep_raw else None
                if sleep_val is not None and not (0 <= sleep_val <= 24):
                    raise ValueError
            except ValueError:
                status.value = t("log.error.invalid_sleep")
                status.color = theme.DANGER
                status.update()
                return False
            notes_val = (notes_field.value or "").strip() or None
            with get_session() as s:
                mood_row_db = (s.query(MoodLog)
                               .filter(MoodLog.log_date == d).one_or_none())
                if mood_row_db is None:
                    s.add(MoodLog(
                        log_date=d,
                        mood_score=state["mood"],
                        mood_morning=state.get("mood_morning"),
                        mood_afternoon=state.get("mood_afternoon"),
                        mood_evening=state.get("mood_evening"),
                        sleep_hours=sleep_val,
                        notes=notes_val,
                    ))
                else:
                    mood_row_db.mood_score = state["mood"]
                    mood_row_db.mood_morning = state.get("mood_morning")
                    mood_row_db.mood_afternoon = state.get("mood_afternoon")
                    mood_row_db.mood_evening = state.get("mood_evening")
                    mood_row_db.sleep_hours = sleep_val
                    mood_row_db.notes = notes_val
            _refresh_backfill_badge()
            native_bridge.schedule_auto_backup(page, trigger="save")
            return True

        def save(_e: ft.ControlEvent) -> None:
            if not _commit_current_entry():
                return
            d = state["date"]
            if d == date.today():
                status.value = t("log.success")
            else:
                status.value = t("log.success_past", date=d.isoformat())
            status.color = theme.SUCCESS
            status.update()

        def save_and_next_missed(_e: ft.ControlEvent) -> None:
            if not _commit_current_entry():
                return
            missed = [m for m in analytics.get_missed_dates(days=30) if m != state["date"]]
            if missed:
                change_date(missed[0])
            else:
                status.value = t("backfill.all_caught_up")
                status.color = theme.SUCCESS
                status.update()

        save_btn = ft.FilledButton(
            content=ft.Text(
                t("log.save") if is_today else t("log.save_past"),
                weight=ft.FontWeight.W_600,
            ),
            icon=ft.Icons.CHECK_ROUNDED,
            on_click=save,
            style=ft.ButtonStyle(
                bgcolor=theme.PRIMARY,
                padding=ft.Padding.symmetric(horizontal=18, vertical=14),
                shape=ft.RoundedRectangleBorder(radius=theme.RADIUS_MD),
            ),
        )

        other_missed = (
            [m for m in analytics.get_missed_dates(days=30) if m != state["date"]]
            if not is_today else []
        )
        action_buttons: list[ft.Control] = []
        if not is_today and other_missed:
            action_buttons.append(
                ft.OutlinedButton(
                    content=ft.Text(t("log.save_next_missed"), size=12,
                                    weight=ft.FontWeight.W_600),
                    icon=ft.Icons.SKIP_NEXT_ROUNDED,
                    on_click=save_and_next_missed,
                )
            )
        action_buttons.append(save_btn)

        # Put Today's Medications right at the top when medications exist so
        # taking a dose is effortless and immediate!
        controls: list[ft.Control] = [
            med_section_host,
            se_section_host,
            ft.Divider(height=1, color=theme.DIVIDER),
            _section_title(t("log.mood.heading") if is_today else t("log.mood.heading_past")),
            mood_row,
            intraday_host,
            _section_title(t("log.sleep.heading") if is_today else t("log.sleep.heading_past")),
            sleep_field,
            _section_title(t("log.notes.heading")),
            notes_field,
            ft.Container(height=theme.PAD_SM),
            status,
            ft.Row(
                alignment=ft.MainAxisAlignment.END,
                wrap=True,
                spacing=8,
                controls=action_buttons,
            ),
            ft.Container(height=theme.PAD_LG),
        ]
        return ft.Column(spacing=theme.PAD_MD, controls=controls)

    # --- Date navigation handlers ------------------------------------
    def change_date(d: date) -> None:
        today_d = date.today()
        earliest = today_d - timedelta(days=HISTORY_DAYS)
        if d > today_d:
            d = today_d
        if d < earliest:
            d = earliest
        load_state_for(d)
        render_date_bar()
        form_container.content = render_form()
        try:
            form_container.update()
        except RuntimeError:
            pass

    prev_btn.on_click = lambda _e: change_date(state["date"] - timedelta(days=1))
    next_btn.on_click = lambda _e: change_date(state["date"] + timedelta(days=1))
    jump_today_btn.on_click = lambda _e: change_date(date.today())

    # --- DatePicker ---------------------------------------------------
    def on_date_picked(e):
        v = e.control.value
        if v is None:
            return
        d = v.date() if isinstance(v, datetime) else v
        change_date(d)

    def open_picker(_e):
        today_d = date.today()
        earliest_dt = datetime.combine(
            today_d - timedelta(days=HISTORY_DAYS), datetime.min.time()
        )
        today_dt = datetime.combine(today_d, datetime.min.time())
        cur_dt = datetime.combine(state["date"], datetime.min.time())
        picker = ft.DatePicker(
            first_date=earliest_dt,
            last_date=today_dt,
            current_date=cur_dt,
            value=cur_dt,
            help_text=t("log.date.picker_title"),
            cancel_text=t("log.date.cancel"),
            confirm_text=t("log.date.confirm"),
            on_change=on_date_picked,
        )
        page.show_dialog(picker)

    date_pill = ft.Container(
        bgcolor=theme.SURFACE,
        border_radius=theme.RADIUS_MD,
        padding=ft.Padding.symmetric(horizontal=12, vertical=8),
        ink=True,
        on_click=open_picker,
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.CALENDAR_TODAY, color=theme.PRIMARY, size=16),
                date_label,
                today_chip,
            ],
        ),
    )

    date_bar = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            prev_btn,
            ft.Container(expand=True, content=date_pill),
            next_btn,
        ],
    )

    # --- Backfill header button --------------------------------------
    backfill_btn_label = ft.Text("", size=12, weight=ft.FontWeight.W_600,
                                 color=theme.PRIMARY)

    def _refresh_backfill_badge() -> None:
        missed_7 = len(analytics.get_missed_dates(days=7))
        backfill_btn_label.value = (
            t("backfill.btn_count", n=missed_7) if missed_7 > 0
            else t("backfill.btn")
        )
        try:
            backfill_btn_label.update()
        except RuntimeError:
            pass

    def _open_backfill(_e: ft.ControlEvent) -> None:
        open_backfill_dialog(
            page=page,
            on_pick_full_date=change_date,
            on_quick_saved=lambda: (
                _refresh_backfill_badge(),
                load_state_for(state["date"]),
                setattr(form_container, "content", render_form()),
                _safe_update(form_container),
            ),
        )

    backfill_btn = ft.Container(
        bgcolor=theme.SURFACE,
        border=ft.Border.all(1, theme.PRIMARY_SOFT),
        border_radius=999,
        padding=ft.Padding.symmetric(horizontal=12, vertical=7),
        ink=True,
        on_click=_open_backfill,
        content=ft.Row(
            spacing=5, tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.HISTORY_EDU, size=15, color=theme.PRIMARY),
                backfill_btn_label,
            ],
        ),
    )

    # --- Initial population ------------------------------------------
    _refresh_backfill_badge()
    load_state_for(state["date"])
    today_chip.visible = state["date"] == today
    next_btn.disabled = state["date"] == today
    prev_btn.disabled = state["date"] <= earliest_date
    past_notice.visible = state["date"] != today
    date_label.value = state["date"].strftime("%A, %d %B %Y")
    form_container.content = render_form()

    return ft.Container(
        padding=theme.PAD_LG,
        content=ft.Column(
            spacing=theme.PAD_MD,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(t("log.title"), size=26, weight=ft.FontWeight.W_600,
                                color=theme.TEXT),
                        backfill_btn,
                    ],
                ),
                date_bar,
                past_notice,
                form_container,
            ],
        ),
    )


def _safe_update(ctl: ft.Control) -> None:
    try:
        ctl.update()
    except RuntimeError:
        pass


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


def _section_title(text: str) -> ft.Control:
    return ft.Container(
        padding=ft.Padding.only(top=theme.PAD_SM, bottom=2),
        content=ft.Text(text, size=13, weight=ft.FontWeight.W_600,
                        color=theme.TEXT_MUTED),
    )


def _open_side_effect_dialog(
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
