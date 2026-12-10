"""Unit tests for Hong Kong Hospital Authority (HA Go) OCR & file importer."""
from __future__ import annotations

import unittest
from datetime import date

import tests.test_env as test_env
from database import get_session
from models import DispensingRecord, Medication
from utils.hago_importer import (
    commit_hago_import,
    merge_parsed_records,
    parse_hago_text,
    parse_hago_texts_batch,
)


class TestHaGoImporter(unittest.TestCase):
    def setUp(self) -> None:
        test_env.reset_test_db()

    def test_parse_single_xigduo_screenshot_text(self) -> None:
        raw = """
        11:21 5G 100%
        配藥紀錄
        2026年5月19日 星期二
        最新紀錄 所有紀錄
        2026年5月19日 李嘉誠專科診所/ 內科-普通科2組
        XIGDUO XR EXTENDED RELEASE TAB
        10MG/1000MG
        口服晚餐時一次，每次一粒
        如有疑問，請向你的醫生、藥劑師或有關醫護人員查詢。
        """
        rec = parse_hago_text(raw)
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(rec.dispense_date, date(2026, 5, 19))
        self.assertIn("李嘉誠專科診所", rec.clinic)
        self.assertEqual(len(rec.items), 1)
        item = rec.items[0]
        self.assertIn("XIGDUO XR", item.name.upper())
        self.assertFalse(item.is_prn)
        self.assertEqual(item.schedule_time, "19:00")

    def test_parse_multi_med_and_prn_detection(self) -> None:
        raw = """
        2026年8月26日 李嘉誠專科診所/ 精神科-成人科
        DESVENLAFAXINE EXTENDED RELEASE TAB 50MG
        口服早上一次，每次兩粒
        QUETIAPINE FUMARATE TAB 25MG
        口服睡前一次，每次一粒
        LORAZEPAM TAB 1MG
        需要時口服半粒（焦慮或失眠）
        """
        rec = parse_hago_text(raw)
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(len(rec.items), 3)
        by_name = {it.name.upper(): it for it in rec.items}
        des = next(v for k, v in by_name.items() if "DESVENLAFAXINE" in k)
        quet = next(v for k, v in by_name.items() if "QUETIAPINE" in k)
        lora = next(v for k, v in by_name.items() if "LORAZEPAM" in k)

        self.assertFalse(des.is_prn)
        self.assertEqual(des.schedule_time, "08:00")
        self.assertFalse(quet.is_prn)
        self.assertEqual(quet.schedule_time, "21:00")
        self.assertTrue(lora.is_prn)

    def test_batch_merge_deduplicates_identical_meds(self) -> None:
        txt1 = """
        2026年8月26日 瑪麗醫院精神科
        LITHIUM CARBONATE TAB 250MG
        口服晚上一次，每次兩粒
        """
        txt2 = """
        2026年8月26日 瑪麗醫院精神科
        LITHIUM CARBONATE TAB 250MG
        口服晚上一次，每次兩粒
        LAMOTRIGINE TAB 100MG
        口服早上一次，每次一粒
        """
        records = parse_hago_texts_batch([txt1, txt2])
        merged = merge_parsed_records(records)
        self.assertEqual(len(merged), 1)
        self.assertEqual(len(merged[0].items), 2)

    def test_commit_hago_import_creates_dispensing_and_syncs_medications(self) -> None:
        rec = parse_hago_text(
            """
            2026年9月1日 威爾斯親王醫院精神科
            QUETIAPINE TAB 50MG
            口服睡前一次，每次一粒
            """
        )
        assert rec is not None
        saved_disp, saved_meds = commit_hago_import([rec], sync_active_meds=True)
        self.assertEqual(saved_disp, 1)
        self.assertEqual(saved_meds, 1)

        with get_session() as s:
            self.assertEqual(s.query(DispensingRecord).count(), 1)
            meds = s.query(Medication).all()
            self.assertEqual(len(meds), 1)
            self.assertIn("QUETIAPINE", meds[0].name.upper())
            self.assertFalse(meds[0].is_prn)


if __name__ == "__main__":
    unittest.main()
