"""UI smoke tests verifying views & dialogs construct cleanly with 0 Flet warnings."""
from __future__ import annotations

import unittest
import warnings

import flet as ft

import tests.test_env as test_env
from utils import i18n
from views import dashboard_view, history_view, log_view, settings_view, wisdom_view


class _DummyPage:
    def __init__(self) -> None:
        self.overlay: list = []
        self.services: list = []
        self.controls: list = []
        self.platform = ft.PagePlatform.ANDROID
        self.width = 412
        self.height = 915
        self.theme_mode = ft.ThemeMode.LIGHT
        self.opened: list = []

    def open(self, ctrl) -> None:
        self.opened.append(ctrl)
        if ctrl not in self.overlay:
            self.overlay.append(ctrl)

    def close(self, ctrl) -> None:
        if ctrl in self.overlay:
            self.overlay.remove(ctrl)

    def show_dialog(self, dlg) -> None:
        self.open(dlg)

    def pop_dialog(self) -> None:
        if self.opened:
            self.opened.pop()

    def update(self) -> None:
        pass

    def run_task(self, coro, *args, **kwargs) -> None:
        # Don't execute background async coroutines in synchronous smoke test
        pass


class TestViewsSmoke(unittest.TestCase):
    def setUp(self) -> None:
        test_env.reset_test_db()
        i18n.set_language(i18n.LANG_ZH)

    def test_all_src_modules_import_and_main_app_builds_cleanly(self) -> None:
        """Import EVERY Python module under src/ (including main.py) & build app shell."""
        import importlib
        from pathlib import Path

        src_root = Path(__file__).resolve().parent.parent / "src"
        imported = 0
        for py_file in sorted(src_root.rglob("*.py")):
            if py_file.name == "__init__.py":
                continue
            rel = py_file.relative_to(src_root).with_suffix("")
            mod_name = ".".join(rel.parts)
            importlib.import_module(mod_name)
            imported += 1
        self.assertGreaterEqual(imported, 25)

        import main as app_main

        page = _DummyPage()
        i18n.init_language()
        shell = app_main._build_app(page)
        self.assertIsNotNone(shell)

    def test_all_primary_views_build_with_zero_deprecation_warnings(self) -> None:
        page = _DummyPage()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            self.assertIsNotNone(dashboard_view.build(page))
            self.assertIsNotNone(history_view.build(page))
            self.assertIsNotNone(log_view.build(page))
            self.assertIsNotNone(wisdom_view.build(page))
            self.assertIsNotNone(settings_view.build(page))

        flet_deprecations = [
            str(w.message) for w in caught if "flet" in (w.filename or "").lower()
        ]
        self.assertEqual(flet_deprecations, [], f"Flet deprecation warnings: {flet_deprecations}")

    def test_settings_and_modular_dialogs_open_cleanly(self) -> None:
        from datetime import date
        from database import get_session
        from models import Medication, MoodLog
        from views import meds_view

        with get_session() as s:
            s.add(Medication(name="Quetiapine", dosage="25mg", schedule_time="21:00", is_active=True))
            s.add(MoodLog(log_date=date.today(), mood_score=3, mood_morning=2, mood_evening=4, sleep_hours=7.0))

        page = _DummyPage()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            self.assertIsNotNone(dashboard_view.build(page))
            settings_view._reminders_dialog(page)
            settings_view._export_dialog(page)
            settings_view._cleanup_old_data_dialog(page)
            settings_view._pin_dialog(page)
            settings_view._language_dialog(page)
            settings_view._resources_dialog(page)
            meds_view.open_med_hub_dialog(page)
            meds_view.open_hago_import_dialog(page)
            log_view.open_backfill_dialog(page, on_pick_full_date=lambda _d: None)
            log_view._open_side_effect_dialog(page, date.today(), [], None, lambda: None)

        flet_deprecations = [
            str(w.message) for w in caught if "flet" in (w.filename or "").lower()
        ]
        self.assertEqual(flet_deprecations, [], f"Dialog Flet warnings: {flet_deprecations}")

    def test_ios_platform_shell_and_views_build_cleanly(self) -> None:
        import main as app_main

        page = _DummyPage()
        page.platform = ft.PagePlatform.IOS
        i18n.init_language()
        self.assertIsNotNone(app_main._build_app(page))
        self.assertIsNotNone(dashboard_view.build(page))
        self.assertIsNotNone(log_view.build(page))
        self.assertIsNotNone(settings_view.build(page))


if __name__ == "__main__":
    unittest.main()
