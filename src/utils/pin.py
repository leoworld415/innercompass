"""App Lock & Security settings (PBKDF2 PIN, 5-attempt lockout, Biometrics, Privacy Screen).

* **PIN hashing**: ``pbkdf2_sha256$<iters>$<salt_hex>$<hash_hex>`` using
  200,000 iterations of PBKDF2-HMAC-SHA256 with constant-time verification.
  Legacy ``<salt_hex>:<sha256_hex>`` PINs are verified seamlessly and
  transparently upgraded to PBKDF2 on first unlock.
* **Brute-force cooldown**: 5 consecutive failed PIN attempts trigger a
  persisted 30-second cooldown (survives app restarts).
* **Security preferences**: Biometric (Class 3 strong fingerprint) unlock,
  auto-lock on background, and Android Privacy Screen (``FLAG_SECURE``).
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import time

from database import get_session
from models import AppSetting

PIN_KEY = "pin"
FAIL_COUNT_KEY = "pin_fail_count"
LOCK_UNTIL_KEY = "pin_lock_until"
BIOMETRIC_KEY = "security_biometric_enabled"
AUTOLOCK_KEY = "security_autolock_enabled"
PRIVACY_SCREEN_KEY = "security_privacy_screen"

PBKDF2_PREFIX = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 200_000
MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 30


def _pbkdf2_hash(pin_val: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> str:
    dk = hashlib.pbkdf2_hmac("sha256", pin_val.encode("utf-8"), salt, iterations)
    return dk.hex()


def _legacy_hash(pin_val: str, salt: bytes) -> str:
    return hashlib.sha256(salt + pin_val.encode("utf-8")).hexdigest()


def _get_setting(key: str, default: str = "") -> str:
    with get_session() as s:
        row = s.get(AppSetting, key)
        return row.value if row is not None else default


def _set_setting(key: str, value: str) -> None:
    with get_session() as s:
        row = s.get(AppSetting, key)
        if row is None:
            s.add(AppSetting(key=key, value=value))
        else:
            row.value = value


def _delete_setting(key: str) -> None:
    with get_session() as s:
        row = s.get(AppSetting, key)
        if row is not None:
            s.delete(row)


# --- PIN lifecycle ------------------------------------------------------
def is_pin_set() -> bool:
    with get_session() as s:
        return s.get(AppSetting, PIN_KEY) is not None


def set_pin(pin_val: str) -> None:
    """Store a fresh PBKDF2-HMAC-SHA256 salted hash for ``pin_val``."""
    salt = os.urandom(16)
    encoded = f"{PBKDF2_PREFIX}${PBKDF2_ITERATIONS}${salt.hex()}${_pbkdf2_hash(pin_val, salt)}"
    with get_session() as s:
        row = s.get(AppSetting, PIN_KEY)
        if row is None:
            s.add(AppSetting(key=PIN_KEY, value=encoded))
        else:
            row.value = encoded
        for k in (FAIL_COUNT_KEY, LOCK_UNTIL_KEY):
            r = s.get(AppSetting, k)
            if r is not None:
                s.delete(r)


def clear_pin() -> None:
    with get_session() as s:
        for k in (PIN_KEY, FAIL_COUNT_KEY, LOCK_UNTIL_KEY, BIOMETRIC_KEY):
            row = s.get(AppSetting, k)
            if row is not None:
                s.delete(row)


def get_lockout_remaining_seconds() -> int:
    """Seconds remaining in an active PIN brute-force cooldown (0 if unlocked)."""
    raw = _get_setting(LOCK_UNTIL_KEY, "")
    if not raw:
        return 0
    try:
        until = float(raw)
    except ValueError:
        return 0
    rem = until - time.time()
    if rem <= 0:
        return 0
    return int(math.ceil(rem))


def reset_lockout() -> None:
    """Clear failed-attempt counter & cooldown (after valid PIN or biometric unlock)."""
    with get_session() as s:
        for k in (FAIL_COUNT_KEY, LOCK_UNTIL_KEY):
            row = s.get(AppSetting, k)
            if row is not None:
                s.delete(row)


def _check_pin_value(stored: str, candidate: str) -> tuple[bool, bool]:
    """Return ``(matches, needs_upgrade)``."""
    if stored.startswith(f"{PBKDF2_PREFIX}$"):
        parts = stored.split("$")
        if len(parts) != 4:
            return False, False
        try:
            iters = int(parts[1])
            salt = bytes.fromhex(parts[2])
            expected = parts[3]
        except ValueError:
            return False, False
        actual = _pbkdf2_hash(candidate, salt, iterations=iters)
        return hmac.compare_digest(actual, expected), (iters < PBKDF2_ITERATIONS)

    # Legacy v0.1–v0.4 format: "<salt_hex>:<sha256_hex>"
    try:
        salt_hex, hash_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False, False
    actual = _legacy_hash(candidate, salt)
    return hmac.compare_digest(actual, hash_hex), True


def verify_pin_detailed(pin_val: str) -> tuple[bool, int, int]:
    """Verify ``pin_val`` with brute-force lockout protection.

    Returns ``(ok, remaining_attempts_before_lockout, cooldown_seconds_left)``.
    """
    cooldown = get_lockout_remaining_seconds()
    if cooldown > 0:
        return False, 0, cooldown

    with get_session() as s:
        row = s.get(AppSetting, PIN_KEY)
        if row is None:
            return True, MAX_ATTEMPTS, 0
        stored = row.value

    ok, needs_upgrade = _check_pin_value(stored, pin_val)
    if ok:
        if needs_upgrade:
            set_pin(pin_val)
        else:
            reset_lockout()
        return True, MAX_ATTEMPTS, 0

    # Record failed attempt
    try:
        fails = int(_get_setting(FAIL_COUNT_KEY, "0") or "0")
    except ValueError:
        fails = 0
    fails += 1

    if fails >= MAX_ATTEMPTS:
        _set_setting(FAIL_COUNT_KEY, "0")
        _set_setting(LOCK_UNTIL_KEY, str(time.time() + LOCKOUT_SECONDS))
        return False, 0, LOCKOUT_SECONDS

    _set_setting(FAIL_COUNT_KEY, str(fails))
    return False, MAX_ATTEMPTS - fails, 0


def verify_pin(pin_val: str) -> bool:
    """Boolean convenience wrapper around :func:`verify_pin_detailed`."""
    ok, _, _ = verify_pin_detailed(pin_val)
    return ok


# --- Security feature flags ---------------------------------------------
def is_biometric_enabled() -> bool:
    return is_pin_set() and _get_setting(BIOMETRIC_KEY, "0") == "1"


def set_biometric_enabled(enabled: bool) -> None:
    _set_setting(BIOMETRIC_KEY, "1" if (enabled and is_pin_set()) else "0")


def is_autolock_enabled() -> bool:
    return _get_setting(AUTOLOCK_KEY, "1") == "1"


def set_autolock_enabled(enabled: bool) -> None:
    _set_setting(AUTOLOCK_KEY, "1" if enabled else "0")


def is_privacy_screen_enabled() -> bool:
    return _get_setting(PRIVACY_SCREEN_KEY, "0") == "1"


def set_privacy_screen_enabled(enabled: bool) -> None:
    _set_setting(PRIVACY_SCREEN_KEY, "1" if enabled else "0")
