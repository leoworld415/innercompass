"""Unit tests for proactive Android medication & mood reminder scheduling."""
from __future__ import annotations

import unittest

import tests.test_env as test_env
from database import get_session
from models import Medication
from utils import reminders


class TestReminders(unittest.TestCase):
    def setUp(self) -> None:
        test_env.reset_test_db()

    def test_build_android_alarm_specs_scheduled_meds_midnight_wrap_and_moods(self) -> None:
        with get_session() as s:
            s.add_all(
                [
                    Medication(
                        name="Lithium",
                        dosage="400mg",
                        schedule_time="08:00",
                        is_prn=False,
                        is_active=True,
                    ),
                    Medication(
                        name="NightMed",
                        dosage="25mg",
                        schedule_time="00:05",
                        is_prn=False,
                        is_active=True,
                    ),
                    Medication(
                        name="Lorazepam",
                        dosage="1mg",
                        schedule_time="22:00",
                        is_prn=True,
                        is_active=True,
                    ),
                    Medication(
                        name="OldStoppedMed",
                        dosage="50mg",
                        schedule_time="12:00",
                        is_prn=False,
                        is_active=False,
                    ),
                ]
            )

        cfg = reminders.ReminderConfig(
            enabled=True,
            lead_minutes=15,
            mood_enabled=True,
            mood_morning_on=True,
            mood_morning_time="09:30",
            mood_afternoon_on=True,
            mood_afternoon_time="15:00",
            mood_evening_on=True,
            mood_evening_time="21:30",
        )
        reminders.save_config(cfg)

        specs = reminders.build_android_alarm_specs("zh-HK")
        med_specs = [x for x in specs if x["channel"] == "innercompass_meds"]
        mood_specs = [x for x in specs if x["channel"] == "innercompass_mood"]

        # Only the 2 active non-PRN meds should be scheduled
        self.assertEqual(len(med_specs), 2)
        times = {(x["hour"], x["minute"]) for x in med_specs}
        # 08:00 - 15m = 07:45; 00:05 - 15m wraps cleanly to 23:50
        self.assertEqual(times, {(7, 45), (23, 50)})

        # All 3 mood check-in slots scheduled
        self.assertEqual(len(mood_specs), 3)
        mood_times = {(x["hour"], x["minute"]) for x in mood_specs}
        self.assertEqual(mood_times, {(9, 30), (15, 0), (21, 30)})

        # All alarm IDs must be unique positive integers
        ids = [x["id"] for x in specs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i > 0 for i in ids))

    def test_disabled_meds_and_moods_produce_zero_alarms(self) -> None:
        with get_session() as s:
            s.add(Medication(name="Lithium", dosage="400mg", schedule_time="08:00", is_active=True))

        reminders.save_config(
            reminders.ReminderConfig(
                enabled=False,
                mood_enabled=False,
                mood_morning_on=True,
                mood_evening_on=True,
            )
        )
        self.assertEqual(reminders.build_android_alarm_specs("en"), [])


if __name__ == "__main__":
    unittest.main()
