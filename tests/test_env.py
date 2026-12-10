"""Isolated test environment bootstrapper.

MUST be imported before any module under ``src/`` so that ``database.py``
binds to an isolated temporary SQLite database instead of the user's
real ``app_data/inner_compass.db``.
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

_TMP_DIR = Path(tempfile.mkdtemp(prefix="innercompass_tests_"))
os.environ["FLET_APP_STORAGE_DATA"] = str(_TMP_DIR)


def _cleanup_tmp() -> None:
    try:
        from database import engine

        engine.dispose()
    except Exception:
        pass
    shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup_tmp)


def reset_test_db() -> None:
    """Drop and recreate all tables inside the isolated test database."""
    import database
    from models import Base

    Base.metadata.drop_all(bind=database.engine)
    Base.metadata.create_all(bind=database.engine)
