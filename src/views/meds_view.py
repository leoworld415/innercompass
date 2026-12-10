"""Medication Hub — HA-Go-inspired 3-tab medication & dispensing manager.

Three calm, familiar tabs:
1. **配藥紀錄 (Dispensing Records)** — clinic visit snapshots (date, clinic,
   drug cards with full instructions & Scheduled/PRN tags), previous/next
   navigation, and "+ Add Dispensing Record" (can snapshot current active meds
   or enter a new clinic prescription).
2. **我的藥物 (My Medications)** — manage active/inactive medications grouped
   into Scheduled (`定時服用`) and As-Needed (`需要時服用 PRN`), with quick
   time presets, native TimePicker, instructions, and per-med reminders.
3. **用藥進度 (Medication Progress)** — live today 1-tap check-off plus 30-day
   scheduled adherence % and PRN usage counts.
"""
from __future__ import annotations

import json
from datetime import date, time
from typing import Callable, Optional

import flet as ft

from database import get_session
from models import DispensingRecord, Medication
from utils import analytics, hago_importer, med_knowledge, native_bridge, reminders, theme
from utils.i18n import t


def open_med_hub_dialog(
    page: ft.Page,
    on_changed: Optional[Callable[[], None]] = None,
    initial_tab: str = "dispensing",
) -> None:
    """Open the 3-tab Medication Hub dialog (callable from Log or Settings)."""
    hub_state: dict = {
        "tab": initial_tab if initial_tab in ("dispensing", "meds", "progress") else "meds",
        "disp_idx": 0,  # 0 = latest dispensing record
    }

    tab_bar = ft.Row(spacing=6)
    body_host = ft.Container(expand=True)

    def _notify() -> None:
        if on_changed is not None:
            on_changed()

    def _close(_e=None) -> None:
        dlg.open = False
        page.update()

    def _refresh() -> None:
        _render_tabs()
        if hub_state["tab"] == "dispensing":
            body_host.content = _build_dispensing_tab()
        elif hub_state["tab"] == "meds":
            body_host.content = _build_meds_tab()
        else:
            body_host.content = _build_progress_tab()
        for ctl in (tab_bar, body_host):
            try:
                ctl.update()
            except RuntimeError:
                pass

    def _set_tab(k: str) -> None:
        hub_state["tab"] = k
        _refresh()

    def _render_tabs() -> None:
        tab_bar.controls.clear()
        specs = [
            ("dispensing", "medhub.tab.dispensing", ft.Icons.RECEIPT_LONG_OUTLINED),
            ("meds",       "medhub.tab.meds",       ft.Icons.MEDICATION_OUTLINED),
            ("progress",   "medhub.tab.progress",   ft.Icons.EVENT_AVAILABLE_OUTLINED),
        ]
        for key, lkey, icon in specs:
            active = hub_state["tab"] == key
            tab_bar.controls.append(
                ft.Container(
                    expand=True,
                    padding=ft.Padding.symmetric(horizontal=6, vertical=8),
                    border_radius=theme.RADIUS_MD,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE_ALT,
                    ink=True,
                    on_click=lambda _e, k=key: _set_tab(k),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=4,
                        controls=[
                            ft.Icon(icon, size=14,
                                    color="#FFFFFF" if active else theme.PRIMARY),
                            ft.Text(t(lkey), size=11, weight=ft.FontWeight.W_600,
                                    color="#FFFFFF" if active else theme.TEXT),
                        ],
                    ),
                )
            )

    # =====================================================================
    # TAB 1: DISPENSING RECORDS (配藥紀錄 — HA Go style)
    # =====================================================================
    def _build_dispensing_tab() -> ft.Control:
        with get_session() as s:
            recs = (
                s.query(DispensingRecord)
                .order_by(DispensingRecord.dispense_date.desc(), DispensingRecord.id.desc())
                .all()
            )
            records = [
                (r.id, r.dispense_date, r.clinic, r.items_json, r.notes)
                for r in recs
            ]

        def _open_add_disp(_e: ft.ControlEvent) -> None:
            _add_dispensing_dialog(
                page,
                on_save=lambda: (
                    hub_state.__setitem__("disp_idx", 0),
                    _refresh(),
                    _notify(),
                ),
            )

        def _open_import_hago(_e: ft.ControlEvent) -> None:
            open_hago_import_dialog(
                page,
                on_imported=lambda: (
                    hub_state.__setitem__("disp_idx", 0),
                    _refresh(),
                    _notify(),
                ),
            )

        top_bar = ft.Column(
            spacing=6,
            tight=True,
            controls=[
                ft.Row(
                    controls=[
                        ft.FilledButton(
                            content=ft.Text(t("hago.btn"), size=12, weight=ft.FontWeight.W_600),
                            icon=ft.Icons.UPLOAD_FILE_OUTLINED,
                            on_click=_open_import_hago,
                            expand=True,
                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                        ),
                    ],
                ),
                ft.Row(
                    controls=[
                        ft.OutlinedButton(
                            content=ft.Text(t("medhub.disp.add_btn"), size=12),
                            icon=ft.Icons.ADD,
                            on_click=_open_add_disp,
                            expand=True,
                        ),
                    ],
                ),
            ],
        )

        if not records:
            return ft.Column(
                spacing=theme.PAD_SM,
                controls=[
                    top_bar,
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=theme.PAD_LG,
                        alignment=ft.Alignment.CENTER,
                        content=ft.Text(
                            t("medhub.disp.empty"),
                            size=12, color=theme.TEXT_MUTED, italic=True,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ),
                ],
            )

        idx = max(0, min(hub_state["disp_idx"], len(records) - 1))
        hub_state["disp_idx"] = idx
        rec_id, d_date, clinic, items_json, rec_notes = records[idx]
        try:
            items = json.loads(items_json)
        except Exception:  # noqa: BLE001
            items = []

        # Prev = older record (idx + 1), Next = newer record (idx - 1), matching HA Go
        nav_row = ft.Row(
            spacing=8,
            controls=[
                ft.OutlinedButton(
                    content=ft.Text(t("medhub.disp.prev"), size=11),
                    disabled=(idx >= len(records) - 1),
                    expand=True,
                    on_click=lambda _e: (
                        hub_state.__setitem__("disp_idx", idx + 1),
                        _refresh(),
                    ),
                ),
                ft.OutlinedButton(
                    content=ft.Text(t("medhub.disp.next"), size=11),
                    disabled=(idx <= 0),
                    expand=True,
                    on_click=lambda _e: (
                        hub_state.__setitem__("disp_idx", idx - 1),
                        _refresh(),
                    ),
                ),
            ],
        )

        def _delete_rec(_e: ft.ControlEvent) -> None:
            with get_session() as s:
                obj = s.get(DispensingRecord, rec_id)
                if obj is not None:
                    s.delete(obj)
            hub_state["disp_idx"] = 0
            _refresh()

        header_card = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Column(
                    spacing=2, tight=True, expand=True,
                    controls=[
                        ft.Row(
                            spacing=6,
                            controls=[
                                ft.Text(
                                    d_date.strftime("%Y-%m-%d"),
                                    size=14, weight=ft.FontWeight.W_700,
                                    color=theme.DANGER,
                                ),
                                ft.Container(
                                    visible=(idx == 0),
                                    padding=ft.Padding.symmetric(horizontal=7, vertical=1),
                                    border_radius=999,
                                    bgcolor=theme.SURFACE_ALT,
                                    content=ft.Text(
                                        t("medhub.disp.latest_badge"),
                                        size=9, weight=ft.FontWeight.W_600,
                                        color=theme.PRIMARY,
                                    ),
                                ),
                            ],
                        ),
                        ft.Text(clinic, size=13, weight=ft.FontWeight.W_600,
                                color=theme.TEXT),
                    ],
                ),
                ft.IconButton(
                    icon=ft.Icons.DELETE_OUTLINE,
                    icon_size=18,
                    icon_color=theme.TEXT_MUTED,
                    tooltip=t("settings.med.delete_tooltip"),
                    on_click=_delete_rec,
                ),
            ],
        )

        drug_cards: list[ft.Control] = []
        for it in items:
            is_prn = bool(it.get("is_prn", False))
            drug_cards.append(
                ft.Container(
                    bgcolor=theme.SURFACE,
                    border=ft.Border.all(1, theme.DIVIDER),
                    border_radius=theme.RADIUS_MD,
                    padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                    content=ft.Column(
                        spacing=4, tight=True,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.START,
                                controls=[
                                    ft.Text(
                                        it.get("name", ""),
                                        size=13, weight=ft.FontWeight.W_600,
                                        color=theme.TEXT, expand=True,
                                    ),
                                    ft.Container(
                                        padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                                        border_radius=999,
                                        bgcolor="#E4F0F4" if is_prn else "#E9F6F2",
                                        content=ft.Text(
                                            t("med.badge.prn") if is_prn
                                            else t("med.badge.scheduled"),
                                            size=9, weight=ft.FontWeight.W_600,
                                            color=theme.PRIMARY if is_prn else "#2E7D6F",
                                        ),
                                    ),
                                ],
                            ),
                            ft.Text(
                                it.get("instructions") or it.get("dosage", ""),
                                size=12, color=theme.TEXT_MUTED,
                            ),
                        ],
                    ),
                )
            )

        notice_box = ft.Container(
            bgcolor="#FDECEA",
            border_radius=theme.RADIUS_MD,
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            content=ft.Text(
                t("medhub.disp.footer_warning"),
                size=11, color=theme.DANGER, weight=ft.FontWeight.W_500,
            ),
        )

        items_list: list[ft.Control] = [
            top_bar,
            nav_row,
            header_card,
            *drug_cards,
        ]
        if rec_notes:
            items_list.append(
                ft.Text(rec_notes, size=11, color=theme.TEXT_MUTED, italic=True)
            )
        items_list.append(notice_box)

        return ft.Column(
            spacing=theme.PAD_SM,
            scroll=ft.ScrollMode.AUTO,
            controls=items_list,
        )

    # =====================================================================
    # TAB 2: MY MEDICATIONS (我的藥物 — Scheduled + PRN)
    # =====================================================================
    def _build_meds_tab() -> ft.Control:
        cfg = reminders.get_config()
        with get_session() as s:
            meds = s.query(Medication).order_by(
                Medication.is_active.desc(),
                Medication.is_prn.asc(),
                Medication.schedule_time,
                Medication.name,
            ).all()
            rows = [
                (m.id, m.name, m.dosage, m.schedule_time,
                 bool(m.is_active), bool(m.is_prn), m.instructions or "")
                for m in meds
            ]

        def _open_add(_e: ft.ControlEvent) -> None:
            open_med_form_dialog(
                page,
                on_save=lambda: (_refresh(), _notify()),
            )

        def _open_batch_ocr(_e: ft.ControlEvent) -> None:
            open_hago_import_dialog(
                page,
                on_imported=lambda: (
                    hub_state.__setitem__("disp_idx", 0),
                    _refresh(),
                    _notify(),
                ),
            )

        header = ft.Column(
            spacing=6,
            tight=True,
            controls=[
                ft.Row(
                    controls=[
                        ft.FilledButton(
                            content=ft.Text(
                                t("medhub.meds.ocr_shortcut"),
                                size=12,
                                weight=ft.FontWeight.W_600,
                            ),
                            icon=ft.Icons.ADD_PHOTO_ALTERNATE_OUTLINED,
                            on_click=_open_batch_ocr,
                            expand=True,
                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                        ),
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text(
                            t("settings.dialog.medications.subtitle"),
                            color=theme.TEXT_MUTED,
                            size=12,
                            expand=True,
                        ),
                        ft.OutlinedButton(
                            content=ft.Text(t("settings.dialog.medications.add"), size=12),
                            on_click=_open_add,
                        ),
                    ],
                ),
            ],
        )

        if not rows:
            return ft.Column(
                spacing=theme.PAD_SM,
                controls=[
                    header,
                    ft.Text(t("settings.dialog.medications.empty"),
                            color=theme.TEXT_MUTED, italic=True),
                ],
            )

        scheduled_rows = [r for r in rows if not r[5]]
        prn_rows = [r for r in rows if r[5]]

        def _render_med_card(r) -> ft.Control:
            mid, name, dosage, sched, active, is_prn, instr = r
            rem_on = (not is_prn) and cfg.is_med_enabled(mid)

            def _edit(_e) -> None:
                open_med_form_dialog(
                    page,
                    on_save=lambda: (_refresh(), _notify()),
                    med_id=mid,
                    initial_name=name,
                    initial_dosage=dosage,
                    initial_sched=sched,
                    initial_is_prn=is_prn,
                    initial_instructions=instr,
                    initial_reminder_on=rem_on,
                )

            def _toggle(_e) -> None:
                with get_session() as s:
                    obj = s.get(Medication, mid)
                    if obj is not None:
                        obj.is_active = not obj.is_active
                native_bridge.schedule_reminder_sync(page)
                _refresh()
                _notify()

            def _delete(_e) -> None:
                with get_session() as s:
                    obj = s.get(Medication, mid)
                    if obj is not None:
                        s.delete(obj)
                native_bridge.schedule_reminder_sync(page)
                _refresh()
                _notify()

            type_badge = ft.Container(
                padding=ft.Padding.symmetric(horizontal=7, vertical=1),
                border_radius=999,
                bgcolor="#E4F0F4" if is_prn else "#E9F6F2",
                content=ft.Text(
                    t("med.badge.prn") if is_prn else t("med.badge.scheduled"),
                    size=9, weight=ft.FontWeight.W_600,
                    color=theme.PRIMARY if is_prn else "#2E7D6F",
                ),
            )
            status_badge = ft.Container(
                padding=ft.Padding.symmetric(horizontal=7, vertical=1),
                border_radius=999,
                bgcolor=theme.SUCCESS if active else theme.DIVIDER,
                content=ft.Text(
                    t("settings.med.active") if active else t("settings.med.inactive"),
                    size=9, weight=ft.FontWeight.W_500,
                    color="#FFFFFF" if active else theme.TEXT_MUTED,
                ),
            )
            sub_line = instr if instr else f"{dosage} • {sched}"
            meta_line = f"{dosage}" + ("" if is_prn else f" • {sched}")

            return ft.Container(
                bgcolor=theme.SURFACE_ALT,
                border_radius=theme.RADIUS_MD,
                padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                content=ft.Row(
                    controls=[
                        ft.Column(
                            expand=True, spacing=2, tight=True,
                            controls=[
                                ft.Text(name, size=12, weight=ft.FontWeight.W_600,
                                        color=theme.TEXT),
                                ft.Row(spacing=5, wrap=True,
                                       controls=[type_badge, status_badge]),
                                ft.Text(sub_line, size=11, color=theme.TEXT_MUTED),
                                ft.Text(meta_line, size=10, color=theme.PRIMARY),
                            ],
                        ),
                        ft.IconButton(
                            icon=ft.Icons.EDIT_OUTLINED,
                            icon_size=18, icon_color=theme.PRIMARY,
                            tooltip=t("settings.med.edit_tooltip"),
                            on_click=_edit,
                        ),
                        ft.IconButton(
                            icon=(ft.Icons.PAUSE_CIRCLE_OUTLINE if active
                                  else ft.Icons.PLAY_CIRCLE_OUTLINE),
                            icon_size=18, icon_color=theme.PRIMARY,
                            tooltip=(t("settings.med.deactivate_tooltip") if active
                                     else t("settings.med.reactivate_tooltip")),
                            on_click=_toggle,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.DELETE_OUTLINE,
                            icon_size=18, icon_color=theme.DANGER,
                            tooltip=t("settings.med.delete_tooltip"),
                            on_click=_delete,
                        ),
                    ],
                ),
            )

        body_items: list[ft.Control] = [header]
        if scheduled_rows:
            body_items.append(
                ft.Text(t("medhub.group.scheduled"), size=11,
                        weight=ft.FontWeight.W_600, color=theme.PRIMARY)
            )
            body_items.extend(_render_med_card(r) for r in scheduled_rows)
        if prn_rows:
            body_items.append(
                ft.Text(t("medhub.group.prn"), size=11,
                        weight=ft.FontWeight.W_600, color=theme.PRIMARY)
            )
            body_items.extend(_render_med_card(r) for r in prn_rows)

        return ft.Column(
            spacing=theme.PAD_SM,
            scroll=ft.ScrollMode.AUTO,
            controls=body_items,
        )

    # =====================================================================
    # TAB 3: MEDICATION PROGRESS (用藥進度)
    # =====================================================================
    def _build_progress_tab() -> ft.Control:
        today_doses = reminders.get_today_dose_statuses()
        s30 = analytics.load_period_summary(days=30)

        def _toggle_today(ds: reminders.DoseStatus) -> None:
            reminders.mark_dose_taken(ds.medication_id, taken=not ds.taken)
            _refresh()
            _notify()

        controls: list[ft.Control] = [
            ft.Text(t("medhub.progress.today_heading"), size=12,
                    weight=ft.FontWeight.W_600, color=theme.PRIMARY),
        ]

        if not today_doses:
            controls.append(
                ft.Text(t("settings.dialog.medications.empty"),
                        size=12, color=theme.TEXT_MUTED, italic=True)
            )
        else:
            for ds in today_doses:
                pill_bg = theme.SUCCESS if ds.taken else theme.SURFACE_ALT
                pill_fg = "#FFFFFF" if ds.taken else theme.TEXT
                controls.append(
                    ft.Container(
                        bgcolor=theme.SURFACE,
                        border=ft.Border.all(1, theme.SUCCESS if ds.taken else theme.DIVIDER),
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        ink=True,
                        on_click=lambda _e, _ds=ds: _toggle_today(_ds),
                        content=ft.Row(
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=1, tight=True, expand=True,
                                    controls=[
                                        ft.Text(ds.name, size=12,
                                                weight=ft.FontWeight.W_600,
                                                color=theme.TEXT),
                                        ft.Text(
                                            (t("med.badge.prn") if ds.is_prn else ds.schedule_time)
                                            + f" • {ds.instructions or ds.dosage}",
                                            size=10, color=theme.TEXT_MUTED,
                                        ),
                                    ],
                                ),
                                ft.Container(
                                    padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                                    border_radius=999,
                                    bgcolor=pill_bg,
                                    content=ft.Text(
                                        t("reminder.status.taken") if ds.taken
                                        else t("reminder.banner.take_btn"),
                                        size=11, weight=ft.FontWeight.W_600,
                                        color=pill_fg,
                                    ),
                                ),
                            ],
                        ),
                    )
                )

        controls.append(ft.Divider(height=1, color=theme.DIVIDER))
        controls.append(
            ft.Text(t("medhub.progress.30d_heading"), size=12,
                    weight=ft.FontWeight.W_600, color=theme.PRIMARY)
        )

        if not s30.med_adherence:
            controls.append(
                ft.Text(t("dashboard.section.adherence.none"),
                        size=11, color=theme.TEXT_MUTED, italic=True)
            )
        else:
            for m in s30.med_adherence:
                if m.is_prn:
                    controls.append(
                        ft.Container(
                            bgcolor=theme.SURFACE_ALT,
                            border_radius=theme.RADIUS_MD,
                            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(f"{m.name} ({t('med.badge.prn')})",
                                            size=11, weight=ft.FontWeight.W_600,
                                            color=theme.TEXT, expand=True),
                                    ft.Text(
                                        t("doctor.meds.prn_used",
                                          used=m.taken_days, total=m.expected_days),
                                        size=11, weight=ft.FontWeight.W_600,
                                        color=theme.PRIMARY,
                                    ),
                                ],
                            ),
                        )
                    )
                else:
                    controls.append(
                        ft.Container(
                            bgcolor=theme.SURFACE_ALT,
                            border_radius=theme.RADIUS_MD,
                            padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                            content=ft.Column(
                                spacing=4, tight=True,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            ft.Text(m.name, size=11,
                                                    weight=ft.FontWeight.W_600,
                                                    color=theme.TEXT, expand=True),
                                            ft.Text(
                                                f"{m.adherence_pct}% ({m.taken_days}/{m.expected_days})",
                                                size=11, weight=ft.FontWeight.W_600,
                                                color=theme.SUCCESS
                                                if m.adherence_pct >= 80 else theme.DANGER,
                                            ),
                                        ],
                                    ),
                                    ft.ProgressBar(
                                        value=min(1.0, m.adherence_pct / 100.0),
                                        color=theme.SUCCESS
                                        if m.adherence_pct >= 80 else theme.DANGER,
                                        bgcolor=theme.DIVIDER,
                                        height=5,
                                    ),
                                ],
                            ),
                        )
                    )

        return ft.Column(
            spacing=theme.PAD_SM,
            scroll=ft.ScrollMode.AUTO,
            controls=controls,
        )

    _refresh()

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("medhub.title")),
        content=ft.Container(
            width=430,
            height=490,
            content=ft.Column(
                spacing=theme.PAD_SM,
                controls=[tab_bar, body_host],
            ),
        ),
        actions=[
            ft.TextButton(t("settings.dialog.medications.close"), on_click=_close),
        ],
    )
    page.show_dialog(dlg)


# =========================================================================
# Add / Edit Medication Form (supports Scheduled vs PRN + Instructions)
# =========================================================================
def open_med_form_dialog(
    page: ft.Page,
    on_save: Callable[[], None],
    med_id: Optional[int] = None,
    initial_name: str = "",
    initial_dosage: str = "",
    initial_sched: str = "",
    initial_is_prn: bool = False,
    initial_instructions: str = "",
    initial_reminder_on: bool = True,
) -> None:
    is_edit = med_id is not None
    form_state = {"is_prn": bool(initial_is_prn)}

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
    instructions = ft.TextField(
        label=t("settings.dialog.med_form.instructions"),
        value=initial_instructions,
        border_radius=theme.RADIUS_MD,
        hint_text=t("settings.dialog.med_form.instructions_hint"),
    )
    sched = ft.TextField(
        label=t("settings.dialog.med_form.time"),
        value=initial_sched or "21:00",
        border_radius=theme.RADIUS_MD,
        hint_text=t("settings.dialog.med_form.time_hint"),
        expand=True,
    )
    reminder_sw = ft.Switch(
        label=t("settings.dialog.med_form.reminder_on"),
        value=initial_reminder_on and (not initial_is_prn),
        active_color=theme.PRIMARY,
        visible=not initial_is_prn,
    )
    prn_hint = ft.Text(
        t("settings.dialog.med_form.prn_hint"),
        size=11, color=theme.PRIMARY, italic=True,
        visible=initial_is_prn,
    )
    type_row = ft.Row(spacing=6)
    err = ft.Text("", color=theme.DANGER, size=12)

    def _render_type_pills() -> None:
        type_row.controls.clear()
        for val, lkey in (
            (False, "med.badge.scheduled"),
            (True,  "med.badge.prn"),
        ):
            active = form_state["is_prn"] == val

            def _pick(_e, _v=val) -> None:
                form_state["is_prn"] = _v
                reminder_sw.visible = not _v
                if _v:
                    reminder_sw.value = False
                prn_hint.visible = _v
                _render_type_pills()
                for c in (type_row, reminder_sw, prn_hint):
                    try:
                        c.update()
                    except RuntimeError:
                        pass

            type_row.controls.append(
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=8),
                    border_radius=theme.RADIUS_MD,
                    bgcolor=theme.PRIMARY if active else theme.SURFACE_ALT,
                    ink=True,
                    on_click=_pick,
                    content=ft.Text(
                        t(lkey), size=12, weight=ft.FontWeight.W_600,
                        color="#FFFFFF" if active else theme.TEXT,
                    ),
                )
            )

    _render_type_pills()

    def _set_time_str(val: str) -> None:
        sched.value = val
        try:
            sched.update()
        except RuntimeError:
            pass

    def _open_time_picker(_e: ft.ControlEvent) -> None:
        cur_t = reminders.parse_hhmm(sched.value or "") or time(21, 0)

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
        ("settings.dialog.med_form.preset_bed",  "21:00"),
    ]
    preset_row = ft.Row(
        spacing=6, wrap=True,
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

    def _close(_e=None) -> None:
        dialog.open = False
        page.update()

    def save(_: ft.ControlEvent) -> None:
        n = (name.value or "").strip()
        d = (dosage.value or "").strip()
        s_val = (sched.value or "").strip() or "21:00"
        instr_val = (instructions.value or "").strip() or None
        is_prn_val = bool(form_state["is_prn"])
        if not n or not d:
            err.value = t("settings.dialog.med_form.error_required")
            err.update()
            return
        if reminders.parse_hhmm(s_val) is None:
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
                    obj.is_prn = is_prn_val
                    obj.instructions = instr_val
            else:
                obj = Medication(
                    name=n, dosage=d, schedule_time=s_val,
                    is_active=True, is_prn=is_prn_val,
                    instructions=instr_val,
                )
                ses.add(obj)
                ses.flush()
                saved_id = obj.id
        if saved_id is not None:
            reminders.set_med_reminder_enabled(
                saved_id, (not is_prn_val) and bool(reminder_sw.value)
            )
        native_bridge.schedule_reminder_sync(page)
        if not is_edit:
            import threading
            if med_knowledge.match_offline_guide(n) is not None:
                try:
                    med_knowledge.ensure_wisdom_for_medication(
                        n, instructions=instr_val, allow_online_lookup=False
                    )
                except Exception:  # noqa: BLE001
                    pass
            else:
                threading.Thread(
                    target=med_knowledge.ensure_wisdom_for_medication,
                    args=(n, instr_val, True),
                    daemon=True,
                ).start()
        _close()
        on_save()

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(
            t("settings.dialog.med_form.title_edit") if is_edit
            else t("settings.dialog.med_form.title_add")
        ),
        content=ft.Container(
            width=370,
            height=450,
            content=ft.Column(
                spacing=theme.PAD_SM,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    type_row,
                    prn_hint,
                    name,
                    dosage,
                    instructions,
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
            ft.TextButton(t("wisdom.cancel"), on_click=_close),
            ft.FilledButton(t("wisdom.save"), on_click=save,
                            style=ft.ButtonStyle(bgcolor=theme.PRIMARY)),
        ],
    )
    page.show_dialog(dialog)


# =========================================================================
# Add Dispensing Record dialog (snapshots active meds or custom visit)
# =========================================================================
def _add_dispensing_dialog(page: ft.Page, on_save: Callable[[], None]) -> None:
    today_s = date.today().isoformat()
    date_field = ft.TextField(
        label=t("medhub.disp.field_date"),
        value=today_s,
        hint_text="YYYY-MM-DD",
        border_radius=theme.RADIUS_MD,
    )
    clinic_field = ft.TextField(
        label=t("medhub.disp.field_clinic"),
        hint_text=t("medhub.disp.clinic_hint"),
        border_radius=theme.RADIUS_MD,
    )
    notes_field = ft.TextField(
        label=t("log.notes.heading"),
        multiline=True, min_lines=2, max_lines=3,
        border_radius=theme.RADIUS_MD,
    )
    err = ft.Text("", color=theme.DANGER, size=12)

    def _close(_e=None) -> None:
        dlg.open = False
        page.update()

    def _save(_e: ft.ControlEvent) -> None:
        clinic = (clinic_field.value or "").strip()
        if not clinic:
            err.value = t("medhub.disp.err_clinic")
            err.update()
            return
        try:
            d_val = date.fromisoformat((date_field.value or "").strip())
        except ValueError:
            err.value = t("medhub.disp.err_date")
            err.update()
            return

        with get_session() as s:
            active_meds = (
                s.query(Medication)
                .filter(Medication.is_active.is_(True))
                .order_by(Medication.is_prn.asc(), Medication.schedule_time, Medication.name)
                .all()
            )
            items = [
                {
                    "name": m.name,
                    "dosage": m.dosage,
                    "instructions": m.instructions or f"{m.dosage} ({m.schedule_time})",
                    "is_prn": bool(m.is_prn),
                    "schedule_time": m.schedule_time,
                }
                for m in active_meds
            ]
            s.add(
                DispensingRecord(
                    dispense_date=d_val,
                    clinic=clinic,
                    items_json=json.dumps(items, ensure_ascii=False),
                    notes=(notes_field.value or "").strip() or None,
                )
            )
        _close()
        on_save()

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("medhub.disp.add_title")),
        content=ft.Container(
            width=360,
            content=ft.Column(
                tight=True, spacing=theme.PAD_SM,
                controls=[
                    ft.Text(t("medhub.disp.snapshot_hint"), size=11,
                            color=theme.TEXT_MUTED),
                    date_field,
                    clinic_field,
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


# =========================================================================
# Import HA Go Dispensing Data dialog (Picture OCR, Clipboard, Paste, File)
# =========================================================================
def _get_or_create_file_picker(page: ft.Page) -> ft.FilePicker:
    for svc in page.services:
        if isinstance(svc, ft.FilePicker):
            return svc
    p = ft.FilePicker()
    page.services.append(p)
    return p


def _get_or_create_clipboard(page: ft.Page) -> ft.Clipboard:
    for svc in page.services:
        if isinstance(svc, ft.Clipboard):
            return svc
    c = ft.Clipboard()
    page.services.append(c)
    return c


def _get_or_create_ocr_service(page: ft.Page):
    """Return the mounted MlKitOcr service if the mobile extension is installed."""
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


def open_hago_import_dialog(
    page: ft.Page,
    on_imported: Optional[Callable[[], None]] = None,
) -> None:
    """Open the HA Go Medication & Dispensing Record importer dialog."""
    # Pre-register services before showing the dialog so Flutter mounts them immediately.
    _get_or_create_file_picker(page)
    _get_or_create_clipboard(page)
    _get_or_create_ocr_service(page)

    imp_state: dict = {
        "parsed": [],       # list[hago_importer.ParsedDispensing]
        "sync_meds": True,
        "raw_text": "",
    }

    paste_field = ft.TextField(
        label=t("hago.paste_label"),
        hint_text=t("hago.paste_hint"),
        multiline=True,
        min_lines=3,
        max_lines=6,
        border_radius=theme.RADIUS_MD,
        filled=True,
        fill_color=theme.SURFACE,
        on_change=lambda e: imp_state.__setitem__("raw_text", e.control.value or ""),
    )
    sync_checkbox = ft.Checkbox(
        value=True,
        fill_color=theme.PRIMARY,
        on_change=lambda e: imp_state.__setitem__("sync_meds", bool(e.control.value)),
    )
    sync_cb = ft.Row(
        spacing=4,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            sync_checkbox,
            ft.Text(t("hago.sync_meds_cb"), size=12, color=theme.TEXT, expand=True),
        ],
    )
    busy_text = ft.Text("", size=12, color=theme.PRIMARY, expand=True)
    busy_row = ft.Row(
        spacing=8,
        visible=False,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.ProgressRing(width=16, height=16, stroke_width=2, color=theme.PRIMARY),
            busy_text,
        ],
    )
    err = ft.Text("", color=theme.DANGER, size=12)
    preview_col = ft.Column(spacing=6, tight=True)
    confirm_btn = ft.FilledButton(
        content=ft.Text(t("hago.confirm_btn"), weight=ft.FontWeight.W_600),
        disabled=True,
        style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
    )

    def _safe_update(*ctls: ft.Control) -> None:
        for ctl in ctls:
            try:
                ctl.update()
            except RuntimeError:
                pass

    def _close(_e=None) -> None:
        dlg.open = False
        page.update()

    def _render_preview() -> None:
        preview_col.controls.clear()
        recs: list[hago_importer.ParsedDispensing] = imp_state["parsed"]
        total_meds = sum(len(r.items) for r in recs)
        confirm_btn.disabled = (total_meds == 0)

        if not recs or total_meds == 0:
            err.value = t("hago.error.empty")
        else:
            err.value = ""
            preview_col.controls.append(
                ft.Text(
                    t("hago.preview_header", recs=len(recs), meds=total_meds),
                    size=12, weight=ft.FontWeight.W_600, color=theme.SUCCESS,
                )
            )
            for rec in recs:
                preview_col.controls.append(
                    ft.Text(
                        f"{rec.dispense_date.isoformat()} • {rec.clinic}",
                        size=11, weight=ft.FontWeight.W_600, color=theme.PRIMARY,
                    )
                )
                for it in rec.items:
                    tag = (
                        t("med.badge.prn") if it.is_prn
                        else f"{t('med.badge.scheduled')} ({it.schedule_time})"
                    )
                    preview_col.controls.append(
                        ft.Container(
                            bgcolor=theme.SURFACE_ALT,
                            border_radius=theme.RADIUS_SM,
                            padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                            content=ft.Column(
                                spacing=2, tight=True,
                                controls=[
                                    ft.Row(
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        controls=[
                                            ft.Text(it.name, size=11,
                                                    weight=ft.FontWeight.W_600,
                                                    color=theme.TEXT, expand=True),
                                            ft.Container(
                                                padding=ft.Padding.symmetric(horizontal=6, vertical=1),
                                                border_radius=999,
                                                bgcolor="#E4F0F4" if it.is_prn else "#E9F6F2",
                                                content=ft.Text(
                                                    tag, size=9, weight=ft.FontWeight.W_600,
                                                    color=theme.PRIMARY if it.is_prn else "#2E7D6F",
                                                ),
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        it.instructions or it.dosage,
                                        size=10, color=theme.TEXT_MUTED,
                                    ),
                                ],
                            ),
                        )
                    )
        _safe_update(err, preview_col, confirm_btn)

    def _parse_text_and_preview(raw: str) -> None:
        cleaned = (raw or "").strip()
        if not cleaned:
            imp_state["parsed"] = []
            _render_preview()
            return
        # Support multi-screenshot OCR text separated by "---" lines
        blocks = [b.strip() for b in cleaned.split("\n---\n") if b.strip()]
        if len(blocks) > 1:
            imp_state["parsed"] = hago_importer.parse_hago_texts_batch(blocks)
        else:
            parsed = hago_importer.parse_hago_text(cleaned)
            imp_state["parsed"] = [parsed] if parsed.items else []
        _render_preview()

    async def _on_pick_images_ocr(_e: ft.ControlEvent) -> None:
        from pathlib import Path

        ocr = _get_or_create_ocr_service(page)
        if ocr is None:
            err.value = t("hago.ocr_desktop_note")
            _safe_update(err)
            return

        picker = _get_or_create_file_picker(page)
        try:
            files = await picker.pick_files(
                dialog_title=t("hago.ocr_dialog"),
                file_type=ft.FilePickerFileType.IMAGE,
                allow_multiple=True,
                with_data=True,
            )
        except Exception as exc:  # noqa: BLE001
            err.value = t("hago.ocr_error", err=exc)
            _safe_update(err)
            return
        if not files:
            return

        err.value = ""
        busy_row.visible = True
        total = len(files)
        ocr_texts: list[str] = []
        try:
            for idx, f in enumerate(files, start=1):
                busy_text.value = t("hago.ocr_busy", cur=idx, total=total)
                _safe_update(err, busy_row, busy_text)

                recognized = ""
                f_path = getattr(f, "path", None)
                f_bytes = getattr(f, "bytes", None)
                if f_path and Path(f_path).exists():
                    try:
                        recognized = await ocr.recognize_file(str(f_path), script="chinese")
                    except Exception:  # noqa: BLE001
                        recognized = ""
                if not recognized:
                    if f_bytes:
                        raw_bytes = bytes(f_bytes)
                    elif f_path:
                        raw_bytes = Path(f_path).read_bytes()
                    else:
                        continue
                    recognized = await ocr.recognize_bytes(raw_bytes, script="chinese")
                if recognized.strip():
                    ocr_texts.append(recognized.strip())
        except Exception as exc:  # noqa: BLE001
            busy_row.visible = False
            err.value = t("hago.ocr_error", err=exc)
            _safe_update(busy_row, err)
            return

        busy_row.visible = False
        combined = "\n---\n".join(ocr_texts)
        paste_field.value = combined
        imp_state["raw_text"] = combined
        imp_state["parsed"] = hago_importer.parse_hago_texts_batch(ocr_texts)
        _safe_update(busy_row, paste_field)
        _render_preview()

    async def _on_paste_clipboard(_e: ft.ControlEvent) -> None:
        clip = _get_or_create_clipboard(page)
        try:
            clip_text = await clip.get()
        except Exception as exc:  # noqa: BLE001
            err.value = t("hago.error.file", err=exc)
            _safe_update(err)
            return
        if not clip_text or not clip_text.strip():
            err.value = t("hago.clip_empty")
            _safe_update(err)
            return
        paste_field.value = clip_text
        imp_state["raw_text"] = clip_text
        _safe_update(paste_field)
        _parse_text_and_preview(clip_text)

    def _on_parse_click(_e: ft.ControlEvent) -> None:
        raw = (paste_field.value or imp_state.get("raw_text") or "").strip()
        _parse_text_and_preview(raw)

    async def _on_pick_file(_e: ft.ControlEvent) -> None:
        from pathlib import Path
        picker = _get_or_create_file_picker(page)
        try:
            # Use FilePickerFileType.ANY so Android 15 My Files never greys out .json/.txt
            files = await picker.pick_files(
                dialog_title=t("hago.file_dialog"),
                file_type=ft.FilePickerFileType.ANY,
                allow_multiple=False,
                with_data=True,
            )
        except Exception as exc:  # noqa: BLE001
            err.value = t("hago.error.file", err=exc)
            _safe_update(err)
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
            recs = hago_importer.parse_import_file(f.name or "", raw_bytes)
        except Exception as exc:  # noqa: BLE001
            err.value = t("hago.error.file", err=exc)
            _safe_update(err)
            return
        imp_state["parsed"] = recs
        _render_preview()

    async def _on_confirm(_e: ft.ControlEvent) -> None:
        import asyncio

        recs = imp_state["parsed"]
        if not recs:
            return
        saved_r, saved_m = hago_importer.commit_hago_import(
            recs,
            sync_active_meds=bool(imp_state["sync_meds"]),
        )
        # Auto-match & add Wisdom Vault articles for every imported medication
        med_specs = [
            (it.name, it.instructions)
            for rec in recs
            for it in rec.items
        ]
        try:
            added_articles = await asyncio.to_thread(
                med_knowledge.sync_wisdom_for_medications,
                med_specs,
                True,
            )
        except Exception:  # noqa: BLE001
            added_articles = []

        _close()
        if added_articles:
            msg = t(
                "hago.success_with_wisdom",
                recs=saved_r,
                meds=saved_m,
                articles=len(added_articles),
            )
        else:
            msg = t("hago.success", recs=saved_r, meds=saved_m)
        sb = ft.SnackBar(
            content=ft.Text(msg, color="#FFFFFF", weight=ft.FontWeight.W_600),
            bgcolor=theme.SUCCESS,
        )
        page.show_dialog(sb)
        native_bridge.schedule_auto_backup(page, trigger="save")
        native_bridge.schedule_reminder_sync(page)
        if on_imported is not None:
            on_imported()

    confirm_btn.on_click = _on_confirm

    dlg = ft.AlertDialog(
        modal=True,
        title=ft.Text(t("hago.title"), size=16),
        content=ft.Container(
            width=420,
            height=500,
            content=ft.Column(
                spacing=theme.PAD_SM,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    ft.Container(
                        bgcolor=theme.SURFACE_ALT,
                        border_radius=theme.RADIUS_MD,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                        content=ft.Text(t("hago.tip"), size=11, color=theme.TEXT),
                    ),
                    ft.Row(
                        controls=[
                            ft.FilledButton(
                                content=ft.Text(
                                    t("hago.ocr_btn"),
                                    size=13,
                                    weight=ft.FontWeight.W_600,
                                ),
                                icon=ft.Icons.ADD_PHOTO_ALTERNATE_OUTLINED,
                                on_click=_on_pick_images_ocr,
                                expand=True,
                                style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                            ),
                        ],
                    ),
                    busy_row,
                    ft.Row(
                        controls=[
                            ft.OutlinedButton(
                                content=ft.Text(t("hago.clip_btn"), size=12),
                                icon=ft.Icons.CONTENT_PASTE_GO_OUTLINED,
                                on_click=_on_paste_clipboard,
                                expand=True,
                            ),
                        ],
                    ),
                    paste_field,
                    ft.Row(
                        controls=[
                            ft.OutlinedButton(
                                content=ft.Text(t("hago.parse_btn"), size=12),
                                icon=ft.Icons.AUTO_AWESOME,
                                on_click=_on_parse_click,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.Row(
                        controls=[
                            ft.OutlinedButton(
                                content=ft.Text(t("hago.file_btn"), size=12),
                                icon=ft.Icons.FOLDER_OPEN_OUTLINED,
                                on_click=_on_pick_file,
                                expand=True,
                            ),
                        ],
                    ),
                    sync_cb,
                    err,
                    preview_col,
                ],
            ),
        ),
        actions=[
            ft.TextButton(t("wisdom.cancel"), on_click=_close),
            confirm_btn,
        ],
    )
    page.show_dialog(dlg)
