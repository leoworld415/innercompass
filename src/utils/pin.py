"""Simple PIN lock.

Stored as ``"<salt_hex>:<hash_hex>"`` in the ``app_settings`` table under
key ``"pin"``.  SHA-256 over (salt || pin) — good enough for a local device
lock; this is not protecting against a motivated attacker with disk access,
just a casual privacy gate.
"""
from __future__ import annotations

import hashlib
import os

from database import get_session
from models import AppSetting

PIN_KEY = "pin"


def _hash(pin: str, salt: bytes) -> str:
    digest = hashlib.sha256(salt + pin.encode("utf-8")).hexdigest()
    return digest


def is_pin_set() -> bool:
    with get_session() as s:
        return s.get(AppSetting, PIN_KEY) is not None


def set_pin(pin: str) -> None:
    """Store a fresh salt+hash for ``pin``."""
    salt = os.urandom(16)
    value = salt.hex() + ":" + _hash(pin, salt)
    with get_session() as s:
        row = s.get(AppSetting, PIN_KEY)
        if row is None:
            s.add(AppSetting(key=PIN_KEY, value=value))
        else:
            row.value = value


def clear_pin() -> None:
    with get_session() as s:
        row = s.get(AppSetting, PIN_KEY)
        if row is not None:
            s.delete(row)


def verify_pin(pin: str) -> bool:
    with get_session() as s:
        row = s.get(AppSetting, PIN_KEY)
        if row is None:
            return True  # no PIN set -> no lock
        try:
            salt_hex, hash_hex = row.value.split(":", 1)
        except ValueError:
            return False
        salt = bytes.fromhex(salt_hex)
        return _hash(pin, salt) == hash_hex
