"""Unit tests for full backup/restore, 1-year data cleanup, and PBKDF2 PIN security."""
from __future__ import annotations

import hashlib
import os
import unittest
from datetime import date, timedelta

import tests.test_env as test_env
from database import get_session
from models import AppSetting, DispensingRecord, Medication, MedicationLog, MoodLog, SideEffectLog
from utils import backup_crypto, exporter, maintenance, pin


class TestExporterMaintenanceAndPin(unittest.TestCase):
    def setUp(self) -> None:
        test_env.reset_test_db()

    def test_full_backup_and_restore_plain_and_encrypted(self) -> None:
        today = date.today()
        with get_session() as s:
            med = Medication(name="Quetiapine", dosage="50mg", schedule_time="22:00", is_active=True)
            s.add(med)
            s.flush()
            s.add(
                MoodLog(
                    log_date=today,
                    mood_score=3,
                    mood_morning=2,
                    mood_afternoon=3,
                    mood_evening=4,
                    sleep_hours=7.5,
                    notes="測試日內情緒記錄",
                )
            )
            s.add(MedicationLog(log_date=today, medication_id=med.id, taken=True))

        plain_bytes = exporter.build_full_backup_json_bytes()
        enc_bytes = backup_crypto.encrypt_backup_bytes(plain_bytes, "RestorePass88")

        # Wipe database completely then verify missing password is rejected
        test_env.reset_test_db()
        with self.assertRaises(ValueError):
            exporter.restore_full_backup_json_bytes(enc_bytes)

        # Restore directly from encrypted envelope with password
        stats = exporter.restore_full_backup_json_bytes(enc_bytes, password="RestorePass88")
        self.assertGreaterEqual(stats.get("moods", 0), 1)
        self.assertGreaterEqual(stats.get("meds", 0), 1)
        self.assertGreaterEqual(stats.get("med_logs", 0), 1)

        with get_session() as s:
            ml = s.query(MoodLog).first()
            self.assertIsNotNone(ml)
            assert ml is not None
            self.assertEqual(ml.mood_morning, 2)
            self.assertEqual(ml.mood_evening, 4)
            self.assertEqual(ml.notes, "測試日內情緒記錄")
            self.assertEqual(s.query(Medication).count(), 1)
            self.assertEqual(s.query(MedicationLog).count(), 1)

    def test_cleanup_old_data_preserves_recent_logs_and_medications(self) -> None:
        ref = date(2026, 12, 10)
        old_day = ref - timedelta(days=400)
        recent_day = ref - timedelta(days=30)

        with get_session() as s:
            med = Medication(name="Lithium", dosage="400mg", schedule_time="21:00", is_active=True)
            s.add(med)
            s.flush()
            s.add_all(
                [
                    MoodLog(log_date=old_day, mood_score=2, sleep_hours=5.0),
                    MoodLog(log_date=recent_day, mood_score=3, sleep_hours=7.5),
                    MedicationLog(log_date=old_day, medication_id=med.id, taken=True),
                    MedicationLog(log_date=recent_day, medication_id=med.id, taken=True),
                    SideEffectLog(log_date=old_day, symptom="Dry mouth", severity=2),
                    SideEffectLog(log_date=recent_day, symptom="Drowsiness", severity=1),
                    DispensingRecord(dispense_date=old_day, clinic="HA Clinic", items_json="[]"),
                ]
            )

        preview = maintenance.preview_old_data(days=365, ref_date=ref)
        self.assertEqual(preview.mood_logs, 1)
        self.assertEqual(preview.medication_logs, 1)
        self.assertEqual(preview.side_effect_logs, 1)
        self.assertEqual(preview.dispensing_records, 1)

        # Purge daily logs only (keep dispensing)
        res = maintenance.purge_old_data(days=365, include_dispensing=False, ref_date=ref)
        self.assertEqual(res.deleted_moods, 1)
        self.assertEqual(res.deleted_med_logs, 1)
        self.assertEqual(res.deleted_side_effects, 1)
        self.assertEqual(res.deleted_dispensing, 0)

        with get_session() as s:
            self.assertEqual(s.query(Medication).count(), 1)
            self.assertEqual(s.query(MoodLog).count(), 1)
            self.assertEqual(s.query(MoodLog).first().log_date, recent_day)
            self.assertEqual(s.query(DispensingRecord).count(), 1)

    def test_pin_pbkdf2_legacy_upgrade_and_lockout(self) -> None:
        # Simulate legacy SHA-256 PIN format and verify transparent upgrade to PBKDF2
        salt = os.urandom(16)
        legacy = f"{salt.hex()}:{hashlib.sha256(salt + b'2468').hexdigest()}"
        with get_session() as s:
            s.add(AppSetting(key=pin.PIN_KEY, value=legacy))

        self.assertTrue(pin.verify_pin("2468"))
        with get_session() as s:
            upgraded = s.get(AppSetting, pin.PIN_KEY).value
        self.assertTrue(upgraded.startswith(pin.PBKDF2_PREFIX + "$"))

        # 5 consecutive failures must trigger cooldown
        for _ in range(pin.MAX_ATTEMPTS):
            self.assertFalse(pin.verify_pin("0000"))
        self.assertGreater(pin.get_lockout_remaining_seconds(), 0)
        # Even right PIN is blocked during cooldown
        self.assertFalse(pin.verify_pin("2468"))
        pin.reset_lockout()
        self.assertTrue(pin.verify_pin("2468"))


if __name__ == "__main__":
    unittest.main()
