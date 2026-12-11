"""Lightweight JSON-backed i18n layer for InnerCompass.

* Translations live in ``src/data/i18n/en.json`` and ``src/data/i18n/zh_HK.json``
  and are loaded lazily per locale and cached in memory.
* Active language is persisted in the ``app_settings`` table so it survives
  restarts.
* ``t(key, **kwargs)`` returns the translation for the active language, falling
  back to English then to the literal key.
* ``STRINGS`` is exposed via lazy module ``__getattr__`` for backwards
  compatibility with tests and tooling.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from database import get_session
from models import AppSetting

LANG_EN = "en"
LANG_ZH = "zh-HK"
SUPPORTED = (LANG_EN, LANG_ZH)
DEFAULT = LANG_EN

# language code -> display name (shown in the Settings dialog).
LANG_NAMES: dict[str, str] = {
    LANG_EN: "English",
    LANG_ZH: "繁體中文 (香港)",
}

_LOCALE_FILES: dict[str, str] = {
    LANG_EN: "en.json",
    LANG_ZH: "zh_HK.json",
}
_I18N_DIR = Path(__file__).resolve().parent.parent / "data" / "i18n"

_active: str = DEFAULT
_listeners: list[Callable[[str], None]] = []
_locale_cache: dict[str, dict[str, str]] = {}


def _load_locale(code: str) -> dict[str, str]:
    """Lazily load and cache a single locale JSON file."""
    cached = _locale_cache.get(code)
    if cached is not None:
        return cached
    filename = _LOCALE_FILES.get(code, "en.json")
    path = _I18N_DIR / filename
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except Exception:  # noqa: BLE001
        data = {}
    _locale_cache[code] = data
    return data


def _build_combined_strings() -> dict[str, dict[str, str]]:
    """Build combined ``{key: {"en": ..., "zh-HK": ...}}`` view on demand."""
    en_map = _load_locale(LANG_EN)
    zh_map = _load_locale(LANG_ZH)
    all_keys = list(dict.fromkeys([*en_map.keys(), *zh_map.keys()]))
    return {
        k: {
            LANG_EN: en_map.get(k, ""),
            LANG_ZH: zh_map.get(k, ""),
        }
        for k in all_keys
    }


def __getattr__(name: str):
    if name == "STRINGS":
        return _build_combined_strings()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def init_language() -> None:
    """Load the persisted language from AppSetting on app start."""
    global _active
    try:
        with get_session() as s:
            row = s.get(AppSetting, "language")
            if row is not None and row.value in SUPPORTED:
                _active = row.value
    except Exception:  # noqa: BLE001 — pre-init_db calls are tolerated.
        pass


load_language = init_language


def get_language() -> str:
    return _active


def set_language(code: str) -> None:
    global _active
    if code not in SUPPORTED:
        return
    if code == _active:
        return
    _active = code
    try:
        with get_session() as s:
            row = s.get(AppSetting, "language")
            if row is None:
                s.add(AppSetting(key="language", value=code))
            else:
                row.value = code
    except Exception:  # noqa: BLE001
        pass
    for fn in list(_listeners):
        try:
            fn(code)
        except Exception:  # noqa: BLE001
            pass


def register_listener(fn: Callable[[str], None]) -> None:
    """Subscribe to language-change events (used by main.py to rebuild the UI)."""
    if fn not in _listeners:
        _listeners.append(fn)


def t(key: str, **kwargs) -> str:
    """Return the translation for ``key`` in the active language.

    Falls back to English then to the literal key. ``**kwargs`` are
    formatted into the result via ``str.format`` so callers can write
    ``t("dashboard.section.adherence.subtitle", pct="83%")``.
    """
    active_map = _load_locale(_active)
    text = active_map.get(key)
    if not text and _active != LANG_EN:
        text = _load_locale(LANG_EN).get(key)
    if not text:
        return key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, IndexError):
            return text
    return text
