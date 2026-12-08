"""Export InnerCompass data to CSV or a printable Doctor Clinical Report (HTML).

* ``build_csv_bytes()`` — full database dump (UTF-8 with BOM so Excel on
  Windows renders Traditional Chinese cleanly).
* ``build_doctor_report_html(period_days)`` — self-contained, offline,
  print-ready clinical summary designed for psychiatric consultations
  (supports 7D / 30D / 90D / 1 Year).
"""
from __future__ import annotations

import csv
import html
import io
import json
import re
from datetime import date, datetime

from database import get_session
from models import (
    AppSetting,
    DispensingRecord,
    Medication,
    MedicationLog,
    MoodLog,
    SideEffectLog,
    WisdomEntry,
)
from utils import side_effects as se_mod
from utils.analytics import (
    SHORT_SLEEP_THRESHOLD,
    build_chart_buckets,
    load_period_summary,
)
from utils.i18n import get_language, t
from utils.mood import LEVELS, by_score, label_for


def build_csv_bytes() -> bytes:
    """Return a UTF-8-SIG CSV dump of the full database, ready to write to disk."""
    buf = io.StringIO()
    w = csv.writer(buf)

    # Header row: who/what/when this file is.
    w.writerow(["# InnerCompass export",
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")])

    with get_session() as s:
        # --- Mood ----------------------------------------------------
        w.writerow([]); w.writerow(["# TABLE: mood_logs"])
        w.writerow(["date", "mood_score", "mood_morning", "mood_afternoon",
                    "mood_evening", "sleep_hours", "notes", "created_at"])
        for m in s.query(MoodLog).order_by(MoodLog.log_date).all():
            w.writerow([m.log_date.isoformat(), m.mood_score,
                        m.mood_morning if m.mood_morning is not None else "",
                        m.mood_afternoon if m.mood_afternoon is not None else "",
                        m.mood_evening if m.mood_evening is not None else "",
                        m.sleep_hours if m.sleep_hours is not None else "",
                        (m.notes or "").replace("\n", " / "),
                        m.created_at.isoformat()])

        # --- Medications --------------------------------------------
        w.writerow([]); w.writerow(["# TABLE: medications"])
        w.writerow(["id", "name", "dosage", "schedule_time", "is_prn",
                    "instructions", "is_active", "notes"])
        for med in s.query(Medication).order_by(Medication.id).all():
            w.writerow([med.id, med.name, med.dosage, med.schedule_time,
                        int(bool(med.is_prn)),
                        (med.instructions or "").replace("\n", " / "),
                        int(med.is_active),
                        (med.notes or "").replace("\n", " / ")])

        # --- Medication logs ----------------------------------------
        w.writerow([]); w.writerow(["# TABLE: medication_logs"])
        w.writerow(["medication_id", "medication_name", "date",
                    "taken", "taken_at"])
        q = (s.query(MedicationLog, Medication)
             .join(Medication, MedicationLog.medication_id == Medication.id)
             .order_by(MedicationLog.log_date))
        for ml, med in q.all():
            w.writerow([ml.medication_id, med.name, ml.log_date.isoformat(),
                        int(ml.taken),
                        ml.taken_at.isoformat() if ml.taken_at else ""])

        # --- Side effects -------------------------------------------
        w.writerow([]); w.writerow(["# TABLE: side_effect_logs"])
        w.writerow(["date", "medication_id", "medication_name",
                    "symptom", "severity", "notes", "created_at"])
        se_q = (s.query(SideEffectLog, Medication.name)
                .outerjoin(Medication, SideEffectLog.medication_id == Medication.id)
                .order_by(SideEffectLog.log_date, SideEffectLog.id))
        for se, med_name in se_q.all():
            w.writerow([se.log_date.isoformat(),
                        se.medication_id if se.medication_id is not None else "",
                        med_name or "",
                        se_mod.label_for_symptom(se.symptom),
                        se.severity,
                        (se.notes or "").replace("\n", " / "),
                        se.created_at.isoformat()])

        # --- Dispensing records -------------------------------------
        w.writerow([]); w.writerow(["# TABLE: dispensing_records"])
        w.writerow(["id", "dispense_date", "clinic", "items_json", "notes"])
        for dr in s.query(DispensingRecord).order_by(DispensingRecord.dispense_date).all():
            w.writerow([dr.id, dr.dispense_date.isoformat(), dr.clinic,
                        dr.items_json, (dr.notes or "").replace("\n", " / ")])

        # --- Wisdom -------------------------------------------------
        w.writerow([]); w.writerow(["# TABLE: wisdom_entries"])
        w.writerow(["id", "title", "category", "content", "updated_at"])
        for e in s.query(WisdomEntry).order_by(WisdomEntry.id).all():
            w.writerow([e.id, e.title, e.category,
                        e.content.replace("\n", " / "),
                        e.updated_at.isoformat()])

        # App settings (excluding PIN, for obvious reasons) -----------
        w.writerow([]); w.writerow(["# TABLE: app_settings (sensitive keys redacted)"])
        w.writerow(["key", "value", "updated_at"])
        for row in s.query(AppSetting).all():
            value = "<redacted>" if row.key == "pin" else row.value
            w.writerow([row.key, value, row.updated_at.isoformat()])

    return buf.getvalue().encode("utf-8-sig")


def default_filename() -> str:
    return f"inner_compass_export_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"


def default_full_backup_filename() -> str:
    return f"inner_compass_full_backup_{datetime.now().strftime('%Y%m%d_%H%M')}.json"


def build_full_backup_json_bytes() -> bytes:
    """Export ALL local InnerCompass data (moods, intra-day moods, sleep, meds,
    adherence logs, side effects, HA Go dispensing records, wisdom vault, and
    non-sensitive preferences) as a single portable JSON backup file.
    """
    with get_session() as s:
        mood_rows = [
            {
                "log_date": m.log_date.isoformat(),
                "mood_score": m.mood_score,
                "mood_morning": m.mood_morning,
                "mood_afternoon": m.mood_afternoon,
                "mood_evening": m.mood_evening,
                "sleep_hours": m.sleep_hours,
                "notes": m.notes,
            }
            for m in s.query(MoodLog).order_by(MoodLog.log_date).all()
        ]
        med_rows = [
            {
                "id": med.id,
                "name": med.name,
                "dosage": med.dosage,
                "schedule_time": med.schedule_time,
                "is_prn": bool(med.is_prn),
                "instructions": med.instructions,
                "is_active": bool(med.is_active),
                "notes": med.notes,
            }
            for med in s.query(Medication).order_by(Medication.id).all()
        ]
        med_name_by_id = {m["id"]: m["name"] for m in med_rows}
        med_log_rows = [
            {
                "medication_id": ml.medication_id,
                "medication_name": med_name_by_id.get(ml.medication_id, ""),
                "log_date": ml.log_date.isoformat(),
                "taken": bool(ml.taken),
                "taken_at": ml.taken_at.isoformat() if ml.taken_at else None,
            }
            for ml in s.query(MedicationLog).order_by(MedicationLog.log_date).all()
        ]
        se_rows = [
            {
                "log_date": se.log_date.isoformat(),
                "medication_id": se.medication_id,
                "medication_name": med_name_by_id.get(se.medication_id) if se.medication_id else None,
                "symptom": se.symptom,
                "severity": se.severity,
                "notes": se.notes,
            }
            for se in s.query(SideEffectLog).order_by(SideEffectLog.log_date, SideEffectLog.id).all()
        ]
        disp_rows = [
            {
                "dispense_date": dr.dispense_date.isoformat(),
                "clinic": dr.clinic,
                "items_json": dr.items_json,
                "notes": dr.notes,
            }
            for dr in s.query(DispensingRecord).order_by(DispensingRecord.dispense_date).all()
        ]
        wisdom_rows = [
            {
                "title": w.title,
                "category": w.category,
                "content": w.content,
            }
            for w in s.query(WisdomEntry).order_by(WisdomEntry.id).all()
        ]
        setting_rows = [
            {"key": row.key, "value": row.value}
            for row in s.query(AppSetting).all()
            if row.key not in (
                "pin",
                "pin_fail_count",
                "pin_lock_until",
                "auto_backup_config",
                "backup_enc_passphrase",
            )
        ]

    payload = {
        "schema": "innercompass_full_backup_v1",
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mood_logs": mood_rows,
        "medications": med_rows,
        "medication_logs": med_log_rows,
        "side_effect_logs": se_rows,
        "dispensing_records": disp_rows,
        "wisdom_entries": wisdom_rows,
        "app_settings": setting_rows,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def restore_full_backup_json_bytes(
    raw_bytes: bytes,
    password: str | None = None,
) -> dict[str, int]:
    """Idempotently restore/merge an InnerCompass full JSON backup (plain or AES-256 encrypted)
    or legacy HA Go JSON bundle.

    Returns a summary count dict: ``moods``, ``meds``, ``med_logs``,
    ``side_effects``, ``dispensing``, ``wisdom``.
    """
    from utils import backup_crypto

    if backup_crypto.is_encrypted_backup(raw_bytes):
        if not password:
            raise ValueError("ENCRYPTED_PASSWORD_REQUIRED")
        raw_bytes = backup_crypto.decrypt_backup_bytes(raw_bytes, password)

    text = raw_bytes.decode("utf-8-sig", errors="replace").strip()
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Invalid backup JSON structure")

    # Gracefully support HA Go medication-only JSON bundles if the user picks one
    if data.get("schema") != "innercompass_full_backup_v1":
        if "records" in data and isinstance(data["records"], list):
            from utils import hago_importer
            recs = hago_importer.parse_import_file("backup.json", raw_bytes)
            saved_r, saved_m = hago_importer.commit_hago_import(recs, sync_active_meds=True)
            return {
                "moods": 0,
                "meds": saved_m,
                "med_logs": 0,
                "side_effects": 0,
                "dispensing": saved_r,
                "wisdom": 0,
            }
        raise ValueError("Unrecognized InnerCompass backup format")

    counts = {
        "moods": 0,
        "meds": 0,
        "med_logs": 0,
        "side_effects": 0,
        "dispensing": 0,
        "wisdom": 0,
    }

    def _norm(s: str) -> str:
        return re.sub(r"\s+", " ", (s or "").strip().upper())

    with get_session() as s:
        # 1. Mood logs (upsert by date)
        for row in data.get("mood_logs", []):
            d_str = row.get("log_date")
            if not d_str or row.get("mood_score") is None:
                continue
            d_val = date.fromisoformat(d_str[:10])
            existing = s.query(MoodLog).filter(MoodLog.log_date == d_val).one_or_none()
            if existing is None:
                s.add(MoodLog(
                    log_date=d_val,
                    mood_score=int(row["mood_score"]),
                    mood_morning=row.get("mood_morning"),
                    mood_afternoon=row.get("mood_afternoon"),
                    mood_evening=row.get("mood_evening"),
                    sleep_hours=row.get("sleep_hours"),
                    notes=row.get("notes"),
                ))
            else:
                existing.mood_score = int(row["mood_score"])
                if row.get("mood_morning") is not None:
                    existing.mood_morning = row.get("mood_morning")
                if row.get("mood_afternoon") is not None:
                    existing.mood_afternoon = row.get("mood_afternoon")
                if row.get("mood_evening") is not None:
                    existing.mood_evening = row.get("mood_evening")
                if row.get("sleep_hours") is not None:
                    existing.sleep_hours = row.get("sleep_hours")
                if row.get("notes"):
                    existing.notes = row.get("notes")
            counts["moods"] += 1

        # 2. Medications (upsert by normalized name, maintain old_id -> new_id map)
        existing_meds = {_norm(m.name): m for m in s.query(Medication).all()}
        old_id_to_live: dict[int, int] = {}
        for row in data.get("medications", []):
            mname = (row.get("name") or "").strip()
            if not mname:
                continue
            k = _norm(mname)
            med = existing_meds.get(k)
            if med is None:
                med = Medication(
                    name=mname,
                    dosage=(row.get("dosage") or "1 dose").strip(),
                    schedule_time=(row.get("schedule_time") or "21:00").strip(),
                    is_prn=bool(row.get("is_prn", False)),
                    instructions=row.get("instructions"),
                    is_active=bool(row.get("is_active", True)),
                    notes=row.get("notes"),
                )
                s.add(med)
                s.flush()
                existing_meds[k] = med
            else:
                med.dosage = (row.get("dosage") or med.dosage).strip()
                med.schedule_time = (row.get("schedule_time") or med.schedule_time).strip()
                med.is_prn = bool(row.get("is_prn", med.is_prn))
                if row.get("instructions"):
                    med.instructions = row.get("instructions")
                med.is_active = bool(row.get("is_active", med.is_active))
                if row.get("notes"):
                    med.notes = row.get("notes")
            if row.get("id") is not None:
                old_id_to_live[int(row["id"])] = med.id
            counts["meds"] += 1

        # 3. Medication logs (upsert by live_med_id + log_date)
        for row in data.get("medication_logs", []):
            live_mid = None
            if row.get("medication_id") is not None:
                live_mid = old_id_to_live.get(int(row["medication_id"]))
            if live_mid is None and row.get("medication_name"):
                m_obj = existing_meds.get(_norm(row["medication_name"]))
                if m_obj is not None:
                    live_mid = m_obj.id
            if live_mid is None or not row.get("log_date"):
                continue
            d_val = date.fromisoformat(row["log_date"][:10])
            taken_at_dt = None
            if row.get("taken_at"):
                try:
                    taken_at_dt = datetime.fromisoformat(row["taken_at"])
                except ValueError:
                    taken_at_dt = None
            existing_ml = (
                s.query(MedicationLog)
                .filter(MedicationLog.medication_id == live_mid, MedicationLog.log_date == d_val)
                .one_or_none()
            )
            if existing_ml is None:
                s.add(MedicationLog(
                    medication_id=live_mid,
                    log_date=d_val,
                    taken=bool(row.get("taken", False)),
                    taken_at=taken_at_dt,
                ))
            else:
                existing_ml.taken = bool(row.get("taken", existing_ml.taken))
                if taken_at_dt is not None:
                    existing_ml.taken_at = taken_at_dt
            counts["med_logs"] += 1

        # 4. Side effect logs (deduplicated insert)
        existing_se = {
            (se.log_date, se.medication_id, se.symptom, se.severity, (se.notes or "").strip())
            for se in s.query(SideEffectLog).all()
        }
        for row in data.get("side_effect_logs", []):
            if not row.get("log_date") or not row.get("symptom"):
                continue
            d_val = date.fromisoformat(row["log_date"][:10])
            live_mid = None
            if row.get("medication_id") is not None:
                live_mid = old_id_to_live.get(int(row["medication_id"]))
            if live_mid is None and row.get("medication_name"):
                m_obj = existing_meds.get(_norm(row["medication_name"]))
                if m_obj is not None:
                    live_mid = m_obj.id
            sym = str(row["symptom"]).strip()
            sev = int(row.get("severity", 1))
            note_s = (row.get("notes") or "").strip()
            sig = (d_val, live_mid, sym, sev, note_s)
            if sig not in existing_se:
                s.add(SideEffectLog(
                    log_date=d_val,
                    medication_id=live_mid,
                    symptom=sym,
                    severity=sev,
                    notes=note_s or None,
                ))
                existing_se.add(sig)
                counts["side_effects"] += 1

        # 5. Dispensing records (upsert by dispense_date + clinic)
        for row in data.get("dispensing_records", []):
            if not row.get("dispense_date") or not row.get("clinic"):
                continue
            d_val = date.fromisoformat(row["dispense_date"][:10])
            clinic_s = str(row["clinic"]).strip()
            items_j = row.get("items_json") or "[]"
            existing_dr = (
                s.query(DispensingRecord)
                .filter(DispensingRecord.dispense_date == d_val, DispensingRecord.clinic == clinic_s)
                .first()
            )
            if existing_dr is None:
                s.add(DispensingRecord(
                    dispense_date=d_val,
                    clinic=clinic_s,
                    items_json=items_j,
                    notes=row.get("notes"),
                ))
            else:
                existing_dr.items_json = items_j
                if row.get("notes"):
                    existing_dr.notes = row.get("notes")
            counts["dispensing"] += 1

        # 6. Wisdom Vault entries (deduplicate by normalized title)
        existing_wisdom = {_norm(w.title) for w in s.query(WisdomEntry.title).all()}
        for row in data.get("wisdom_entries", []):
            title_s = (row.get("title") or "").strip()
            content_s = (row.get("content") or "").strip()
            if not title_s or not content_s:
                continue
            tk = _norm(title_s)
            if tk not in existing_wisdom:
                s.add(WisdomEntry(
                    title=title_s,
                    category=(row.get("category") or "General").strip() or "General",
                    content=content_s,
                ))
                existing_wisdom.add(tk)
                counts["wisdom"] += 1

        # 7. Non-sensitive app settings (excluding PIN, lockout & backup passphrase)
        for row in data.get("app_settings", []):
            k = (row.get("key") or "").strip()
            if not k or k in (
                "pin",
                "pin_fail_count",
                "pin_lock_until",
                "auto_backup_config",
                "backup_enc_passphrase",
            ):
                continue
            val = str(row.get("value") or "")
            existing_set = s.get(AppSetting, k)
            if existing_set is None:
                s.add(AppSetting(key=k, value=val))
            else:
                existing_set.value = val

    return counts


def default_report_filename(period_days: int = 90) -> str:
    tag = "1y" if period_days >= 360 else f"{period_days}d"
    return f"inner_compass_doctor_report_{tag}_{datetime.now().strftime('%Y%m%d_%H%M')}.html"


def _esc(val: object) -> str:
    return html.escape(str(val))


def build_doctor_report_html(period_days: int = 90) -> bytes:
    """Return a self-contained, printable HTML clinical summary report."""
    summary = load_period_summary(days=period_days)
    buckets = build_chart_buckets(summary, period_days if period_days >= 90 else 90)
    if period_days <= 30:
        buckets = build_chart_buckets(summary, 90)  # weekly buckets for compact table
    else:
        buckets = build_chart_buckets(summary, period_days)

    lang = get_language()
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    avg_mood_str = f"{summary.avg_mood:.2f}" if summary.avg_mood is not None else "—"
    mood_range_str = (
        f"{summary.min_mood}–{summary.max_mood}"
        if summary.min_mood is not None and summary.max_mood is not None
        else "—"
    )
    sd_str = f"{summary.mood_std:.2f}" if summary.mood_std is not None else "—"
    avg_sleep_str = f"{summary.avg_sleep:.1f}h" if summary.avg_sleep is not None else "—"
    adherence_str = (
        f"{summary.overall_adherence_pct}%"
        if summary.overall_adherence_pct is not None
        else "—"
    )

    # Polarity percentages
    logged = summary.days_logged or 1
    low_pct = round(100 * summary.low_days / logged) if summary.days_logged else 0
    stable_pct = round(100 * summary.stable_days / logged) if summary.days_logged else 0
    high_pct = round(100 * summary.high_days / logged) if summary.days_logged else 0

    # Clinical flags HTML
    if summary.flags:
        flag_items = []
        for fl in summary.flags:
            cls = f"flag-{fl.severity}"
            flag_items.append(
                f'<li class="{cls}">{_esc(t(fl.key, **fl.params))}</li>'
            )
        flags_html = f'<ul class="flags">{"".join(flag_items)}</ul>'
    else:
        flags_html = f'<p class="muted">{_esc(t("doctor.flags.empty"))}</p>'

    # Mood 5-level distribution rows
    dist_rows = []
    for lvl in LEVELS:
        cnt = summary.mood_counts.get(lvl.score, 0)
        pct = round(100 * cnt / summary.days_logged) if summary.days_logged else 0
        dist_rows.append(
            f"<tr>"
            f'<td><span class="dot" style="background:{lvl.color}"></span> '
            f"{_esc(lvl.score)} — {_esc(label_for(lvl))}</td>"
            f'<td class="num">{cnt}</td>'
            f'<td class="num">{pct}%</td>'
            f'<td><div class="bar-bg"><div class="bar-fill" '
            f'style="width:{pct}%;background:{lvl.color}"></div></div></td>'
            f"</tr>"
        )

    # Medications table
    if summary.med_adherence:
        med_rows = []
        for m in summary.med_adherence:
            status_lbl = t("settings.med.active") if m.is_active else t("settings.med.inactive")
            badge_cls = "badge-ok" if m.is_active else "badge-muted"
            type_lbl = t("med.badge.prn") if m.is_prn else t("med.badge.scheduled")
            type_badge = f'<span class="badge badge-muted">{_esc(type_lbl)}</span>'
            instr_txt = m.instructions if m.instructions else f"{m.dosage} ({m.schedule_time})"
            if m.is_prn:
                doses_cell = _esc(t("doctor.meds.prn_used", used=m.taken_days, total=m.expected_days))
                pct_cell = "PRN"
            else:
                doses_cell = f"{m.taken_days} / {m.expected_days}"
                pct_cell = f"<strong>{m.adherence_pct}%</strong>"
            med_rows.append(
                f"<tr>"
                f'<td><strong>{_esc(m.name)}</strong> {type_badge} '
                f'<span class="badge {badge_cls}">{_esc(status_lbl)}</span></td>'
                f"<td>{_esc(instr_txt)}</td>"
                f"<td>{_esc(m.schedule_time if not m.is_prn else 'PRN')}</td>"
                f'<td class="num">{doses_cell}</td>'
                f'<td class="num">{pct_cell}</td>'
                f"</tr>"
            )
        meds_html = (
            "<table><thead><tr>"
            f"<th>{_esc(t('settings.dialog.med_form.name'))}</th>"
            f"<th>{_esc(t('settings.dialog.med_form.dosage'))}</th>"
            f"<th>{_esc(t('settings.dialog.med_form.time'))}</th>"
            f'<th class="num">{_esc(t("doctor.table.col.meds"))}</th>'
            f'<th class="num">%</th>'
            "</tr></thead><tbody>"
            + "".join(med_rows)
            + "</tbody></table>"
        )
    else:
        meds_html = f'<p class="muted">{_esc(t("dashboard.section.adherence.none"))}</p>'

    # Period summary table (monthly for 1Y, weekly for <=90D)
    bucket_rows = []
    for b in buckets:
        if b.days_logged == 0 and period_days <= 90:
            continue
        m_avg = f"{b.avg_mood:.1f}" if b.avg_mood is not None else "—"
        m_rng = f" ({b.min_mood}–{b.max_mood})" if b.min_mood is not None else ""
        sl_str = f"{b.avg_sleep:.1f}h" if b.avg_sleep is not None else "—"
        ad_str = f"{b.adherence_pct}%" if b.adherence_pct is not None else "—"
        period_lbl = b.sublabel if period_days >= 180 else b.sublabel
        bucket_rows.append(
            f"<tr>"
            f"<td>{_esc(period_lbl)}</td>"
            f'<td class="num">{b.days_logged}/{b.total_days}</td>'
            f'<td class="num">{_esc(m_avg + m_rng)}</td>'
            f'<td class="num">{b.low_days} / {b.stable_days} / {b.high_days}</td>'
            f'<td class="num">{_esc(sl_str)}</td>'
            f'<td class="num">{_esc(ad_str)}</td>'
            f"</tr>"
        )

    # Side effects summary HTML
    if summary.side_effect_summary:
        se_rows_html = []
        for ses in summary.side_effect_summary:
            meds_txt = ", ".join(ses.medications) if ses.medications else t("se.dialog.med_general")
            sev_lbl = se_mod.severity_label(ses.max_severity)
            cls = ' class="warn-cell"' if ses.urgent else ""
            se_rows_html.append(
                f"<tr>"
                f"<td{cls}><strong>{_esc(se_mod.label_for_symptom(ses.symptom))}</strong></td>"
                f"<td>{_esc(meds_txt)}</td>"
                f'<td class="num">{ses.count}</td>'
                f'<td class="num"{cls}>{_esc(sev_lbl)}</td>'
                f"</tr>"
            )
        se_html = (
            "<table><thead><tr>"
            f"<th>{_esc(t('se.section.title'))}</th>"
            f"<th>{_esc(t('se.dialog.med_label'))}</th>"
            f'<th class="num">Count</th>'
            f'<th class="num">{_esc(t("se.dialog.severity_label"))}</th>'
            "</tr></thead><tbody>"
            + "".join(se_rows_html)
            + "</tbody></table>"
        )
    else:
        se_html = f'<p class="muted">{_esc(t("doctor.se.empty"))}</p>'

    # Chronological daily entries (newest first — includes side-effect-only days)
    all_dates_desc = sorted(
        {r.log_date for r in summary.records}
        | {d for d, rec in summary.day_map.items() if rec.side_effects},
        reverse=True,
    )
    entry_rows = []
    for d in all_dates_desc:
        rec = summary.day_map[d]
        lvl = by_score(rec.mood_score) if rec.mood_score is not None else None
        mood_txt = f"{rec.mood_score} ({label_for(lvl)})" if lvl else "—"
        if rec.has_intraday:
            id_parts = []
            if rec.mood_morning is not None:
                id_parts.append(f"{t('log.mood.slot.morning')}:{rec.mood_morning}")
            if rec.mood_afternoon is not None:
                id_parts.append(f"{t('log.mood.slot.afternoon')}:{rec.mood_afternoon}")
            if rec.mood_evening is not None:
                id_parts.append(f"{t('log.mood.slot.evening')}:{rec.mood_evening}")
            mood_txt += f" [{' / '.join(id_parts)}]"
        mood_color = lvl.color if lvl else "#999"
        sleep_txt = f"{rec.sleep_hours:.1f}h" if rec.sleep_hours is not None else "—"
        sleep_cls = (
            ' class="warn-cell"'
            if rec.sleep_hours is not None and rec.sleep_hours < SHORT_SLEEP_THRESHOLD
            else ""
        )
        meds_txt = f"{rec.meds_taken}/{rec.meds_total}" if rec.meds_total else "—"
        se_parts = []
        for item in rec.side_effects:
            mp = f"{item.medication_name}: " if item.medication_name else ""
            part = f"{mp}{se_mod.label_for_symptom(item.symptom)} ({se_mod.severity_label(item.severity)})"
            if item.notes:
                part += f" - {item.notes}"
            se_parts.append(_esc(part))
        se_txt = "<br>".join(se_parts) if se_parts else "—"
        notes_txt = _esc(rec.notes or "").replace("\n", "<br>")
        entry_rows.append(
            f"<tr>"
            f'<td class="nowrap">{rec.log_date.isoformat()}</td>'
            f'<td class="nowrap"><span class="dot" style="background:{mood_color}"></span> '
            f"{_esc(mood_txt)}</td>"
            f"<td{sleep_cls}>{_esc(sleep_txt)}</td>"
            f'<td class="num">{_esc(meds_txt)}</td>'
            f"<td>{se_txt}</td>"
            f"<td>{notes_txt}</td>"
            f"</tr>"
        )

    doc_html = f"""<!DOCTYPE html>
<html lang="{_esc(lang)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(t("app.title"))} — {_esc(t("doctor.banner.title"))}</title>
<style>
  :root {{
    --bg: #F3F7F9; --surface: #FFFFFF; --alt: #E8F0F3;
    --primary: #4A90A4; --text: #1F3A44; --muted: #6B828C;
    --border: #D6E2E7; --warn: #C97B63; --ok: #6FB3A8;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang HK", "Microsoft JhengHei", sans-serif;
    background: var(--bg); color: var(--text); margin: 0; padding: 24px;
    line-height: 1.5; font-size: 13px;
  }}
  .page {{ max-width: 920px; margin: 0 auto; }}
  .header {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 14px; padding: 20px 24px; margin-bottom: 16px;
  }}
  .header h1 {{ margin: 0 0 4px 0; font-size: 20px; color: var(--text); }}
  .meta {{ color: var(--muted); font-size: 12px; }}
  .disclaimer {{
    background: var(--alt); border-left: 4px solid var(--primary);
    padding: 10px 14px; border-radius: 8px; margin-top: 12px;
    font-size: 12px; color: var(--text);
  }}
  .kpis {{
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px;
    margin-bottom: 16px;
  }}
  .kpi {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 12px; padding: 14px;
  }}
  .kpi .val {{ font-size: 20px; font-weight: 700; color: var(--text); }}
  .kpi .lbl {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  .kpi .sub {{ font-size: 11px; color: var(--primary); margin-top: 4px; }}
  .card {{
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 14px; padding: 18px 20px; margin-bottom: 16px;
  }}
  .card h2 {{ margin: 0 0 10px 0; font-size: 15px; color: var(--text); }}
  .muted {{ color: var(--muted); }}
  .flags {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; }}
  .flags li {{ padding: 8px 12px; border-radius: 8px; font-size: 12.5px; }}
  .flag-warning {{ background: #FDECEA; border-left: 4px solid #C97B63; }}
  .flag-caution {{ background: #FFF6E5; border-left: 4px solid #E0B566; }}
  .flag-positive {{ background: #E9F6F2; border-left: 4px solid #6FB3A8; }}
  .flag-info {{ background: var(--alt); border-left: 4px solid var(--primary); }}
  .polarity-bar {{
    display: flex; height: 14px; border-radius: 7px; overflow: hidden;
    background: var(--alt); margin: 10px 0 12px 0;
  }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th, td {{ text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }}
  th {{ color: var(--muted); font-weight: 600; font-size: 11px; background: var(--bg); }}
  .num {{ text-align: right; white-space: nowrap; }}
  .nowrap {{ white-space: nowrap; }}
  .dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 50%; vertical-align: middle; margin-right: 4px; }}
  .bar-bg {{ width: 100%; height: 8px; background: var(--alt); border-radius: 4px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 4px; }}
  .badge {{ display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 10px; margin-left: 4px; }}
  .badge-ok {{ background: #E9F6F2; color: #2E7D6F; }}
  .badge-muted {{ background: var(--alt); color: var(--muted); }}
  .warn-cell {{ color: #B8523A; font-weight: 600; }}
  @media (max-width: 680px) {{ .kpis {{ grid-template-columns: repeat(2, 1fr); }} }}
  @media print {{
    body {{ background: #FFFFFF; padding: 0; }}
    .card, .header, .kpi {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
<div class="page">
  <div class="header">
    <h1>{_esc(t("app.title"))} — {_esc(t("doctor.banner.title"))}</h1>
    <div class="meta">
      {_esc(summary.start_date.isoformat())} → {_esc(summary.end_date.isoformat())}
      ({summary.total_days}d) &nbsp;|&nbsp;
      {_esc(t("doctor.kpi.coverage", logged=summary.days_logged, total=summary.total_days, pct=summary.coverage_pct))}
      &nbsp;|&nbsp; Generated: {_esc(generated)}
    </div>
    <div class="disclaimer">{_esc(t("doctor.disclaimer"))}</div>
  </div>

  <div class="kpis">
    <div class="kpi">
      <div class="val">{_esc(avg_mood_str)}</div>
      <div class="lbl">{_esc(t("doctor.kpi.mood_range"))}</div>
      <div class="sub">{_esc(mood_range_str)}</div>
    </div>
    <div class="kpi">
      <div class="val">{summary.rapid_swings}</div>
      <div class="lbl">{_esc(t("doctor.kpi.volatility"))}</div>
      <div class="sub">{_esc(t("doctor.kpi.volatility.sub", sd=sd_str, swings=summary.rapid_swings))}</div>
    </div>
    <div class="kpi">
      <div class="val">{_esc(avg_sleep_str)}</div>
      <div class="lbl">{_esc(t("doctor.kpi.sleep_profile"))}</div>
      <div class="sub">{_esc(t("doctor.kpi.sleep_sub", short=summary.short_sleep_days, long=summary.long_sleep_days))}</div>
    </div>
    <div class="kpi">
      <div class="val">{_esc(adherence_str)}</div>
      <div class="lbl">{_esc(t("doctor.kpi.adherence"))}</div>
      <div class="sub">{summary.total_doses_taken}/{summary.total_doses_expected}</div>
    </div>
  </div>

  <div class="card">
    <h2>{_esc(t("doctor.flags.title"))}</h2>
    {flags_html}
  </div>

  <div class="card">
    <h2>{_esc(t("doctor.polarity.title"))}</h2>
    <div class="polarity-bar">
      <div style="width:{low_pct}%;background:#6B7FA6"></div>
      <div style="width:{stable_pct}%;background:#9FB9AA"></div>
      <div style="width:{high_pct}%;background:#D98B5F"></div>
    </div>
    <p class="meta">
      {_esc(t("doctor.polarity.low"))}: {summary.low_days} ({low_pct}%) &nbsp;|&nbsp;
      {_esc(t("doctor.polarity.stable"))}: {summary.stable_days} ({stable_pct}%) &nbsp;|&nbsp;
      {_esc(t("doctor.polarity.high"))}: {summary.high_days} ({high_pct}%)
    </p>
    <table>
      <thead><tr><th>Mood</th><th class="num">Days</th><th class="num">%</th><th style="width:40%">Distribution</th></tr></thead>
      <tbody>{"".join(dist_rows)}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>{_esc(t("doctor.meds.title"))}</h2>
    {meds_html}
  </div>

  <div class="card">
    <h2>{_esc(t("doctor.se.title"))}</h2>
    {se_html}
  </div>

  <div class="card">
    <h2>{_esc(t("doctor.table.title"))}</h2>
    <table>
      <thead><tr>
        <th>{_esc(t("doctor.table.col.period"))}</th>
        <th class="num">{_esc(t("doctor.table.col.logged"))}</th>
        <th class="num">{_esc(t("doctor.table.col.mood"))}</th>
        <th class="num">L / S / H</th>
        <th class="num">{_esc(t("doctor.table.col.sleep"))}</th>
        <th class="num">{_esc(t("doctor.table.col.meds"))}</th>
      </tr></thead>
      <tbody>{"".join(bucket_rows) if bucket_rows else '<tr><td colspan="6" class="muted">—</td></tr>'}</tbody>
    </table>
  </div>

  <div class="card">
    <h2>{_esc(t("doctor.entries.title"))} ({len(entry_rows)})</h2>
    <table>
      <thead><tr>
        <th>Date</th><th>Mood</th><th>Sleep</th><th class="num">Meds</th><th>{_esc(t("se.section.title"))}</th><th>Notes</th>
      </tr></thead>
      <tbody>{"".join(entry_rows) if entry_rows else '<tr><td colspan="6" class="muted">—</td></tr>'}</tbody>
    </table>
  </div>
</div>
</body>
</html>
"""
    return doc_html.encode("utf-8")
