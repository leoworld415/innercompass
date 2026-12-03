"""Curated Hong Kong mental-health contacts (bilingual EN / 繁中).

These are public hotlines and HA-operated psychiatric facilities. Phone
numbers use the international ``+852`` prefix so ``tel:`` URLs work on
both Android and iOS without depending on the user's dialer locale.

``name_zh`` and ``detail_zh`` are optional Traditional Chinese (HK)
versions, picked up automatically by ``settings_view._resources_dialog``
when the active language is ``zh-HK``.
"""
from __future__ import annotations
from typing import NamedTuple, Optional


class Resource(NamedTuple):
    name: str
    detail: str
    phone: Optional[str]   # "+852XXXXXXXX" or None
    url: Optional[str]     # https URL or None
    name_zh: Optional[str] = None
    detail_zh: Optional[str] = None


HOTLINES: list[Resource] = [
    Resource(
        "The Samaritan Befrienders Hong Kong",
        "24-hour Cantonese suicide-prevention hotline",
        "+85223892222",
        "https://www.sbhk.org.hk/",
        "香港撒瑪利亞防止自殺會",
        "24 小時粵語防止自殺熱線",
    ),
    Resource(
        "Samaritans Hong Kong",
        "24-hour multilingual emotional support (English/Putonghua/Cantonese)",
        "+85228960000",
        "https://samaritans.org.hk/",
        "撒瑪利亞會",
        "24 小時多語情緒支援（英、普、粵）",
    ),
    Resource(
        "Suicide Prevention Services",
        "24-hour hotline; also serves the elderly and youth",
        "+85223820000",
        "https://www.sps.org.hk/",
        "生命熱線",
        "24 小時熱線；亦服務長者及青少年",
    ),
    Resource(
        "Caritas Family Crisis Support Centre",
        "24-hour hotline for family/relationship/emotional crises",
        "+85218288",
        "https://fcsc.caritas.org.hk/",
        "明愛向晴軒",
        "24 小時家庭、感情及情緒危機熱線",
    ),
    Resource(
        "Hospital Authority Mental Health Direct",
        "Psychiatric nurse consultation, 24 hours",
        "+85224667350",
        "https://www.ha.org.hk/",
        "醫管局精神健康專線",
        "24 小時精神科護士諮詢",
    ),
    Resource(
        "Social Welfare Department Hotline",
        "Welfare enquiries & referrals, 24 hours",
        "+85223432255",
        "https://www.swd.gov.hk/",
        "社會福利署熱線",
        "24 小時福利查詢及轉介",
    ),
]

HOSPITALS: list[Resource] = [
    Resource(
        "Castle Peak Hospital",
        "Largest psychiatric hospital, Tuen Mun",
        "+85224567111",
        "https://www3.ha.org.hk/cph/",
        "青山醫院",
        "全港最大精神科醫院（屯門）",
    ),
    Resource(
        "Kwai Chung Hospital",
        "Psychiatric specialist outpatient & inpatient, Kwai Chung",
        "+85229598888",
        "https://www3.ha.org.hk/kch/",
        "葵涌醫院",
        "精神科專科門診及住院（葵涌）",
    ),
    Resource(
        "Queen Mary Hospital — Psychiatry",
        "Psychiatric services, Pok Fu Lam",
        "+85222553838",
        "https://www3.ha.org.hk/qmh/",
        "瑪麗醫院—精神科",
        "精神科服務（薄扶林）",
    ),
    Resource(
        "Prince of Wales Hospital — Psychiatry",
        "Psychiatric services, Sha Tin",
        "+85226322211",
        "https://www3.ha.org.hk/pwh/",
        "威爾斯親王醫院—精神科",
        "精神科服務（沙田）",
    ),
    Resource(
        "Pamela Youde Nethersole Eastern Hospital",
        "Psychiatric services, Chai Wan",
        "+85225957111",
        "https://www3.ha.org.hk/pyneh/",
        "東區尤德夫人那打素醫院",
        "精神科服務（柴灣）",
    ),
]

ONLINE_INFO: list[Resource] = [
    Resource(
        "Mind HK — Bipolar Disorder info",
        "Local mental-health charity, evidence-based articles",
        None,
        "https://www.mind.org.hk/mental-health-a-to-z/bipolar-disorder/",
        "Mind HK—躁鬱症資訊",
        "本地精神健康慈善機構，循證文章",
    ),
    Resource(
        "Mental Health Association of Hong Kong",
        "Community rehabilitation & peer support",
        "+85225287161",
        "https://www.mhahk.org.hk/",
        "香港心理衞生會",
        "社區復康及朋輩支援",
    ),
    Resource(
        "Joyful@HK",
        "Government public education platform for mental wellness",
        None,
        "https://www.joyfulathk.gov.hk/",
        "陪我講 Shall We Talk",
        "政府精神健康公眾教育平台",
    ),
]


def localized(r: Resource, lang: str) -> tuple[str, str]:
    """Return ``(name, detail)`` in the requested language, falling back to EN."""
    if lang == "zh-HK" and r.name_zh and r.detail_zh:
        return (r.name_zh, r.detail_zh)
    return (r.name, r.detail)
