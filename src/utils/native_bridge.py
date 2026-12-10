"""Shared helper to access the bundled Android native service (OCR, Biometric, Privacy Screen, Downloads Backup)."""
from __future__ import annotations

import flet as ft


def get_native_service(page: ft.Page):
    """Return the shared MlKitOcr / native Android service if available, else None."""
    try:
        from flet_mlkit_ocr import MlKitOcr
    except ImportError:
        return None
    for svc in page.services:
        if isinstance(svc, MlKitOcr):
            return svc
    svc = MlKitOcr()
    page.services.append(svc)
    return svc


def schedule_auto_backup(page: ft.Page, trigger: str = "save", force: bool = False) -> None:
    """Schedule a non-blocking auto-backup task on ``page`` if due."""
    from utils import auto_backup

    if not force and not auto_backup.should_run_now(trigger=trigger):
        return
    native_svc = get_native_service(page)

    async def _job() -> None:
        try:
            await auto_backup.run_auto_backup_async(
                force=force,
                trigger=trigger,
                native_service=native_svc,
            )
        except Exception:  # noqa: BLE001
            pass

    if hasattr(page, "run_task"):
        page.run_task(_job)
    else:
        # Fallback for mock pages in unit tests
        try:
            auto_backup.run_local_backup(force=force, trigger=trigger)
        except Exception:  # noqa: BLE001
            pass


def schedule_reminder_sync(page: ft.Page, request_permission: bool = False) -> None:
    """Sync all active daily Medication + Mood alarms to Android AlarmManager."""
    import json
    from utils import reminders
    from utils.i18n import get_language

    native_svc = get_native_service(page)
    if native_svc is None or not hasattr(native_svc, "sync_daily_reminders"):
        return

    async def _job() -> None:
        try:
            if request_permission and hasattr(native_svc, "request_notification_permission"):
                await native_svc.request_notification_permission()
            specs = reminders.build_android_alarm_specs(lang=get_language())
            await native_svc.sync_daily_reminders(json.dumps(specs, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            pass

    if hasattr(page, "run_task"):
        page.run_task(_job)
