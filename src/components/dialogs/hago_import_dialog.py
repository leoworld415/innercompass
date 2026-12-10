"""HA Go Dispensing & Medication Importer dialog (Offline ML Kit OCR, Clipboard, File)."""
from __future__ import annotations

from typing import Callable, Optional

import flet as ft

from components.ui_helpers import (
    get_or_create_ocr_service as _get_or_create_ocr_service,
    get_or_create_service,
)
from utils import hago_importer, med_knowledge, native_bridge, theme
from utils.i18n import t


def _get_or_create_file_picker(page: ft.Page) -> ft.FilePicker:
    return get_or_create_service(page, ft.FilePicker)


def _get_or_create_clipboard(page: ft.Page) -> ft.Clipboard:
    return get_or_create_service(page, ft.Clipboard)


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
