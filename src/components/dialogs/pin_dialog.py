"""App Lock Security dialog (PBKDF2 PIN, Biometric Fingerprint, Privacy Screen)."""
from __future__ import annotations

import flet as ft

from components.ui_helpers import (
    close_dialog as _close,
    open_dialog as _open,
    toast as _toast,
)
from utils import native_bridge, pin, theme
from utils.i18n import t


def open_pin_dialog(page: ft.Page) -> None:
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
