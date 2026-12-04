"""Wisdom Vault — browsable + searchable reference library with My Meds auto-matching."""
from __future__ import annotations

import asyncio
import flet as ft

from database import get_session
from models import Medication, WisdomEntry, search_wisdom
from utils import med_knowledge, theme
from utils.i18n import t


def build(page: ft.Page) -> ft.Control:
    state: dict = {
        "filter": "all",  # "my_meds" | "all" | "medication" | "other"
        "syncing": False,
    }

    query_field = ft.TextField(
        hint_text=t("wisdom.search.hint"),
        prefix_icon=ft.Icons.SEARCH,
        border_radius=theme.RADIUS_MD,
        filled=True,
        fill_color=theme.SURFACE,
        on_change=lambda _e: refresh(),
    )

    filter_row = ft.Row(spacing=6, scroll=ft.ScrollMode.AUTO)
    sync_status = ft.Text("", size=12, weight=ft.FontWeight.W_600, color=theme.PRIMARY, visible=False)
    results_column = ft.Column(spacing=8, scroll=ft.ScrollMode.AUTO, expand=True)

    def _active_med_names() -> list[str]:
        with get_session() as s:
            return [
                m.name
                for m in s.query(Medication)
                .filter(Medication.is_active.is_(True))
                .all()
            ]

    def load_entries() -> tuple[list[tuple[int, str, str, str, bool]], list[str]]:
        q = (query_field.value or "").strip()
        active_meds = _active_med_names()
        with get_session() as s:
            if q:
                rows = search_wisdom(s, q, limit=100)
            else:
                rows = (
                    s.query(WisdomEntry)
                    .order_by(WisdomEntry.category, WisdomEntry.title)
                    .all()
                )
            raw = [(e.id, e.title, e.category, e.content) for e in rows]

        enriched: list[tuple[int, str, str, str, bool]] = []
        for eid, title, cat, content in raw:
            is_mine = med_knowledge.entry_matches_active_meds(title, content, active_meds)
            flt = state["filter"]
            if flt == "my_meds" and not is_mine:
                continue
            if flt == "medication" and "med" not in cat.lower() and "藥" not in cat:
                continue
            if flt == "other" and ("med" in cat.lower() or "藥" in cat):
                continue
            enriched.append((eid, title, cat, content, is_mine))

        # Always pin articles matching the user's active medications to the top!
        enriched.sort(key=lambda item: (0 if item[4] else 1, item[2].lower(), item[1].lower()))
        return enriched, active_meds

    def _render_filters() -> None:
        filter_row.controls.clear()
        specs = [
            ("my_meds",    "wisdom.filter.my_meds"),
            ("all",        "wisdom.filter.all"),
            ("medication", "wisdom.filter.medication"),
            ("other",      "wisdom.filter.other"),
        ]
        for key, lkey in specs:
            active = state["filter"] == key
            filter_row.controls.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=11, vertical=6),
                    border_radius=999,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE,
                    border=ft.Border.all(1, theme.PRIMARY if active else theme.DIVIDER),
                    ink=True,
                    on_click=lambda _e, k=key: _set_filter(k),
                    content=ft.Text(
                        t(lkey),
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )

    def _set_filter(k: str) -> None:
        state["filter"] = k
        _render_filters()
        refresh()
        try:
            filter_row.update()
        except RuntimeError:
            pass

    async def _on_sync_med_articles(_e: ft.ControlEvent) -> None:
        if state["syncing"]:
            return
        state["syncing"] = True
        sync_status.value = t("wisdom.sync_busy")
        sync_status.color = theme.PRIMARY
        sync_status.visible = True
        try:
            sync_status.update()
        except RuntimeError:
            pass

        try:
            added = await asyncio.to_thread(
                med_knowledge.sync_wisdom_for_medications,
                None,
                True,
            )
        except Exception:  # noqa: BLE001
            added = []

        state["syncing"] = False
        if added:
            sync_status.value = t("wisdom.sync_done", n=len(added))
            sync_status.color = theme.SUCCESS
            state["filter"] = "my_meds"
            _render_filters()
        else:
            sync_status.value = t("wisdom.sync_none")
            sync_status.color = theme.TEXT_MUTED
        refresh()
        for ctl in (sync_status, filter_row):
            try:
                ctl.update()
            except RuntimeError:
                pass

    def entry_card(
        eid: int,
        title: str,
        category: str,
        content: str,
        is_mine: bool,
    ) -> ft.Control:
        body = ft.Text(
            content,
            size=13,
            weight=ft.FontWeight.W_500,
            color=theme.TEXT,
            selectable=True,
        )
        expanded = {"open": False}

        def toggle(_: ft.ControlEvent) -> None:
            expanded["open"] = not expanded["open"]
            body_container.visible = expanded["open"]
            chevron.name = (
                ft.Icons.EXPAND_LESS if expanded["open"] else ft.Icons.EXPAND_MORE
            )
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

        meta_chips: list[ft.Control] = [
            ft.Text(
                category.upper(),
                size=10,
                weight=ft.FontWeight.W_600,
                color=theme.PRIMARY,
            ),
        ]
        if is_mine:
            meta_chips.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=7, vertical=1),
                    border_radius=999,
                    bgcolor="#E5F4F0",
                    content=ft.Text(
                        t("wisdom.badge.my_med"),
                        size=10,
                        weight=ft.FontWeight.W_700,
                        color="#267365",
                    ),
                )
            )

        card = ft.Container(
            bgcolor=theme.SURFACE,
            border_radius=theme.RADIUS_MD,
            border=(ft.Border.all(1.5, theme.ACCENT) if is_mine else None),
            padding=theme.PAD_MD,
            content=ft.Column(
                spacing=4,
                controls=[
                    ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                expand=True,
                                spacing=3,
                                tight=True,
                                controls=[
                                    ft.Text(
                                        title,
                                        weight=ft.FontWeight.W_700,
                                        color=theme.TEXT,
                                        size=14,
                                    ),
                                    ft.Row(
                                        spacing=6,
                                        wrap=True,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        controls=meta_chips,
                                    ),
                                ],
                            ),
                            ft.IconButton(
                                icon=ft.Icons.DELETE_OUTLINE,
                                icon_color=theme.TEXT_MUTED,
                                tooltip=t("wisdom.delete_tooltip"),
                                on_click=delete,
                            ),
                            ft.Container(
                                ink=True,
                                padding=6,
                                border_radius=20,
                                on_click=toggle,
                                content=chevron,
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
        title_input = ft.TextField(
            label=t("wisdom.add.title_field"),
            border_radius=theme.RADIUS_MD,
        )
        category_input = ft.TextField(
            label=t("wisdom.add.category_field"),
            border_radius=theme.RADIUS_MD,
            hint_text=t("wisdom.add.category_hint"),
        )
        content_input = ft.TextField(
            label=t("wisdom.add.content_field"),
            multiline=True,
            min_lines=4,
            max_lines=10,
            border_radius=theme.RADIUS_MD,
        )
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
                    spacing=theme.PAD_SM,
                    tight=True,
                    controls=[title_input, category_input, content_input, err],
                ),
            ),
            actions=[
                ft.TextButton(t("wisdom.cancel"), on_click=close_dialog),
                ft.FilledButton(
                    t("wisdom.save"),
                    on_click=save_new,
                    style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                ),
            ],
        )
        page.show_dialog(dialog)

    def refresh() -> None:
        rows, _ = load_entries()
        results_column.controls.clear()
        if not rows:
            results_column.controls.append(
                ft.Container(
                    padding=theme.PAD_LG,
                    content=ft.Text(
                        t("wisdom.empty"),
                        color=theme.TEXT_MUTED,
                        italic=True,
                    ),
                )
            )
        else:
            for r in rows:
                results_column.controls.append(entry_card(*r))
        try:
            results_column.update()
        except RuntimeError:
            pass

    _render_filters()
    for r in load_entries()[0]:
        results_column.controls.append(entry_card(*r))

    return ft.Container(
        padding=theme.PAD_LG,
        content=ft.Column(
            spacing=theme.PAD_SM,
            expand=True,
            controls=[
                ft.Row(
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            t("wisdom.title"),
                            size=24,
                            weight=ft.FontWeight.W_700,
                            color=theme.TEXT,
                            expand=True,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.ADD_CIRCLE,
                            icon_color=theme.PRIMARY,
                            icon_size=30,
                            tooltip=t("wisdom.add.tooltip"),
                            on_click=open_add,
                        ),
                    ],
                ),
                ft.Row(
                    controls=[
                        ft.OutlinedButton(
                            content=ft.Text(
                                t("wisdom.sync_btn"),
                                size=12,
                                weight=ft.FontWeight.W_600,
                            ),
                            icon=ft.Icons.AUTO_AWESOME,
                            on_click=_on_sync_med_articles,
                            expand=True,
                        ),
                    ],
                ),
                sync_status,
                query_field,
                filter_row,
                ft.Container(expand=True, content=results_column),
            ],
        ),
    )
