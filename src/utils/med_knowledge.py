"""Automatic medication knowledge matcher & Wisdom Vault populator.

Whenever the user imports HA Go dispensing records or adds a medication:
1. Matches the medication name against a rich, offline-first bilingual
   (Traditional Chinese zh-HK + English) Hong Kong Hospital Authority (HA)
   psychiatric & medical drug reference library loaded lazily from
   ``src/data/med_catalog.json`` (~41 common medications).
2. If the drug is not in the built-in offline catalog, optionally tries a
   privacy-safe generic-name-only lookup (Wikipedia REST summary API,
   4s timeout — zero personal data ever sent) and gracefully falls back to
   a clean structured reference card when offline.
3. Upserts/inserts deduplicated entries into ``WisdomEntry`` so the user
   never has to hunt manually for articles about the drugs they actually take.
"""
from __future__ import annotations

import functools
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from database import get_session
from models import Medication, WisdomEntry
from utils.i18n import get_language


@dataclass(frozen=True)
class MedGuide:
    key: str
    keywords: tuple[str, ...]
    title_zh: str
    title_en: str
    body_zh: str
    body_en: str


_CATALOG_PATH = Path(__file__).resolve().parent.parent / "data" / "med_catalog.json"


@functools.lru_cache(maxsize=1)
def load_med_library() -> tuple[MedGuide, ...]:
    """Lazily load and cache the offline Hong Kong HA drug catalog from JSON."""
    try:
        raw = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return ()
    guides: list[MedGuide] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        guides.append(
            MedGuide(
                key=str(item.get("key", "")),
                keywords=tuple(str(k).lower() for k in item.get("keywords", [])),
                title_zh=str(item.get("title_zh", "")),
                title_en=str(item.get("title_en", "")),
                body_zh=str(item.get("body_zh", "")),
                body_en=str(item.get("body_en", "")),
            )
        )
    return tuple(guides)


def __getattr__(name: str):
    if name == "MED_LIBRARY":
        return load_med_library()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


_DOSE_SUFFIX_RE = re.compile(
    r"\b(EXTENDED\s+RELEASE|MODIFIED\s+RELEASE|SUSTAINED\s+RELEASE|PROLONGED\s+RELEASE|"
    r"FILM\s+COATED|ENTERIC\s+COATED|TABLETS?|TABS?|CAPSULES?|CAPS?|"
    r"XR|ER|SR|CR|MR|HCL|HYDROCHLORIDE|FUMARATE|SODIUM|MALEATE|SULPHATE|SULFATE|"
    r"TARTRATE|SUCCINATE|BESYLATE|MESYLATE|OXALATE|CITRATE|POTASSIUM|"
    r"SYRUP|SOLUTION|SUSPENSION|ORAL|INJECTION|INJ|CREAM|OINTMENT|DROPS|SPRAY)\b",
    re.IGNORECASE,
)
_STRENGTH_STRIP_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:MG|MCG|UG|G|ML|IU|%)(?:\s*/\s*\d+(?:\.\d+)?\s*(?:MG|MCG|G|ML))?\b",
    re.IGNORECASE,
)


def extract_generic_drug_name(raw_name: str) -> str:
    """Clean an HA Go drug string into a searchable generic drug name."""
    s = (raw_name or "").strip()
    s = re.sub(r"[()\[\],]", " ", s)
    s = _STRENGTH_STRIP_RE.sub(" ", s)
    s = _DOSE_SUFFIX_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" -/")
    if not s:
        return (raw_name or "").strip()
    words = s.split()
    return " ".join(w.capitalize() for w in words[:2])


def match_offline_guide(med_name: str) -> Optional[MedGuide]:
    """Return a built-in MedGuide if ``med_name`` matches any known keyword."""
    low = (med_name or "").lower()
    if not low.strip():
        return None
    for guide in load_med_library():
        for kw in guide.keywords:
            if kw in low:
                return guide
    return None


def _fetch_wikipedia_summary(
    term: str, lang_code: str = "zh", timeout: float = 4.0
) -> Optional[tuple[str, str, str]]:
    """Privacy-safe lookup using ONLY the generic drug name on Wikipedia REST API.

    Returns ``(page_title, extract_text, url)`` or ``None`` if unavailable/offline.
    """
    slug = urllib.parse.quote(term.replace(" ", "_"))
    url = f"https://{lang_code}.wikipedia.org/api/rest_v1/page/summary/{slug}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "InnerCompass/0.6 (Local Bipolar Self-Care App)",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001 — offline or not found is expected & safe
        return None

    if data.get("type") == "disambiguation":
        return None
    extract = (data.get("extract") or "").strip()
    if len(extract) < 35:
        return None
    page_title = (data.get("title") or term).strip()
    page_url = (
        data.get("content_urls", {}).get("desktop", {}).get("page")
        or f"https://{lang_code}.wikipedia.org/wiki/{slug}"
    )
    return page_title, extract, page_url


def _already_in_wisdom(existing_titles_lower: list[str], search_tokens: Iterable[str]) -> bool:
    for tok in search_tokens:
        t_low = tok.strip().lower()
        if len(t_low) < 3:
            continue
        for et in existing_titles_lower:
            if t_low in et:
                return True
    return False


def ensure_wisdom_for_medication(
    med_name: str,
    instructions: Optional[str] = None,
    allow_online_lookup: bool = True,
) -> Optional[str]:
    """Ensure a helpful Wisdom Vault article exists for ``med_name``.

    Returns the newly created article title if one was added, or ``None`` if
    an article covering this medication already exists.
    """
    clean_generic = extract_generic_drug_name(med_name)
    if not clean_generic:
        return None

    guide = match_offline_guide(med_name)
    lang = get_language()

    with get_session() as s:
        existing_titles = [
            (e.title or "").lower()
            for e in s.query(WisdomEntry.title).all()
        ]
        tokens = list(guide.keywords) if guide else [clean_generic.lower(), med_name.strip().lower()]
        if _already_in_wisdom(existing_titles, tokens):
            return None

        if guide is not None:
            title = guide.title_zh if lang == "zh-HK" else guide.title_en
            body = guide.body_zh if lang == "zh-HK" else guide.body_en
            if instructions and instructions.strip():
                prefix = (
                    f"【你的處方標籤】{med_name.strip()} — {instructions.strip()}\n\n"
                    if lang == "zh-HK"
                    else f"[Your prescription] {med_name.strip()} — {instructions.strip()}\n\n"
                )
                body = prefix + body
            s.add(WisdomEntry(title=title, category="Medication", content=body))
            return title

    online_zh = _fetch_wikipedia_summary(clean_generic, "zh") if allow_online_lookup else None
    online_en = _fetch_wikipedia_summary(clean_generic, "en") if (allow_online_lookup and online_zh is None) else None

    if online_zh is not None:
        w_title, extract, url = online_zh
        title = f"{clean_generic}（{w_title}）— 自動匯入藥物參考"
        parts = []
        if instructions and instructions.strip():
            parts.append(f"【你的處方標籤】{med_name.strip()} — {instructions.strip()}")
        parts.append(f"【藥物簡介（自動檢索）】\n{extract}")
        parts.append(
            "【安全提醒】以上摘要僅供一般教育參考，實際劑量、停藥或副作用處理請以你的醫院管理局醫生或藥劑師指示為準。\n"
            f"參考來源：{url}"
        )
        body = "\n\n".join(parts)
    elif online_en is not None:
        w_title, extract, url = online_en
        title = (
            f"{clean_generic} — 自動匯入藥物參考"
            if lang == "zh-HK"
            else f"{clean_generic} — Auto-matched Drug Reference"
        )
        parts = []
        if instructions and instructions.strip():
            lbl = "【你的處方標籤】" if lang == "zh-HK" else "[Your prescription] "
            parts.append(f"{lbl}{med_name.strip()} — {instructions.strip()}")
        parts.append(extract)
        parts.append(
            f"Reference: {url}\n"
            + (
                "提示：一般教育參考，用藥調整請先聯絡醫生或藥劑師。"
                if lang == "zh-HK"
                else "Note: General reference only. Always consult your doctor or pharmacist."
            )
        )
        body = "\n\n".join(parts)
    else:
        medline_q = urllib.parse.quote(clean_generic)
        if lang == "zh-HK":
            title = f"{clean_generic} — 我的藥物筆記與參考"
            instr_line = f"• 處方指示：{instructions.strip()}\n" if (instructions and instructions.strip()) else ""
            body = (
                f"【已從我的藥物自動建立】{med_name.strip()}\n"
                f"{instr_line}\n"
                "【覆診可記錄事項】\n"
                "• 服藥後是否出現嗜睡、頭暈、腸胃不適、皮疹或情緒波動？\n"
                "• 如需進一步查閱權威藥理資料，可搜尋香港藥物辦公室或 MedlinePlus：\n"
                f"https://medlineplus.gov/druginformation.html （搜尋：{clean_generic}）\n"
                f"https://www.drugoffice.gov.hk/ （查詢：{medline_q}）"
            )
        else:
            title = f"{clean_generic} — My Medication Notes & Reference"
            instr_line = f"• Instructions: {instructions.strip()}\n" if (instructions and instructions.strip()) else ""
            body = (
                f"[Auto-created from My Medications] {med_name.strip()}\n"
                f"{instr_line}\n"
                "Suggested review notes:\n"
                "• Track any drowsiness, dizziness, GI upset, rash, or mood shifts.\n"
                f"• Official reference: https://medlineplus.gov/druginformation.html (search: {clean_generic})"
            )

    with get_session() as s:
        existing_titles = [(e.title or "").lower() for e in s.query(WisdomEntry.title).all()]
        if _already_in_wisdom(existing_titles, [clean_generic.lower(), med_name.strip().lower()]):
            return None
        s.add(WisdomEntry(title=title, category="Medication", content=body))
        return title


def sync_wisdom_for_medications(
    med_specs: Optional[Iterable[tuple[str, Optional[str]]]] = None,
    allow_online_lookup: bool = True,
) -> list[str]:
    """Auto-add missing Wisdom Vault articles for given meds (or all active meds).

    Returns list of newly added article titles.
    """
    if med_specs is None:
        with get_session() as s:
            rows = (
                s.query(Medication)
                .filter(Medication.is_active.is_(True))
                .order_by(Medication.id)
                .all()
            )
            specs = [(m.name, m.instructions) for m in rows]
    else:
        specs = list(med_specs)

    added: list[str] = []
    seen_generics: set[str] = set()
    for name, instr in specs:
        g = extract_generic_drug_name(name).lower()
        if not g or g in seen_generics:
            continue
        seen_generics.add(g)
        created = ensure_wisdom_for_medication(
            name,
            instructions=instr,
            allow_online_lookup=allow_online_lookup,
        )
        if created:
            added.append(created)
    return added


def entry_matches_active_meds(entry_title: str, entry_content: str, active_med_names: list[str]) -> bool:
    """True when a Wisdom Vault entry matches any of the user's active medications."""
    if not active_med_names:
        return False
    hay = f"{entry_title} {entry_content[:200]}".lower()
    for mname in active_med_names:
        guide = match_offline_guide(mname)
        if guide is not None:
            if any(kw in hay for kw in guide.keywords):
                return True
        g = extract_generic_drug_name(mname).lower()
        if len(g) >= 4 and g in hay:
            return True
    return False
