"""Medication reminder engine, instant dose logging, OS notifications, & ICS export.

Design goals:
* Zero extra Python dependencies (works offline on desktop & mobile `flet build`).
* No SQLite schema migration — reminder preferences live in `app_settings` as JSON.
* One-tap instant dose check-off (saves `MedicationLog` immediately without
  requiring a mood entry first).
* Background live reminder evaluation for the open app + native desktop
  notifications (Windows toast + sound, macOS osascript, Linux notify-send).
* One-tap `.ics` daily calendar alarm export (`RRULE:FREQ=DAILY` + `VALARM`)
  so iOS / Android / desktop calendars alert the user reliably even when
  InnerCompass is completely closed.
"""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from database import get_session
from models import AppSetting, Medication, MedicationLog


SETTINGS_KEY = "med_reminders_config"
DEFAULT_SNOOZE_MINUTES = 15

# In-memory per-session state (reset daily automatically via date key).
_snoozed_until: dict[tuple[date, int], datetime] = {}
_alerted_at: dict[tuple[date, int], datetime] = {}


@dataclass(frozen=True)
class ReminderConfig:
    enabled: bool = True
    sound: bool = True
    lead_minutes: int = 0          # 0, 5, 10, 15
    snooze_minutes: int = DEFAULT_SNOOZE_MINUTES
    muted_med_ids: tuple[int, ...] = ()
    # Proactive daily mood check-in reminders (Morning / Afternoon / Evening)
    mood_enabled: bool = True
    mood_morning_on: bool = False
    mood_morning_time: str = "09:30"
    mood_afternoon_on: bool = False
    mood_afternoon_time: str = "15:00"
    mood_evening_on: bool = True
    mood_evening_time: str = "21:30"

    def is_med_enabled(self, med_id: int) -> bool:
        return self.enabled and (med_id not in self.muted_med_ids)


@dataclass(frozen=True)
class DoseStatus:
    medication_id: int
    name: str
    dosage: str
    schedule_time: str             # "HH:MM"
    scheduled_dt: datetime
    is_prn: bool
    instructions: Optional[str]
    reminder_enabled: bool
    taken: bool
    taken_at: Optional[datetime]
    status: str                    # "taken" | "due" | "snoozed" | "upcoming" | "prn_idle"
    minutes_delta: int             # >=0 overdue when "due", >=0 until when "upcoming"/"snoozed"
    snooze_until: Optional[datetime] = None


def parse_hhmm(val: str) -> Optional[time]:
    """Parse ``HH:MM`` 24-hour string into a ``datetime.time``."""
    s = (val or "").strip()
    if len(s) != 5 or s[2] != ":":
        return None
    hh_s, mm_s = s[:2], s[3:]
    if not (hh_s.isdigit() and mm_s.isdigit()):
        return None
    hh, mm = int(hh_s), int(mm_s)
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return time(hour=hh, minute=mm)


# ---------------------------------------------------------------------------
# Config persistence (AppSetting JSON)
# ---------------------------------------------------------------------------
def get_config() -> ReminderConfig:
    try:
        with get_session() as s:
            row = s.get(AppSetting, SETTINGS_KEY)
            if row is None:
                return ReminderConfig()
            data = json.loads(row.value)
            return ReminderConfig(
                enabled=bool(data.get("enabled", True)),
                sound=bool(data.get("sound", True)),
                lead_minutes=int(data.get("lead_minutes", 0)),
                snooze_minutes=int(data.get("snooze_minutes", DEFAULT_SNOOZE_MINUTES)),
                muted_med_ids=tuple(int(x) for x in data.get("muted_med_ids", [])),
                mood_enabled=bool(data.get("mood_enabled", True)),
                mood_morning_on=bool(data.get("mood_morning_on", False)),
                mood_morning_time=str(data.get("mood_morning_time", "09:30")),
                mood_afternoon_on=bool(data.get("mood_afternoon_on", False)),
                mood_afternoon_time=str(data.get("mood_afternoon_time", "15:00")),
                mood_evening_on=bool(data.get("mood_evening_on", True)),
                mood_evening_time=str(data.get("mood_evening_time", "21:30")),
            )
    except Exception:  # noqa: BLE001
        return ReminderConfig()


def save_config(cfg: ReminderConfig) -> None:
    payload = json.dumps({
        "enabled": cfg.enabled,
        "sound": cfg.sound,
        "lead_minutes": cfg.lead_minutes,
        "snooze_minutes": cfg.snooze_minutes,
        "muted_med_ids": list(cfg.muted_med_ids),
        "mood_enabled": cfg.mood_enabled,
        "mood_morning_on": cfg.mood_morning_on,
        "mood_morning_time": cfg.mood_morning_time,
        "mood_afternoon_on": cfg.mood_afternoon_on,
        "mood_afternoon_time": cfg.mood_afternoon_time,
        "mood_evening_on": cfg.mood_evening_on,
        "mood_evening_time": cfg.mood_evening_time,
    })
    with get_session() as s:
        row = s.get(AppSetting, SETTINGS_KEY)
        if row is None:
            s.add(AppSetting(key=SETTINGS_KEY, value=payload))
        else:
            row.value = payload


def set_med_reminder_enabled(med_id: int, enabled: bool) -> ReminderConfig:
    cfg = get_config()
    muted = set(cfg.muted_med_ids)
    if enabled:
        muted.discard(med_id)
    else:
        muted.add(med_id)
    new_cfg = ReminderConfig(
        enabled=cfg.enabled,
        sound=cfg.sound,
        lead_minutes=cfg.lead_minutes,
        snooze_minutes=cfg.snooze_minutes,
        muted_med_ids=tuple(sorted(muted)),
        mood_enabled=cfg.mood_enabled,
        mood_morning_on=cfg.mood_morning_on,
        mood_morning_time=cfg.mood_morning_time,
        mood_afternoon_on=cfg.mood_afternoon_on,
        mood_afternoon_time=cfg.mood_afternoon_time,
        mood_evening_on=cfg.mood_evening_on,
        mood_evening_time=cfg.mood_evening_time,
    )
    save_config(new_cfg)
    return new_cfg


def build_android_alarm_specs(lang: str = "zh-HK") -> list[dict]:
    """Build daily AlarmManager specs for active scheduled meds + mood check-ins."""
    cfg = get_config()
    specs: list[dict] = []
    is_zh = (lang == "zh-HK")

    # 1. Scheduled (non-PRN) active medication alarms
    if cfg.enabled:
        with get_session() as s:
            meds = (
                s.query(Medication)
                .filter(Medication.is_active.is_(True), Medication.is_prn.is_(False))
                .order_by(Medication.schedule_time, Medication.id)
                .all()
            )
            med_rows = [
                (m.id, m.name, m.dosage, m.schedule_time, m.instructions or "")
                for m in meds
            ]
        for mid, mname, dosage, sched_s, instr in med_rows:
            if not cfg.is_med_enabled(mid):
                continue
            tm = parse_hhmm(sched_s)
            if tm is None:
                continue
            total_mins = (tm.hour * 60 + tm.minute - cfg.lead_minutes) % (24 * 60)
            hh, mm = divmod(total_mins, 60)
            detail = instr.strip() if instr.strip() else dosage
            if is_zh:
                title = f"💊 該食藥了（{sched_s}）"
                body = f"{mname}（{detail}）— 點此打開心內羅盤打卡記錄。"
            else:
                title = f"💊 Time for medication ({sched_s})"
                body = f"{mname} ({detail}) — Tap to open InnerCompass and mark taken."
            specs.append({
                "id": 1000 + int(mid),
                "hour": hh,
                "minute": mm,
                "channel": "innercompass_meds",
                "title": title,
                "body": body,
            })

    # 2. Proactive Mood Check-in alarms (Morning / Afternoon / Evening)
    if cfg.mood_enabled:
        mood_slots = [
            (
                2001,
                cfg.mood_morning_on,
                cfg.mood_morning_time,
                "🌅 早安！記低上午心情",
                "花 10 秒點按記錄上午情緒狀態，陪你平穩展開今日。",
                "🌅 Morning Mood Check-in",
                "Take 10 seconds to log your morning mood in InnerCompass.",
            ),
            (
                2002,
                cfg.mood_afternoon_on,
                cfg.mood_afternoon_time,
                "☀️ 下午情緒小記",
                "下午情緒有冇起伏？花 10 秒記低，幫自己同醫生掌握日內變化。",
                "☀️ Afternoon Mood Check-in",
                "How is your afternoon going? Tap to log your mid-day mood.",
            ),
            (
                2003,
                cfg.mood_evening_on,
                cfg.mood_evening_time,
                "🌙 晚上記錄心情與睡眠",
                "睡前花 10 秒記錄今日情緒、晚上狀態與睡眠時間，保持穩定節奏。",
                "🌙 Evening Mood & Sleep Check-in",
                "Take 10 seconds before bed to log today’s mood and sleep.",
            ),
        ]
        for aid, is_on, time_s, zh_t, zh_b, en_t, en_b in mood_slots:
            if not is_on:
                continue
            tm = parse_hhmm(time_s)
            if tm is None:
                continue
            specs.append({
                "id": aid,
                "hour": tm.hour,
                "minute": tm.minute,
                "channel": "innercompass_mood",
                "title": zh_t if is_zh else en_t,
                "body": zh_b if is_zh else en_b,
            })

    return specs


# ---------------------------------------------------------------------------
# Instant 1-tap dose check-off & snooze
# ---------------------------------------------------------------------------
def mark_dose_taken(
    med_id: int,
    taken: bool = True,
    target_date: Optional[date] = None,
    now: Optional[datetime] = None,
) -> None:
    """Immediately upsert a single MedicationLog row (no mood log required)."""
    ts = now or datetime.now()
    d = target_date or ts.date()
    with get_session() as s:
        ml = (
            s.query(MedicationLog)
            .filter(
                MedicationLog.medication_id == med_id,
                MedicationLog.log_date == d,
            )
            .one_or_none()
        )
        if ml is None:
            s.add(
                MedicationLog(
                    medication_id=med_id,
                    log_date=d,
                    taken=taken,
                    taken_at=ts if taken else None,
                )
            )
        else:
            ml.taken = taken
            ml.taken_at = ts if taken else None

    if taken:
        _snoozed_until.pop((d, med_id), None)


def mark_all_active_taken(
    target_date: Optional[date] = None,
    only_due: bool = False,
    now: Optional[datetime] = None,
) -> int:
    """Mark all regular scheduled active (or currently due) medications as taken.

    PRN (as-needed) medications are intentionally excluded so rescue meds are
    never marked taken automatically unless explicitly tapped by the user.
    """
    ts = now or datetime.now()
    d = target_date or ts.date()
    if only_due and d == ts.date():
        statuses = get_today_dose_statuses(now=ts)
        med_ids = [
            ds.medication_id for ds in statuses
            if ds.status == "due" and not ds.is_prn
        ]
    else:
        with get_session() as s:
            med_ids = [
                m.id
                for m in s.query(Medication)
                .filter(Medication.is_active.is_(True), Medication.is_prn.is_(False))
                .all()
            ]
    for mid in med_ids:
        mark_dose_taken(mid, taken=True, target_date=d, now=ts)
    return len(med_ids)


def snooze_med(
    med_id: int,
    minutes: Optional[int] = None,
    now: Optional[datetime] = None,
) -> datetime:
    """Snooze a medication reminder for ``minutes`` (default from config)."""
    ts = now or datetime.now()
    cfg = get_config()
    mins = minutes if minutes is not None else cfg.snooze_minutes
    until = ts + timedelta(minutes=max(1, mins))
    key = (ts.date(), med_id)
    _snoozed_until[key] = until
    _alerted_at.pop(key, None)  # allow alert again once snooze expires
    return until


def clear_session_alerts() -> None:
    """Clear in-memory snooze & alerted tracking (useful for tests)."""
    _snoozed_until.clear()
    _alerted_at.clear()


# ---------------------------------------------------------------------------
# Schedule evaluation
# ---------------------------------------------------------------------------
def get_today_dose_statuses(now: Optional[datetime] = None) -> list[DoseStatus]:
    """Return live status of every active medication for today, sorted by time."""
    ts = now or datetime.now()
    today = ts.date()
    cfg = get_config()

    # Clean up stale day keys from in-memory dicts
    for dct in (_snoozed_until, _alerted_at):
        stale = [k for k in dct if k[0] != today]
        for k in stale:
            dct.pop(k, None)

    with get_session() as s:
        meds = (
            s.query(Medication)
            .filter(Medication.is_active.is_(True))
            .order_by(Medication.is_prn.asc(), Medication.schedule_time, Medication.name)
            .all()
        )
        logs = {
            ml.medication_id: (bool(ml.taken), ml.taken_at)
            for ml in s.query(MedicationLog)
            .filter(MedicationLog.log_date == today)
            .all()
        }
        med_rows = [
            (m.id, m.name, m.dosage, m.schedule_time, bool(m.is_prn), m.instructions)
            for m in meds
        ]

    out: list[DoseStatus] = []
    for mid, name, dosage, sched_str, is_prn, instructions in med_rows:
        parsed_t = parse_hhmm(sched_str) or time(21, 0)
        sched_dt = datetime.combine(today, parsed_t)
        trigger_dt = sched_dt - timedelta(minutes=max(0, cfg.lead_minutes))
        taken, taken_at = logs.get(mid, (False, None))
        rem_on = (not is_prn) and cfg.is_med_enabled(mid)
        snooze_until = _snoozed_until.get((today, mid))

        if taken:
            status = "taken"
            delta_min = 0
        elif is_prn:
            status = "prn_idle"
            delta_min = 0
        elif snooze_until is not None and ts < snooze_until:
            status = "snoozed"
            delta_min = max(1, int((snooze_until - ts).total_seconds() // 60) + 1)
        elif ts >= trigger_dt:
            status = "due"
            overdue_sec = (ts - sched_dt).total_seconds()
            delta_min = max(0, int(overdue_sec // 60))
        else:
            status = "upcoming"
            delta_min = max(1, int((sched_dt - ts).total_seconds() // 60) + 1)

        out.append(
            DoseStatus(
                medication_id=mid,
                name=name,
                dosage=dosage,
                schedule_time=sched_str,
                scheduled_dt=sched_dt,
                is_prn=is_prn,
                instructions=instructions,
                reminder_enabled=rem_on,
                taken=taken,
                taken_at=taken_at,
                status=status,
                minutes_delta=delta_min,
                snooze_until=snooze_until if status == "snoozed" else None,
            )
        )
    return out


def collect_newly_due_reminders(now: Optional[datetime] = None) -> list[DoseStatus]:
    """Return due medications with reminders enabled that haven't popped up yet."""
    ts = now or datetime.now()
    today = ts.date()
    cfg = get_config()
    if not cfg.enabled:
        return []

    newly_due: list[DoseStatus] = []
    for ds in get_today_dose_statuses(now=ts):
        if ds.status != "due" or not ds.reminder_enabled:
            continue
        key = (today, ds.medication_id)
        if key not in _alerted_at:
            _alerted_at[key] = ts
            newly_due.append(ds)
    return newly_due


def format_duration_short(minutes: int, lang: str = "en") -> str:
    """Format a minute count cleanly, e.g. ``2h 15m`` or ``2 小時 15 分``."""
    m = max(0, int(minutes))
    hrs, rem = divmod(m, 60)
    if lang == "zh-HK":
        if hrs and rem:
            return f"{hrs} 小時 {rem} 分鐘"
        if hrs:
            return f"{hrs} 小時"
        return f"{rem} 分鐘"
    if hrs and rem:
        return f"{hrs}h {rem}m"
    if hrs:
        return f"{hrs}h"
    return f"{rem}m"


# ---------------------------------------------------------------------------
# Native desktop OS notification + gentle chime (non-blocking)
# ---------------------------------------------------------------------------
def send_os_notification(title: str, body: str, play_sound: bool = True) -> None:
    """Fire a best-effort native OS notification on desktop without blocking UI."""
    def _worker() -> None:
        sys_name = platform.system()
        if sys_name == "Windows":
            if play_sound:
                try:
                    import winsound
                    winsound.MessageBeep(winsound.MB_ICONASTERISK)
                except Exception:  # noqa: BLE001
                    pass
            try:
                safe_t = title.replace("'", "''").replace("\n", " ")
                safe_b = body.replace("'", "''").replace("\n", " ")
                ps = (
                    "[Windows.UI.Notifications.ToastNotificationManager, "
                    "Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
                    "$tpl = [Windows.UI.Notifications.ToastNotificationManager]::"
                    "GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
                    "$nodes = $tpl.GetElementsByTagName('text'); "
                    f"$nodes.Item(0).AppendChild($tpl.CreateTextNode('{safe_t}')) | Out-Null; "
                    f"$nodes.Item(1).AppendChild($tpl.CreateTextNode('{safe_b}')) | Out-Null; "
                    "$toast = [Windows.UI.Notifications.ToastNotification]::new($tpl); "
                    "$notifier = [Windows.UI.Notifications.ToastNotificationManager]::"
                    "CreateToastNotifier('InnerCompass'); "
                    "$notifier.Show($toast);"
                )
                subprocess.run(
                    ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                    timeout=6,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception:  # noqa: BLE001
                pass
        elif sys_name == "Darwin":
            try:
                esc_t = title.replace('"', '\\"')
                esc_b = body.replace('"', '\\"')
                sound_part = ' sound name "Glass"' if play_sound else ""
                subprocess.run(
                    ["osascript", "-e", f'display notification "{esc_b}" with title "{esc_t}"{sound_part}'],
                    timeout=5,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:  # noqa: BLE001
                pass
        elif sys_name == "Linux" and shutil.which("notify-send"):
            try:
                subprocess.run(
                    ["notify-send", title, body],
                    timeout=5,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:  # noqa: BLE001
                pass

    threading.Thread(target=_worker, daemon=True).start()


# ---------------------------------------------------------------------------
# Daily Calendar Alarm Export (.ics) — works on iOS / Android / Desktop even
# when InnerCompass is closed!
# ---------------------------------------------------------------------------
def _ics_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def build_reminders_ics_bytes(ref_date: Optional[date] = None) -> bytes:
    """Build an RFC-5545 `.ics` file with daily repeating alarms for active meds."""
    today = ref_date or date.today()
    cfg = get_config()
    now_utc = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

    with get_session() as s:
        meds = (
            s.query(Medication)
            .filter(Medication.is_active.is_(True), Medication.is_prn.is_(False))
            .order_by(Medication.schedule_time, Medication.name)
            .all()
        )
        med_rows = [(m.id, m.name, m.dosage, m.schedule_time) for m in meds]

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//InnerCompass//Medication Reminders//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:InnerCompass Medications",
    ]

    lead = max(0, cfg.lead_minutes)
    trigger = f"-PT{lead}M" if lead > 0 else "-PT0M"

    for mid, name, dosage, sched_str in med_rows:
        if mid in cfg.muted_med_ids:
            continue
        parsed_t = parse_hhmm(sched_str) or time(9, 0)
        start_dt = datetime.combine(today, parsed_t)
        end_dt = start_dt + timedelta(minutes=15)
        summary = _ics_escape(f"💊 {name} ({dosage})")
        desc = _ics_escape(f"InnerCompass medication reminder: {name} — {dosage} at {sched_str}")

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:innercompass-med-{mid}@local",
            f"DTSTAMP:{now_utc}",
            f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%S')}",
            f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}",
            "RRULE:FREQ=DAILY",
            f"SUMMARY:{summary}",
            f"DESCRIPTION:{desc}",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{summary}",
            f"TRIGGER:{trigger}",
            "END:VALARM",
            "END:VEVENT",
        ])

    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def default_ics_filename() -> str:
    return f"inner_compass_med_reminders_{datetime.now().strftime('%Y%m%d')}.ics"
