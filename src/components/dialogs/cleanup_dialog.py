"""Clean Up Data Older Than 1 Year dialog with safety backup & SQLite VACUUM."""
from __future__ import annotations

from typing import Callable, Optional

import flet as ft

from components.ui_helpers import (
    close_dialog as _close,
    open_dialog as _open,
    toast as _toast,
)
from utils import auto_backup, maintenance, native_bridge, theme
from utils.i18n import t


def open_cleanup_old_data_dialog(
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
