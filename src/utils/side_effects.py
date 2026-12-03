"""Medication side-effect presets, CRUD helpers, and clinical helpers.

Presets cover common & clinically important bipolar medication side effects
(Lithium, Lamotrigine, Valproate, atypical antipsychotics). Supports both
preset keys (localised via i18n) and custom user-entered symptoms.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import NamedTuple, Optional

from database import get_session
from models import Medication, SideEffectLog
from utils.i18n import t


class SideEffectPreset(NamedTuple):
    key: str
    label_key: str
    urgent: bool = False   # e.g. skin rash (Lamotrigine SJS warning)


PRESETS: list[SideEffectPreset] = [
    SideEffectPreset("drowsiness",          "se.preset.drowsiness"),
    SideEffectPreset("morning_grogginess",  "se.preset.morning_grogginess"),
    SideEffectPreset("tremor",              "se.preset.tremor"),
    SideEffectPreset("nausea",              "se.preset.nausea"),
    SideEffectPreset("thirst",              "se.preset.thirst"),
    SideEffectPreset("frequent_urination",  "se.preset.frequent_urination"),
    SideEffectPreset("dizziness",           "se.preset.dizziness"),
    SideEffectPreset("sweating",            "se.preset.sweating"),
    SideEffectPreset("headache",            "se.preset.headache"),
    SideEffectPreset("weight_appetite",     "se.preset.weight_appetite"),
    SideEffectPreset("brain_fog",           "se.preset.brain_fog"),
    SideEffectPreset("restlessness",        "se.preset.restlessness"),
    SideEffectPreset("insomnia",            "se.preset.insomnia"),
    SideEffectPreset("sexual_dysfunction",  "se.preset.sexual_dysfunction"),
    SideEffectPreset("rash",                "se.preset.rash", urgent=True),
]

PRESET_BY_KEY: dict[str, SideEffectPreset] = {p.key: p for p in PRESETS}
URGENT_SYMPTOMS: set[str] = {p.key for p in PRESETS if p.urgent}


@dataclass(frozen=True)
class SideEffectItem:
    id: int
    log_date: date
    medication_id: Optional[int]
    medication_name: Optional[str]
    symptom: str
    severity: int          # 1 = mild, 2 = moderate, 3 = severe
    notes: Optional[str]


def label_for_symptom(symptom: str) -> str:
    """Return localised label for a preset key, or the custom symptom verbatim."""
    preset = PRESET_BY_KEY.get(symptom)
    if preset is not None:
        return t(preset.label_key)
    return symptom


def severity_label(severity: int) -> str:
    if severity >= 3:
        return t("se.severity.severe")
    if severity == 2:
        return t("se.severity.moderate")
    return t("se.severity.mild")


def severity_colors(severity: int) -> tuple[str, str]:
    """Return ``(bg_hex, fg_hex)`` for a severity level."""
    if severity >= 3:
        return "#FDECEA", "#B84A39"
    if severity == 2:
        return "#FFF6E5", "#A66E1B"
    return "#E8F0F3", "#4A90A4"


def is_urgent_symptom(symptom: str) -> bool:
    return symptom in URGENT_SYMPTOMS


def add_side_effects(
    log_date: date,
    medication_id: Optional[int],
    symptoms: list[str],
    severity: int = 1,
    notes: Optional[str] = None,
) -> int:
    """Insert one or more side-effect logs for ``log_date``. Returns count added."""
    sev = max(1, min(3, int(severity)))
    clean_notes = (notes or "").strip() or None
    cleaned = [s.strip() for s in symptoms if s and s.strip()]
    if not cleaned:
        return 0
    with get_session() as s:
        for sym in cleaned:
            s.add(
                SideEffectLog(
                    log_date=log_date,
                    medication_id=medication_id,
                    symptom=sym,
                    severity=sev,
                    notes=clean_notes,
                )
            )
    return len(cleaned)


def delete_side_effect(entry_id: int) -> None:
    with get_session() as s:
        obj = s.get(SideEffectLog, entry_id)
        if obj is not None:
            s.delete(obj)


def get_side_effects_for_date(d: date) -> list[SideEffectItem]:
    with get_session() as s:
        rows = (
            s.query(SideEffectLog, Medication.name)
            .outerjoin(Medication, SideEffectLog.medication_id == Medication.id)
            .filter(SideEffectLog.log_date == d)
            .order_by(SideEffectLog.created_at.asc(), SideEffectLog.id.asc())
            .all()
        )
        return [
            SideEffectItem(
                id=se.id,
                log_date=se.log_date,
                medication_id=se.medication_id,
                medication_name=med_name,
                symptom=se.symptom,
                severity=se.severity,
                notes=se.notes,
            )
            for se, med_name in rows
        ]
