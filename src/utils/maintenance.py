"""Database maintenance helpers — preview and safely purge data older than 1 year.

Removes historical daily logs strictly older than ``cutoff = today - days``:
* ``MoodLog`` (``log_date < cutoff``)
* ``MedicationLog`` (``log_date < cutoff``)
* ``SideEffectLog`` (``log_date < cutoff``)
* Optionally ``DispensingRecord`` (``dispense_date < cutoff``)

NEVER touches active/inactive ``Medication`` definitions, ``WisdomEntry``
articles, or ``AppSetting`` preferences. Runs SQLite ``VACUUM`` after deletion
so disk space is actually reclaimed on the device.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import text

from database import DB_PATH, engine, get_session
from models import DispensingRecord, MedicationLog, MoodLog, SideEffectLog

DEFAULT_RETENTION_DAYS = 365


@dataclass(frozen=True)
class OldDataSummary:
    cutoff_date: date
    mood_logs: int
    medication_logs: int
    side_effect_logs: int
    dispensing_records: int

    @property
    def daily_logs_total(self) -> int:
        return self.mood_logs + self.medication_logs + self.side_effect_logs

    @property
    def grand_total(self) -> int:
        return self.daily_logs_total + self.dispensing_records


@dataclass(frozen=True)
class PurgeResult:
    cutoff_date: date
    deleted_moods: int
    deleted_med_logs: int
    deleted_side_effects: int
    deleted_dispensing: int
    bytes_reclaimed: int

    @property
    def total_deleted(self) -> int:
        return (
            self.deleted_moods
            + self.deleted_med_logs
            + self.deleted_side_effects
            + self.deleted_dispensing
        )


def preview_old_data(
    days: int = DEFAULT_RETENTION_DAYS,
    ref_date: Optional[date] = None,
) -> OldDataSummary:
    """Count records strictly older than ``ref_date - days`` without deleting anything."""
    cutoff = (ref_date or date.today()) - timedelta(days=days)
    with get_session() as s:
        mood_cnt = s.query(MoodLog).filter(MoodLog.log_date < cutoff).count()
        med_log_cnt = s.query(MedicationLog).filter(MedicationLog.log_date < cutoff).count()
        se_cnt = s.query(SideEffectLog).filter(SideEffectLog.log_date < cutoff).count()
        disp_cnt = (
            s.query(DispensingRecord)
            .filter(DispensingRecord.dispense_date < cutoff)
            .count()
        )
    return OldDataSummary(
        cutoff_date=cutoff,
        mood_logs=mood_cnt,
        medication_logs=med_log_cnt,
        side_effect_logs=se_cnt,
        dispensing_records=disp_cnt,
    )


def purge_old_data(
    days: int = DEFAULT_RETENTION_DAYS,
    include_dispensing: bool = False,
    ref_date: Optional[date] = None,
) -> PurgeResult:
    """Delete historical logs strictly older than ``ref_date - days`` and VACUUM SQLite."""
    cutoff = (ref_date or date.today()) - timedelta(days=days)
    size_before = DB_PATH.stat().st_size if DB_PATH.exists() else 0

    with get_session() as s:
        del_moods = (
            s.query(MoodLog)
            .filter(MoodLog.log_date < cutoff)
            .delete(synchronize_session=False)
        )
        del_med_logs = (
            s.query(MedicationLog)
            .filter(MedicationLog.log_date < cutoff)
            .delete(synchronize_session=False)
        )
        del_se = (
            s.query(SideEffectLog)
            .filter(SideEffectLog.log_date < cutoff)
            .delete(synchronize_session=False)
        )
        del_disp = 0
        if include_dispensing:
            del_disp = (
                s.query(DispensingRecord)
                .filter(DispensingRecord.dispense_date < cutoff)
                .delete(synchronize_session=False)
            )

    # Reclaim freed pages inside inner_compass.db (must run outside transaction)
    if (del_moods + del_med_logs + del_se + del_disp) > 0:
        try:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(text("VACUUM"))
        except Exception:  # noqa: BLE001
            pass

    size_after = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    reclaimed = max(0, size_before - size_after)

    return PurgeResult(
        cutoff_date=cutoff,
        deleted_moods=int(del_moods),
        deleted_med_logs=int(del_med_logs),
        deleted_side_effects=int(del_se),
        deleted_dispensing=int(del_disp),
        bytes_reclaimed=reclaimed,
    )
