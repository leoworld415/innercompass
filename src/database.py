"""SQLite engine + session factory for InnerCompass.

Storage location is platform-aware:

* **Mobile (Android / iOS, packaged via ``flet build``)** — Flet exposes the
  app's writable persistent directory through the ``FLET_APP_STORAGE_DATA``
  env var. That's where the DB belongs so it survives app restarts and isn't
  wiped by the OS.
* **Desktop dev** — falls back to ``./app_data/`` next to the project so
  you can eyeball the file during development.

Call :func:`init_db` once at app start-up to create tables and the FTS5
virtual table used by the Wisdom Vault search.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def _resolve_data_dir() -> Path:
    """Pick the right writable folder for this platform."""
    mobile = os.environ.get("FLET_APP_STORAGE_DATA")
    if mobile:
        return Path(mobile)
    return Path(__file__).resolve().parent.parent / "app_data"


DATA_DIR: Path = _resolve_data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH: Path = DATA_DIR / "inner_compass.db"


engine: Engine = create_engine(
    f"sqlite:///{DB_PATH}",
    echo=False,
    future=True,
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _enable_sqlite_pragmas(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
    future=True,
)


@contextmanager
def get_session() -> Iterator[Session]:
    """Yield a session; commits on success, rolls back on error."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


FTS_SQL = [
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS wisdom_fts
    USING fts5(
        title, content, category,
        content='wisdom_entries',
        content_rowid='id',
        tokenize='porter unicode61'
    );
    """,
    """
    CREATE TRIGGER IF NOT EXISTS wisdom_ai AFTER INSERT ON wisdom_entries
    BEGIN
        INSERT INTO wisdom_fts(rowid, title, content, category)
        VALUES (new.id, new.title, new.content, new.category);
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS wisdom_ad AFTER DELETE ON wisdom_entries
    BEGIN
        INSERT INTO wisdom_fts(wisdom_fts, rowid, title, content, category)
        VALUES ('delete', old.id, old.title, old.content, old.category);
    END;
    """,
    """
    CREATE TRIGGER IF NOT EXISTS wisdom_au AFTER UPDATE ON wisdom_entries
    BEGIN
        INSERT INTO wisdom_fts(wisdom_fts, rowid, title, content, category)
        VALUES ('delete', old.id, old.title, old.content, old.category);
        INSERT INTO wisdom_fts(rowid, title, content, category)
        VALUES (new.id, new.title, new.content, new.category);
    END;
    """,
]


def init_db() -> None:
    """Create all tables + FTS5 virtual table, triggers, and safe column migrations."""
    import models  # noqa: F401 — registers mappers on Base
    models.Base.metadata.create_all(engine)
    with engine.begin() as conn:
        # Non-destructive column migrations for existing local SQLite databases.
        med_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(medications)")).all()
        }
        if "is_prn" not in med_cols:
            conn.execute(
                text("ALTER TABLE medications ADD COLUMN is_prn BOOLEAN NOT NULL DEFAULT 0")
            )
        if "instructions" not in med_cols:
            conn.execute(
                text("ALTER TABLE medications ADD COLUMN instructions TEXT")
            )
        mood_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(mood_logs)")).all()
        }
        for col in ("mood_morning", "mood_afternoon", "mood_evening"):
            if col not in mood_cols:
                conn.execute(text(f"ALTER TABLE mood_logs ADD COLUMN {col} INTEGER"))
        for stmt in FTS_SQL:
            conn.execute(text(stmt))
