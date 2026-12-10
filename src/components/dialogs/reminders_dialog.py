"""Proactive Medication & Mood Check-in Reminders dialog."""
from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Callable, Optional

import flet as ft

from components.ui_helpers import (
    close_dialog as _close,
    get_or_create_service as _get_or_create_service,
    open_dialog as _open,
    toast as _toast,
)
from database import get_session
from models import Medication
from utils import native_bridge, reminders, theme
from utils.i18n import get_language, t


def open_reminders_dialog(
    page: ft.Page,
    on_changed: Optional[Callable[[], None]] = None,
) -> None:
    cfg_state = {"cfg": reminders.get_config()}
    picker = _get_or_create_service(page, ft.FilePicker)
    native_svc = native_bridge.get_native_service(page)

    lead_row = ft.Row(spacing=6)
    meds_col = ft.Column(spacing=6, tight=True)
    mood_col = ft.Column(spacing=6, tight=True)
    sync_status_txt = ft.Text("", size=11, weight=ft.FontWeight.W_600, color=theme.PRIMARY)

    def _safe_upd(*ctls: ft.Control) -> None:
        for c in ctls:
            try:
                c.update()
            except RuntimeError:
                pass

    def _notify_parent() -> None:
        if on_changed is not None:
            on_changed()

    def _refresh_sync_badge() -> None:
        specs = reminders.build_android_alarm_specs(lang=get_language())
        sync_status_txt.value = t("settings.reminders.scheduled_count", n=len(specs))
        _safe_upd(sync_status_txt)

    def _save_cfg(
        *,
        enabled: Optional[bool] = None,
        sound: Optional[bool] = None,
        lead_minutes: Optional[int] = None,
        muted_med_ids: Optional[tuple[int, ...]] = None,
        mood_enabled: Optional[bool] = None,
        mood_morning_on: Optional[bool] = None,
        mood_morning_time: Optional[str] = None,
        mood_afternoon_on: Optional[bool] = None,
        mood_afternoon_time: Optional[str] = None,
        mood_evening_on: Optional[bool] = None,
        mood_evening_time: Optional[str] = None,
    ) -> None:
        cur = cfg_state["cfg"]
        new_cfg = reminders.ReminderConfig(
            enabled=cur.enabled if enabled is None else enabled,
            sound=cur.sound if sound is None else sound,
            lead_minutes=cur.lead_minutes if lead_minutes is None else lead_minutes,
            snooze_minutes=cur.snooze_minutes,
            muted_med_ids=cur.muted_med_ids if muted_med_ids is None else muted_med_ids,
            mood_enabled=cur.mood_enabled if mood_enabled is None else mood_enabled,
            mood_morning_on=cur.mood_morning_on if mood_morning_on is None else mood_morning_on,
            mood_morning_time=cur.mood_morning_time if mood_morning_time is None else mood_morning_time,
            mood_afternoon_on=cur.mood_afternoon_on if mood_afternoon_on is None else mood_afternoon_on,
            mood_afternoon_time=cur.mood_afternoon_time if mood_afternoon_time is None else mood_afternoon_time,
            mood_evening_on=cur.mood_evening_on if mood_evening_on is None else mood_evening_on,
            mood_evening_time=cur.mood_evening_time if mood_evening_time is None else mood_evening_time,
        )
        reminders.save_config(new_cfg)
        cfg_state["cfg"] = new_cfg
        _render_mood_slots()
        _render_lead_pills()
        _render_med_switches()
        _refresh_sync_badge()
        native_bridge.schedule_reminder_sync(page)
        _notify_parent()

    def _pick_mood_time(slot_field: str, current_hhmm: str) -> None:
        cur_t = reminders.parse_hhmm(current_hhmm) or time(21, 30)

        def _on_picked(ev: ft.ControlEvent) -> None:
            v = ev.control.value
            if v is not None:
                _save_cfg(**{slot_field: f"{v.hour:02d}:{v.minute:02d}"})

        tp = ft.TimePicker(
            value=cur_t,
            help_text=t("settings.dialog.med_form.pick_time"),
            cancel_text=t("log.date.cancel"),
            confirm_text=t("log.date.confirm"),
            on_change=_on_picked,
        )
        page.show_dialog(tp)

    def _render_mood_slots() -> None:
        mood_col.controls.clear()
        cfg = cfg_state["cfg"]
        slots = [
            ("🌅", t("settings.reminders.mood_am"), "mood_morning_on", "mood_morning_time",
             cfg.mood_morning_on, cfg.mood_morning_time),
            ("☀️", t("settings.reminders.mood_pm"), "mood_afternoon_on", "mood_afternoon_time",
             cfg.mood_afternoon_on, cfg.mood_afternoon_time),
            ("🌙", t("settings.reminders.mood_eve"), "mood_evening_on", "mood_evening_time",
             cfg.mood_evening_on, cfg.mood_evening_time),
        ]
        for icon_txt, label_txt, on_key, time_key, is_on, hhmm in slots:
            mood_col.controls.append(
                ft.Container(
                    bgcolor=theme.SURFACE,
                    border_radius=theme.RADIUS_MD,
                    border=ft.Border.all(1, theme.DIVIDER),
                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    content=ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Text(
                                f"{icon_txt} {label_txt}",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=theme.TEXT,
                                expand=True,
                            ),
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=9, vertical=4),
                                border_radius=999,
                                bgcolor=theme.SURFACE_ALT,
                                ink=True,
                                on_click=lambda _e, tk=time_key, cur=hhmm: _pick_mood_time(tk, cur),
                                content=ft.Text(
                                    hhmm,
                                    size=12,
                                    weight=ft.FontWeight.W_700,
                                    color=theme.PRIMARY,
                                ),
                            ),
                            ft.Switch(
                                value=is_on,
                                disabled=not cfg.mood_enabled,
                                active_color=theme.PRIMARY,
                                on_change=lambda e, ok=on_key: _save_cfg(**{ok: bool(e.control.value)}),
                            ),
                        ],
                    ),
                )
            )
        _safe_upd(mood_col)

    def _render_lead_pills() -> None:
        lead_row.controls.clear()
        cur_lead = cfg_state["cfg"].lead_minutes
        for mins in (0, 5, 10, 15):
            active = cur_lead == mins
            lbl = (
                t("settings.reminders.lead_0") if mins == 0
                else t("settings.reminders.lead_min", m=mins)
            )
            lead_row.controls.append(
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding.symmetric(horizontal=6, vertical=7),
                    border_radius=999,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE_ALT,
                    ink=True,
                    on_click=lambda _e, m=mins: _save_cfg(lead_minutes=m),
                    content=ft.Text(
                        lbl, size=11, weight=ft.FontWeight.W_600,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )
        _safe_upd(lead_row)

    def _render_med_switches() -> None:
        meds_col.controls.clear()
        cfg = cfg_state["cfg"]
        with get_session() as s:
            meds = (
                s.query(Medication)
                .filter(Medication.is_active.is_(True), Medication.is_prn.is_(False))
                .order_by(Medication.schedule_time, Medication.name)
                .all()
            )
            rows = [(m.id, m.name, m.dosage, m.schedule_time) for m in meds]

        if not rows:
            meds_col.controls.append(
                ft.Text(t("settings.reminders.no_meds"), size=12,
                        color=theme.TEXT_MUTED, italic=True)
            )
        else:
            for mid, mname, dosage, sched in rows:
                is_on = mid not in cfg.muted_med_ids

                def _on_toggle(e: ft.ControlEvent, _id: int = mid) -> None:
                    muted = set(cfg_state["cfg"].muted_med_ids)
                    if e.control.value:
                        muted.discard(_id)
                    else:
                        muted.add(_id)
                    _save_cfg(muted_med_ids=tuple(sorted(muted)))

                meds_col.controls.append(
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                        content=ft.Row(
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=1, tight=True, expand=True,
                                    controls=[
                                        ft.Text(mname, size=13,
                                                weight=ft.FontWeight.W_600,
                                                color=theme.TEXT),
                                        ft.Text(f"{dosage} • {sched}", size=11,
                                                color=theme.TEXT_MUTED),
                                    ],
                                ),
                                ft.Switch(
                                    value=is_on,
                                    disabled=not cfg.enabled,
                                    active_color=theme.PRIMARY,
                                    on_change=_on_toggle,
                                ),
                            ],
                        ),
                    )
                )
        _safe_upd(meds_col)

    async def _request_perm_and_sync(_e: ft.ControlEvent) -> None:
        import json

        if native_svc is None or not hasattr(native_svc, "request_notification_permission"):
            _toast(page, t("settings.reminders.perm_desktop"))
            return
        try:
            granted = await native_svc.request_notification_permission()
            specs = reminders.build_android_alarm_specs(lang=get_language())
            cnt = await native_svc.sync_daily_reminders(json.dumps(specs, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            _toast(page, str(exc), error=True)
            return
        _refresh_sync_badge()
        if granted:
            _toast(page, t("settings.reminders.perm_ok", n=cnt))
        else:
            _toast(page, t("settings.reminders.perm_denied"), error=True)

    async def _test_alert(_e: ft.ControlEvent) -> None:
        import json

        title = t("reminder.test.title")
        body = t("reminder.test.body")
        if native_svc is not None and hasattr(native_svc, "show_instant_notification"):
            try:
                granted = await native_svc.request_notification_permission()
                specs = reminders.build_android_alarm_specs(lang=get_language())
                await native_svc.sync_daily_reminders(json.dumps(specs, ensure_ascii=False))
                if granted:
                    await native_svc.show_instant_notification(9901, "innercompass_meds", title, body)
                    _toast(page, t("settings.reminders.test_sent_android"))
                    return
                _toast(page, t("settings.reminders.perm_denied"), error=True)
                return
            except Exception:  # noqa: BLE001
                pass
        reminders.send_os_notification(title, body, play_sound=cfg_state["cfg"].sound)
        _toast(page, body)

    async def _export_ics(_e: ft.ControlEvent) -> None:
        cfg = cfg_state["cfg"]
        with get_session() as s:
            active_ids = [
                m.id for m in s.query(Medication)
                .filter(Medication.is_active.is_(True), Medication.is_prn.is_(False)).all()
                if m.id not in cfg.muted_med_ids
            ]
        if not active_ids:
            _toast(page, t("settings.reminders.ics_empty"), error=True)
            return
        try:
            data = reminders.build_reminders_ics_bytes()
            path = await picker.save_file(
                dialog_title=t("settings.reminders.ics_dialog"),
                file_name=reminders.default_ics_filename(),
                allowed_extensions=["ics"],
                src_bytes=data,
            )
        except Exception as exc:  # noqa: BLE001
            _toast(page, t("settings.export.failed", err=exc), error=True)
            return
        if not path:
            return
        try:
            Path(path).write_bytes(data)
        except Exception:  # noqa: BLE001
            pass
        _toast(page, t("settings.reminders.ics_success", path=path))

    mood_enable_sw = ft.Switch(
        label=t("settings.reminders.mood_enable"),
        value=cfg_state["cfg"].mood_enabled,
        active_color=theme.PRIMARY,
        on_change=lambda e: _save_cfg(mood_enabled=bool(e.control.value)),
    )
    enable_sw = ft.Switch(
        label=t("settings.reminders.enable"),
        value=cfg_state["cfg"].enabled,
        active_color=theme.PRIMARY,
        on_change=lambda e: _save_cfg(enabled=bool(e.control.value)),
    )
    sound_sw = ft.Switch(
        label=t("settings.reminders.sound"),
        value=cfg_state["cfg"].sound,
        active_color=theme.PRIMARY,
        on_change=lambda e: _save_cfg(sound=bool(e.control.value)),
    )

    _render_mood_slots()
    _render_lead_pills()
    _render_med_switches()
    _refresh_sync_badge()

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("settings.reminders.title")),
        content=ft.Container(
            width=420,
            height=500,
            content=ft.Column(
                spacing=theme.PAD_SM,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    ft.Container(
                        bgcolor="#E4F2F6",
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Column(
                            spacing=6,
                            tight=True,
                            controls=[
                                sync_status_txt,
                                ft.Row(
                                    controls=[
                                        ft.FilledButton(
                                            content=ft.Text(
                                                t("settings.reminders.perm_btn"),
                                                size=12,
                                                weight=ft.FontWeight.W_600,
                                            ),
                                            icon=ft.Icons.NOTIFICATIONS_ACTIVE,
                                            on_click=_request_perm_and_sync,
                                            expand=True,
                                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    ),
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Column(
                            spacing=6,
                            tight=True,
                            controls=[
                                ft.Text(
                                    t("settings.reminders.mood_heading"),
                                    size=13,
                                    weight=ft.FontWeight.W_700,
                                    color=theme.PRIMARY,
                                ),
                                mood_enable_sw,
                                mood_col,
                            ],
                        ),
                    ),
                    ft.Divider(height=1, color=theme.DIVIDER),
                    ft.Text(
                        t("settings.reminders.med_heading"),
                        size=13,
                        weight=ft.FontWeight.W_700,
                        color=theme.PRIMARY,
                    ),
                    enable_sw,
                    sound_sw,
                    ft.Text(t("settings.reminders.lead_label"), size=12,
                            weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                    lead_row,
                    ft.Text(t("settings.reminders.per_med"), size=12,
                            weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                    meds_col,
                    ft.Divider(height=1, color=theme.DIVIDER),
                    ft.Row(
                        controls=[
                            ft.FilledButton(
                                content=ft.Text(t("settings.reminders.test_btn"), size=12,
                                                weight=ft.FontWeight.W_600),
                                icon=ft.Icons.NOTIFICATION_IMPORTANT_OUTLINED,
                                on_click=_test_alert,
                                expand=True,
                                style=ft.ButtonStyle(bgcolor=theme.ACCENT),
                            ),
                        ],
                    ),
                    ft.Row(
                        controls=[
                            ft.OutlinedButton(
                                content=ft.Text(t("settings.reminders.ics_btn"), size=12),
                                icon=ft.Icons.EVENT_REPEAT,
                                on_click=_export_ics,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.Text(t("settings.reminders.samsung_tip"), size=11,
                            color=theme.TEXT_MUTED),
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("settings.dialog.medications.close"),
                          on_click=lambda e: _close(dialog, page)),
        ],
    )
    _open(dialog, page)
