"""Settings — medications, reminders, PIN lock, export & doctor reports, language, HK resources."""
from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Callable, Optional

import flet as ft

from database import get_session
from models import Medication
from utils import (
    auto_backup,
    backup_crypto,
    exporter,
    hk_resources,
    maintenance,
    native_bridge,
    pin,
    reminders,
    theme,
)
from utils.i18n import (
    LANG_EN, LANG_ZH, LANG_NAMES, get_language, set_language, t,
)


def _get_or_create_service(page: ft.Page, cls):
    for svc in page.services:
        if isinstance(svc, cls):
            return svc
    inst = cls()
    page.services.append(inst)
    return inst


def open_medications_dialog(
    page: ft.Page,
    on_changed: Optional[Callable[[], None]] = None,
    initial_tab: str = "dispensing",
) -> None:
    """Open the HA-Go-style 3-tab Medication Hub (callable from Settings or Daily Log)."""
    from views import meds_view
    meds_view.open_med_hub_dialog(
        page,
        on_changed=on_changed,
        initial_tab=initial_tab,
    )


def build(
    page: ft.Page,
    on_reminders_changed: Optional[Callable[[], None]] = None,
) -> ft.Control:

    def open_meds(_: ft.ControlEvent) -> None:
        open_medications_dialog(page, on_changed=on_reminders_changed)

    def open_hago_import(_: ft.ControlEvent) -> None:
        from views import meds_view
        meds_view.open_hago_import_dialog(page, on_imported=on_reminders_changed)

    def open_reminders(_: ft.ControlEvent) -> None:
        _reminders_dialog(page, on_changed=on_reminders_changed)

    def open_pin(_: ft.ControlEvent) -> None:
        _pin_dialog(page)

    def open_export(_: ft.ControlEvent) -> None:
        _export_dialog(page, on_restored=on_reminders_changed)

    def open_cleanup(_: ft.ControlEvent) -> None:
        _cleanup_old_data_dialog(page, on_cleaned=on_reminders_changed)

    def open_resources(_: ft.ControlEvent) -> None:
        _resources_dialog(page)

    def open_language(_: ft.ControlEvent) -> None:
        _language_dialog(page)

    return ft.Container(
        padding=theme.PAD_LG,
        content=ft.Column(
            spacing=theme.PAD_MD,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Text(t("settings.title"), size=26, weight=ft.FontWeight.W_600,
                        color=theme.TEXT),
                _row(t("settings.row.medications.title"),
                     t("settings.row.medications.subtitle"),
                     ft.Icons.MEDICATION, open_meds),
                _row(t("settings.row.hago_import.title"),
                     t("settings.row.hago_import.subtitle"),
                     ft.Icons.UPLOAD_FILE_OUTLINED, open_hago_import),
                _row(t("settings.row.reminders.title"),
                     t("settings.row.reminders.subtitle"),
                     ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED, open_reminders),
                _row(t("settings.row.pin.title"),
                     t("settings.row.pin.subtitle"),
                     ft.Icons.LOCK_OUTLINE, open_pin),
                _row(t("settings.row.export.title"),
                     t("settings.row.export.subtitle"),
                     ft.Icons.DOWNLOAD_OUTLINED, open_export),
                _row(t("settings.row.cleanup.title"),
                     t("settings.row.cleanup.subtitle"),
                     ft.Icons.CLEANING_SERVICES_OUTLINED, open_cleanup),
                _row(t("settings.row.language.title"),
                     t("settings.row.language.subtitle"),
                     ft.Icons.LANGUAGE, open_language),
                _row(t("settings.row.resources.title"),
                     t("settings.row.resources.subtitle"),
                     ft.Icons.LOCAL_HOSPITAL_OUTLINED, open_resources),
                ft.Container(height=theme.PAD_MD),
                ft.Text(t("settings.footer"),
                        size=12, italic=True, color=theme.TEXT_MUTED),
            ],
        ),
    )


# =========================================================================
# Helpers
# =========================================================================
def _open(dialog: ft.AlertDialog, page: ft.Page) -> None:
    page.show_dialog(dialog)


def _close(dialog: ft.AlertDialog, page: ft.Page) -> None:
    dialog.open = False
    page.update()


def _row(title: str, subtitle: str, icon, on_click) -> ft.Control:
    return ft.Container(
        bgcolor=theme.SURFACE,
        border_radius=theme.RADIUS_MD,
        padding=theme.PAD_MD,
        ink=True,
        on_click=on_click,
        content=ft.Row(
            controls=[
                ft.Icon(icon, color=theme.PRIMARY, size=28),
                ft.Column(
                    spacing=2, expand=True,
                    controls=[
                        ft.Text(title, weight=ft.FontWeight.W_500,
                                color=theme.TEXT),
                        ft.Text(subtitle, size=12, color=theme.TEXT_MUTED),
                    ],
                ),
                ft.Icon(ft.Icons.CHEVRON_RIGHT, color=theme.TEXT_MUTED),
            ],
        ),
    )


# =========================================================================
# Proactive Medication & Mood Check-in Reminders dialog
# =========================================================================
def _reminders_dialog(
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


# =========================================================================
# Export & Full Backup / Restore dialog
# =========================================================================
def _export_dialog(
    page: ft.Page,
    on_restored: Optional[Callable[[], None]] = None,
) -> None:
    picker = _get_or_create_service(page, ft.FilePicker)

    async def _run_save(
        data: bytes,
        dialog_title: str,
        file_name: str,
        ext: str,
        success_key: str,
    ) -> None:
        _close(dialog, page)
        try:
            path = await picker.save_file(
                dialog_title=dialog_title,
                file_name=file_name,
                allowed_extensions=[ext],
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
        _toast(page, t(success_key, path=path))

    def _finish_restore(counts: dict[str, int]) -> None:
        _toast(
            page,
            t(
                "settings.backup.restore_success",
                moods=counts["moods"],
                meds=counts["meds"],
                wisdom=counts["wisdom"],
            ),
        )
        if on_restored is not None:
            on_restored()

    def _prompt_decrypt_and_restore(raw_bytes: bytes) -> None:
        pwd_field = ft.TextField(
            label=t("settings.backup.enc_enter_pwd"),
            password=True,
            can_reveal_password=True,
            border_radius=theme.RADIUS_MD,
        )
        dec_err = ft.Text("", color=theme.DANGER, size=12, weight=ft.FontWeight.W_600)

        def _do_decrypt(_e=None) -> None:
            pwd = (pwd_field.value or "").strip()
            if not pwd:
                dec_err.value = t("settings.backup.enc_pwd_short")
                dec_err.update()
                return
            try:
                counts = exporter.restore_full_backup_json_bytes(raw_bytes, password=pwd)
            except Exception as exc:  # noqa: BLE001
                dec_err.value = t("settings.backup.enc_wrong_pwd")
                dec_err.update()
                return
            _close(pwd_dlg, page)
            _finish_restore(counts)

        pwd_field.on_submit = _do_decrypt
        pwd_dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text(t("settings.backup.enc_prompt_title")),
            content=ft.Container(
                width=340,
                content=ft.Column(
                    tight=True,
                    spacing=theme.PAD_SM,
                    controls=[
                        ft.Text(t("settings.backup.enc_prompt_sub"), size=12,
                                color=theme.TEXT_MUTED),
                        pwd_field,
                        dec_err,
                    ],
                ),
            ),
            actions=[
                ft.TextButton(t("wisdom.cancel"), on_click=lambda _e: _close(pwd_dlg, page)),
                ft.FilledButton(
                    t("settings.autobackup.restore_snap"),
                    on_click=_do_decrypt,
                    style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                ),
            ],
        )
        _open(pwd_dlg, page)

    def _restore_bytes_smart(raw_bytes: bytes) -> None:
        if backup_crypto.is_encrypted_backup(raw_bytes):
            saved_pwd = auto_backup.get_backup_password()
            if saved_pwd:
                try:
                    counts = exporter.restore_full_backup_json_bytes(raw_bytes, password=saved_pwd)
                    _finish_restore(counts)
                    return
                except Exception:  # noqa: BLE001
                    pass
            _prompt_decrypt_and_restore(raw_bytes)
            return
        try:
            counts = exporter.restore_full_backup_json_bytes(raw_bytes)
        except Exception as exc:  # noqa: BLE001
            _toast(page, t("settings.backup.restore_failed", err=exc), error=True)
            return
        _finish_restore(counts)

    async def export_full_backup(_e: ft.ControlEvent) -> None:
        data, _is_enc = auto_backup.build_backup_payload()
        await _run_save(
            data,
            t("settings.export.dialog_title"),
            exporter.default_full_backup_filename(),
            "json",
            "settings.export.success",
        )

    async def restore_full_backup(_e: ft.ControlEvent) -> None:
        _close(dialog, page)
        try:
            files = await picker.pick_files(
                dialog_title=t("settings.backup.restore_dialog"),
                file_type=ft.FilePickerFileType.ANY,
                allow_multiple=False,
                with_data=True,
            )
        except Exception as exc:  # noqa: BLE001
            _toast(page, t("settings.backup.restore_failed", err=exc), error=True)
            return
        if not files:
            return
        f = files[0]
        try:
            if getattr(f, "bytes", None):
                raw_bytes = bytes(f.bytes)
            elif getattr(f, "path", None):
                raw_bytes = Path(f.path).read_bytes()
            else:
                raise ValueError("Empty file")
        except Exception as exc:  # noqa: BLE001
            _toast(page, t("settings.backup.restore_failed", err=exc), error=True)
            return
        _restore_bytes_smart(raw_bytes)

    async def export_report_90(_e: ft.ControlEvent) -> None:
        await _run_save(
            exporter.build_doctor_report_html(period_days=90),
            t("doctor.export.dialog_title"),
            exporter.default_report_filename(90),
            "html",
            "doctor.export.success",
        )

    async def export_report_1y(_e: ft.ControlEvent) -> None:
        await _run_save(
            exporter.build_doctor_report_html(period_days=365),
            t("doctor.export.dialog_title"),
            exporter.default_report_filename(365),
            "html",
            "doctor.export.success",
        )

    async def export_csv(_e: ft.ControlEvent) -> None:
        await _run_save(
            exporter.build_csv_bytes(),
            t("settings.export.dialog_title"),
            exporter.default_filename(),
            "csv",
            "settings.export.success",
        )

    async def export_hago_json(_e: ft.ControlEvent) -> None:
        from utils import hago_importer
        await _run_save(
            hago_importer.export_hago_bundle_json_bytes(),
            t("settings.export.dialog_title"),
            hago_importer.default_hago_json_filename(),
            "json",
            "settings.export.success",
        )

    def option_tile(label: str, icon, handler, trailing_icon=ft.Icons.DOWNLOAD_OUTLINED, highlight: bool = False) -> ft.Control:
        return ft.Container(
            bgcolor="#E4F2F6" if highlight else theme.SURFACE_ALT,
            border=ft.Border.all(1.5, theme.PRIMARY) if highlight else None,
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.symmetric(horizontal=12, vertical=11),
            ink=True,
            on_click=handler,
            content=ft.Row(
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(icon, color=theme.PRIMARY, size=20),
                    ft.Text(label, size=13, weight=ft.FontWeight.W_600,
                            color=theme.TEXT, expand=True),
                    ft.Icon(trailing_icon, color=theme.PRIMARY if highlight else theme.TEXT_MUTED, size=18),
                ],
            ),
        )

    # --- Auto-Backup controls inside Backup / Restore / Export dialog ---
    ab_state = {"cfg": auto_backup.get_config()}
    native_svc = native_bridge.get_native_service(page)
    freq_row = ft.Row(spacing=6)
    ab_status_txt = ft.Text("", size=11, color=theme.PRIMARY, weight=ft.FontWeight.W_600)
    snaps_col = ft.Column(spacing=4, tight=True)

    def _safe_upd(*ctls: ft.Control) -> None:
        for c in ctls:
            try:
                c.update()
            except RuntimeError:
                pass

    def _refresh_ab_ui() -> None:
        cfg = auto_backup.get_config()
        ab_state["cfg"] = cfg
        if cfg.last_backup_at:
            status_line = t("settings.autobackup.last", ts=cfg.last_backup_at)
            if cfg.last_downloads_path:
                status_line += f"\n{t('settings.autobackup.dl_path', path=cfg.last_downloads_path)}"
            ab_status_txt.value = status_line
        else:
            ab_status_txt.value = t("settings.autobackup.never")

        freq_row.controls.clear()
        for fk, lkey in (
            ("daily", "settings.autobackup.freq.daily"),
            ("weekly", "settings.autobackup.freq.weekly"),
            ("on_save", "settings.autobackup.freq.on_save"),
        ):
            active = cfg.frequency == fk
            freq_row.controls.append(
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding.symmetric(horizontal=6, vertical=6),
                    border_radius=999,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE,
                    border=ft.Border.all(1, theme.PRIMARY if active else theme.DIVIDER),
                    ink=True,
                    on_click=lambda _e, _fk=fk: _update_ab(frequency=_fk),
                    content=ft.Text(
                        t(lkey),
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )

        snaps_col.controls.clear()
        snaps = auto_backup.list_snapshots(limit=5)
        if not snaps:
            snaps_col.controls.append(
                ft.Text(t("settings.autobackup.no_snaps"), size=11,
                        color=theme.TEXT_MUTED, italic=True)
            )
        else:
            for snap in snaps:
                def _restore_snap(_e, p=snap.path) -> None:
                    try:
                        raw_bytes = p.read_bytes()
                    except Exception as exc:  # noqa: BLE001
                        _toast(page, t("settings.backup.restore_failed", err=exc), error=True)
                        return
                    _close(dialog, page)
                    _restore_bytes_smart(raw_bytes)

                snaps_col.controls.append(
                    ft.Container(
                        bgcolor=theme.SURFACE,
                        border_radius=theme.RADIUS_SM,
                        border=ft.Border.all(1, theme.DIVIDER),
                        padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                        content=ft.Row(
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=1,
                                    tight=True,
                                    expand=True,
                                    controls=[
                                        ft.Text(snap.modified_str, size=11,
                                                weight=ft.FontWeight.W_600, color=theme.TEXT),
                                        ft.Text(f"{snap.filename} ({snap.size_kb} KB)",
                                                size=10, color=theme.TEXT_MUTED),
                                    ],
                                ),
                                ft.TextButton(
                                    content=ft.Text(t("settings.autobackup.restore_snap"),
                                                    size=11, weight=ft.FontWeight.W_600),
                                    on_click=_restore_snap,
                                ),
                            ],
                        ),
                    )
                )
        _safe_upd(ab_status_txt, freq_row, snaps_col)

    def _update_ab(
        *,
        enabled: Optional[bool] = None,
        frequency: Optional[str] = None,
        mirror_downloads: Optional[bool] = None,
    ) -> None:
        cur = auto_backup.get_config()
        auto_backup.save_config(
            auto_backup.AutoBackupConfig(
                enabled=cur.enabled if enabled is None else enabled,
                frequency=cur.frequency if frequency is None else frequency,
                mirror_downloads=(
                    cur.mirror_downloads if mirror_downloads is None else mirror_downloads
                ),
                last_backup_at=cur.last_backup_at,
                last_downloads_path=cur.last_downloads_path,
            )
        )
        _refresh_ab_ui()

    async def _run_ab_now(_e: ft.ControlEvent) -> None:
        try:
            res = await auto_backup.run_auto_backup_async(
                force=True,
                trigger="manual",
                native_service=native_svc,
            )
        except Exception as exc:  # noqa: BLE001
            _toast(page, t("settings.export.failed", err=exc), error=True)
            return
        _refresh_ab_ui()
        if res is not None:
            loc = res.downloads_path or res.local_path.name
            _toast(page, t("settings.autobackup.now_done", loc=loc))

    enc_badge_txt = ft.Text("", size=11, weight=ft.FontWeight.W_700)

    def _refresh_enc_badge() -> None:
        if auto_backup.is_backup_encryption_enabled():
            enc_badge_txt.value = t("settings.backup.enc_status_on")
            enc_badge_txt.color = "#267365"
        else:
            enc_badge_txt.value = t("settings.backup.enc_status_off")
            enc_badge_txt.color = theme.DANGER
        _safe_upd(enc_badge_txt)

    def _open_enc_pwd_dialog(_e: ft.ControlEvent) -> None:
        has_enc = auto_backup.is_backup_encryption_enabled()
        new_p = ft.TextField(
            label=t("settings.backup.enc_new_pwd"),
            password=True,
            can_reveal_password=True,
            border_radius=theme.RADIUS_MD,
        )
        conf_p = ft.TextField(
            label=t("settings.backup.enc_confirm_pwd"),
            password=True,
            can_reveal_password=True,
            border_radius=theme.RADIUS_MD,
        )
        p_err = ft.Text("", color=theme.DANGER, size=12, weight=ft.FontWeight.W_600)

        def _save_p(_ev=None) -> None:
            p1 = (new_p.value or "").strip()
            p2 = (conf_p.value or "").strip()
            if len(p1) < 4:
                p_err.value = t("settings.backup.enc_pwd_short")
                p_err.update()
                return
            if p1 != p2:
                p_err.value = t("settings.backup.enc_pwd_mismatch")
                p_err.update()
                return
            auto_backup.set_backup_password(p1)
            _close(enc_dlg, page)
            _refresh_enc_badge()
            _toast(page, t("settings.backup.enc_saved"))

        def _remove_p(_ev=None) -> None:
            auto_backup.clear_backup_password()
            _close(enc_dlg, page)
            _refresh_enc_badge()
            _toast(page, t("settings.backup.enc_removed"))

        enc_actions = [ft.TextButton(t("wisdom.cancel"), on_click=lambda _ev: _close(enc_dlg, page))]
        if has_enc:
            enc_actions.append(
                ft.TextButton(
                    t("settings.backup.enc_disable"),
                    on_click=_remove_p,
                    style=ft.ButtonStyle(color=theme.DANGER),
                )
            )
        enc_actions.append(
            ft.FilledButton(
                t("wisdom.save"),
                on_click=_save_p,
                style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
            )
        )
        enc_dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text(t("settings.backup.enc_dialog_title")),
            content=ft.Container(
                width=350,
                content=ft.Column(
                    tight=True,
                    spacing=theme.PAD_SM,
                    controls=[
                        ft.Text(t("settings.backup.enc_dialog_hint"), size=11,
                                color=theme.TEXT_MUTED),
                        new_p,
                        conf_p,
                        p_err,
                    ],
                ),
            ),
            actions=enc_actions,
        )
        _open(enc_dlg, page)

    async def _share_to_google_drive(_e: ft.ControlEvent) -> None:
        import asyncio

        try:
            data, is_enc = await asyncio.to_thread(auto_backup.build_backup_payload)
            fname = exporter.default_full_backup_filename()
            if native_svc is not None and hasattr(native_svc, "share_backup_file"):
                ok = await native_svc.share_backup_file(
                    fname,
                    data.decode("utf-8"),
                    t("settings.autobackup.share_chooser"),
                )
                if ok:
                    _toast(
                        page,
                        t("settings.autobackup.share_opened_enc") if is_enc
                        else t("settings.autobackup.share_opened"),
                    )
                    return
            # Desktop fallback: open Save dialog
            await _run_save(
                data,
                t("settings.export.dialog_title"),
                fname,
                "json",
                "settings.export.success",
            )
        except Exception as exc:  # noqa: BLE001
            _toast(page, t("settings.export.failed", err=exc), error=True)

    ab_enable_sw = ft.Switch(
        label=t("settings.autobackup.enable"),
        value=ab_state["cfg"].enabled,
        active_color=theme.PRIMARY,
        on_change=lambda e: _update_ab(enabled=bool(e.control.value)),
    )
    ab_dl_sw = ft.Switch(
        label=t("settings.autobackup.mirror_dl"),
        value=ab_state["cfg"].mirror_downloads,
        active_color=theme.PRIMARY,
        on_change=lambda e: _update_ab(mirror_downloads=bool(e.control.value)),
    )
    _refresh_ab_ui()
    _refresh_enc_badge()

    auto_backup_card = ft.Container(
        bgcolor=theme.SURFACE_ALT,
        border_radius=theme.RADIUS_MD,
        padding=ft.Padding.symmetric(horizontal=10, vertical=10),
        content=ft.Column(
            spacing=6,
            tight=True,
            controls=[
                ft.Text(t("settings.autobackup.heading"), size=13,
                        weight=ft.FontWeight.W_700, color=theme.PRIMARY),
                ab_enable_sw,
                ft.Text(t("settings.autobackup.freq_label"), size=11,
                        weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                freq_row,
                ab_dl_sw,
                enc_badge_txt,
                ft.Row(
                    controls=[
                        ft.OutlinedButton(
                            content=ft.Text(t("settings.backup.enc_btn"), size=12,
                                            weight=ft.FontWeight.W_600),
                            icon=ft.Icons.ENHANCED_ENCRYPTION_OUTLINED,
                            on_click=_open_enc_pwd_dialog,
                            expand=True,
                        ),
                    ],
                ),
                ab_status_txt,
                ft.Row(
                    controls=[
                        ft.FilledButton(
                            content=ft.Text(t("settings.autobackup.run_now"), size=12,
                                            weight=ft.FontWeight.W_600),
                            icon=ft.Icons.CLOUD_DONE_OUTLINED,
                            on_click=_run_ab_now,
                            expand=True,
                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                        ),
                    ],
                ),
                ft.Row(
                    controls=[
                        ft.FilledButton(
                            content=ft.Text(t("settings.autobackup.share_drive"), size=12,
                                            weight=ft.FontWeight.W_600),
                            icon=ft.Icons.ADD_TO_DRIVE,
                            on_click=_share_to_google_drive,
                            expand=True,
                            style=ft.ButtonStyle(bgcolor=theme.ACCENT),
                        ),
                    ],
                ),
                ft.Text(t("settings.autobackup.drivesync_tip"), size=11,
                        color=theme.TEXT_MUTED),
                ft.Text(t("settings.autobackup.snaps_heading"), size=11,
                        weight=ft.FontWeight.W_600, color=theme.TEXT_MUTED),
                snaps_col,
            ],
        ),
    )

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("settings.export.choice_title")),
        content=ft.Container(
            width=390,
            height=500,
            content=ft.Column(
                scroll=ft.ScrollMode.AUTO,
                spacing=theme.PAD_SM,
                controls=[
                    ft.Text(t("settings.export.choice_subtitle"),
                            size=12, color=theme.TEXT_MUTED),
                    auto_backup_card,
                    ft.Divider(height=1, color=theme.DIVIDER),
                    option_tile(
                        t("settings.backup.full_export"),
                        ft.Icons.BACKUP_OUTLINED,
                        export_full_backup,
                        trailing_icon=ft.Icons.DOWNLOAD_OUTLINED,
                        highlight=True,
                    ),
                    option_tile(
                        t("settings.backup.full_restore"),
                        ft.Icons.RESTORE_OUTLINED,
                        restore_full_backup,
                        trailing_icon=ft.Icons.UPLOAD_FILE_OUTLINED,
                        highlight=True,
                    ),
                    ft.Divider(height=1, color=theme.DIVIDER),
                    option_tile(t("settings.export.report_90d"),
                                ft.Icons.MEDICAL_INFORMATION_OUTLINED, export_report_90),
                    option_tile(t("settings.export.report_1y"),
                                ft.Icons.CALENDAR_MONTH_OUTLINED, export_report_1y),
                    option_tile(t("settings.export.hago_json"),
                                ft.Icons.MEDICATION_OUTLINED, export_hago_json),
                    option_tile(t("settings.export.full_csv"),
                                ft.Icons.TABLE_VIEW_OUTLINED, export_csv),
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("settings.dialog.medications.close"),
                          on_click=lambda e: _close(dialog, page)),
        ],
    )
    _open(dialog, page)


# =========================================================================
# Medication row & Add/Edit dialog (with TimePicker + Quick Presets!)
# =========================================================================
def _med_row(
    page: ft.Page,
    mid: int,
    name: str,
    dosage: str,
    sched: str,
    active: bool,
    reminder_on: bool,
    refresh,
) -> ft.Control:
    def edit_med(_: ft.ControlEvent) -> None:
        _med_form_dialog(
            page,
            on_save=refresh,
            med_id=mid,
            initial_name=name,
            initial_dosage=dosage,
            initial_sched=sched,
            initial_reminder_on=reminder_on,
        )

    def toggle_active(_: ft.ControlEvent) -> None:
        with get_session() as s:
            obj = s.get(Medication, mid)
            if obj is not None:
                obj.is_active = not obj.is_active
        refresh()

    def delete(_: ft.ControlEvent) -> None:
        with get_session() as s:
            obj = s.get(Medication, mid)
            if obj is not None:
                s.delete(obj)
        refresh()

    status_badge = ft.Container(
        padding=ft.Padding.symmetric(horizontal=8, vertical=2),
        border_radius=999,
        bgcolor=theme.SUCCESS if active else theme.DIVIDER,
        content=ft.Text(t("settings.med.active") if active
                        else t("settings.med.inactive"),
                        size=10, weight=ft.FontWeight.W_500,
                        color="#FFFFFF" if active else theme.TEXT_MUTED),
    )

    bell_icon = ft.Icon(
        ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED if (active and reminder_on)
        else ft.Icons.NOTIFICATIONS_OFF_OUTLINED,
        size=14,
        color=theme.PRIMARY if (active and reminder_on) else theme.TEXT_MUTED,
    )

    return ft.Container(
        bgcolor=theme.SURFACE_ALT,
        border_radius=theme.RADIUS_MD,
        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
        content=ft.Row(
            controls=[
                ft.Column(
                    expand=True, spacing=2, tight=True,
                    controls=[
                        ft.Row(controls=[
                            ft.Text(name, weight=ft.FontWeight.W_600,
                                    color=theme.TEXT),
                            status_badge,
                            bell_icon,
                        ], spacing=6),
                        ft.Text(f"{dosage} • {sched}",
                                size=12, color=theme.TEXT_MUTED),
                    ],
                ),
                ft.IconButton(
                    icon=ft.Icons.EDIT_OUTLINED,
                    icon_color=theme.PRIMARY,
                    tooltip=t("settings.med.edit_tooltip"),
                    on_click=edit_med,
                ),
                ft.IconButton(
                    icon=(ft.Icons.PAUSE_CIRCLE_OUTLINE if active
                          else ft.Icons.PLAY_CIRCLE_OUTLINE),
                    icon_color=theme.PRIMARY,
                    tooltip=(t("settings.med.deactivate_tooltip") if active
                             else t("settings.med.reactivate_tooltip")),
                    on_click=toggle_active,
                ),
                ft.IconButton(
                    icon=ft.Icons.DELETE_OUTLINE,
                    icon_color=theme.DANGER,
                    tooltip=t("settings.med.delete_tooltip"),
                    on_click=delete,
                ),
            ],
        ),
    )


def _is_valid_hhmm(val: str) -> bool:
    return reminders.parse_hhmm(val) is not None


def _med_form_dialog(
    page: ft.Page,
    on_save,
    med_id: Optional[int] = None,
    initial_name: str = "",
    initial_dosage: str = "",
    initial_sched: str = "",
    initial_reminder_on: bool = True,
) -> None:
    is_edit = med_id is not None
    name = ft.TextField(
        label=t("settings.dialog.med_form.name"),
        value=initial_name,
        border_radius=theme.RADIUS_MD,
        hint_text=t("settings.dialog.med_form.name_hint"),
    )
    dosage = ft.TextField(
        label=t("settings.dialog.med_form.dosage"),
        value=initial_dosage,
        border_radius=theme.RADIUS_MD,
        hint_text=t("settings.dialog.med_form.dosage_hint"),
    )
    sched = ft.TextField(
        label=t("settings.dialog.med_form.time"),
        value=initial_sched or "08:00",
        border_radius=theme.RADIUS_MD,
        hint_text=t("settings.dialog.med_form.time_hint"),
        expand=True,
    )
    reminder_sw = ft.Switch(
        label=t("settings.dialog.med_form.reminder_on"),
        value=initial_reminder_on,
        active_color=theme.PRIMARY,
    )
    err = ft.Text("", color=theme.DANGER, size=12)

    def _set_time_str(val: str) -> None:
        sched.value = val
        try:
            sched.update()
        except RuntimeError:
            pass

    def _open_time_picker(_e: ft.ControlEvent) -> None:
        cur_t = reminders.parse_hhmm(sched.value or "") or time(8, 0)

        def _on_picked(ev: ft.ControlEvent) -> None:
            v = ev.control.value
            if v is not None:
                _set_time_str(f"{v.hour:02d}:{v.minute:02d}")

        tp = ft.TimePicker(
            value=cur_t,
            help_text=t("settings.dialog.med_form.pick_time"),
            cancel_text=t("log.date.cancel"),
            confirm_text=t("log.date.confirm"),
            on_change=_on_picked,
        )
        page.show_dialog(tp)

    presets = [
        ("settings.dialog.med_form.preset_morn", "08:00"),
        ("settings.dialog.med_form.preset_noon", "12:30"),
        ("settings.dialog.med_form.preset_eve",  "18:00"),
        ("settings.dialog.med_form.preset_bed",  "22:00"),
    ]
    preset_row = ft.Row(
        spacing=6,
        wrap=True,
        controls=[
            ft.Container(
                padding=ft.Padding.symmetric(horizontal=9, vertical=5),
                border_radius=999,
                bgcolor=theme.SURFACE_ALT,
                ink=True,
                on_click=lambda _e, tm=tm_val: _set_time_str(tm),
                content=ft.Text(f"{t(lkey)} {tm_val}", size=11,
                                color=theme.PRIMARY, weight=ft.FontWeight.W_500),
            )
            for lkey, tm_val in presets
        ],
    )

    def save(_: ft.ControlEvent) -> None:
        n = (name.value or "").strip()
        d = (dosage.value or "").strip()
        s_val = (sched.value or "").strip()
        if not n or not d or not s_val:
            err.value = t("settings.dialog.med_form.error_required")
            err.update()
            return
        if not _is_valid_hhmm(s_val):
            err.value = t("settings.dialog.med_form.error_time")
            err.update()
            return
        saved_id = med_id
        with get_session() as ses:
            if is_edit:
                obj = ses.get(Medication, med_id)
                if obj is not None:
                    obj.name = n
                    obj.dosage = d
                    obj.schedule_time = s_val
            else:
                obj = Medication(name=n, dosage=d, schedule_time=s_val,
                                 is_active=True)
                ses.add(obj)
                ses.flush()
                saved_id = obj.id
        if saved_id is not None:
            reminders.set_med_reminder_enabled(saved_id, bool(reminder_sw.value))
        _close(dialog, page)
        on_save()

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(
            t("settings.dialog.med_form.title_edit") if is_edit
            else t("settings.dialog.med_form.title_add")
        ),
        content=ft.Container(
            width=360,
            content=ft.Column(
                tight=True, spacing=theme.PAD_SM,
                controls=[
                    name,
                    dosage,
                    ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            sched,
                            ft.IconButton(
                                icon=ft.Icons.ACCESS_TIME,
                                icon_color=theme.PRIMARY,
                                tooltip=t("settings.dialog.med_form.pick_time"),
                                on_click=_open_time_picker,
                            ),
                        ],
                    ),
                    ft.Text(t("settings.dialog.med_form.presets"), size=11,
                            color=theme.TEXT_MUTED),
                    preset_row,
                    reminder_sw,
                    err,
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("wisdom.cancel"),
                          on_click=lambda e: _close(dialog, page)),
            ft.FilledButton(t("wisdom.save"), on_click=save,
                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY)),
        ],
    )
    _open(dialog, page)


# =========================================================================
# Clean up old data (> 1 year) dialog
# =========================================================================
def _cleanup_old_data_dialog(
    page: ft.Page,
    on_cleaned: Optional[Callable[[], None]] = None,
) -> None:
    summary = maintenance.preview_old_data(days=365)
    native_svc = native_bridge.get_native_service(page)
    state = {
        "include_dispensing": False,
        "backup_first": True,
        "busy": False,
    }

    status_txt = ft.Text("", size=12, weight=ft.FontWeight.W_600, color=theme.PRIMARY)

    def _selected_count() -> int:
        return summary.daily_logs_total + (
            summary.dispensing_records if state["include_dispensing"] else 0
        )

    confirm_btn = ft.FilledButton(
        content=ft.Text(t("settings.cleanup.confirm_btn"), weight=ft.FontWeight.W_600),
        icon=ft.Icons.DELETE_SWEEP_OUTLINED,
        disabled=(_selected_count() == 0),
        style=ft.ButtonStyle(bgcolor=theme.DANGER),
    )

    def _refresh_btn() -> None:
        confirm_btn.disabled = state["busy"] or (_selected_count() == 0)
        try:
            confirm_btn.update()
        except RuntimeError:
            pass

    disp_cb = ft.Checkbox(
        value=False,
        fill_color=theme.PRIMARY,
        disabled=(summary.dispensing_records == 0),
        on_change=lambda e: (
            state.__setitem__("include_dispensing", bool(e.control.value)),
            _refresh_btn(),
        ),
    )
    backup_cb = ft.Checkbox(
        value=True,
        fill_color=theme.PRIMARY,
        on_change=lambda e: state.__setitem__("backup_first", bool(e.control.value)),
    )

    async def _on_confirm(_e: ft.ControlEvent) -> None:
        import asyncio

        if state["busy"] or _selected_count() == 0:
            return
        state["busy"] = True
        _refresh_btn()

        if state["backup_first"]:
            status_txt.value = t("settings.cleanup.backing_up")
            try:
                status_txt.update()
            except RuntimeError:
                pass
            try:
                await auto_backup.run_auto_backup_async(
                    force=True,
                    trigger="pre_cleanup",
                    native_service=native_svc,
                )
            except Exception as exc:  # noqa: BLE001
                state["busy"] = False
                status_txt.value = t("settings.export.failed", err=exc)
                status_txt.color = theme.DANGER
                try:
                    status_txt.update()
                except RuntimeError:
                    pass
                _refresh_btn()
                return

        status_txt.value = t("settings.cleanup.deleting")
        try:
            status_txt.update()
        except RuntimeError:
            pass

        try:
            res = await asyncio.to_thread(
                maintenance.purge_old_data,
                365,
                bool(state["include_dispensing"]),
            )
        except Exception as exc:  # noqa: BLE001
            state["busy"] = False
            status_txt.value = str(exc)
            status_txt.color = theme.DANGER
            try:
                status_txt.update()
            except RuntimeError:
                pass
            _refresh_btn()
            return

        _close(dialog, page)
        _toast(
            page,
            t(
                "settings.cleanup.done",
                total=res.total_deleted,
                cutoff=res.cutoff_date.isoformat(),
            ),
        )
        if on_cleaned is not None:
            on_cleaned()

    confirm_btn.on_click = _on_confirm

    if summary.grand_total == 0:
        preview_box = ft.Container(
            bgcolor="#E9F6F2",
            border_radius=theme.RADIUS_MD,
            padding=theme.PAD_MD,
            content=ft.Text(
                t("settings.cleanup.none_found", cutoff=summary.cutoff_date.isoformat()),
                size=12,
                weight=ft.FontWeight.W_600,
                color="#267365",
            ),
        )
    else:
        preview_box = ft.Container(
            bgcolor=theme.SURFACE_ALT,
            border_radius=theme.RADIUS_MD,
            padding=theme.PAD_MD,
            content=ft.Column(
                spacing=4,
                tight=True,
                controls=[
                    ft.Text(
                        t("settings.cleanup.found_header", cutoff=summary.cutoff_date.isoformat()),
                        size=12,
                        weight=ft.FontWeight.W_700,
                        color=theme.PRIMARY,
                    ),
                    ft.Text(
                        t("settings.cleanup.count_moods", n=summary.mood_logs),
                        size=12, color=theme.TEXT,
                    ),
                    ft.Text(
                        t("settings.cleanup.count_med_logs", n=summary.medication_logs),
                        size=12, color=theme.TEXT,
                    ),
                    ft.Text(
                        t("settings.cleanup.count_se", n=summary.side_effect_logs),
                        size=12, color=theme.TEXT,
                    ),
                    ft.Text(
                        t("settings.cleanup.count_disp", n=summary.dispensing_records),
                        size=12, color=theme.TEXT_MUTED,
                    ),
                ],
            ),
        )

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("settings.cleanup.title")),
        content=ft.Container(
            width=370,
            content=ft.Column(
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                spacing=theme.PAD_SM,
                controls=[
                    ft.Text(t("settings.cleanup.desc"), size=12, color=theme.TEXT_MUTED),
                    preview_box,
                    ft.Row(
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            disp_cb,
                            ft.Text(
                                t("settings.cleanup.include_disp", n=summary.dispensing_records),
                                size=12, color=theme.TEXT, expand=True,
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            backup_cb,
                            ft.Text(
                                t("settings.cleanup.backup_first"),
                                size=12, color=theme.TEXT, expand=True,
                            ),
                        ],
                    ),
                    ft.Text(t("settings.cleanup.safe_note"), size=11,
                            color=theme.PRIMARY, italic=True),
                    status_txt,
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("wisdom.cancel"), on_click=lambda _e: _close(dialog, page)),
            confirm_btn,
        ],
    )
    _open(dialog, page)


# =========================================================================
# PIN, Language, HK Resources dialogs
# =========================================================================
def _pin_dialog(page: ft.Page) -> None:
    has_pin = pin.is_pin_set()
    native_svc = native_bridge.get_native_service(page)
    title = ft.Text(t("settings.dialog.pin.title.change") if has_pin
                    else t("settings.dialog.pin.title.set"))

    current_field = ft.TextField(
        label=t("settings.dialog.pin.current"),
        password=True, can_reveal_password=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        border_radius=theme.RADIUS_MD, visible=has_pin,
    )
    new_field = ft.TextField(
        label=t("settings.dialog.pin.new"),
        password=True, can_reveal_password=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        border_radius=theme.RADIUS_MD,
    )
    confirm_field = ft.TextField(
        label=t("settings.dialog.pin.confirm"),
        password=True, can_reveal_password=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        border_radius=theme.RADIUS_MD,
    )
    err = ft.Text("", color=theme.DANGER, size=12, weight=ft.FontWeight.W_600)
    sec_msg = ft.Text("", color=theme.SUCCESS, size=11, weight=ft.FontWeight.W_600)

    def _safe_upd(*ctls: ft.Control) -> None:
        for c in ctls:
            try:
                c.update()
            except RuntimeError:
                pass

    async def _on_toggle_bio(e: ft.ControlEvent) -> None:
        want_on = bool(e.control.value)
        if not want_on:
            pin.set_biometric_enabled(False)
            sec_msg.value = t("settings.security.bio_off")
            sec_msg.color = theme.TEXT_MUTED
            _safe_upd(sec_msg)
            return
        if not pin.is_pin_set():
            e.control.value = False
            err.value = t("settings.security.bio_need_pin")
            _safe_upd(e.control, err)
            return
        if native_svc is None:
            e.control.value = False
            err.value = t("settings.security.bio_mobile_only")
            _safe_upd(e.control, err)
            return
        try:
            avail = await native_svc.can_biometric()
        except Exception:  # noqa: BLE001
            avail = False
        if not avail:
            e.control.value = False
            err.value = t("settings.security.bio_not_enrolled")
            _safe_upd(e.control, err)
            return
        res = await native_svc.authenticate_biometric(
            title=t("settings.security.bio_verify_title"),
            subtitle=t("settings.security.bio_verify_sub"),
            cancel_text=t("wisdom.cancel"),
        )
        if res.get("ok"):
            pin.set_biometric_enabled(True)
            err.value = ""
            sec_msg.value = t("settings.security.bio_on")
            sec_msg.color = theme.SUCCESS
            _safe_upd(err, sec_msg)
        else:
            e.control.value = False
            err.value = res.get("message") or t("app.unlock.bio_failed")
            _safe_upd(e.control, err)

    def _on_toggle_autolock(e: ft.ControlEvent) -> None:
        pin.set_autolock_enabled(bool(e.control.value))

    async def _on_toggle_privacy(e: ft.ControlEvent) -> None:
        enabled = bool(e.control.value)
        pin.set_privacy_screen_enabled(enabled)
        if native_svc is not None:
            try:
                await native_svc.set_privacy_screen(enabled)
            except Exception:  # noqa: BLE001
                pass
        sec_msg.value = (
            t("settings.security.privacy_on") if enabled
            else t("settings.security.privacy_off")
        )
        sec_msg.color = theme.PRIMARY if enabled else theme.TEXT_MUTED
        _safe_upd(sec_msg)

    bio_sw = ft.Switch(
        label=t("settings.security.bio_label"),
        value=pin.is_biometric_enabled(),
        active_color=theme.PRIMARY,
        on_change=_on_toggle_bio,
    )
    autolock_sw = ft.Switch(
        label=t("settings.security.autolock_label"),
        value=pin.is_autolock_enabled(),
        active_color=theme.PRIMARY,
        on_change=_on_toggle_autolock,
    )
    privacy_sw = ft.Switch(
        label=t("settings.security.privacy_label"),
        value=pin.is_privacy_screen_enabled(),
        active_color=theme.PRIMARY,
        on_change=_on_toggle_privacy,
    )

    def save(_: ft.ControlEvent) -> None:
        new_val = (new_field.value or "").strip()
        conf_val = (confirm_field.value or "").strip()
        # Allow closing cleanly if user only toggled security switches without changing PIN
        if has_pin and not new_val and not conf_val and not (current_field.value or "").strip():
            _close(dialog, page)
            return
        if has_pin:
            cur = (current_field.value or "").strip()
            ok, rem, cd = pin.verify_pin_detailed(cur)
            if not ok:
                err.value = (
                    t("app.unlock.locked_out", secs=cd) if cd > 0
                    else t("settings.dialog.pin.error.current")
                )
                _safe_upd(err)
                return
        if not (4 <= len(new_val) <= 6) or not new_val.isdigit():
            err.value = t("settings.dialog.pin.error.length")
            _safe_upd(err)
            return
        if new_val != conf_val:
            err.value = t("settings.dialog.pin.error.match")
            _safe_upd(err)
            return
        pin.set_pin(new_val)
        _close(dialog, page)
        _toast(page, t("settings.security.pin_saved"))

    def remove_pin(_: ft.ControlEvent) -> None:
        cur = (current_field.value or "").strip()
        if has_pin and not pin.verify_pin(cur):
            err.value = t("settings.dialog.pin.error.current")
            _safe_upd(err)
            return
        pin.clear_pin()
        _close(dialog, page)
        _toast(page, t("settings.security.pin_removed"))

    actions = [ft.TextButton(t("settings.dialog.pin.cancel"),
                             on_click=lambda e: _close(dialog, page))]
    if has_pin:
        actions.append(ft.TextButton(t("settings.dialog.pin.remove"),
                                     on_click=remove_pin,
                                     style=ft.ButtonStyle(color=theme.DANGER)))
    actions.append(ft.FilledButton(t("settings.dialog.pin.save"),
                                   on_click=save,
                                   style=ft.ButtonStyle(bgcolor=theme.PRIMARY)))

    dialog = ft.AlertDialog(
        modal=True, title=title,
        content=ft.Container(
            width=370,
            height=450,
            content=ft.Column(
                scroll=ft.ScrollMode.AUTO,
                spacing=theme.PAD_SM,
                controls=[
                    ft.Text(t("settings.security.pin_hint"), size=11,
                            color=theme.TEXT_MUTED),
                    current_field,
                    new_field,
                    confirm_field,
                    err,
                    ft.Divider(height=1, color=theme.DIVIDER),
                    ft.Text(t("settings.security.extra_heading"), size=12,
                            weight=ft.FontWeight.W_700, color=theme.PRIMARY),
                    bio_sw,
                    autolock_sw,
                    privacy_sw,
                    ft.Text(t("settings.security.privacy_hint"), size=11,
                            color=theme.TEXT_MUTED),
                    sec_msg,
                ],
            ),
        ),
        actions=actions,
    )
    _open(dialog, page)


def _language_dialog(page: ft.Page) -> None:
    current = get_language()
    state = {"choice": current}

    def make_radio(code: str) -> ft.Control:
        def on_click(_e):
            state["choice"] = code
            body.controls.clear()
            body.controls.extend(_radio_rows())
            body.update()
        is_selected = state["choice"] == code
        return ft.Container(
            bgcolor=theme.SURFACE_ALT if is_selected else theme.SURFACE,
            border=ft.Border.all(2 if is_selected else 1,
                                 theme.PRIMARY if is_selected else theme.DIVIDER),
            border_radius=theme.RADIUS_MD,
            padding=theme.PAD_MD,
            ink=True,
            on_click=on_click,
            content=ft.Row(
                controls=[
                    ft.Icon(
                        ft.Icons.RADIO_BUTTON_CHECKED if is_selected
                        else ft.Icons.RADIO_BUTTON_UNCHECKED,
                        color=theme.PRIMARY if is_selected else theme.TEXT_MUTED,
                    ),
                    ft.Text(LANG_NAMES[code], size=14,
                            weight=(ft.FontWeight.W_600 if is_selected
                                    else ft.FontWeight.W_500),
                            color=theme.TEXT),
                ],
                spacing=12,
            ),
        )

    def _radio_rows() -> list[ft.Control]:
        return [make_radio(LANG_EN), make_radio(LANG_ZH)]

    body = ft.Column(spacing=theme.PAD_SM, tight=True,
                     controls=_radio_rows())

    async def save(_e: ft.ControlEvent) -> None:
        chosen = state["choice"]
        _close(dialog, page)
        if chosen == current:
            return
        import asyncio
        await asyncio.sleep(0.05)
        set_language(chosen)

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("settings.dialog.language.title")),
        content=ft.Container(
            width=320,
            content=ft.Column(
                tight=True, spacing=theme.PAD_SM,
                controls=[
                    ft.Text(t("settings.dialog.language.subtitle"),
                            color=theme.TEXT_MUTED, size=12),
                    body,
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("wisdom.cancel"),
                          on_click=lambda e: _close(dialog, page)),
            ft.FilledButton(t("wisdom.save"), on_click=save,
                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY)),
        ],
    )
    _open(dialog, page)


def _resources_dialog(page: ft.Page) -> None:
    launcher = _get_or_create_service(page, ft.UrlLauncher)
    lang = get_language()

    def make_opener(url: str):
        async def _handler(_e: ft.ControlEvent) -> None:
            try:
                await launcher.launch_url(url)
            except Exception as exc:  # noqa: BLE001
                _toast(page, t("settings.resources.error", err=exc), error=True)
        return _handler

    def resource_row(r) -> ft.Control:
        name, detail = hk_resources.localized(r, lang)
        actions = []
        if r.phone:
            actions.append(ft.IconButton(
                icon=ft.Icons.CALL, icon_color=theme.SUCCESS,
                tooltip=t("settings.resources.call_tooltip", phone=r.phone),
                on_click=make_opener(f"tel:{r.phone}"),
            ))
        if r.url:
            actions.append(ft.IconButton(
                icon=ft.Icons.OPEN_IN_NEW, icon_color=theme.PRIMARY,
                tooltip=t("settings.resources.web_tooltip"),
                on_click=make_opener(r.url),
            ))
        return ft.Container(
            bgcolor=theme.SURFACE_ALT,
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.symmetric(horizontal=12, vertical=10),
            content=ft.Row(
                controls=[
                    ft.Column(
                        expand=True, spacing=2, tight=True,
                        controls=[
                            ft.Text(name, weight=ft.FontWeight.W_600,
                                    color=theme.TEXT, size=13),
                            ft.Text(detail, size=11, color=theme.TEXT_MUTED),
                            ft.Text(r.phone if r.phone else "",
                                    size=11, color=theme.PRIMARY,
                                    visible=bool(r.phone)),
                        ],
                    ),
                    *actions,
                ],
            ),
        )

    def section(header: str, items) -> ft.Control:
        return ft.Column(
            spacing=theme.PAD_SM, tight=True,
            controls=[
                ft.Text(header.upper(), size=11, weight=ft.FontWeight.W_600,
                        color=theme.PRIMARY),
                *[resource_row(r) for r in items],
                ft.Container(height=theme.PAD_SM),
            ],
        )

    body = ft.Column(
        scroll=ft.ScrollMode.AUTO,
        controls=[
            ft.Container(
                bgcolor="#FDECEA", padding=theme.PAD_MD,
                border_radius=theme.RADIUS_MD,
                content=ft.Text(t("settings.resources.warning"),
                                color=theme.DANGER,
                                weight=ft.FontWeight.W_600, size=12),
            ),
            ft.Container(height=theme.PAD_SM),
            section(t("settings.resources.section.hotlines"),
                    hk_resources.HOTLINES),
            section(t("settings.resources.section.hospitals"),
                    hk_resources.HOSPITALS),
            section(t("settings.resources.section.online"),
                    hk_resources.ONLINE_INFO),
        ],
    )

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("settings.resources.title")),
        content=ft.Container(width=440, height=500, content=body),
        actions=[ft.TextButton(t("settings.resources.close"),
                               on_click=lambda e: _close(dialog, page))],
    )
    _open(dialog, page)


def _toast(page: ft.Page, msg: str, error: bool = False) -> None:
    sb = ft.SnackBar(
        content=ft.Text(msg, color="#FFFFFF"),
        bgcolor=theme.DANGER if error else theme.SUCCESS,
    )
    page.show_dialog(sb)
