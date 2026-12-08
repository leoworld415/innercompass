"""Automatic rolling local & Android Downloads backup engine.

Keeps the user's health history safe automatically without cloud accounts:
* Writes rolling daily JSON snapshots under ``<DATA_DIR>/auto_backups/``
  (retains the most recent 14 dated backups, 1-tap restore inside Settings).
* On Android 10–15 (e.g. Samsung S25+), optionally mirrors the latest snapshot
  to ``Download/InnerCompass/inner_compass_auto_latest.json`` via Android
  ``MediaStore.Downloads`` (zero storage permissions required, survives app
  uninstall, and can be synced automatically by Samsung Cloud / Google Drive).
* Supports three schedules: ``daily`` (default), ``weekly``, and ``on_save``.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from database import DATA_DIR, get_session
from models import AppSetting
from utils import backup_crypto, exporter

CONFIG_KEY = "auto_backup_config"
ENC_PASSPHRASE_KEY = "backup_enc_passphrase"
AUTO_BACKUP_DIR: Path = DATA_DIR / "auto_backups"
MAX_LOCAL_SNAPSHOTS = 14
DOWNLOADS_LATEST_NAME = "inner_compass_auto_latest.json"


def get_backup_password() -> str:
    """Return configured backup encryption passphrase, or empty string if unencrypted."""
    with get_session() as s:
        row = s.get(AppSetting, ENC_PASSPHRASE_KEY)
        return (row.value or "").strip() if row is not None else ""


def is_backup_encryption_enabled() -> bool:
    return len(get_backup_password()) >= 4


def set_backup_password(password: str) -> None:
    pwd = (password or "").strip()
    if len(pwd) < 4:
        raise ValueError("Backup password must be at least 4 characters.")
    with get_session() as s:
        row = s.get(AppSetting, ENC_PASSPHRASE_KEY)
        if row is None:
            s.add(AppSetting(key=ENC_PASSPHRASE_KEY, value=pwd))
        else:
            row.value = pwd


def clear_backup_password() -> None:
    with get_session() as s:
        row = s.get(AppSetting, ENC_PASSPHRASE_KEY)
        if row is not None:
            s.delete(row)


def build_backup_payload() -> tuple[bytes, bool]:
    """Build full JSON backup bytes, encrypting with AES-256 if a backup password is set."""
    plain = exporter.build_full_backup_json_bytes()
    pwd = get_backup_password()
    if len(pwd) >= 4:
        return backup_crypto.encrypt_backup_bytes(plain, pwd), True
    return plain, False


@dataclass(frozen=True)
class AutoBackupConfig:
    enabled: bool = True
    frequency: str = "daily"          # "daily" | "weekly" | "on_save"
    mirror_downloads: bool = True
    last_backup_at: Optional[str] = None
    last_downloads_path: Optional[str] = None


@dataclass(frozen=True)
class AutoBackupSnapshot:
    path: Path
    filename: str
    modified_str: str
    size_kb: float


@dataclass(frozen=True)
class AutoBackupResult:
    local_path: Path
    downloads_path: str
    timestamp: str


def get_config() -> AutoBackupConfig:
    with get_session() as s:
        row = s.get(AppSetting, CONFIG_KEY)
        if row is None:
            return AutoBackupConfig()
        try:
            raw = json.loads(row.value)
        except Exception:  # noqa: BLE001
            return AutoBackupConfig()
    freq = raw.get("frequency", "daily")
    if freq not in ("daily", "weekly", "on_save"):
        freq = "daily"
    return AutoBackupConfig(
        enabled=bool(raw.get("enabled", True)),
        frequency=freq,
        mirror_downloads=bool(raw.get("mirror_downloads", True)),
        last_backup_at=raw.get("last_backup_at"),
        last_downloads_path=raw.get("last_downloads_path"),
    )


def save_config(cfg: AutoBackupConfig) -> None:
    payload = json.dumps(
        {
            "enabled": cfg.enabled,
            "frequency": cfg.frequency,
            "mirror_downloads": cfg.mirror_downloads,
            "last_backup_at": cfg.last_backup_at,
            "last_downloads_path": cfg.last_downloads_path,
        },
        ensure_ascii=False,
    )
    with get_session() as s:
        row = s.get(AppSetting, CONFIG_KEY)
        if row is None:
            s.add(AppSetting(key=CONFIG_KEY, value=payload))
        else:
            row.value = payload


def _parse_ts(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def should_run_now(cfg: Optional[AutoBackupConfig] = None, trigger: str = "startup") -> bool:
    """Return True if an automatic backup is due for ``trigger`` ('startup' | 'save')."""
    c = cfg or get_config()
    if not c.enabled:
        return False

    now = datetime.now()
    last_dt = _parse_ts(c.last_backup_at)
    if last_dt is None:
        return True

    if c.frequency == "on_save":
        if trigger == "save":
            # Throttle rapid back-to-back taps to at most once per 30 seconds
            return (now - last_dt) >= timedelta(seconds=30)
        return last_dt.date() < now.date()

    if c.frequency == "weekly":
        return (now - last_dt) >= timedelta(days=7)

    # Default: "daily" — run once per calendar day (or if >24h old)
    return last_dt.date() < now.date()


def _prune_old_snapshots(backup_dir: Path, keep: int = MAX_LOCAL_SNAPSHOTS) -> None:
    dated = sorted(
        backup_dir.glob("inner_compass_auto_????????.json"),
        key=lambda p: p.name,
        reverse=True,
    )
    for old in dated[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def list_snapshots(limit: int = 14) -> list[AutoBackupSnapshot]:
    """Return existing local auto-backup snapshots, newest first."""
    AUTO_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(
        AUTO_BACKUP_DIR.glob("inner_compass_auto_????????.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    out: list[AutoBackupSnapshot] = []
    for p in files[:limit]:
        try:
            st = p.stat()
            out.append(
                AutoBackupSnapshot(
                    path=p,
                    filename=p.name,
                    modified_str=datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    size_kb=round(st.st_size / 1024.0, 1),
                )
            )
        except OSError:
            continue
    return out


def run_local_backup(force: bool = False, trigger: str = "startup") -> Optional[tuple[Path, bytes, str]]:
    """Write today's rolling local JSON snapshot if due (or ``force=True``).

    Returns ``(local_path, raw_bytes, timestamp_str)`` or ``None`` if skipped.
    """
    cfg = get_config()
    if not force and not should_run_now(cfg, trigger=trigger):
        return None

    AUTO_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    raw_bytes, _is_enc = build_backup_payload()
    now = datetime.now()
    ts_str = now.strftime("%Y-%m-%d %H:%M:%S")

    dated_path = AUTO_BACKUP_DIR / f"inner_compass_auto_{now.strftime('%Y%m%d')}.json"
    latest_path = AUTO_BACKUP_DIR / DOWNLOADS_LATEST_NAME
    dated_path.write_bytes(raw_bytes)
    latest_path.write_bytes(raw_bytes)
    _prune_old_snapshots(AUTO_BACKUP_DIR)

    save_config(
        AutoBackupConfig(
            enabled=cfg.enabled,
            frequency=cfg.frequency,
            mirror_downloads=cfg.mirror_downloads,
            last_backup_at=ts_str,
            last_downloads_path=cfg.last_downloads_path,
        )
    )
    return dated_path, raw_bytes, ts_str


async def run_auto_backup_async(
    *,
    force: bool = False,
    trigger: str = "startup",
    native_service=None,
) -> Optional[AutoBackupResult]:
    """Run local rolling auto-backup and optionally mirror to Android Downloads."""
    cfg = get_config()
    if not force and not should_run_now(cfg, trigger=trigger):
        return None

    res = await asyncio.to_thread(run_local_backup, force, trigger)
    if res is None:
        return None
    local_path, raw_bytes, ts_str = res

    dl_path = ""
    if cfg.mirror_downloads and native_service is not None and hasattr(native_service, "save_backup_to_downloads"):
        try:
            dl_path = await native_service.save_backup_to_downloads(
                DOWNLOADS_LATEST_NAME,
                raw_bytes.decode("utf-8"),
            )
        except Exception:  # noqa: BLE001
            dl_path = ""
        if dl_path:
            cur = get_config()
            save_config(
                AutoBackupConfig(
                    enabled=cur.enabled,
                    frequency=cur.frequency,
                    mirror_downloads=cur.mirror_downloads,
                    last_backup_at=cur.last_backup_at or ts_str,
                    last_downloads_path=dl_path,
                )
            )

    return AutoBackupResult(
        local_path=local_path,
        downloads_path=dl_path,
        timestamp=ts_str,
    )
