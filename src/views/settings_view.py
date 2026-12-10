"""Settings — medications, reminders, PIN lock, export & doctor reports, language, HK resources."""
from __future__ import annotations

from typing import Callable, Optional

import flet as ft

from components.dialogs.backup_dialog import open_export_dialog as _export_dialog
from components.dialogs.cleanup_dialog import (
    open_cleanup_old_data_dialog as _cleanup_old_data_dialog,
)
from components.dialogs.pin_dialog import open_pin_dialog as _pin_dialog
from components.dialogs.reminders_dialog import open_reminders_dialog as _reminders_dialog
from components.ui_helpers import (
    close_dialog as _close,
    get_or_create_service as _get_or_create_service,
    open_dialog as _open,
    settings_row as _row,
    toast as _toast,
)
from utils import hk_resources, theme
from utils.i18n import LANG_EN, LANG_NAMES, LANG_ZH, get_language, set_language, t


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
                ft.Text(
                    t("settings.title"),
                    size=26,
                    weight=ft.FontWeight.W_600,
                    color=theme.TEXT,
                ),
                _row(
                    t("settings.row.medications.title"),
                    t("settings.row.medications.subtitle"),
                    ft.Icons.MEDICATION,
                    open_meds,
                ),
                _row(
                    t("settings.row.hago_import.title"),
                    t("settings.row.hago_import.subtitle"),
                    ft.Icons.UPLOAD_FILE_OUTLINED,
                    open_hago_import,
                ),
                _row(
                    t("settings.row.reminders.title"),
                    t("settings.row.reminders.subtitle"),
                    ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED,
                    open_reminders,
                ),
                _row(
                    t("settings.row.pin.title"),
                    t("settings.row.pin.subtitle"),
                    ft.Icons.LOCK_OUTLINE,
                    open_pin,
                ),
                _row(
                    t("settings.row.export.title"),
                    t("settings.row.export.subtitle"),
                    ft.Icons.DOWNLOAD_OUTLINED,
                    open_export,
                ),
                _row(
                    t("settings.row.cleanup.title"),
                    t("settings.row.cleanup.subtitle"),
                    ft.Icons.CLEANING_SERVICES_OUTLINED,
                    open_cleanup,
                ),
                _row(
                    t("settings.row.language.title"),
                    t("settings.row.language.subtitle"),
                    ft.Icons.LANGUAGE,
                    open_language,
                ),
                _row(
                    t("settings.row.resources.title"),
                    t("settings.row.resources.subtitle"),
                    ft.Icons.LOCAL_HOSPITAL_OUTLINED,
                    open_resources,
                ),
                ft.Container(height=theme.PAD_MD),
                ft.Text(
                    t("settings.footer"),
                    size=12,
                    italic=True,
                    color=theme.TEXT_MUTED,
                ),
            ],
        ),
    )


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
