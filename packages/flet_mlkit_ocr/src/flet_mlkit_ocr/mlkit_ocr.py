"""Flet Service control bridging Python to on-device Google ML Kit OCR."""
from __future__ import annotations

import base64
import flet as ft


@ft.control("MlKitOcr")
class MlKitOcr(ft.Service):
    """On-device Chinese + Latin text recognition via Google ML Kit (Android/iOS)."""

    async def recognize_file(
        self,
        file_path: str,
        script: str = "chinese",
    ) -> str:
        """Run on-device OCR directly on a local image file path."""
        res = await self._invoke_method(
            "recognize_file",
            {"file_path": file_path, "script": script},
        )
        return str(res or "")

    async def recognize_bytes(
        self,
        image_bytes: bytes,
        script: str = "chinese",
    ) -> str:
        """Run on-device OCR on raw PNG/JPEG bytes and return line-ordered text."""
        b64 = base64.b64encode(image_bytes).decode("ascii")
        res = await self._invoke_method(
            "recognize_bytes",
            {"image_base64": b64, "script": script},
        )
        return str(res or "")

    async def can_biometric(self) -> bool:
        """True if Android device has Class 3 strong biometrics (e.g. ultrasonic fingerprint)."""
        res = await self._invoke_method("can_biometric", {})
        return bool(res)

    async def authenticate_biometric(
        self,
        title: str = "Unlock InnerCompass",
        subtitle: str = "",
        cancel_text: str = "Use PIN",
    ) -> dict:
        """Show native Android BiometricPrompt (BIOMETRIC_STRONG only)."""
        res = await self._invoke_method(
            "authenticate_biometric",
            {"title": title, "subtitle": subtitle, "cancel_text": cancel_text},
            timeout=120,
        )
        if isinstance(res, dict):
            return res
        return {"ok": False, "reason": "error", "message": ""}

    async def set_privacy_screen(self, enabled: bool) -> bool:
        """Enable/disable Android FLAG_SECURE (hides recent apps thumbnail & blocks screenshots)."""
        res = await self._invoke_method("set_privacy_screen", {"enabled": bool(enabled)})
        return bool(res)

    async def save_backup_to_downloads(self, file_name: str, content: str) -> str:
        """Mirror a JSON auto-backup to Android Downloads/InnerCompass (zero permissions)."""
        res = await self._invoke_method(
            "save_backup_to_downloads",
            {"file_name": file_name, "content": content},
            timeout=30,
        )
        return str(res or "")

    async def share_backup_file(
        self,
        file_name: str,
        content: str,
        chooser_title: str = "Share Backup to Google Drive",
    ) -> bool:
        """Write backup to MediaStore.Downloads and open Android Share Sheet (e.g. Google Drive)."""
        res = await self._invoke_method(
            "share_backup_file",
            {
                "file_name": file_name,
                "content": content,
                "chooser_title": chooser_title,
            },
            timeout=30,
        )
        return bool(res)

    async def request_notification_permission(self) -> bool:
        """Request Android 13+ POST_NOTIFICATIONS runtime permission."""
        res = await self._invoke_method("request_notification_permission", {}, timeout=60)
        return bool(res)

    async def sync_daily_reminders(self, alarms_json: str) -> int:
        """Schedule all daily Medication + Mood alarms in Android AlarmManager."""
        res = await self._invoke_method(
            "sync_daily_reminders",
            {"alarms_json": alarms_json},
            timeout=30,
        )
        return int(res or 0)

    async def show_instant_notification(
        self,
        notif_id: int,
        channel: str,
        title: str,
        body: str,
    ) -> bool:
        """Display an immediate Android system notification."""
        res = await self._invoke_method(
            "show_instant_notification",
            {"id": int(notif_id), "channel": channel, "title": title, "body": body},
            timeout=15,
        )
        return bool(res)
