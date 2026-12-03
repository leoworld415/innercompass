"""Wisdom Vault — browsable + searchable reference library."""
from __future__ import annotations

import flet as ft

from database import get_session
from models import WisdomEntry, search_wisdom
from utils import theme
from utils.i18n import t


def build(page: ft.Page) -> ft.Control:

    query_field = ft.TextField(
        hint_text=t("wisdom.search.hint"),
        prefix_icon=ft.Icons.SEARCH,
        border_radius=theme.RADIUS_MD,
        filled=True,
        fill_color=theme.SURFACE,
        on_change=lambda e: refresh(),
    )

    results_column = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO,
                               expand=True)

    def load_entries() -> list[tuple[int, str, str, str]]:
        q = (query_field.value or "").strip()
        with get_session() as s:
            if q:
                rows = search_wisdom(s, q, limit=100)
            else:
                rows = (s.query(WisdomEntry)
                        .order_by(WisdomEntry.category, WisdomEntry.title)
                        .all())
            return [(e.id, e.title, e.category, e.content) for e in rows]

    def entry_card(eid: int, title: str, category: str,
                   content: str) -> ft.Control:
        body = ft.Text(content, size=13, color=theme.TEXT,
                       selectable=True)
        expanded = {"open": False}

        def toggle(_: ft.ControlEvent) -> None:
            expanded["open"] = not expanded["open"]
            body_container.visible = expanded["open"]
            chevron.name = (ft.Icons.EXPAND_LESS if expanded["open"]
                            else ft.Icons.EXPAND_MORE)
            card.update()

        def delete(_: ft.ControlEvent) -> None:
            with get_session() as s:
                obj = s.get(WisdomEntry, eid)
                if obj:
                    s.delete(obj)
            refresh()

        chevron = ft.Icon(ft.Icons.EXPAND_MORE, color=theme.TEXT_MUTED)
        body_container = ft.Container(
            visible=False,
            padding=ft.Padding.only(top=theme.PAD_SM),
            content=body,
        )

        card = ft.Container(
            bgcolor=theme.SURFACE,
            border_radius=theme.RADIUS_MD,
            padding=theme.PAD_MD,
            content=ft.Column(
                spacing=4,
                controls=[
                    ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                expand=True, spacing=2, tight=True,
                                controls=[
                                    ft.Text(title, weight=ft.FontWeight.W_600,
                                            color=theme.TEXT, size=14),
                                    ft.Text(category.upper(), size=10,
                                            weight=ft.FontWeight.W_500,
                                            color=theme.PRIMARY),
                                ],
                            ),
                            ft.IconButton(
                                icon=ft.Icons.DELETE_OUTLINE,
                                icon_color=theme.TEXT_MUTED,
                                tooltip=t("wisdom.delete_tooltip"),
                                on_click=delete,
                            ),
                            ft.Container(
                                ink=True, padding=6, border_radius=20,
                                on_click=toggle, content=chevron,
                            ),
                        ],
                    ),
                    body_container,
                ],
            ),
        )
        card.on_click = toggle
        card.ink = True
        return card

    # --- Add-entry dialog ---------------------------------------------------
    def open_add(_: ft.ControlEvent) -> None:
        title_input = ft.TextField(label=t("wisdom.add.title_field"),
                                   border_radius=theme.RADIUS_MD)
        category_input = ft.TextField(label=t("wisdom.add.category_field"),
                                      border_radius=theme.RADIUS_MD,
                                      hint_text=t("wisdom.add.category_hint"))
        content_input = ft.TextField(label=t("wisdom.add.content_field"),
                                     multiline=True, min_lines=4, max_lines=10,
                                     border_radius=theme.RADIUS_MD)
        err = ft.Text("", color=theme.DANGER, size=12)

        def close_dialog(_: ft.ControlEvent | None = None) -> None:
            dialog.open = False
            page.update()

        def save_new(_: ft.ControlEvent) -> None:
            ti = (title_input.value or "").strip()
            c = (content_input.value or "").strip()
            cat = (category_input.value or "General").strip() or "General"
            if not ti or not c:
                err.value = t("wisdom.add.error_required")
                err.update()
                return
            with get_session() as s:
                s.add(WisdomEntry(title=ti, category=cat, content=c))
            close_dialog()
            refresh()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(t("wisdom.add.title")),
            content=ft.Container(
                width=420,
                content=ft.Column(
                    spacing=theme.PAD_SM, tight=True,
                    controls=[title_input, category_input, content_input, err],
                ),
            ),
            actions=[
                ft.TextButton(t("wisdom.cancel"), on_click=close_dialog),
                ft.FilledButton(t("wisdom.save"), on_click=save_new,
                                style=ft.ButtonStyle(bgcolor=theme.PRIMARY)),
            ],
        )
        page.show_dialog(dialog)

    def refresh() -> None:
        rows = load_entries()
        results_column.controls.clear()
        if not rows:
            results_column.controls.append(
                ft.Container(
                    padding=theme.PAD_LG,
                    content=ft.Text(t("wisdom.empty"),
                                    color=theme.TEXT_MUTED, italic=True),
                )
            )
        else:
            for r in rows:
                results_column.controls.append(entry_card(*r))
        try:
            results_column.update()
        except RuntimeError:
            pass

    for r in load_entries():
        results_column.controls.append(entry_card(*r))

    return ft.Container(
        padding=theme.PAD_LG,
        content=ft.Column(
            spacing=theme.PAD_MD,
            expand=True,
            controls=[
                ft.Row(
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(t("wisdom.title"), size=26,
                                weight=ft.FontWeight.W_600, color=theme.TEXT,
                                expand=True),
                        ft.IconButton(
                            icon=ft.Icons.ADD_CIRCLE,
                            icon_color=theme.PRIMARY,
                            icon_size=32,
                            tooltip=t("wisdom.add.tooltip"),
                            on_click=open_add,
                        ),
                    ],
                ),
                query_field,
                ft.Container(expand=True, content=results_column),
            ],
        ),
    )
