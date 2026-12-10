"""Encrypted Backup, Restore, Share to Google Drive & Clinical Export dialog."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

import flet as ft

from components.ui_helpers import (
    close_dialog as _close,
    get_or_create_service as _get_or_create_service,
    open_dialog as _open,
    toast as _toast,
)
from utils import auto_backup, backup_crypto, exporter, native_bridge, theme
from utils.i18n import t


def open_export_dialog(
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
