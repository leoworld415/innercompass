"""Smart importer for Hong Kong Hospital Authority (HA Go) dispensing records.

Supports 100% offline import on Android (e.g. Samsung Galaxy S25+ Gallery [T] /
Circle-to-Search text copy) and desktop:
1. **Paste HA Go text** — parses real HA Go 「配藥紀錄」 text copied directly
   from screenshots, handling:
   - wrapped or single-line drug names (uppercase OR mixed/title case)
   - drug name + Chinese instructions merged onto the same line by OCR
   - clinic headers wrapped across lines, Chinese/ISO/DMY dates
   - phone status-bar & navigation-bar OCR noise
   - regular vs PRN (「需要時」) detection, dosage extraction, and meal/time hints
2. **Import from file (`.txt`, `.json`, `.csv`)** — supports plain HA Go text,
   structured JSON transfer files, and InnerCompass full CSV backups.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from database import get_session
from models import DispensingRecord, Medication
from utils import reminders


@dataclass
class ParsedMedItem:
    name: str
    dosage: str
    instructions: str
    is_prn: bool
    schedule_time: str


@dataclass
class ParsedDispensing:
    dispense_date: date
    clinic: str
    items: list[ParsedMedItem] = field(default_factory=list)
    notes: Optional[str] = "HA Go 配藥紀錄"


# Lines commonly captured when OCR'ing a full HA Go phone screenshot.
_NOISE_PATTERNS = [
    re.compile(r"^(配藥紀錄|最新紀錄|所有紀錄|上一個紀錄|下一個紀錄|我的藥物|用藥進度|藥劑部|更多)$"),
    re.compile(r"^最新紀錄\s+所有紀錄$"),
    re.compile(r"^如有疑問.*"),
    re.compile(r"^人員查詢[。.]?$"),
    re.compile(r"^\d{1,2}:\d{2}(\s+.*)?$"),
    re.compile(r"^(\d{1,3}%?|csl\.?|5G|4G|LTE|Wi-?Fi|VoLTE|HA\s*Go|Rx|AM|PM|SIM\d?)$", re.IGNORECASE),
    re.compile(r"^[<>○◯□△|•·\s\d]{1,6}$"),
]

_CN_DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ISO_DATE_RE = re.compile(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")

_CLINIC_HINT_RE = re.compile(
    r"(診所|醫院|精神科|內科|外科|專科|門診|藥房|Clinic|Hospital|Psychiatry|Medicine)",
    re.IGNORECASE,
)

_INSTRUCTION_START_RE = re.compile(
    r"(口服|外用|吸入|注射|每日|每天|每次|早上|中午|晚上|晚餐|早餐|午餐|睡前|需要時|有需要|必要時|"
    r"飯前|飯後|餐前|餐後|飽肚|空肚)",
)

_INSTRUCTION_HINT_RE = re.compile(
    r"(口服|外用|吸入|每日|每天|每次|早上|中午|晚上|晚餐|早餐|午餐|睡前|需要時|有需要|"
    r"一粒|兩粒|半粒|三粒|一包|滴|噴|餐前|餐後|飯前|飯後|"
    r"\bTAKE\b|\bORAL\b|\bDAILY\b|\bPRN\b|\bAS NEEDED\b|\bNIGHT\b|\bMORNING\b)",
    re.IGNORECASE,
)

_PRN_RE = re.compile(
    r"(需要時|有需要|必要時|\bPRN\b|AS NEEDED|WHEN REQUIRED)",
    re.IGNORECASE,
)

_STRENGTH_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:MG|MCG|UG|G|ML|IU|%)(?:\s*/\s*\d+(?:\.\d+)?\s*(?:MG|MCG|G|ML))?\b",
    re.IGNORECASE,
)

_PHARMA_FORM_RE = re.compile(
    r"\b(TAB|TABLET|TABS|CAP|CAPSULE|EXTENDED\s+RELEASE|MODIFIED\s+RELEASE|"
    r"XR|ER|SR|CR|MR|FUMARATE|HYDROCHLORIDE|HCL|SODIUM|MALEATE|SULPHATE|SULFATE|"
    r"SYRUP|SOLUTION|SUSPENSION|CREAM|OINTMENT|INHALER|SPRAY|DROPS|PATCH)\b",
    re.IGNORECASE,
)

_QTY_CN_RE = re.compile(r"(每次[一二兩三四五半\d.]+[粒片包匙滴毫升ml]+)", re.IGNORECASE)


def _is_noise(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    for pat in _NOISE_PATTERNS:
        if pat.match(s):
            return True
    return False


def _extract_date(text: str) -> Optional[date]:
    m = _CN_DATE_RE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    m = _ISO_DATE_RE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    m = _DMY_DATE_RE.search(text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return None


def _split_inline_drug_and_instr(line: str) -> list[str]:
    """If OCR merges a Latin drug name and Chinese instructions onto one line, split them."""
    s = line.strip()
    if not s:
        return []
    m = _INSTRUCTION_START_RE.search(s)
    if m and m.start() >= 4:
        left = s[: m.start()].strip(" -•·:：")
        right = s[m.start():].strip()
        if left and right and not re.search(r"[\u4e00-\u9fff]", left) and re.search(r"[A-Za-z]{3,}", left):
            return [left, right]
    return [s]


def _looks_like_drug_line(line: str, next_line: Optional[str] = None) -> bool:
    """True when a line looks like an HA drug name (uppercase, pharma terms, or followed by dosing)."""
    s = line.strip()
    if not s or len(s) < 3:
        return False
    if re.search(r"[\u4e00-\u9fff]", s):
        return False
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 2:
        return False
    if _STRENGTH_RE.search(s) or _PHARMA_FORM_RE.search(s):
        return True
    upper_ratio = sum(1 for c in letters if c.isupper()) / len(letters)
    if upper_ratio >= 0.65 and len(letters) >= 4:
        return True
    # Fallback: Latin drug name in mixed/title case immediately followed by dosing instructions
    if next_line and _INSTRUCTION_HINT_RE.search(next_line) and len(letters) >= 4:
        return True
    return False


def _looks_like_drug_continuation(line: str) -> bool:
    """True when a line is the wrapped 2nd line of a drug name (e.g. 'TAB 50MG', '10MG/1000MG')."""
    s = line.strip()
    if not s or re.search(r"[\u4e00-\u9fff]", s):
        return False
    if _INSTRUCTION_HINT_RE.search(s) and not _PHARMA_FORM_RE.search(s) and not _STRENGTH_RE.search(s):
        return False
    if _STRENGTH_RE.search(s) or _PHARMA_FORM_RE.search(s):
        return True
    if re.match(r"^(TAB|TABLET|CAP|CAPSULE|XR|ER|SR|CR|SYRUP|INJ|\d)", s, re.IGNORECASE):
        return True
    letters = [c for c in s if c.isalpha()]
    if letters and (sum(1 for c in letters if c.isupper()) / len(letters)) >= 0.7 and len(s) <= 24:
        return True
    return False


def _infer_schedule_time(instructions: str) -> str:
    txt = instructions or ""
    if re.search(r"(晚餐|傍晚|晚飯|DINNER|EVENING)", txt, re.IGNORECASE):
        return "19:00"
    if re.search(r"(早上|早餐|上午|晨|MORNING|BREAKFAST)", txt, re.IGNORECASE):
        return "08:00"
    if re.search(r"(中午|午餐|午飯|NOON|LUNCH)", txt, re.IGNORECASE):
        return "12:30"
    if re.search(r"(晚上|睡前|臨睡|夜間|NIGHT|BEDTIME)", txt, re.IGNORECASE):
        return "21:00"
    return "21:00"


def _infer_dosage(drug_name: str, instructions: str) -> str:
    strength_m = _STRENGTH_RE.search(drug_name)
    qty_m = _QTY_CN_RE.search(instructions or "")
    parts: list[str] = []
    if strength_m:
        parts.append(strength_m.group(0).upper().replace(" ", ""))
    if qty_m:
        parts.append(qty_m.group(1))
    if parts:
        return " • ".join(parts)
    if instructions:
        return instructions[:48]
    return "1 dose"


def parse_hago_text(raw_text: str) -> ParsedDispensing:
    """Parse pasted HA Go 「配藥紀錄」 text into a structured ParsedDispensing."""
    expanded_lines: list[str] = []
    for raw_ln in (raw_text or "").splitlines():
        for part in _split_inline_drug_and_instr(raw_ln):
            if not _is_noise(part):
                expanded_lines.append(part)
    lines = expanded_lines

    found_date: Optional[date] = None
    clinic_parts: list[str] = []
    items: list[ParsedMedItem] = []

    i = 0
    while i < len(lines):
        ln = lines[i]
        nxt_ln = lines[i + 1] if (i + 1 < len(lines)) else None

        # 1. Date + optional clinic header line
        dt = _extract_date(ln)
        if dt is not None:
            if found_date is None:
                found_date = dt
            remainder = _CN_DATE_RE.sub("", ln)
            remainder = _ISO_DATE_RE.sub("", remainder)
            remainder = _DMY_DATE_RE.sub("", remainder)
            remainder = re.sub(r"星期[一二三四五六日天]", "", remainder).strip(" -|/")
            if remainder and not _is_noise(remainder) and _CLINIC_HINT_RE.search(remainder):
                clinic_parts = [remainder]
                if (
                    i + 1 < len(lines)
                    and not _looks_like_drug_line(lines[i + 1])
                    and not _INSTRUCTION_HINT_RE.search(lines[i + 1])
                    and _extract_date(lines[i + 1]) is None
                    and len(lines[i + 1]) <= 24
                ):
                    clinic_parts.append(lines[i + 1])
                    i += 1
            i += 1
            continue

        # 2. Standalone clinic line before medications
        if not items and not clinic_parts and _CLINIC_HINT_RE.search(ln) and not _looks_like_drug_line(ln, nxt_ln):
            clinic_parts.append(ln)
            if (
                i + 1 < len(lines)
                and not _looks_like_drug_line(lines[i + 1])
                and not _INSTRUCTION_HINT_RE.search(lines[i + 1])
                and _extract_date(lines[i + 1]) is None
                and len(lines[i + 1]) <= 24
            ):
                clinic_parts.append(lines[i + 1])
                i += 1
            i += 1
            continue

        # 3. Drug block: 1+ drug lines followed by 0+ instruction lines
        if _looks_like_drug_line(ln, nxt_ln):
            name_parts = [ln]
            while i + 1 < len(lines) and _looks_like_drug_continuation(lines[i + 1]):
                i += 1
                name_parts.append(lines[i])
            drug_name = re.sub(r"\s+", " ", " ".join(name_parts)).strip()

            instr_parts: list[str] = []
            while i + 1 < len(lines):
                cand = lines[i + 1]
                cand_next = lines[i + 2] if (i + 2 < len(lines)) else None
                if _extract_date(cand) is not None or _looks_like_drug_line(cand, cand_next):
                    break
                if _INSTRUCTION_HINT_RE.search(cand):
                    i += 1
                    instr_parts.append(cand)
                elif not instr_parts and not _CLINIC_HINT_RE.search(cand):
                    i += 1
                    instr_parts.append(cand)
                else:
                    break

            instr = " ".join(instr_parts).strip()
            is_prn = bool(_PRN_RE.search(instr))
            sched_time = _infer_schedule_time(instr)
            dosage = _infer_dosage(drug_name, instr)
            items.append(
                ParsedMedItem(
                    name=drug_name,
                    dosage=dosage,
                    instructions=instr,
                    is_prn=is_prn,
                    schedule_time=sched_time,
                )
            )
            i += 1
            continue

        i += 1

    clinic_str = "".join(clinic_parts).strip() if clinic_parts else "HA Go 專科門診"
    clinic_str = re.sub(r"\s*/\s*", " / ", clinic_str)

    return ParsedDispensing(
        dispense_date=found_date or date.today(),
        clinic=clinic_str,
        items=items,
    )


def merge_parsed_records(records: list[ParsedDispensing]) -> list[ParsedDispensing]:
    """Merge records sharing the same (dispense_date, clinic) and deduplicate drugs."""
    merged: dict[tuple[date, str], ParsedDispensing] = {}
    order: list[tuple[date, str]] = []
    for rec in records:
        if not rec.items:
            continue
        key = (rec.dispense_date, rec.clinic.strip())
        if key not in merged:
            merged[key] = ParsedDispensing(
                dispense_date=rec.dispense_date,
                clinic=rec.clinic.strip(),
                items=[],
                notes=rec.notes,
            )
            order.append(key)
        target = merged[key]
        seen_names = {
            re.sub(r"\s+", " ", it.name.strip().upper())
            for it in target.items
        }
        for it in rec.items:
            norm = re.sub(r"\s+", " ", it.name.strip().upper())
            if norm not in seen_names:
                target.items.append(it)
                seen_names.add(norm)
    return [merged[k] for k in order]


def parse_hago_texts_batch(texts: list[str]) -> list[ParsedDispensing]:
    """Parse multiple OCR'd HA Go screenshots into merged dispensing records."""
    parsed = [parse_hago_text(txt) for txt in texts if (txt or "").strip()]
    return merge_parsed_records(parsed)


def parse_import_file(filename: str, raw_bytes: bytes) -> list[ParsedDispensing]:
    """Parse an uploaded `.txt`, `.json`, or InnerCompass `.csv` file."""
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    lower = (filename or "").lower()

    if lower.endswith(".json") or text.lstrip().startswith("{") or text.lstrip().startswith("["):
        return _parse_json_records(text)
    if lower.endswith(".csv") or "# TABLE: medications" in text or "# TABLE: dispensing_records" in text:
        return _parse_innercompass_csv(text)
    parsed = parse_hago_text(text)
    return [parsed] if parsed.items else []


def _parse_json_records(text: str) -> list[ParsedDispensing]:
    data = json.loads(text)
    if isinstance(data, dict) and "records" in data:
        raw_recs = data["records"]
    elif isinstance(data, dict):
        raw_recs = [data]
    elif isinstance(data, list):
        raw_recs = data
    else:
        return []

    out: list[ParsedDispensing] = []
    for rec in raw_recs:
        if not isinstance(rec, dict):
            continue
        d_raw = rec.get("dispense_date") or rec.get("date")
        d_val = _extract_date(str(d_raw)) if d_raw else date.today()
        clinic = str(rec.get("clinic") or "HA Go 專科門診").strip()
        items: list[ParsedMedItem] = []
        for it in rec.get("items") or rec.get("medications") or []:
            if not isinstance(it, dict) or not it.get("name"):
                continue
            instr = str(it.get("instructions") or "").strip()
            is_prn = bool(it.get("is_prn", _PRN_RE.search(instr)))
            sched = str(it.get("schedule_time") or _infer_schedule_time(instr)).strip()
            if reminders.parse_hhmm(sched) is None:
                sched = _infer_schedule_time(instr)
            dosage = str(it.get("dosage") or _infer_dosage(str(it["name"]), instr)).strip()
            items.append(
                ParsedMedItem(
                    name=str(it["name"]).strip(),
                    dosage=dosage,
                    instructions=instr,
                    is_prn=is_prn,
                    schedule_time=sched,
                )
            )
        if items:
            out.append(
                ParsedDispensing(
                    dispense_date=d_val or date.today(),
                    clinic=clinic,
                    items=items,
                    notes=rec.get("notes") or "HA Go JSON",
                )
            )
    return out


def _parse_innercompass_csv(text: str) -> list[ParsedDispensing]:
    """Extract dispensing records & medications from an InnerCompass CSV backup."""
    reader = csv.reader(io.StringIO(text))
    section: Optional[str] = None
    headers: list[str] = []
    med_items: list[ParsedMedItem] = []
    disp_records: list[ParsedDispensing] = []

    for row in reader:
        if not row:
            continue
        first = row[0].strip()
        if first.startswith("# TABLE:"):
            section = first.replace("# TABLE:", "").strip().split()[0]
            headers = []
            continue
        if first.startswith("#"):
            continue
        if not headers:
            headers = [h.strip() for h in row]
            continue

        row_map = dict(zip(headers, row))
        if section == "dispensing_records":
            d_val = _extract_date(row_map.get("dispense_date", "")) or date.today()
            clinic = row_map.get("clinic", "").strip() or "HA Go 專科門診"
            try:
                raw_items = json.loads(row_map.get("items_json", "[]"))
            except Exception:  # noqa: BLE001
                raw_items = []
            parsed_items = [
                ParsedMedItem(
                    name=str(it.get("name", "")).strip(),
                    dosage=str(it.get("dosage", "")).strip() or "1 dose",
                    instructions=str(it.get("instructions", "")).strip(),
                    is_prn=bool(it.get("is_prn", False)),
                    schedule_time=str(it.get("schedule_time", "21:00")).strip() or "21:00",
                )
                for it in raw_items
                if isinstance(it, dict) and it.get("name")
            ]
            if parsed_items:
                disp_records.append(
                    ParsedDispensing(
                        dispense_date=d_val,
                        clinic=clinic,
                        items=parsed_items,
                        notes=row_map.get("notes") or None,
                    )
                )
        elif section == "medications":
            if row_map.get("is_active", "1") == "0":
                continue
            name = row_map.get("name", "").strip()
            if not name:
                continue
            instr = row_map.get("instructions", "").strip()
            is_prn = row_map.get("is_prn", "0") == "1" or bool(_PRN_RE.search(instr))
            sched = row_map.get("schedule_time", "21:00").strip() or "21:00"
            if reminders.parse_hhmm(sched) is None:
                sched = "21:00"
            med_items.append(
                ParsedMedItem(
                    name=name,
                    dosage=row_map.get("dosage", "").strip() or _infer_dosage(name, instr),
                    instructions=instr,
                    is_prn=is_prn,
                    schedule_time=sched,
                )
            )

    if disp_records:
        return disp_records
    if med_items:
        return [
            ParsedDispensing(
                dispense_date=date.today(),
                clinic="InnerCompass CSV Import",
                items=med_items,
            )
        ]
    return []


def commit_hago_import(
    records: list[ParsedDispensing],
    sync_active_meds: bool = True,
) -> tuple[int, int]:
    """Save parsed dispensing records (and optionally upsert active medications).

    Returns ``(dispensing_records_saved, medications_upserted)``.
    """
    saved_disp = 0
    saved_meds = 0
    reminder_updates: list[tuple[int, bool]] = []

    with get_session() as s:
        existing_meds = {
            re.sub(r"\s+", " ", m.name.strip().upper()): m
            for m in s.query(Medication).all()
        }

        for rec in records:
            if not rec.items:
                continue
            items_payload = [
                {
                    "name": it.name,
                    "dosage": it.dosage,
                    "instructions": it.instructions,
                    "is_prn": bool(it.is_prn),
                    "schedule_time": it.schedule_time,
                }
                for it in rec.items
            ]
            existing_dr = (
                s.query(DispensingRecord)
                .filter(
                    DispensingRecord.dispense_date == rec.dispense_date,
                    DispensingRecord.clinic == rec.clinic,
                )
                .first()
            )
            if existing_dr is None:
                s.add(
                    DispensingRecord(
                        dispense_date=rec.dispense_date,
                        clinic=rec.clinic,
                        items_json=json.dumps(items_payload, ensure_ascii=False),
                        notes=rec.notes,
                    )
                )
            else:
                existing_dr.items_json = json.dumps(items_payload, ensure_ascii=False)
                if rec.notes:
                    existing_dr.notes = rec.notes
            saved_disp += 1

            if sync_active_meds:
                for it in rec.items:
                    norm = re.sub(r"\s+", " ", it.name.strip().upper())
                    med = existing_meds.get(norm)
                    if med is None:
                        med = Medication(
                            name=it.name,
                            dosage=it.dosage,
                            schedule_time=it.schedule_time,
                            is_active=True,
                            is_prn=bool(it.is_prn),
                            instructions=it.instructions or None,
                        )
                        s.add(med)
                        s.flush()
                        existing_meds[norm] = med
                        reminder_updates.append((med.id, not bool(it.is_prn)))
                    else:
                        med.dosage = it.dosage
                        med.instructions = it.instructions or med.instructions
                        med.is_prn = bool(it.is_prn)
                        med.is_active = True
                        reminder_updates.append((med.id, not bool(it.is_prn)))
                    saved_meds += 1

    # Update reminder config OUTSIDE the DB write transaction to avoid SQLite lock.
    for mid, rem_on in reminder_updates:
        reminders.set_med_reminder_enabled(mid, rem_on)

    return saved_disp, saved_meds


def export_hago_bundle_json_bytes() -> bytes:
    """Export all dispensing records & active medications as a portable JSON file."""
    with get_session() as s:
        recs = (
            s.query(DispensingRecord)
            .order_by(DispensingRecord.dispense_date.desc())
            .all()
        )
        out_records = []
        for r in recs:
            try:
                items = json.loads(r.items_json)
            except Exception:  # noqa: BLE001
                items = []
            out_records.append({
                "dispense_date": r.dispense_date.isoformat(),
                "clinic": r.clinic,
                "notes": r.notes,
                "items": items,
            })

        if not out_records:
            meds = s.query(Medication).filter(Medication.is_active.is_(True)).all()
            if meds:
                out_records.append({
                    "dispense_date": date.today().isoformat(),
                    "clinic": "InnerCompass",
                    "items": [
                        {
                            "name": m.name,
                            "dosage": m.dosage,
                            "instructions": m.instructions or "",
                            "is_prn": bool(m.is_prn),
                            "schedule_time": m.schedule_time,
                        }
                        for m in meds
                    ],
                })

    payload = {
        "source": "InnerCompass / HA Go",
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "records": out_records,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def default_hago_json_filename() -> str:
    return f"inner_compass_hago_meds_{datetime.now().strftime('%Y%m%d')}.json"
