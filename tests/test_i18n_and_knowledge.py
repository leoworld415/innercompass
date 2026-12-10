"""Unit tests for bilingual i18n parity and offline medication knowledge catalog."""
from __future__ import annotations

import unittest

import tests.test_env as test_env
from database import get_session
from models import WisdomEntry
from utils import i18n, med_knowledge


class TestI18nAndMedKnowledge(unittest.TestCase):
    def setUp(self) -> None:
        test_env.reset_test_db()
        i18n.set_language(i18n.LANG_EN)

    def test_i18n_100_percent_en_and_zh_hk_parity(self) -> None:
        self.assertGreater(len(i18n.STRINGS), 200)
        missing_en = [k for k, v in i18n.STRINGS.items() if not v.get(i18n.LANG_EN)]
        missing_zh = [k for k, v in i18n.STRINGS.items() if not v.get(i18n.LANG_ZH)]
        self.assertEqual(missing_en, [], f"Missing EN translations: {missing_en}")
        self.assertEqual(missing_zh, [], f"Missing zh-HK translations: {missing_zh}")

    def test_i18n_language_switch_and_formatting(self) -> None:
        i18n.set_language(i18n.LANG_EN)
        self.assertEqual(i18n.t("app.title"), "InnerCompass")
        i18n.set_language(i18n.LANG_ZH)
        self.assertEqual(i18n.t("app.title"), "心內羅盤")
        formatted = i18n.t("dashboard.period_label", start="2026-01-01", end="2026-01-31")
        self.assertIn("2026-01-01", formatted)
        self.assertIn("2026-01-31", formatted)

    def test_med_knowledge_offline_catalog_matching_and_sync(self) -> None:
        self.assertGreaterEqual(len(med_knowledge.MED_LIBRARY), 30)
        for sample in (
            "LITHIUM CARBONATE TAB 250MG",
            "DESVENLAFAXINE EXTENDED RELEASE TAB 50MG",
            "QUETIAPINE FUMARATE TAB 25MG",
            "XIGDUO XR EXTENDED RELEASE TAB 10MG/1000MG",
        ):
            guide = med_knowledge.match_offline_guide(sample)
            self.assertIsNotNone(guide, f"Expected offline guide for {sample}")

        i18n.set_language(i18n.LANG_ZH)
        added = med_knowledge.sync_wisdom_for_medications(
            [("QUETIAPINE TAB 25MG", "睡前一粒"), ("LITHIUM TAB 250MG", "晚飯後兩粒")],
            allow_online_lookup=False,
        )
        self.assertEqual(len(added), 2)
        with get_session() as s:
            self.assertEqual(s.query(WisdomEntry).count(), 2)

        # Second sync must deduplicate and add 0
        added_again = med_knowledge.sync_wisdom_for_medications(
            [("QUETIAPINE TAB 25MG", "睡前一粒")],
            allow_online_lookup=False,
        )
        self.assertEqual(added_again, [])


if __name__ == "__main__":
    unittest.main()
