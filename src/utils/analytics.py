"""Clinical analytics & 1-year history aggregation for InnerCompass.

Pure data-layer helpers shared by:
* Dashboard (Overview & Doctor Review modes, 7D / 30D / 90D / 1Y)
* 1-Year History view (calendar & searchable timeline)
* Doctor Summary Report exporter (HTML & CSV)

All calculations are purely descriptive / observational and non-diagnostic.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import mean, stdev
from typing import Optional

from database import get_session
from models import Medication, MedicationLog, MoodLog, SideEffectLog
from utils import side_effects as se_mod


# Clinical thresholds (aligned with standard bipolar self-monitoring practice).
SHORT_SLEEP_THRESHOLD = 5.0   # < 5h: key hypomania / mania risk marker
LONG_SLEEP_THRESHOLD = 10.0   # > 10h: hypersomnia / depressive marker
SWING_DELTA_THRESHOLD = 2     # >= 2-point mood jump between nearby logs
SWING_MAX_GAP_DAYS = 3
LOW_STREAK_ALERT_DAYS = 4     # >= 4 consecutive days mood <= 2
HIGH_STREAK_ALERT_DAYS = 3    # >= 3 consecutive days mood >= 4
ADHERENCE_ALERT_PCT = 80


@dataclass(frozen=True)
class MedDayStatus:
    medication_id: int
    name: str
    dosage: str
    schedule_time: str
    is_active: bool
    taken: bool
    is_prn: bool = False


@dataclass(frozen=True)
class DayRecord:
    log_date: date
    mood_score: Optional[int]
    sleep_hours: Optional[float]
    notes: Optional[str]
    meds: list[MedDayStatus] = field(default_factory=list)
    side_effects: list[se_mod.SideEffectItem] = field(default_factory=list)
    mood_morning: Optional[int] = None
    mood_afternoon: Optional[int] = None
    mood_evening: Optional[int] = None

    @property
    def has_intraday(self) -> bool:
        return any(
            v is not None
            for v in (self.mood_morning, self.mood_afternoon, self.mood_evening)
        )

    @property
    def intraday_span(self) -> int:
        vals = [
            v for v in (self.mood_morning, self.mood_afternoon, self.mood_evening)
            if v is not None
        ]
        if len(vals) < 2:
            return 0
        return max(vals) - min(vals)

    @property
    def meds_taken(self) -> int:
        return sum(1 for m in self.meds if (not m.is_prn) and m.taken)

    @property
    def meds_total(self) -> int:
        return sum(1 for m in self.meds if not m.is_prn)

    @property
    def prn_taken(self) -> int:
        return sum(1 for m in self.meds if m.is_prn and m.taken)

    @property
    def has_any_data(self) -> bool:
        return (
            self.mood_score is not None
            or any(m.taken for m in self.meds)
            or bool(self.side_effects)
        )


@dataclass(frozen=True)
class SideEffectSummary:
    symptom: str
    count: int
    max_severity: int
    medications: tuple[str, ...]
    urgent: bool


@dataclass(frozen=True)
class MedAdherence:
    medication_id: int
    name: str
    dosage: str
    schedule_time: str
    is_active: bool
    taken_days: int
    expected_days: int
    adherence_pct: int
    is_prn: bool = False
    instructions: Optional[str] = None


@dataclass(frozen=True)
class StreakInfo:
    length: int
    start_date: Optional[date]
    end_date: Optional[date]


@dataclass(frozen=True)
class ClinicalFlag:
    """Objective pattern observation for clinician review."""
    severity: str       # "warning" | "caution" | "positive" | "info"
    key: str            # i18n key
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class BucketPoint:
    """Aggregated chart bucket (day, week, or month)."""
    label: str
    sublabel: str
    start_date: date
    end_date: date
    days_logged: int
    total_days: int
    avg_mood: Optional[float]
    min_mood: Optional[int]
    max_mood: Optional[int]
    low_days: int
    stable_days: int
    high_days: int
    avg_sleep: Optional[float]
    short_sleep_days: int
    adherence_pct: Optional[int]
    notes_count: int


@dataclass(frozen=True)
class PeriodSummary:
    start_date: date
    end_date: date
    total_days: int
    days_logged: int
    coverage_pct: int

    # Mood metrics
    avg_mood: Optional[float]
    min_mood: Optional[int]
    max_mood: Optional[int]
    mood_std: Optional[float]
    mood_counts: dict[int, int]         # 1..5 -> count
    low_days: int                       # score 1-2
    stable_days: int                    # score 3
    high_days: int                      # score 4-5
    rapid_swings: int
    longest_low_streak: StreakInfo
    longest_high_streak: StreakInfo

    # Sleep metrics
    sleep_logged_days: int
    avg_sleep: Optional[float]
    min_sleep: Optional[float]
    max_sleep: Optional[float]
    short_sleep_days: int
    long_sleep_days: int
    short_sleep_with_elevated: int

    # Medications
    med_adherence: list[MedAdherence]
    overall_adherence_pct: Optional[int]
    total_doses_taken: int
    total_doses_expected: int

    # Observations & raw records
    flags: list[ClinicalFlag]
    records: list[DayRecord]            # only dates with mood logs, asc
    day_map: dict[date, DayRecord]      # date -> DayRecord (for logged dates)
    all_notes_count: int
    has_any_history_ever: bool
    side_effects: list[se_mod.SideEffectItem] = field(default_factory=list)
    side_effect_summary: list[SideEffectSummary] = field(default_factory=list)
    side_effect_days: int = 0


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, (total % 12) + 1


def trailing_months(count: int = 12, ref: Optional[date] = None) -> list[tuple[int, int]]:
    """Return ``count`` (year, month) tuples ending at ``ref``'s month, oldest first."""
    today = ref or date.today()
    return [_shift_month(today.year, today.month, -i) for i in range(count - 1, -1, -1)]


def _longest_streak(dates: list[date]) -> StreakInfo:
    if not dates:
        return StreakInfo(0, None, None)
    best_len = 1
    best_start = dates[0]
    best_end = dates[0]

    cur_len = 1
    cur_start = dates[0]
    prev = dates[0]

    for d in dates[1:]:
        if (d - prev).days == 1:
            cur_len += 1
        else:
            if cur_len > best_len or (cur_len == best_len and prev > best_end):
                best_len = cur_len
                best_start = cur_start
                best_end = prev
            cur_len = 1
            cur_start = d
        prev = d

    if cur_len > best_len or (cur_len == best_len and prev >= best_end):
        best_len = cur_len
        best_start = cur_start
        best_end = prev

    return StreakInfo(best_len, best_start, best_end)


def load_period_summary(
    days: int = 7,
    end_date: Optional[date] = None,
    start_date: Optional[date] = None,
) -> PeriodSummary:
    """Compute a complete clinical & patient summary for ``[start_date, end_date]``."""
    end_d = end_date or date.today()
    start_d = start_date or (end_d - timedelta(days=max(1, days) - 1))
    total_days = (end_d - start_d).days + 1

    with get_session() as s:
        any_ever = s.query(MoodLog.id).first() is not None

        mood_rows = (
            s.query(MoodLog)
            .filter(MoodLog.log_date >= start_d, MoodLog.log_date <= end_d)
            .order_by(MoodLog.log_date.asc())
            .all()
        )
        all_meds = (
            s.query(Medication)
            .order_by(Medication.is_active.desc(), Medication.schedule_time, Medication.name)
            .all()
        )
        med_logs = (
            s.query(MedicationLog)
            .filter(MedicationLog.log_date >= start_d, MedicationLog.log_date <= end_d)
            .all()
        )
        se_rows = (
            s.query(SideEffectLog, Medication.name)
            .outerjoin(Medication, SideEffectLog.medication_id == Medication.id)
            .filter(SideEffectLog.log_date >= start_d, SideEffectLog.log_date <= end_d)
            .order_by(SideEffectLog.log_date.asc(), SideEffectLog.id.asc())
            .all()
        )

        # Detach into plain tuples before closing the session.
        mood_data = [
            (
                m.log_date,
                m.mood_score,
                m.sleep_hours,
                m.notes,
                m.mood_morning,
                m.mood_afternoon,
                m.mood_evening,
            )
            for m in mood_rows
        ]
        med_data = [
            (
                m.id,
                m.name,
                m.dosage,
                m.schedule_time,
                bool(m.is_active),
                m.created_at.date() if m.created_at else start_d,
                bool(m.is_prn),
                m.instructions,
            )
            for m in all_meds
        ]
        med_log_data = [
            (ml.medication_id, ml.log_date, bool(ml.taken))
            for ml in med_logs
        ]
        side_effect_items = [
            se_mod.SideEffectItem(
                id=se.id,
                log_date=se.log_date,
                medication_id=se.medication_id,
                medication_name=med_name,
                symptom=se.symptom,
                severity=se.severity,
                notes=se.notes,
            )
            for se, med_name in se_rows
        ]

    # Index medication logs by (med_id, date) and by med_id.
    taken_by_med_date: dict[tuple[int, date], bool] = {}
    dates_by_med: dict[int, list[date]] = {}
    taken_dates_by_med: dict[int, set[date]] = {}
    for mid, ldate, taken in med_log_data:
        taken_by_med_date[(mid, ldate)] = taken
        dates_by_med.setdefault(mid, []).append(ldate)
        if taken:
            taken_dates_by_med.setdefault(mid, set()).add(ldate)

    # Track medications that are active OR had any log in the selected period.
    tracked_meds = [
        m for m in med_data if m[4] or (m[0] in dates_by_med)
    ]

    # Build per-medication adherence (scheduled) and usage count (PRN).
    med_adherence: list[MedAdherence] = []
    total_taken = 0
    total_expected = 0

    for mid, name, dosage, sched, is_active, created_date, is_prn, instructions in tracked_meds:
        logged_dates = dates_by_med.get(mid, [])
        taken_set = taken_dates_by_med.get(mid, set())
        taken_cnt = len(taken_set)

        if is_prn:
            # PRN / as-needed: track usage count over the window; never penalise adherence.
            expected_cnt = total_days
            pct = round(100 * taken_cnt / expected_cnt) if expected_cnt > 0 else 0
            med_adherence.append(
                MedAdherence(
                    medication_id=mid,
                    name=name,
                    dosage=dosage,
                    schedule_time=sched,
                    is_active=is_active,
                    taken_days=taken_cnt,
                    expected_days=expected_cnt,
                    adherence_pct=pct,
                    is_prn=True,
                    instructions=instructions,
                )
            )
            continue

        if is_active:
            earliest_ref = created_date
            if logged_dates:
                earliest_ref = min(earliest_ref, min(logged_dates))
            eff_start = max(start_d, earliest_ref)
            if eff_start > end_d:
                expected_cnt = len(taken_set)
            else:
                expected_cnt = (end_d - eff_start).days + 1
        else:
            expected_cnt = max(len(set(logged_dates)), taken_cnt)

        expected_cnt = max(expected_cnt, taken_cnt)
        pct = round(100 * taken_cnt / expected_cnt) if expected_cnt > 0 else 0
        med_adherence.append(
            MedAdherence(
                medication_id=mid,
                name=name,
                dosage=dosage,
                schedule_time=sched,
                is_active=is_active,
                taken_days=taken_cnt,
                expected_days=expected_cnt,
                adherence_pct=pct,
                is_prn=False,
                instructions=instructions,
            )
        )
        total_taken += taken_cnt
        total_expected += expected_cnt

    overall_adherence = (
        round(100 * total_taken / total_expected)
        if total_expected > 0
        else None
    )

    # Index side effects by date and compute symptom rollups.
    se_by_date: dict[date, list[se_mod.SideEffectItem]] = {}
    se_agg: dict[str, dict] = {}
    for item in side_effect_items:
        se_by_date.setdefault(item.log_date, []).append(item)
        entry = se_agg.setdefault(
            item.symptom,
            {"count": 0, "max_sev": 1, "meds": set()},
        )
        entry["count"] += 1
        entry["max_sev"] = max(entry["max_sev"], item.severity)
        if item.medication_name:
            entry["meds"].add(item.medication_name)

    side_effect_summary = sorted(
        [
            SideEffectSummary(
                symptom=sym,
                count=info["count"],
                max_severity=info["max_sev"],
                medications=tuple(sorted(info["meds"])),
                urgent=se_mod.is_urgent_symptom(sym) or info["max_sev"] >= 3,
            )
            for sym, info in se_agg.items()
        ],
        key=lambda x: (-int(x.urgent), -x.max_severity, -x.count, x.symptom),
    )

    # Build DayRecord entries for all dates with mood logs, med logs, or side effects.
    mood_by_date = {
        d: (sc, sl, nt, mm, ma, me)
        for d, sc, sl, nt, mm, ma, me in mood_data
    }
    all_record_dates = sorted(
        set(mood_by_date.keys())
        | {ldate for _, ldate, _ in med_log_data}
        | set(se_by_date.keys())
    )

    day_map: dict[date, DayRecord] = {}
    records: list[DayRecord] = []

    for d in all_record_dates:
        sc, sl, nt, mm, ma, me = mood_by_date.get(d, (None, None, None, None, None, None))
        day_meds: list[MedDayStatus] = []
        for mid, name, dosage, sched, is_active, created_date, is_prn, _instr in tracked_meds:
            has_log = (mid, d) in taken_by_med_date
            if is_active or has_log:
                if has_log or (is_active and (not is_prn) and d >= created_date):
                    day_meds.append(
                        MedDayStatus(
                            medication_id=mid,
                            name=name,
                            dosage=dosage,
                            schedule_time=sched,
                            is_active=is_active,
                            taken=taken_by_med_date.get((mid, d), False),
                            is_prn=is_prn,
                        )
                    )
        rec = DayRecord(
            log_date=d,
            mood_score=sc,
            sleep_hours=sl,
            notes=nt,
            meds=day_meds,
            side_effects=se_by_date.get(d, []),
            mood_morning=mm,
            mood_afternoon=ma,
            mood_evening=me,
        )
        day_map[d] = rec
        if sc is not None:
            records.append(rec)

    # Mood statistics
    scores = [sc for _, sc, _, _, _, _, _ in mood_data]
    days_logged = len(scores)
    coverage_pct = round(100 * days_logged / total_days) if total_days else 0

    avg_mood = mean(scores) if scores else None
    min_mood = min(scores) if scores else None
    max_mood = max(scores) if scores else None
    mood_std = stdev(scores) if len(scores) >= 2 else None

    mood_counts = {i: 0 for i in range(1, 6)}
    for sc in scores:
        if sc in mood_counts:
            mood_counts[sc] += 1

    low_days = mood_counts[1] + mood_counts[2]
    stable_days = mood_counts[3]
    high_days = mood_counts[4] + mood_counts[5]

    low_dates = [d for d, sc, _, _, _, _, _ in mood_data if sc <= 2]
    high_dates = [d for d, sc, _, _, _, _, _ in mood_data if sc >= 4]
    longest_low = _longest_streak(low_dates)
    longest_high = _longest_streak(high_dates)

    # Rapid swings (day-to-day + intra-day shifts >= 2 points)
    rapid_swings = 0
    for i in range(1, len(mood_data)):
        prev_d, prev_sc = mood_data[i - 1][0], mood_data[i - 1][1]
        cur_d, cur_sc = mood_data[i][0], mood_data[i][1]
        if (cur_d - prev_d).days <= SWING_MAX_GAP_DAYS and abs(cur_sc - prev_sc) >= SWING_DELTA_THRESHOLD:
            rapid_swings += 1
    intraday_swing_days = sum(1 for r in records if r.intraday_span >= SWING_DELTA_THRESHOLD)

    # Sleep statistics
    sleep_vals = [sl for _, _, sl, _, _, _, _ in mood_data if sl is not None]
    avg_sleep = mean(sleep_vals) if sleep_vals else None
    min_sleep = min(sleep_vals) if sleep_vals else None
    max_sleep = max(sleep_vals) if sleep_vals else None
    short_sleep = sum(1 for sl in sleep_vals if sl < SHORT_SLEEP_THRESHOLD)
    long_sleep = sum(1 for sl in sleep_vals if sl > LONG_SLEEP_THRESHOLD)
    short_sleep_elev = sum(
        1 for _, sc, sl, _, _, _, _ in mood_data
        if sl is not None and sl < SHORT_SLEEP_THRESHOLD and sc >= 4
    )

    notes_count = sum(1 for _, _, _, nt, _, _, _ in mood_data if nt and nt.strip())

    # Automated objective clinical flags
    flags = _build_clinical_flags(
        days_logged=days_logged,
        total_days=total_days,
        stable_days=stable_days,
        avg_sleep=avg_sleep,
        short_sleep=short_sleep,
        long_sleep=long_sleep,
        short_sleep_elev=short_sleep_elev,
        longest_low=longest_low,
        longest_high=longest_high,
        rapid_swings=rapid_swings,
        intraday_swing_days=intraday_swing_days,
        med_adherence=med_adherence,
        overall_adherence=overall_adherence,
        side_effect_summary=side_effect_summary,
        side_effect_total=len(side_effect_items),
    )

    return PeriodSummary(
        start_date=start_d,
        end_date=end_d,
        total_days=total_days,
        days_logged=days_logged,
        coverage_pct=coverage_pct,
        avg_mood=avg_mood,
        min_mood=min_mood,
        max_mood=max_mood,
        mood_std=mood_std,
        mood_counts=mood_counts,
        low_days=low_days,
        stable_days=stable_days,
        high_days=high_days,
        rapid_swings=rapid_swings,
        longest_low_streak=longest_low,
        longest_high_streak=longest_high,
        sleep_logged_days=len(sleep_vals),
        avg_sleep=avg_sleep,
        min_sleep=min_sleep,
        max_sleep=max_sleep,
        short_sleep_days=short_sleep,
        long_sleep_days=long_sleep,
        short_sleep_with_elevated=short_sleep_elev,
        med_adherence=med_adherence,
        overall_adherence_pct=overall_adherence,
        total_doses_taken=total_taken,
        total_doses_expected=total_expected,
        flags=flags,
        records=records,
        day_map=day_map,
        all_notes_count=notes_count,
        has_any_history_ever=any_ever,
        side_effects=side_effect_items,
        side_effect_summary=side_effect_summary,
        side_effect_days=len(se_by_date),
    )


def _build_clinical_flags(
    *,
    days_logged: int,
    total_days: int,
    stable_days: int,
    avg_sleep: Optional[float],
    short_sleep: int,
    long_sleep: int,
    short_sleep_elev: int,
    longest_low: StreakInfo,
    longest_high: StreakInfo,
    rapid_swings: int,
    intraday_swing_days: int = 0,
    med_adherence: list[MedAdherence],
    overall_adherence: Optional[int],
    side_effect_summary: list[SideEffectSummary],
    side_effect_total: int,
) -> list[ClinicalFlag]:
    flags: list[ClinicalFlag] = []

    urgent_ses = [s for s in side_effect_summary if s.urgent]
    if urgent_ses:
        top_u = urgent_ses[0]
        flags.append(ClinicalFlag(
            severity="warning",
            key="doctor.flag.urgent_se",
            params={
                "symptom": se_mod.label_for_symptom(top_u.symptom),
                "n": sum(s.count for s in urgent_ses),
            },
        ))
    elif side_effect_total >= 3 and side_effect_summary:
        top_se = side_effect_summary[0]
        flags.append(ClinicalFlag(
            severity="caution",
            key="doctor.flag.recurring_se",
            params={
                "n": side_effect_total,
                "top": se_mod.label_for_symptom(top_se.symptom),
            },
        ))

    if days_logged == 0:
        return flags

    if short_sleep_elev >= 2:
        flags.append(ClinicalFlag(
            severity="warning",
            key="doctor.flag.short_sleep_elevated",
            params={"n": short_sleep_elev},
        ))
    elif short_sleep >= 2:
        flags.append(ClinicalFlag(
            severity="caution",
            key="doctor.flag.short_sleep",
            params={"n": short_sleep},
        ))

    if longest_high.length >= HIGH_STREAK_ALERT_DAYS:
        flags.append(ClinicalFlag(
            severity="warning",
            key="doctor.flag.high_streak",
            params={
                "n": longest_high.length,
                "start": longest_high.start_date.strftime("%Y-%m-%d") if longest_high.start_date else "",
                "end": longest_high.end_date.strftime("%Y-%m-%d") if longest_high.end_date else "",
            },
        ))

    if longest_low.length >= LOW_STREAK_ALERT_DAYS:
        flags.append(ClinicalFlag(
            severity="warning",
            key="doctor.flag.low_streak",
            params={
                "n": longest_low.length,
                "start": longest_low.start_date.strftime("%Y-%m-%d") if longest_low.start_date else "",
                "end": longest_low.end_date.strftime("%Y-%m-%d") if longest_low.end_date else "",
            },
        ))

    if rapid_swings >= 3 or (total_days <= 14 and rapid_swings >= 2):
        flags.append(ClinicalFlag(
            severity="caution",
            key="doctor.flag.rapid_swings",
            params={"n": rapid_swings},
        ))

    if intraday_swing_days >= 1:
        flags.append(ClinicalFlag(
            severity="caution",
            key="doctor.flag.intraday_swings",
            params={"n": intraday_swing_days},
        ))

    if long_sleep >= 3:
        flags.append(ClinicalFlag(
            severity="caution",
            key="doctor.flag.long_sleep",
            params={"n": long_sleep},
        ))

    low_meds = [
        m for m in med_adherence
        if (not m.is_prn) and m.is_active and m.expected_days >= 3 and m.adherence_pct < ADHERENCE_ALERT_PCT
    ]
    for m in low_meds:
        flags.append(ClinicalFlag(
            severity="caution",
            key="doctor.flag.low_adherence",
            params={"med": m.name, "pct": f"{m.adherence_pct}%"},
        ))

    for m in med_adherence:
        if m.is_prn and m.taken_days > 0:
            frequent = (
                (total_days <= 7 and m.taken_days >= 4)
                or (7 < total_days <= 31 and m.taken_days >= 10)
                or (total_days > 31 and m.taken_days >= 5 and (m.taken_days / total_days) >= 0.35)
            )
            if frequent:
                flags.append(ClinicalFlag(
                    severity="caution",
                    key="doctor.flag.frequent_prn",
                    params={"med": m.name, "used": m.taken_days, "total": total_days},
                ))

    if days_logged >= 5 and total_days >= 14 and (days_logged / total_days) < 0.4:
        flags.append(ClinicalFlag(
            severity="info",
            key="doctor.flag.low_coverage",
            params={"logged": days_logged, "total": total_days},
        ))

    # Positive stability signal if no warning/caution flags and solid logging
    has_concerns = any(f.severity in ("warning", "caution") for f in flags)
    stable_ratio = stable_days / days_logged if days_logged else 0
    if (
        not has_concerns
        and days_logged >= 3
        and stable_ratio >= 0.6
        and (avg_sleep is None or 6.0 <= avg_sleep <= 9.5)
        and (overall_adherence is None or overall_adherence >= 85)
    ):
        flags.append(ClinicalFlag(
            severity="positive",
            key="doctor.flag.stable_pattern",
            params={},
        ))

    return flags


def build_chart_buckets(summary: PeriodSummary, range_days: int) -> list[BucketPoint]:
    """Build chart-ready buckets adapted to the selected time range:

    * 7D  -> 7 daily buckets
    * 30D -> 30 daily buckets
    * 90D -> ~13 weekly buckets
    * 1Y  -> 12 monthly buckets
    """
    if range_days <= 30:
        return _daily_buckets(summary)
    if range_days <= 100:
        return _weekly_buckets(summary)
    return _monthly_buckets(summary, months=12)


def _aggregate_span(
    summary: PeriodSummary,
    span_start: date,
    span_end: date,
    label: str,
    sublabel: str,
) -> BucketPoint:
    total = (span_end - span_start).days + 1
    mood_scores: list[int] = []
    mood_extrema: list[int] = []
    sleep_vals: list[float] = []
    meds_taken = 0
    meds_total = 0
    notes_cnt = 0

    cur = span_start
    while cur <= span_end:
        rec = summary.day_map.get(cur)
        if rec is not None:
            if rec.mood_score is not None:
                mood_scores.append(rec.mood_score)
                mood_extrema.append(rec.mood_score)
            for sv in (rec.mood_morning, rec.mood_afternoon, rec.mood_evening):
                if sv is not None:
                    mood_extrema.append(sv)
            if rec.sleep_hours is not None:
                sleep_vals.append(rec.sleep_hours)
            if rec.notes and rec.notes.strip():
                notes_cnt += 1
            meds_taken += rec.meds_taken
            meds_total += rec.meds_total
        cur += timedelta(days=1)

    return BucketPoint(
        label=label,
        sublabel=sublabel,
        start_date=span_start,
        end_date=span_end,
        days_logged=len(mood_scores),
        total_days=total,
        avg_mood=mean(mood_scores) if mood_scores else None,
        min_mood=min(mood_extrema) if mood_extrema else None,
        max_mood=max(mood_extrema) if mood_extrema else None,
        low_days=sum(1 for x in mood_scores if x <= 2),
        stable_days=sum(1 for x in mood_scores if x == 3),
        high_days=sum(1 for x in mood_scores if x >= 4),
        avg_sleep=mean(sleep_vals) if sleep_vals else None,
        short_sleep_days=sum(1 for x in sleep_vals if x < SHORT_SLEEP_THRESHOLD),
        adherence_pct=round(100 * meds_taken / meds_total) if meds_total > 0 else None,
        notes_count=notes_cnt,
    )


def _daily_buckets(summary: PeriodSummary) -> list[BucketPoint]:
    out: list[BucketPoint] = []
    cur = summary.start_date
    while cur <= summary.end_date:
        out.append(_aggregate_span(
            summary,
            cur,
            cur,
            cur.strftime("%a")[:1],
            str(cur.day),
        ))
        cur += timedelta(days=1)
    return out


def _weekly_buckets(summary: PeriodSummary) -> list[BucketPoint]:
    out: list[BucketPoint] = []
    cur = summary.start_date
    while cur <= summary.end_date:
        span_end = min(cur + timedelta(days=6), summary.end_date)
        out.append(_aggregate_span(
            summary,
            cur,
            span_end,
            cur.strftime("%m/%d"),
            f"{cur.strftime('%m/%d')}–{span_end.strftime('%m/%d')}",
        ))
        cur = span_end + timedelta(days=1)
    return out


def _monthly_buckets(summary: PeriodSummary, months: int = 12) -> list[BucketPoint]:
    out: list[BucketPoint] = []
    for y, m in trailing_months(months, ref=summary.end_date):
        last_dom = calendar.monthrange(y, m)[1]
        m_start = max(summary.start_date, date(y, m, 1))
        m_end = min(summary.end_date, date(y, m, last_dom))
        if m_start > m_end:
            m_start = date(y, m, 1)
            m_end = date(y, m, last_dom)
        out.append(_aggregate_span(
            summary,
            m_start,
            m_end,
            date(y, m, 1).strftime("%b"),
            f"{y}-{m:02d}",
        ))
    return out


def load_year_monthly_summaries(ref: Optional[date] = None) -> tuple[PeriodSummary, list[BucketPoint]]:
    """Load the past 1 year (365 days) summary plus 12 monthly rollups."""
    today = ref or date.today()
    months = trailing_months(12, ref=today)
    first_y, first_m = months[0]
    # Cover at least the full 12 calendar months AND 365 days
    start_d = min(date(first_y, first_m, 1), today - timedelta(days=364))
    summary = load_period_summary(end_date=today, start_date=start_d)
    buckets = _monthly_buckets(summary, months=12)
    return summary, buckets


def get_missed_dates(
    days: int = 30,
    ref: Optional[date] = None,
    include_today: bool = False,
) -> list[date]:
    """Return unlogged dates (no MoodLog) within the last ``days`` days, newest first."""
    today = ref or date.today()
    end_d = today if include_today else (today - timedelta(days=1))
    start_d = today - timedelta(days=max(1, days))
    if start_d > end_d:
        return []
    with get_session() as s:
        logged = {
            r[0]
            for r in s.query(MoodLog.log_date)
            .filter(MoodLog.log_date >= start_d, MoodLog.log_date <= end_d)
            .all()
        }
    missed: list[date] = []
    cur = end_d
    while cur >= start_d:
        if cur not in logged:
            missed.append(cur)
        cur -= timedelta(days=1)
    return missed


def quick_backfill_day(
    target_date: date,
    mood_score: int,
    sleep_hours: Optional[float] = None,
    mark_active_meds_taken: bool = False,
) -> None:
    """Quickly backfill a past day's mood (and optional sleep + active meds)."""
    from datetime import datetime
    with get_session() as s:
        row = s.query(MoodLog).filter(MoodLog.log_date == target_date).one_or_none()
        if row is None:
            s.add(MoodLog(
                log_date=target_date,
                mood_score=mood_score,
                sleep_hours=sleep_hours,
                notes=None,
            ))
        else:
            row.mood_score = mood_score
            if sleep_hours is not None:
                row.sleep_hours = sleep_hours

        if mark_active_meds_taken:
            now = datetime.now()
            active_meds = (
                s.query(Medication)
                .filter(Medication.is_active.is_(True), Medication.is_prn.is_(False))
                .all()
            )
            for med in active_meds:
                ml = (
                    s.query(MedicationLog)
                    .filter(
                        MedicationLog.medication_id == med.id,
                        MedicationLog.log_date == target_date,
                    )
                    .one_or_none()
                )
                if ml is None:
                    s.add(MedicationLog(
                        medication_id=med.id,
                        log_date=target_date,
                        taken=True,
                        taken_at=now,
                    ))
                else:
                    ml.taken = True
                    ml.taken_at = now
