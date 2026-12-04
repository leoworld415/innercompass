"""SQLAlchemy models for InnerCompass.

Schema overview
---------------
* ``MoodLog``          — one row per day: mood score, sleep hours, free-text notes.
* ``Medication``       — user-defined medication with dosage + scheduled time.
* ``MedicationLog``    — daily "taken / not taken" checkmarks per medication.
* ``WisdomEntry``      — markdown snippets for the local Wiki (mirrored into FTS5).
* ``AppSetting``       — simple key/value store (PIN hash, flags, etc.).

All tables live in a single SQLite file at ``app_data/inner_compass.db``.
The FTS5 virtual table ``wisdom_fts`` is created in
:func:`src.database.init_db` and kept in sync via triggers.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
)


class Base(DeclarativeBase):
    """Base class for all ORM models."""


# ---------------------------------------------------------------------------
# Mood & sleep
# ---------------------------------------------------------------------------
class MoodLog(Base):
    """A single daily mood entry.

    The combination of (log_date) is unique — one entry per day.
    To edit, upsert against ``log_date``.
    """

    __tablename__ = "mood_logs"
    __table_args__ = (UniqueConstraint("log_date", name="uq_mood_logs_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    log_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    mood_score: Mapped[int] = mapped_column(Integer, nullable=False)
    """1–5 overall/daily summary score. 1 = very low, 3 = neutral, 5 = very high."""
    mood_morning: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    """Optional intra-day morning mood score (1–5)."""
    mood_afternoon: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    """Optional intra-day afternoon mood score (1–5)."""
    mood_evening: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    """Optional intra-day evening mood score (1–5)."""
    sleep_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MoodLog {self.log_date} score={self.mood_score}>"


# ---------------------------------------------------------------------------
# Medication management
# ---------------------------------------------------------------------------
class Medication(Base):
    """A medication the user takes — name, dose, and scheduled time."""

    __tablename__ = "medications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    dosage: Mapped[str] = mapped_column(String(64), nullable=False)
    """Free-form, e.g. ``"200 mg"`` or ``"1 tablet"``."""
    schedule_time: Mapped[str] = mapped_column(String(8), nullable=False)
    """``HH:MM`` 24-hour — stored as text for simplicity."""
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_prn: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """True = As-needed / PRN (需要時服用); False = Regular scheduled (定時服用)."""
    instructions: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    """Dispensing label instructions, e.g. ``'口服晚上一次，每次兩粒'``."""
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    logs: Mapped[List["MedicationLog"]] = relationship(
        back_populates="medication",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Medication {self.name} {self.dosage} @ {self.schedule_time}>"


class MedicationLog(Base):
    """Daily tick-box indicating whether a dose was taken."""

    __tablename__ = "medication_logs"
    __table_args__ = (
        UniqueConstraint(
            "medication_id", "log_date", name="uq_medication_logs_med_date"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    medication_id: Mapped[int] = mapped_column(
        ForeignKey("medications.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    log_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    taken: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    taken_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    medication: Mapped[Medication] = relationship(back_populates="logs")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MedicationLog med={self.medication_id} {self.log_date} taken={self.taken}>"


class SideEffectLog(Base):
    """A medication side-effect record logged by the user for a given day."""

    __tablename__ = "side_effect_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    log_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    medication_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("medications.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    symptom: Mapped[str] = mapped_column(String(128), nullable=False)
    """Preset key (e.g. ``'drowsiness'``, ``'tremor'``, ``'rash'``) or custom text."""
    severity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    """1 = mild, 2 = moderate, 3 = severe."""
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    medication: Mapped[Optional[Medication]] = relationship()

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SideEffectLog {self.log_date} {self.symptom!r} sev={self.severity}>"


class DispensingRecord(Base):
    """A clinic dispensing / prescription snapshot (e.g. HA Go 配藥紀錄)."""

    __tablename__ = "dispensing_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dispense_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    clinic: Mapped[str] = mapped_column(String(256), nullable=False)
    items_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    """JSON list of dicts: name, dosage, instructions, is_prn, schedule_time."""
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DispensingRecord {self.dispense_date} {self.clinic!r}>"


# ---------------------------------------------------------------------------
# Wisdom Vault
# ---------------------------------------------------------------------------
class WisdomEntry(Base):
    """A markdown snippet — side-effect notes, coping strategies, etc."""

    __tablename__ = "wisdom_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="General")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    """Markdown-formatted body."""
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<WisdomEntry {self.id} {self.title!r}>"


# ---------------------------------------------------------------------------
# Simple key/value settings (PIN hash, onboarding flags, etc.)
# ---------------------------------------------------------------------------
class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AppSetting {self.key}={self.value!r}>"


# ---------------------------------------------------------------------------
# FTS5 helper — used by Step 5 (Wisdom Vault search).
# ---------------------------------------------------------------------------
def search_wisdom(session: Session, query: str, limit: int = 50) -> List[WisdomEntry]:
    """Full-text search over WisdomEntry using FTS5 with a LIKE fallback.

    Returns matches ordered by BM25 relevance when FTS5 matches, and falls
    back to substring LIKE matching so CJK (Traditional Chinese) queries and
    special characters work reliably too. Safe against empty input.
    """
    q = (query or "").strip()
    if not q:
        return []

    escaped = q.replace('"', '""')
    fts_query = f'"{escaped}"*'

    results: List[WisdomEntry] = []
    try:
        rows = session.execute(
            text(
                """
                SELECT w.id
                FROM wisdom_fts f
                JOIN wisdom_entries w ON w.id = f.rowid
                WHERE wisdom_fts MATCH :q
                ORDER BY bm25(wisdom_fts)
                LIMIT :lim
                """
            ),
            {"q": fts_query, "lim": limit},
        ).all()
        for r in rows:
            obj = session.get(WisdomEntry, r.id)
            if obj is not None:
                results.append(obj)
    except Exception:  # noqa: BLE001
        results = []

    if not results:
        like_pat = f"%{q}%"
        results = (
            session.query(WisdomEntry)
            .filter(
                WisdomEntry.title.ilike(like_pat)
                | WisdomEntry.category.ilike(like_pat)
                | WisdomEntry.content.ilike(like_pat)
            )
            .order_by(WisdomEntry.category, WisdomEntry.title)
            .limit(limit)
            .all()
        )
    return results
