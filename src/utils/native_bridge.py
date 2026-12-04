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
