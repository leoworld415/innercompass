"""InnerCompass — Flet app entry point.

Responsibilities:
* Configure theme + window (desktop only).
* Initialise the local SQLite DB and seed the Wisdom Vault on first run.
* Load the active language from the DB and re-render the shell when it
  changes.
* If a PIN is configured, gate the UI behind a full-screen lock overlay.
* Mount the bottom NavigationBar (Dashboard, History, Log, Wisdom, Settings),
  global live Medication Reminder Banner, and background 30s reminder loop.

This module is what ``flet build`` ships inside the APK / IPA.
"""
from __future__ import annotations

import asyncio
import time
from datetime import date
from typing import Optional

import flet as ft

from database import init_db
from utils import auto_backup, native_bridge, pin, reminders, theme
from utils.i18n import init_language, register_listener, t
from utils.seed import seed_wisdom_if_empty
from views import dashboard_view, history_view, log_view, settings_view, wisdom_view


TAB_DASHBOARD = 0
TAB_HISTORY = 1
TAB_LOG = 2
TAB_WISDOM = 3
TAB_SETTINGS = 4


def _is_desktop(page: ft.Page) -> bool:
    return page.platform in (
        ft.PagePlatform.MACOS,
        ft.PagePlatform.WINDOWS,
        ft.PagePlatform.LINUX,
    )


def _build_app(page: ft.Page, stop_event: Optional[asyncio.Event] = None) -> ft.Control:
    """Return the main app UI (shown after any PIN lock has cleared)."""
    body = ft.Container(expand=True)
    reminder_banner = ft.Container(visible=False)
    nav: ft.NavigationBar
    log_dest: ft.NavigationBarDestination
    active_tab = {"idx": TAB_LOG}

    def _due_reminder_doses() -> list[reminders.DoseStatus]:
        cfg = reminders.get_config()
        if not cfg.enabled:
            return []
        return [
            ds for ds in reminders.get_today_dose_statuses()
            if ds.status == "due" and ds.reminder_enabled
        ]

    def _refresh_current_tab_if_relevant() -> None:
        if active_tab["idx"] in (TAB_LOG, TAB_DASHBOARD):
            body.content = _build_tab(active_tab["idx"])
            try:
                body.update()
            except RuntimeError:
                pass

    def _refresh_reminder_chrome() -> None:
        due = _due_reminder_doses()
        cfg = reminders.get_config()

        # Update nav badge on the Log tab
        log_dest.badge = str(len(due)) if due else None
        try:
            nav.update()
        except RuntimeError:
            pass

        if not due:
            reminder_banner.visible = False
            reminder_banner.content = None
            try:
                reminder_banner.update()
            except RuntimeError:
                pass
            return

        def _take_due(_e: ft.ControlEvent) -> None:
            for ds in due:
                reminders.mark_dose_taken(ds.medication_id, taken=True)
            _refresh_reminder_chrome()
            _refresh_current_tab_if_relevant()

        def _snooze_due(_e: ft.ControlEvent) -> None:
            for ds in due:
                reminders.snooze_med(ds.medication_id)
            _refresh_reminder_chrome()
            _refresh_current_tab_if_relevant()

        if len(due) == 1:
            d0 = due[0]
            headline = f"{t('reminder.banner.title')} • {d0.schedule_time}"
            detail = f"{d0.name} ({d0.dosage})"
            take_lbl = t("reminder.banner.take_btn")
        else:
            headline = t("reminder.banner.due_count", n=len(due))
            detail = ", ".join(f"{d.name} ({d.schedule_time})" for d in due[:3])
            take_lbl = t("reminder.banner.take_all_btn")

        reminder_banner.visible = True
        reminder_banner.bgcolor = "#FDECEA"
        reminder_banner.border = ft.Border.only(
            bottom=ft.BorderSide(1, "#E8B9AC")
        )
        reminder_banner.padding = ft.Padding.symmetric(horizontal=14, vertical=8)
        reminder_banner.content = ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE, color=theme.DANGER, size=20),
                ft.Column(
                    spacing=1, tight=True, expand=True,
                    controls=[
                        ft.Text(headline, size=12, weight=ft.FontWeight.W_600,
                                color=theme.DANGER),
                        ft.Text(detail, size=11, color=theme.TEXT),
                    ],
                ),
                ft.TextButton(
                    content=ft.Text(
                        t("reminder.banner.snooze_btn", m=cfg.snooze_minutes),
                        size=11, color=theme.TEXT_MUTED,
                    ),
                    on_click=_snooze_due,
                ),
                ft.FilledButton(
                    content=ft.Text(take_lbl, size=11, weight=ft.FontWeight.W_600),
                    on_click=_take_due,
                    style=ft.ButtonStyle(
                        bgcolor=theme.DANGER,
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                        shape=ft.RoundedRectangleBorder(radius=theme.RADIUS_MD),
                    ),
                ),
            ],
        )
        try:
            reminder_banner.update()
        except RuntimeError:
            pass

    def _show_reminder_popup(newly_due: list[reminders.DoseStatus]) -> None:
        cfg = reminders.get_config()
        lines = [
            ft.Text(t("reminder.dialog.body"), size=12, color=theme.TEXT_MUTED),
        ]
        for ds in newly_due:
            lines.append(
                ft.Container(
                    bgcolor=theme.SURFACE_ALT,
                    border_radius=theme.RADIUS_MD,
                    padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                    content=ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.MEDICATION, color=theme.PRIMARY, size=18),
                            ft.Column(
                                spacing=1, tight=True, expand=True,
                                controls=[
                                    ft.Text(ds.name, size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=theme.TEXT),
                                    ft.Text(f"{ds.dosage} • {ds.schedule_time}",
                                            size=11, color=theme.TEXT_MUTED),
                                ],
                            ),
                        ],
                    ),
                )
            )

        def _close(_e=None) -> None:
            dlg.open = False
            page.update()

        def _mark_taken(_e) -> None:
            for ds in newly_due:
                reminders.mark_dose_taken(ds.medication_id, taken=True)
            _close()
            _refresh_reminder_chrome()
            _refresh_current_tab_if_relevant()

        def _snooze(_e) -> None:
            for ds in newly_due:
                reminders.snooze_med(ds.medication_id)
            _close()
            _refresh_reminder_chrome()
            _refresh_current_tab_if_relevant()

        dlg = ft.AlertDialog(
            modal=False,
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.ALARM, color=theme.DANGER),
                    ft.Text(t("reminder.dialog.title")),
                ],
            ),
            content=ft.Container(
                width=340,
                content=ft.Column(tight=True, spacing=8, controls=lines),
            ),
            actions=[
                ft.TextButton(t("reminder.dialog.later"), on_click=_close),
                ft.TextButton(
                    t("reminder.banner.snooze_btn", m=cfg.snooze_minutes),
                    on_click=_snooze,
                ),
                ft.FilledButton(
                    t("reminder.banner.take_btn") if len(newly_due) == 1
                    else t("reminder.banner.take_all_btn"),
                    on_click=_mark_taken,
                    style=ft.ButtonStyle(bgcolor=theme.PRIMARY),
                ),
            ],
        )
        page.show_dialog(dlg)

    def open_log_date(d: date) -> None:
        active_tab["idx"] = TAB_LOG
        nav.selected_index = TAB_LOG
        body.content = log_view.build(
            page,
            initial_date=d,
            on_med_changed=_refresh_reminder_chrome,
            on_manage_meds=lambda: settings_view.open_medications_dialog(
                page,
                on_changed=lambda: (_refresh_reminder_chrome(), _refresh_current_tab_if_relevant()),
            ),
        )
        nav.update()
        body.update()

    def open_history(
        ym: Optional[tuple[int, int]] = None,
        mode: str = "calendar",
    ) -> None:
        active_tab["idx"] = TAB_HISTORY
        nav.selected_index = TAB_HISTORY
        body.content = history_view.build(
            page,
            on_edit_date=open_log_date,
            initial_month=ym,
            initial_mode=mode,
        )
        nav.update()
        body.update()

    def _build_tab(idx: int) -> ft.Control:
        if idx == TAB_DASHBOARD:
            return dashboard_view.build(
                page,
                on_open_history=open_history,
                on_edit_date=open_log_date,
            )
        if idx == TAB_HISTORY:
            return history_view.build(page, on_edit_date=open_log_date)
        if idx == TAB_LOG:
            return log_view.build(
                page,
                on_med_changed=_refresh_reminder_chrome,
                on_manage_meds=lambda: settings_view.open_medications_dialog(
                    page,
                    on_changed=lambda: (_refresh_reminder_chrome(), _refresh_current_tab_if_relevant()),
                ),
            )
        if idx == TAB_WISDOM:
            return wisdom_view.build(page)
        return settings_view.build(
            page,
            on_reminders_changed=_refresh_reminder_chrome,
        )

    def switch_tab(e: ft.ControlEvent) -> None:
        idx = int(e.control.selected_index)
        active_tab["idx"] = idx
        body.content = _build_tab(idx)
        body.update()

    log_dest = ft.NavigationBarDestination(
        label=t("nav.log"), icon=ft.Icons.EDIT_NOTE,
    )

    nav = ft.NavigationBar(
        selected_index=TAB_LOG,  # default: Daily Log
        on_change=switch_tab,
        bgcolor=theme.SURFACE,
        indicator_color=theme.SURFACE_ALT,
        destinations=[
            ft.NavigationBarDestination(
                label=t("nav.dashboard"), icon=ft.Icons.SPACE_DASHBOARD_OUTLINED,
            ),
            ft.NavigationBarDestination(
                label=t("nav.history"), icon=ft.Icons.CALENDAR_MONTH_OUTLINED,
            ),
            log_dest,
            ft.NavigationBarDestination(
                label=t("nav.wisdom"), icon=ft.Icons.MENU_BOOK_OUTLINED,
            ),
            ft.NavigationBarDestination(
                label=t("nav.settings"), icon=ft.Icons.SETTINGS_OUTLINED,
            ),
        ],
    )

    body.content = _build_tab(TAB_LOG)
    _refresh_reminder_chrome()

    # Background 30-second reminder checker (runs cleanly while app is open)
    if stop_event is not None and hasattr(page, "run_task"):
        async def _reminder_loop() -> None:
            # Brief delay so initial mount completes before any popup fires
            await asyncio.sleep(2.0)
            while not stop_event.is_set():
                try:
                    newly_due = reminders.collect_newly_due_reminders()
                    _refresh_reminder_chrome()
                    if newly_due:
                        cfg = reminders.get_config()
                        summary_txt = ", ".join(
                            f"{d.name} ({d.dosage} @ {d.schedule_time})"
                            for d in newly_due
                        )
                        reminders.send_os_notification(
                            t("reminder.banner.title"),
                            summary_txt,
                            play_sound=cfg.sound,
                        )
                        _show_reminder_popup(newly_due)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=30.0)
                except asyncio.TimeoutError:
                    pass

        page.run_task(_reminder_loop)

    return ft.SafeArea(
        expand=True,
        content=ft.Column(
            spacing=0, expand=True,
            controls=[reminder_banner, body, nav],
        ),
    )


def _build_pin_lock(
    page: ft.Page,
    on_unlock,
    lock_ctx: Optional[dict] = None,
) -> ft.Control:
    """Full-screen PIN + Biometric (Fingerprint) lock screen with lockout cooldown."""
    pin_input = ft.TextField(
        label=t("app.unlock.placeholder"),
        password=True, can_reveal_password=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        border_radius=theme.RADIUS_MD,
        text_align=ft.TextAlign.CENTER,
        text_size=24,
        width=220,
    )
    err = ft.Text("", color=theme.DANGER, size=12, weight=ft.FontWeight.W_600,
                  text_align=ft.TextAlign.CENTER)

    native_svc = native_bridge.get_native_service(page)
    show_bio = pin.is_biometric_enabled() and native_svc is not None

    def _safe_upd(*ctls: ft.Control) -> None:
        for c in ctls:
            try:
                c.update()
            except RuntimeError:
                pass

    def try_unlock(_: ft.ControlEvent | None = None) -> None:
        ok, remaining, cooldown = pin.verify_pin_detailed((pin_input.value or "").strip())
        if ok:
            on_unlock()
            return
        if cooldown > 0:
            err.value = t("app.unlock.locked_out", secs=cooldown)
        else:
            err.value = t("app.unlock.error_attempts", rem=remaining)
        pin_input.value = ""
        _safe_upd(err, pin_input)

    async def try_biometric(_e: ft.ControlEvent | None = None) -> None:
        if native_svc is None:
            return
        if lock_ctx is not None:
            lock_ctx["bio_active"] = True
        try:
            avail = await native_svc.can_biometric()
            if not avail:
                err.value = t("app.unlock.bio_unavailable")
                _safe_upd(err)
                return
            res = await native_svc.authenticate_biometric(
                title=t("app.unlock.bio_title"),
                subtitle=t("app.unlock.bio_subtitle"),
                cancel_text=t("app.unlock.bio_cancel"),
            )
            if res.get("ok"):
                pin.reset_lockout()
                on_unlock()
                return
            reason = res.get("reason", "")
            if reason == "lockout":
                err.value = t("app.unlock.bio_lockout")
                _safe_upd(err)
            elif reason not in ("cancelled", ""):
                err.value = res.get("message") or t("app.unlock.bio_failed")
                _safe_upd(err)
        finally:
            if lock_ctx is not None:
                lock_ctx["bio_active"] = False
                lock_ctx["bg_since"] = None

    pin_input.on_submit = try_unlock

    # Show any active cooldown immediately when lock screen mounts
    active_cd = pin.get_lockout_remaining_seconds()
    if active_cd > 0:
        err.value = t("app.unlock.locked_out", secs=active_cd)

    action_controls: list[ft.Control] = [
        ft.FilledButton(
            content=ft.Text(t("app.unlock.button"), weight=ft.FontWeight.W_600),
            icon=ft.Icons.LOGIN,
            on_click=try_unlock,
            style=ft.ButtonStyle(
                bgcolor=theme.PRIMARY,
                padding=ft.Padding.symmetric(horizontal=32, vertical=14),
                shape=ft.RoundedRectangleBorder(radius=theme.RADIUS_MD),
            ),
        ),
    ]
    if show_bio:
        action_controls.insert(
            0,
            ft.FilledButton(
                content=ft.Text(t("app.unlock.bio_btn"), weight=ft.FontWeight.W_600),
                icon=ft.Icons.FINGERPRINT,
                on_click=try_biometric,
                style=ft.ButtonStyle(
                    bgcolor=theme.ACCENT,
                    padding=ft.Padding.symmetric(horizontal=28, vertical=14),
                    shape=ft.RoundedRectangleBorder(radius=theme.RADIUS_MD),
                ),
            ),
        )
        if hasattr(page, "run_task"):
            async def _auto_bio() -> None:
                await asyncio.sleep(0.35)
                await try_biometric(None)
            page.run_task(_auto_bio)

    return ft.Container(
        expand=True,
        bgcolor=theme.BG,
        alignment=ft.Alignment.CENTER,
        padding=theme.PAD_LG,
        content=ft.Column(
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=theme.PAD_MD,
            controls=[
                ft.Icon(
                    ft.Icons.FINGERPRINT if show_bio else ft.Icons.LOCK_OUTLINE,
                    size=56,
                    color=theme.PRIMARY,
                ),
                ft.Text(t("app.title"), size=22, weight=ft.FontWeight.W_700,
                        color=theme.TEXT),
                ft.Text(
                    t("app.unlock.subtitle_bio") if show_bio else t("app.unlock.subtitle"),
                    color=theme.TEXT_MUTED, size=13, text_align=ft.TextAlign.CENTER,
                ),
                pin_input,
                err,
                *action_controls,
            ],
        ),
    )


def main(page: ft.Page) -> None:
    # --- Theme + window -------------------------------------------------
    page.bgcolor = theme.BG
    page.theme = theme.build_theme()
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 0
    page.adaptive = True

    if _is_desktop(page):
        page.window.width = 440
        page.window.height = 840
        page.window.min_width = 340
        page.window.min_height = 600

    # --- Local data ----------------------------------------------------
    init_db()
    seed_wisdom_if_empty()

    # --- i18n ----------------------------------------------------------
    init_language()
    page.title = t("app.title")

    # Pre-register shared native Android service (OCR, Biometric, Privacy Screen, Auto-Backup)
    native_svc = native_bridge.get_native_service(page)

    shell = ft.Container(expand=True)
    loop_ctl: dict[str, Optional[asyncio.Event]] = {"stop": None}
    lock_ctx: dict = {
        "locked": False,
        "bio_active": False,
        "bg_since": None,
    }

    def _stop_old_loop() -> None:
        if loop_ctl["stop"] is not None:
            loop_ctl["stop"].set()
            loop_ctl["stop"] = None

    def show_app() -> None:
        _stop_old_loop()
        lock_ctx["locked"] = False
        lock_ctx["bg_since"] = None
        ev = asyncio.Event()
        loop_ctl["stop"] = ev
        shell.content = _build_app(page, stop_event=ev)
        shell.update()
        # Run daily/weekly auto-backup & sync native Android daily Med + Mood alarms
        native_bridge.schedule_auto_backup(page, trigger="startup")
        _sync_reminders_with_first_prompt()

    def _sync_reminders_with_first_prompt() -> None:
        from database import get_session
        from models import AppSetting

        first_prompt = False
        try:
            with get_session() as s:
                row = s.get(AppSetting, "notif_perm_prompted")
                if row is None:
                    s.add(AppSetting(key="notif_perm_prompted", value="1"))
                    first_prompt = True
        except Exception:  # noqa: BLE001
            first_prompt = False
        native_bridge.schedule_reminder_sync(page, request_permission=first_prompt)

    def lock_now() -> None:
        if not pin.is_pin_set() or lock_ctx["locked"]:
            return
        _stop_old_loop()
        lock_ctx["locked"] = True
        shell.content = _build_pin_lock(page, on_unlock=show_app, lock_ctx=lock_ctx)
        try:
            shell.update()
        except RuntimeError:
            pass

    def render() -> None:
        _stop_old_loop()
        if pin.is_pin_set():
            lock_ctx["locked"] = True
            shell.content = _build_pin_lock(page, on_unlock=show_app, lock_ctx=lock_ctx)
        else:
            lock_ctx["locked"] = False
            ev = asyncio.Event()
            loop_ctl["stop"] = ev
            shell.content = _build_app(page, stop_event=ev)
            native_bridge.schedule_auto_backup(page, trigger="startup")
            _sync_reminders_with_first_prompt()

    def on_lifecycle_change(e: ft.AppLifecycleStateChangeEvent) -> None:
        st = getattr(e, "state", None)
        if st in (ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.HIDE):
            if not lock_ctx["bio_active"] and lock_ctx["bg_since"] is None:
                lock_ctx["bg_since"] = time.monotonic()
        elif st == ft.AppLifecycleState.RESUME:
            bg_t = lock_ctx["bg_since"]
            lock_ctx["bg_since"] = None
            if (
                bg_t is not None
                and not lock_ctx["bio_active"]
                and not lock_ctx["locked"]
                and pin.is_pin_set()
                and pin.is_autolock_enabled()
                and (time.monotonic() - bg_t) >= 15.0
            ):
                lock_now()

    def on_language_change(_code: str) -> None:
        page.title = t("app.title")
        render()
        try:
            page.update()
        except Exception:  # noqa: BLE001
            pass

    page.on_app_lifecycle_state_change = on_lifecycle_change
    page.on_disconnect = lambda _e: _stop_old_loop()
    register_listener(on_language_change)

    render()
    page.add(shell)

    # Apply persisted Android Privacy Screen (FLAG_SECURE) immediately after mount
    if native_svc is not None and hasattr(page, "run_task"):
        async def _apply_privacy() -> None:
            await asyncio.sleep(0.2)
            try:
                await native_svc.set_privacy_screen(pin.is_privacy_screen_enabled())
            except Exception:  # noqa: BLE001
                pass
        page.run_task(_apply_privacy)


if __name__ == "__main__":
    ft.run(main)
