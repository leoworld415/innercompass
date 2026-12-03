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
