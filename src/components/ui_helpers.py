"""Shared Flet UI helpers & reusable layout primitives for InnerCompass."""
from __future__ import annotations

from typing import TypeVar

import flet as ft

from utils import theme

T = TypeVar("T")


def get_or_create_service(page: ft.Page, cls: type[T]) -> T:
    """Return an existing Flet page service of type ``cls`` or register a new one."""
    for svc in page.services:
        if isinstance(svc, cls):
            return svc
    inst = cls()
    page.services.append(inst)
    return inst


def get_or_create_ocr_service(page: ft.Page):
    """Return the mounted ``MlKitOcr`` native bridge service if installed."""
    try:
        from flet_mlkit_ocr import MlKitOcr
    except ImportError:
        return None
    for svc in page.services:
        if isinstance(svc, MlKitOcr):
            return svc
    ocr = MlKitOcr()
    page.services.append(ocr)
    return ocr


def open_dialog(dialog: ft.AlertDialog, page: ft.Page) -> None:
    """Display an ``AlertDialog`` using Flet 0.84+ ``page.show_dialog``."""
    page.show_dialog(dialog)


def close_dialog(dialog: ft.AlertDialog, page: ft.Page) -> None:
    """Close an open ``AlertDialog`` safely."""
    dialog.open = False
    page.update()


def toast(page: ft.Page, message: str) -> None:
    """Show a non-blocking SnackBar toast message."""
    sb = ft.SnackBar(content=ft.Text(message, color=theme.TEXT), bgcolor=theme.SURFACE)
    page.overlay.append(sb)
    sb.open = True
    page.update()


def safe_update(ctl: ft.Control) -> None:
    """Call ``ctl.update()`` ignoring unmounted-control RuntimeErrors."""
    try:
        ctl.update()
    except RuntimeError:
        pass


def section_title(text: str) -> ft.Control:
    """Consistent bold section header label used across views."""
    return ft.Text(text, size=14, weight=ft.FontWeight.W_600, color=theme.TEXT)


def settings_row(title: str, subtitle: str, icon, on_click) -> ft.Control:
    """Clickable Settings list card with leading icon and trailing chevron."""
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
                    spacing=2,
                    expand=True,
                    controls=[
                        ft.Text(title, weight=ft.FontWeight.W_500, color=theme.TEXT),
                        ft.Text(subtitle, size=12, color=theme.TEXT_MUTED),
                    ],
                ),
                ft.Icon(ft.Icons.CHEVRON_RIGHT, color=theme.TEXT_MUTED),
            ],
        ),
    )
