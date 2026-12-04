"""Automatic medication knowledge matcher & Wisdom Vault populator.

Whenever the user imports HA Go dispensing records or adds a medication:
1. Matches the medication name against a rich, offline-first bilingual
   (Traditional Chinese zh-HK + English) Hong Kong Hospital Authority (HA)
   psychiatric & medical drug reference library (~40 common medications).
2. If the drug is not in the built-in offline catalog, optionally tries a
   privacy-safe generic-name-only lookup (Wikipedia REST summary API,
   4s timeout — zero personal data ever sent) and gracefully falls back to
   a clean structured reference card when offline.
3. Upserts/inserts deduplicated entries into ``WisdomEntry`` so the user
   never has to hunt manually for articles about the drugs they actually take.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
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


# Comprehensive offline Hong Kong HA psychiatric & common comorbid drug library.
# All guidance is general patient education — always defer to HA doctor/pharmacist.
MED_LIBRARY: tuple[MedGuide, ...] = (
    # --- Mood Stabilisers ---------------------------------------------------
    MedGuide(
        key="lithium",
        keywords=("lithium", "priadel", "camcolit", "鋰鹽"),
        title_zh="鋰鹽（Lithium）— 情緒穩定劑指南",
        title_en="Lithium — Mood Stabiliser Guide",
        body_zh=(
            "【藥物類別】情緒穩定劑（雙相情緒障礙一線用藥）\n\n"
            "【主要作用】預防躁狂及抑鬱復發，減少情緒劇烈起伏。\n\n"
            "【常見副作用與應對】\n"
            "• 口渴、多尿、輕微手震、體重上升：維持穩定飲水量（每日約 1.5–2 公升）及均衡鹽分攝取，切勿突然節食或大幅減鹽。\n"
            "• 腸胃不適：可按醫囑隨餐服用。\n\n"
            "【重要安全提醒】\n"
            "• 需定期抽血監測血鋰濃度、腎功能及甲狀腺功能（通常於最後一次服藥後 12 小時抽血）。\n"
            "• 避免自行服用消炎止痛藥（NSAIDs 如 Ibuprofen / Naproxen）以免血鋰升高。\n"
            "• 如出現嚴重手震、嘔吐腹瀉、步履不穩、口齒不清或極度嗜睡，應立即求醫。\n\n"
            "參考：醫院管理局智友站 / MedlinePlus (Lithium)"
        ),
        body_en=(
            "Class: Mood Stabiliser (first-line for bipolar disorder)\n\n"
            "Purpose: Prevents manic and depressive relapses and smooths mood swings.\n\n"
            "Common side effects & tips:\n"
            "• Thirst, frequent urination, mild hand tremor, weight gain: keep daily fluid and salt intake steady; avoid crash diets or dehydration.\n"
            "• Mild stomach upset: taking with food often helps.\n\n"
            "Important safety reminders:\n"
            "• Regular blood tests monitor lithium levels (typically 12 hours after last dose), kidney, and thyroid function.\n"
            "• Avoid over-the-counter NSAID painkillers (e.g., ibuprofen, naproxen) unless approved by your doctor.\n"
            "• Seek urgent care if you develop coarse tremor, vomiting/diarrhoea, slurred speech, unsteady gait, or severe drowsiness."
        ),
    ),
    MedGuide(
        key="valproate",
        keywords=("valproate", "valproic", "epilim", "depakote", "divalproex", "丙戊酸"),
        title_zh="丙戊酸鈉（Sodium Valproate / Epilim）— 用藥指南",
        title_en="Sodium Valproate (Epilim) — Mood Stabiliser Guide",
        body_zh=(
            "【藥物類別】情緒穩定劑（抗痙攣類）\n\n"
            "【主要作用】穩定躁狂、輕躁及混合狀態情緒，減低情緒波動幅度。\n\n"
            "【常見副作用與應對】\n"
            "• 嗜睡、頭暈、胃部不適：隨餐服用可減輕腸胃刺激；初期避免駕駛或操作機械。\n"
            "• 體重上升、輕微脫髮或手震：保持規律運動與均衡飲食，覆診時可與醫生商討。\n\n"
            "【重要安全提醒】\n"
            "• 需按醫生安排定期驗血檢查肝功能及血小板。\n"
            "• 如出現持續腹痛、嘔吐、眼白／皮膚變黃、異常瘀青或出血，請盡快求醫。\n"
            "• 育齡女性必須與醫生討論避孕及懷孕風險，切勿自行停藥。"
        ),
        body_en=(
            "Class: Mood Stabiliser (anticonvulsant)\n\n"
            "Purpose: Stabilises manic, hypomanic, and mixed mood episodes.\n\n"
            "Common side effects & tips:\n"
            "• Drowsiness, dizziness, stomach upset: taking with meals reduces nausea.\n"
            "• Weight gain, mild hair thinning, or fine tremor: discuss with your doctor at review.\n\n"
            "Important safety reminders:\n"
            "• Periodic blood tests check liver function and blood counts.\n"
            "• Contact a doctor promptly for severe abdominal pain, persistent vomiting, yellowing skin/eyes, or unusual bruising.\n"
            "• Never stop abruptly without medical supervision."
        ),
    ),
    MedGuide(
        key="lamotrigine",
        keywords=("lamotrigine", "lamictal", "拉莫三嗪"),
        title_zh="拉莫三嗪（Lamotrigine）— 用藥與皮疹安全指南",
        title_en="Lamotrigine — Mood Stabiliser & Rash Safety Guide",
        body_zh=(
            "【藥物類別】情緒穩定劑（對預防雙相抑鬱特別有效）\n\n"
            "【主要作用】預防雙相抑鬱發作及穩定長遠情緒，一般較少導致體重增加或嗜睡。\n\n"
            "【常見副作用】輕微頭痛、頭暈、視力輕微模糊或失眠。\n\n"
            "【重要安全提醒 — 務必留意】\n"
            "• 必須嚴格按照醫生處方「慢慢加量」，切勿自行加快加藥。\n"
            "• 如連續漏服 5 天以上，切勿自行恢復原本劑量，必須聯絡醫生重新由低劑量開始。\n"
            "• ⚠️ 罕見但嚴重風險：如出現任何新發皮疹、發燒、口腔／眼部潰瘍或水泡，請立即停止並即日求醫（急症室／醫生評估）。"
        ),
        body_en=(
            "Class: Mood Stabiliser (especially effective for preventing bipolar depression)\n\n"
            "Purpose: Helps prevent depressive relapses with low risk of sedation or weight gain.\n\n"
            "Common side effects: Mild headache, dizziness, blurred vision, or insomnia.\n\n"
            "Critical safety reminders:\n"
            "• Follow the slow dose-titration schedule strictly.\n"
            "• If you miss more than 5 consecutive days, contact your doctor before restarting (do not jump back to full dose).\n"
            "• ⚠️ Seek urgent medical evaluation immediately for any new skin rash, fever, blisters, or mouth/eye sores."
        ),
    ),
    MedGuide(
        key="carbamazepine",
        keywords=("carbamazepine", "tegretol", "卡馬西平"),
        title_zh="卡馬西平（Carbamazepine）— 用藥指南",
        title_en="Carbamazepine — Mood Stabiliser Guide",
        body_zh=(
            "【藥物類別】情緒穩定劑\n\n"
            "【主要作用】穩定躁狂與快速循環情緒波動。\n\n"
            "【常見副作用】頭暈、嗜睡、步履不穩、口乾或腸胃不適；通常於適應期後減輕。\n\n"
            "【重要安全提醒】\n"
            "• 避免飲用西柚汁（會影響藥物代謝）。\n"
            "• 與多種藥物有相互作用，配其他中西藥前請先詢問藥劑師。\n"
            "• 如出現皮疹、發燒、喉嚨痛或異常瘀青，應盡快求醫檢查血象及肝功能。"
        ),
        body_en=(
            "Class: Mood Stabiliser\n\n"
            "Purpose: Helps stabilise mania and rapid-cycling mood episodes.\n\n"
            "Common side effects: Dizziness, drowsiness, dry mouth, or mild unsteadiness early in treatment.\n\n"
            "Safety reminders:\n"
            "• Avoid grapefruit juice and check drug interactions with your pharmacist.\n"
            "• Seek prompt review for any rash, fever, sore throat, or unusual bruising."
        ),
    ),
    MedGuide(
        key="oxcarbazepine",
        keywords=("oxcarbazepine", "trileptal", "奧卡西平"),
        title_zh="奧卡西平（Oxcarbazepine）— 用藥指南",
        title_en="Oxcarbazepine — Mood Stabiliser Guide",
        body_zh=(
            "【藥物類別】情緒穩定劑\n\n"
            "【常見副作用】頭暈、疲倦、噁心、輕微視力模糊。\n\n"
            "【重要安全提醒】\n"
            "• 可能引起低血鈉（頭暈、頭痛、精神混亂、噁心），需按醫生指示抽血監測。\n"
            "• 如出現新發皮疹或過敏反應，請盡快聯絡醫生。"
        ),
        body_en=(
            "Class: Mood Stabiliser\n\n"
            "Common side effects: Dizziness, fatigue, nausea, or blurred vision.\n\n"
            "Safety reminders:\n"
            "• Can lower blood sodium (watch for headache, confusion, or nausea).\n"
            "• Report any new rash promptly."
        ),
    ),
    # --- Antipsychotics -----------------------------------------------------
    MedGuide(
        key="quetiapine",
        keywords=("quetiapine", "seroquel", "思樂康", "喹硫平"),
        title_zh="喹硫平（Quetiapine）— 用藥與作息指南",
        title_en="Quetiapine — Bipolar & Sleep Support Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥／雙相情緒穩定用藥\n\n"
            "【主要作用】低劑量（如 25–50mg 需要時或睡前）常輔助放鬆、減低思緒奔馳及改善失眠；中高劑量則有助穩定雙相抑鬱及躁狂情緒。\n\n"
            "【常見副作用與應對】\n"
            "• 嗜睡、翌晨昏沉：建議睡前預留充足睡眠時間；起床時先坐一會再站立，避免姿位性低血壓頭暈。\n"
            "• 口乾、食慾增加：多喝水，留意體重及晚間零食習慣。\n\n"
            "【重要安全提醒】\n"
            "• 如屬「需要時服用（PRN）」，請按處方上限使用，並記錄使用頻率供醫生覆診檢視。\n"
            "• 長期規律服用者應定期檢查血糖、血脂及體重。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic / Bipolar Mood Stabiliser\n\n"
            "Purpose: Low doses (e.g., 25–50 mg bedtime/PRN) often help calm racing thoughts and support sleep; higher doses treat bipolar depression and mania.\n\n"
            "Common side effects & tips:\n"
            "• Sedation / morning grogginess: take early enough before sleep; rise slowly from bed to prevent dizziness.\n"
            "• Dry mouth and increased appetite: stay hydrated and track weight/metabolic health.\n\n"
            "Safety reminders:\n"
            "• If prescribed PRN, stay within daily limits and track how often you need it for your psychiatrist.\n"
            "• Regular weight, glucose, and lipid checks are recommended with ongoing use."
        ),
    ),
    MedGuide(
        key="olanzapine",
        keywords=("olanzapine", "zyprexa", "奧氮平"),
        title_zh="奧氮平（Olanzapine）— 用藥指南",
        title_en="Olanzapine — Bipolar & Antipsychotic Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥／情緒穩定輔助\n\n"
            "【主要作用】快速穩定躁狂、思緒混亂或嚴重失眠，亦可用作維持期預防復發。\n\n"
            "【常見副作用與應對】\n"
            "• 食慾上升、體重增加：建立規律飲食與步行習慣，定期記錄體重。\n"
            "• 嗜睡、頭暈：多安排於晚間服用，服藥後避免駕駛。\n\n"
            "【重要安全提醒】\n"
            "• 建議定期驗血監測空腹血糖及血脂（膽固醇／三酸甘油酯）。\n"
            "• 切勿自行突然停藥，以免引起反彈性失眠或情緒波動。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic / Mood Stabiliser\n\n"
            "Purpose: Effectively calms mania, agitation, and severe insomnia, and helps prevent relapse.\n\n"
            "Common side effects & tips:\n"
            "• Increased appetite and weight gain: monitor weight regularly and keep steady meal/exercise routines.\n"
            "• Drowsiness or dizziness: usually taken at night.\n\n"
            "Safety reminders:\n"
            "• Periodic fasting blood sugar and lipid checks are important.\n"
            "• Do not stop abruptly without discussing with your doctor."
        ),
    ),
    MedGuide(
        key="aripiprazole",
        keywords=("aripiprazole", "abilify", "阿立哌唑"),
        title_zh="阿立哌唑（Aripiprazole）— 用藥指南",
        title_en="Aripiprazole — Bipolar & Mood Stabiliser Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥（多巴胺部分激動劑）\n\n"
            "【主要作用】治療躁狂、輔助改善抑鬱及預防雙相復發，體重增加與嗜睡風險相對較低。\n\n"
            "【常見副作用與應對】\n"
            "• 靜坐不能（雙腳坐立不安、想不停走動）、輕微失眠或提神：若感到提神可按醫囑改為早上服用；若出現明顯坐立不安請告知醫生，可調校劑量或配合輔助藥舒緩。\n"
            "• 噁心或頭暈：首數週較常見，隨餐服用通常會改善。\n\n"
            "【重要安全提醒】\n"
            "• 如出現異常衝動行為（如過度消費／賭博衝動），請及早告知醫生。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic (dopamine partial agonist)\n\n"
            "Purpose: Treats mania, augments depression care, and prevents bipolar relapse with lower sedation/weight risk.\n\n"
            "Common side effects & tips:\n"
            "• Akathisia (inner restlessness / urge to pace) or mild insomnia: morning dosing often helps; tell your doctor if restlessness occurs.\n"
            "• Mild nausea or dizziness during the first weeks.\n\n"
            "Safety reminders:\n"
            "• Report any unusual impulsive urges or severe restlessness promptly."
        ),
    ),
    MedGuide(
        key="risperidone",
        keywords=("risperidone", "risperdal", "利培酮"),
        title_zh="利培酮（Risperidone）— 用藥指南",
        title_en="Risperidone — Medication Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥\n\n"
            "【主要作用】穩定躁狂、情緒激動或思覺失調症狀。\n\n"
            "【常見副作用】肌肉僵硬、手震、坐立不安、嗜睡、體重增加或泌乳素上升（可能影響月經／性功能）。\n\n"
            "【重要安全提醒】\n"
            "• 如出現明顯肌肉緊繃、手抖或靜坐不能，請覆診時記錄並告知醫生調整。\n"
            "• 定期留意體重、血糖及血脂。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic\n\n"
            "Purpose: Stabilises mania, agitation, and psychotic symptoms.\n\n"
            "Common side effects: Muscle stiffness, tremor, restlessness, drowsiness, weight gain, or elevated prolactin.\n\n"
            "Safety reminders: Report stiffness or restlessness to your doctor; monitor weight and metabolic markers."
        ),
    ),
    MedGuide(
        key="lurasidone",
        keywords=("lurasidone", "latuda", "魯拉西酮"),
        title_zh="魯拉西酮（Lurasidone）— 用藥指南",
        title_en="Lurasidone — Bipolar Depression Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥（常用於雙相抑鬱）\n\n"
            "【重要服用貼士】必須與至少約 350 千卡食物（例如正餐／晚餐）一同服用，否則身體吸收率會大減一半以上！\n\n"
            "【常見副作用】嗜睡、輕微噁心、靜坐不能（坐立不安）；體重影響一般較輕。\n\n"
            "【安全提醒】避免西柚汁；如出現明顯坐立不安請告知醫生。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic (bipolar depression)\n\n"
            "Key tip: Must be taken with food (at least ~350 kcal, e.g., dinner) for proper absorption.\n\n"
            "Common side effects: Drowsiness, mild nausea, or restlessness; generally lower weight-gain risk.\n\n"
            "Safety reminders: Avoid grapefruit; report restlessness to your doctor."
        ),
    ),
    MedGuide(
        key="clozapine",
        keywords=("clozapine", "clozaril", "氯氮平"),
        title_zh="氯氮平（Clozapine）— 用藥與驗血安全指南",
        title_en="Clozapine — Monitoring & Safety Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥\n\n"
            "【常見副作用】嗜睡、流口水、便秘、體重增加、頭暈。\n\n"
            "【關鍵安全提醒】\n"
            "• 必須準時定期抽血檢查白血球（ANC）。\n"
            "• 嚴防嚴重便秘：多喝水、攝取纖維，必要時按醫囑服用通便藥。\n"
            "• 如出現發燒、喉嚨痛、感染徵象或胸痛氣促，請立即求醫。\n"
            "• 如漏服超過 48 小時，切勿自行恢復原劑量，須聯絡醫生重新加量。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic\n\n"
            "Common side effects: Sedation, drooling, constipation, weight gain, dizziness.\n\n"
            "Critical safety reminders:\n"
            "• Attend all scheduled blood tests (white blood cell / ANC monitoring).\n"
            "• Manage constipation proactively.\n"
            "• Seek urgent care for fever, sore throat, or chest pain; contact your doctor if you miss >48 hours."
        ),
    ),
    MedGuide(
        key="amisulpride",
        keywords=("amisulpride", "solian", "氨磺必利"),
        title_zh="氨磺必利（Amisulpride）— 用藥指南",
        title_en="Amisulpride — Medication Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥\n\n"
            "【常見副作用】失眠或嗜睡、肌肉緊繃、體重增加、泌乳素升高（影響經期或性功能）。\n\n"
            "【安全提醒】請定時服藥，勿突然停藥；若出現心跳異常或嚴重僵硬請聯絡醫生。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic\n\n"
            "Common side effects: Insomnia or drowsiness, muscle stiffness, weight gain, prolactin elevation.\n\n"
            "Safety reminders: Take regularly and report palpitations or significant stiffness."
        ),
    ),
    MedGuide(
        key="haloperidol",
        keywords=("haloperidol", "serenace", "氟哌啶醇"),
        title_zh="氟哌啶醇（Haloperidol）— 用藥指南",
        title_en="Haloperidol — Medication Guide",
        body_zh=(
            "【藥物類別】傳統抗精神病藥\n\n"
            "【常見副作用】肌肉僵硬、手震、坐立不安、口乾或嗜睡。\n\n"
            "【安全提醒】如出現頸部／眼球抽緊、嚴重僵硬或發高燒，應立即求醫。"
        ),
        body_en=(
            "Class: Typical Antipsychotic\n\n"
            "Common side effects: Muscle stiffness, tremor, restlessness, dry mouth, drowsiness.\n\n"
            "Safety reminders: Seek prompt medical help for sudden muscle spasms, severe stiffness, or high fever."
        ),
    ),
    MedGuide(
        key="paliperidone",
        keywords=("paliperidone", "invega", "帕利哌酮"),
        title_zh="帕利哌酮（Paliperidone）— 用藥指南",
        title_en="Paliperidone — Medication Guide",
        body_zh=(
            "【藥物類別】非典型抗精神病藥（緩釋錠）\n\n"
            "【服用貼士】緩釋藥片須整粒吞服，切勿咬碎或掰開。\n\n"
            "【常見副作用】嗜睡、頭暈、體重微升、肌肉僵硬或泌乳素上升；覆診時可記錄任何不適。"
        ),
        body_en=(
            "Class: Atypical Antipsychotic (extended-release)\n\n"
            "Tip: Swallow extended-release tablets whole — do not crush or chew.\n\n"
            "Common side effects: Drowsiness, dizziness, mild weight gain, stiffness, or prolactin changes."
        ),
    ),
    # --- Antidepressants ----------------------------------------------------
    MedGuide(
        key="desvenlafaxine",
        keywords=("desvenlafaxine", "pristiq", "去甲文拉法辛"),
        title_zh="去甲文拉法辛（Desvenlafaxine XR）— 用藥指南",
        title_en="Desvenlafaxine XR — SNRI Guide",
        body_zh=(
            "【藥物類別】SNRI 抗抑鬱藥（緩釋錠）\n\n"
            "【主要作用】提升血清素及去甲腎上腺素水平，改善情緒低落、乏力及焦慮。緩釋藥片須整粒吞服，切勿咬碎。\n\n"
            "【常見副作用與應對】\n"
            "• 多汗、輕微噁心、口乾、失眠或性功能影響：固定每日同一時間服藥有助穩定血藥濃度。\n"
            "• 偶爾可能令血壓輕微上升，覆診時可留意血壓。\n\n"
            "【重要安全提醒】\n"
            "• ⚠️ 切勿突然自行停藥或漏服多日，否則容易出現「停藥反應」（頭暈、腦部電擊感、噁心、煩躁）。\n"
            "• 雙相患者若出現睡眠大幅減少（<5 小時）卻精力過盛、說話變快或易怒，請記錄並聯絡醫生評估轉躁風險。"
        ),
        body_en=(
            "Class: SNRI Antidepressant (extended-release)\n\n"
            "Purpose: Supports serotonin and norepinephrine to relieve depression and anxiety. Swallow XR tablets whole.\n\n"
            "Common side effects & tips:\n"
            "• Sweating, mild nausea, dry mouth, sleep changes, or sexual side effects: taking at a consistent time daily helps.\n"
            "• Monitor blood pressure periodically.\n\n"
            "Important safety reminders:\n"
            "• ⚠️ Do not stop abruptly (can cause dizziness, 'brain zaps', nausea, or irritability).\n"
            "• In bipolar care, watch for hypomania warning signs (reduced need for sleep, racing thoughts, unusual energy) and tell your doctor."
        ),
    ),
    MedGuide(
        key="venlafaxine",
        keywords=("venlafaxine", "efexor", "effexor", "文拉法辛"),
        title_zh="文拉法辛（Venlafaxine）— 用藥指南",
        title_en="Venlafaxine — SNRI Guide",
        body_zh=(
            "【藥物類別】SNRI 抗抑鬱藥\n\n"
            "【常見副作用】噁心、多汗、口乾、失眠或嗜睡、血壓微升。\n\n"
            "【重要安全提醒】\n"
            "• 切勿突然停藥或漏服，以免引起頭暈及停藥不適。\n"
            "• 雙相患者須留意睡眠減少或情緒過高跡象，如有應及早告知醫生。"
        ),
        body_en=(
            "Class: SNRI Antidepressant\n\n"
            "Common side effects: Nausea, sweating, dry mouth, sleep changes, mild blood pressure increase.\n\n"
            "Safety reminders: Never stop suddenly; monitor for hypomanic mood elevation in bipolar disorder."
        ),
    ),
    MedGuide(
        key="sertraline",
        keywords=("sertraline", "zoloft", "舍曲林"),
        title_zh="舍曲林（Sertraline）— 用藥指南",
        title_en="Sertraline — SSRI Guide",
        body_zh=(
            "【藥物類別】SSRI 抗抑鬱藥\n\n"
            "【主要作用】改善抑鬱、焦慮及強迫症狀，一般需持續服用 2–6 星期逐漸見效。\n\n"
            "【常見副作用】初期噁心、輕微腹瀉、失眠或嗜睡、性功能影響；隨餐服用可減輕胃部不適。\n\n"
            "【安全提醒】切勿突然停藥；雙相患者請同時留意有否睡眠減少或情緒過度高漲。"
        ),
        body_en=(
            "Class: SSRI Antidepressant\n\n"
            "Purpose: Treats depression and anxiety; typically takes 2–6 weeks for full benefit.\n\n"
            "Common side effects: Early nausea, loose stools, sleep changes, or sexual side effects (taking with food helps).\n\n"
            "Safety reminders: Taper only with medical guidance; watch for signs of mood switching in bipolar disorder."
        ),
    ),
    MedGuide(
        key="escitalopram",
        keywords=("escitalopram", "lexapro", "艾司西酞普蘭"),
        title_zh="艾司西酞普蘭（Escitalopram）— 用藥指南",
        title_en="Escitalopram — SSRI Guide",
        body_zh=(
            "【藥物類別】SSRI 抗抑鬱藥\n\n"
            "【主要作用】紓緩抑鬱與廣泛性焦慮，耐受性一般較佳。\n\n"
            "【常見副作用】初期輕微噁心、疲倦或失眠、多汗、性慾減低。\n\n"
            "【安全提醒】避免突然停藥；請按醫生劑量服用，留意雙相轉躁徵象。"
        ),
        body_en=(
            "Class: SSRI Antidepressant\n\n"
            "Purpose: Relieves depression and generalised anxiety.\n\n"
            "Common side effects: Early nausea, fatigue or insomnia, sweating, reduced libido.\n\n"
            "Safety reminders: Do not stop suddenly; monitor for mood elevation."
        ),
    ),
    MedGuide(
        key="fluoxetine",
        keywords=("fluoxetine", "prozac", "氟西汀"),
        title_zh="氟西汀（Fluoxetine）— 用藥指南",
        title_en="Fluoxetine — SSRI Guide",
        body_zh=(
            "【藥物類別】SSRI 抗抑鬱藥（長半衰期）\n\n"
            "【服用貼士】部分人服用後會較提神，通常安排於早上服用以減少失眠。\n\n"
            "【常見副作用】噁心、輕微緊張、失眠、口乾或性功能影響；請留意雙相情緒波動。"
        ),
        body_en=(
            "Class: SSRI Antipsychotic / Antidepressant (long half-life)\n\n"
            "Tip: Often taken in the morning as it can feel activating.\n\n"
            "Common side effects: Nausea, mild restlessness, insomnia, dry mouth, sexual side effects."
        ),
    ),
    MedGuide(
        key="duloxetine",
        keywords=("duloxetine", "cymbalta", "度洛西汀"),
        title_zh="度洛西汀（Duloxetine）— 用藥指南",
        title_en="Duloxetine — SNRI Guide",
        body_zh=(
            "【藥物類別】SNRI 抗抑鬱藥\n\n"
            "【主要作用】改善抑鬱、焦慮及部分神經痛。\n\n"
            "【常見副作用】噁心、口乾、多汗、便秘或疲倦；膠囊須整粒吞服，切勿突然停藥。"
        ),
        body_en=(
            "Class: SNRI Antidepressant\n\n"
            "Common side effects: Nausea, dry mouth, sweating, constipation, fatigue. Swallow capsules whole; do not stop abruptly."
        ),
    ),
    MedGuide(
        key="mirtazapine",
        keywords=("mirtazapine", "remeron", "米氮平"),
        title_zh="米氮平（Mirtazapine）— 用藥指南",
        title_en="Mirtazapine — Antidepressant & Sleep Guide",
        body_zh=(
            "【藥物類別】非典型抗抑鬱藥\n\n"
            "【主要作用】改善抑鬱、焦慮及失眠，一般安排於睡前服用（低劑量助眠效果更明顯）。\n\n"
            "【常見副作用】嗜睡（翌晨昏沉）、食慾增加、體重上升、口乾。\n\n"
            "【安全提醒】睡前服用並確保足夠睡眠；切勿突然停藥。"
        ),
        body_en=(
            "Class: Atypical Antidepressant\n\n"
            "Purpose: Helps depression, anxiety, and insomnia; typically taken at bedtime.\n\n"
            "Common side effects: Drowsiness/morning grogginess, increased appetite, weight gain, dry mouth."
        ),
    ),
    MedGuide(
        key="bupropion",
        keywords=("bupropion", "wellbutrin", "安非他酮"),
        title_zh="安非他酮（Bupropion）— 用藥指南",
        title_en="Bupropion — NDRI Antidepressant Guide",
        body_zh=(
            "【藥物類別】NDRI 抗抑鬱藥\n\n"
            "【特點】對性功能及體重的影響相對較少，並有助改善乏力與專注力。\n\n"
            "【常見副作用】失眠、口乾、輕微頭痛或焦慮；避免太晚服用。\n\n"
            "【安全提醒】切勿超出處方劑量或咬碎緩釋錠，以免增加癲癇風險。"
        ),
        body_en=(
            "Class: NDRI Antidepressant\n\n"
            "Features: Lower risk of sexual side effects and weight gain; can support energy/focus.\n\n"
            "Common side effects: Insomnia, dry mouth, mild headache. Never exceed prescribed dose or crush XR/SR tablets."
        ),
    ),
    MedGuide(
        key="vortioxetine",
        keywords=("vortioxetine", "brintellix", "trintellix", "伏硫西汀"),
        title_zh="伏硫西汀（Vortioxetine）— 用藥指南",
        title_en="Vortioxetine — Antidepressant Guide",
        body_zh=(
            "【藥物類別】多模式抗抑鬱藥\n\n"
            "【常見副作用】首兩週可能出現輕微噁心（隨餐服用可明顯改善）、便秘或輕微頭暈；請按醫囑持續服用。"
        ),
        body_en=(
            "Class: Multimodal Antidepressant\n\n"
            "Common side effects: Mild nausea during the first 1–2 weeks (taking with food helps), constipation, or dizziness."
        ),
    ),
    MedGuide(
        key="trazodone",
        keywords=("trazodone", "曲唑酮"),
        title_zh="曲唑酮（Trazodone）— 用藥指南",
        title_en="Trazodone — Sleep & Mood Support Guide",
        body_zh=(
            "【藥物類別】抗抑鬱藥（低劑量常用於助眠）\n\n"
            "【常見副作用】嗜睡、起床時頭暈、口乾；建議睡前及餐後服用，起身動作放慢。"
        ),
        body_en=(
            "Class: Antidepressant (commonly used at low doses for sleep)\n\n"
            "Common side effects: Drowsiness, lightheadedness on standing, dry mouth. Take at bedtime."
        ),
    ),
    # --- Anxiolytics / Sleep / PRN ------------------------------------------
    MedGuide(
        key="lorazepam",
        keywords=("lorazepam", "ativan", "勞拉西泮"),
        title_zh="勞拉西泮（Lorazepam）— 需要時服用（PRN）指南",
        title_en="Lorazepam — PRN Anxiety & Sleep Guide",
        body_zh=(
            "【藥物類別】苯二氮平類（Benzodiazepine）鎮靜／抗焦慮藥\n\n"
            "【主要作用】快速紓緩急性焦慮、驚恐、煩躁或突發失眠，通常屬「需要時服用（PRN）」。\n\n"
            "【常見副作用與安全提醒】\n"
            "• 嗜睡、反應變慢、集中力下降：服藥後切勿駕駛、操作機械或飲酒。\n"
            "• 長期頻密使用容易產生耐藥性及依賴，建議按「最低有效劑量、有需要才用」原則使用。\n"
            "• 如發現自己一星期使用次數越來越多，覆診時記得打開本 App 的「用藥進度」紀錄與醫生商討。\n"
            "• 切勿與酒精或其他未經處方的鎮靜劑同服。"
        ),
        body_en=(
            "Class: Benzodiazepine (anxiolytic / sedative)\n\n"
            "Purpose: Provides rapid short-term relief for acute anxiety, agitation, panic, or insomnia (commonly PRN).\n\n"
            "Safety reminders:\n"
            "• Causes drowsiness and slower reaction times — avoid driving, machinery, and alcohol.\n"
            "• Frequent use can lead to tolerance or dependence; use only as prescribed and track PRN frequency for your doctor."
        ),
    ),
    MedGuide(
        key="clonazepam",
        keywords=("clonazepam", "rivotril", "氯硝西泮"),
        title_zh="氯硝西泮（Clonazepam）— 用藥安全指南",
        title_en="Clonazepam — Anxiolytic Safety Guide",
        body_zh=(
            "【藥物類別】長效苯二氮平類抗焦慮／鎮靜藥\n\n"
            "【常見副作用】嗜睡、疲倦、平衡感下降、記憶或集中力微減。\n\n"
            "【安全提醒】避免酒精與駕駛；若規律服用切勿自行突然停藥，須在醫生指導下逐步減量。"
        ),
        body_en=(
            "Class: Long-acting Benzodiazepine\n\n"
            "Common side effects: Drowsiness, fatigue, reduced coordination.\n\n"
            "Safety reminders: Avoid alcohol and driving; if taken regularly, taper only with medical supervision."
        ),
    ),
    MedGuide(
        key="diazepam",
        keywords=("diazepam", "valium", "地西泮"),
        title_zh="地西泮（Diazepam）— 用藥安全指南",
        title_en="Diazepam — Anxiolytic Safety Guide",
        body_zh=(
            "【藥物類別】苯二氮平類抗焦慮／肌肉放鬆藥\n\n"
            "【安全提醒】會引起嗜睡及反應減慢，切勿飲酒或駕駛；請按醫囑短期或需要時服用。"
        ),
        body_en=(
            "Class: Benzodiazepine\n\n"
            "Safety reminders: Causes sedation; avoid alcohol and driving; follow prescribed PRN/short-term limits."
        ),
    ),
    MedGuide(
        key="alprazolam",
        keywords=("alprazolam", "xanax", "阿普唑侖"),
        title_zh="阿普唑侖（Alprazolam）— 用藥安全指南",
        title_en="Alprazolam — Anxiolytic Safety Guide",
        body_zh=(
            "【藥物類別】短效苯二氮平類抗焦慮藥\n\n"
            "【安全提醒】起效快但易產生依賴，務必嚴守醫生處方上限；避免飲酒及駕駛，切勿自行突然停藥。"
        ),
        body_en=(
            "Class: Short-acting Benzodiazepine\n\n"
            "Safety reminders: Strictly follow prescribed limits; avoid alcohol/driving; never stop abruptly if taken regularly."
        ),
    ),
    MedGuide(
        key="zopiclone",
        keywords=("zopiclone", "imovane", "佐匹克隆"),
        title_zh="佐匹克隆（Zopiclone）— 助眠用藥指南",
        title_en="Zopiclone — Sleep Medication Guide",
        body_zh=(
            "【藥物類別】非苯二氮平類安眠藥（Z-drug）\n\n"
            "【服用貼士】只在臨睡前且確保有 7–8 小時睡眠時間時服用。\n\n"
            "【常見副作用】翌晨口苦／金屬味、口乾或輕微昏沉；避免飲酒，切勿與其他鎮靜藥自行混用。"
        ),
        body_en=(
            "Class: Non-benzodiazepine Hypnotic (Z-drug)\n\n"
            "Tip: Take only right before bed when you have 7–8 hours for sleep.\n\n"
            "Common side effects: Metallic/bitter taste, dry mouth, next-day drowsiness. Avoid alcohol."
        ),
    ),
    MedGuide(
        key="zolpidem",
        keywords=("zolpidem", "stilnox", "唑吡坦"),
        title_zh="唑吡坦（Zolpidem）— 助眠用藥指南",
        title_en="Zolpidem — Sleep Medication Guide",
        body_zh=(
            "【藥物類別】短效安眠藥\n\n"
            "【服用貼士】上床準備入睡前才服用，服藥後切勿再滑手機、外出或進食；避免飲酒，如曾出現夢遊行為請告知醫生。"
        ),
        body_en=(
            "Class: Short-acting Hypnotic\n\n"
            "Tip: Take immediately before getting into bed; avoid alcohol and report any sleepwalking."
        ),
    ),
    MedGuide(
        key="hydroxyzine",
        keywords=("hydroxyzine", "atarax", "羥嗪"),
        title_zh="羥嗪（Hydroxyzine）— 紓緩焦慮／止癢指南",
        title_en="Hydroxyzine — Non-habit-forming Anxiety Relief",
        body_zh=(
            "【藥物類別】抗組織胺類（非依賴性抗焦慮／助眠輔助）\n\n"
            "【常見副作用】嗜睡、口乾、輕微頭暈；服藥後避免駕駛及飲酒。"
        ),
        body_en=(
            "Class: Antihistamine (non-habit-forming anxiety/sleep support)\n\n"
            "Common side effects: Drowsiness, dry mouth, mild dizziness. Avoid driving and alcohol."
        ),
    ),
    MedGuide(
        key="propranolol",
        keywords=("propranolol", "inderal", "普萘洛爾"),
        title_zh="普萘洛爾（Propranolol）— 減心跳／焦慮手震指南",
        title_en="Propranolol — Beta-Blocker Guide",
        body_zh=(
            "【藥物類別】Beta 受體阻斷劑\n\n"
            "【主要作用】紓緩緊張引起的心跳加速、手震（包括部分藥物引致的手震）或靜坐不能。\n\n"
            "【安全提醒】可能令心跳或血壓偏低、手腳冰涼；有哮喘病史者須先告知醫生，勿突然停服規律劑量。"
        ),
        body_en=(
            "Class: Beta-Blocker\n\n"
            "Purpose: Calms physical anxiety symptoms (fast heartbeat, shaking) and medication-induced tremor.\n\n"
            "Safety reminders: May lower heart rate/blood pressure; mention asthma history to your doctor."
        ),
    ),
    MedGuide(
        key="melatonin",
        keywords=("melatonin", "circadin", "褪黑素"),
        title_zh="褪黑素（Melatonin）— 生理時鐘助眠指南",
        title_en="Melatonin — Circadian Sleep Guide",
        body_zh=(
            "【藥物類別】睡眠節律荷爾蒙補充劑\n\n"
            "【服用貼士】於睡前 30–60 分鐘服用，同時調暗室內燈光及減少強藍光刺激，效果更佳；屬緩釋錠時須整粒吞服。"
        ),
        body_en=(
            "Class: Circadian Sleep Hormone\n\n"
            "Tip: Take 30–60 minutes before bedtime with dim lighting for best effect; swallow prolonged-release tablets whole."
        ),
    ),
    MedGuide(
        key="benzhexol",
        keywords=("benzhexol", "trihexyphenidyl", "artane", "苯海索"),
        title_zh="苯海索（Benzhexol / Trihexyphenidyl）— 紓緩手震僵硬指南",
        title_en="Benzhexol (Trihexyphenidyl) — Side-Effect Relief Guide",
        body_zh=(
            "【藥物類別】抗膽鹼類藥物\n\n"
            "【主要作用】減輕抗精神病藥物引致的肌肉僵硬、手震或動作遲緩。\n\n"
            "【常見副作用】口乾、輕微視力模糊、便秘或排尿較慢；多飲水並留意排便情況。"
        ),
        body_en=(
            "Class: Anticholinergic\n\n"
            "Purpose: Relieves muscle stiffness or tremor caused by antipsychotic medications.\n\n"
            "Common side effects: Dry mouth, mild blurred vision, constipation."
        ),
    ),
    # --- Common HK HA Internal Medicine / Metabolic -------------------------
    MedGuide(
        key="xigduo",
        keywords=("xigduo", "dapagliflozin", "empagliflozin", "forxiga", "jardiance"),
        title_zh="Xigduo XR（Dapagliflozin + Metformin）— 控糖與安全指南",
        title_en="Xigduo XR (Dapagliflozin + Metformin) — Diabetes Care Guide",
        body_zh=(
            "【藥物類別】複方口服降糖藥（SGLT2 抑制劑＋二甲雙胍緩釋錠）\n\n"
            "【服用貼士】\n"
            "• 建議**晚餐時整粒吞服**（切勿咬碎或切開），可減少腸胃不適並平穩控糖。\n"
            "• 如糞便偶爾見到像藥殼般的殘餘物屬緩釋錠正常現象，藥物成份已被吸收。\n\n"
            "【常見副作用與應對】\n"
            "• 小便次數增加、口渴：保持充足水分。\n"
            "• 較易出現泌尿道／私密處念珠菌感染：注意個人衛生，如小便灼痛或不適請看醫生。\n\n"
            "【重要安全提醒（生病日規則）】\n"
            "• 如遇嚴重嘔吐腹瀉、發高燒、無法進食或準備接受手術／顯影劑檢查，請聯絡內科醫生評估是否需暫停服用，以防脫水或酮酸中毒。"
        ),
        body_en=(
            "Class: Combination Diabetes Medication (SGLT2 inhibitor + Metformin XR)\n\n"
            "Tips:\n"
            "• Swallow whole with your evening meal (do not crush or split) to reduce stomach upset.\n\n"
            "Common side effects:\n"
            "• Frequent urination and thirst — stay well hydrated.\n"
            "• Higher risk of urinary/genital yeast infections — seek care for burning or itching.\n\n"
            "Important sick-day rule:\n"
            "• Contact your doctor about temporarily pausing during severe vomiting/diarrhoea, dehydration, high fever, or before surgery/contrast scans."
        ),
    ),
    MedGuide(
        key="metformin",
        keywords=("metformin", "glucophage", "二甲雙胍"),
        title_zh="二甲雙胍（Metformin）— 控糖用藥指南",
        title_en="Metformin — Blood Sugar & Metabolic Guide",
        body_zh=(
            "【藥物類別】一線口服降糖藥（有時亦用於減緩精神科藥物引致的體重上升）\n\n"
            "【服用貼士】隨餐或餐後服用可大幅減少胃脹、噁心或稀便；緩釋錠（XR/SR）須整粒吞服。\n\n"
            "【安全提醒】長期服用可於覆診時按醫生指示監測腎功能及維他命 B12。"
        ),
        body_en=(
            "Class: First-line Diabetes / Metabolic Medication\n\n"
            "Tip: Take with meals to minimise stomach upset; swallow XR/SR tablets whole.\n\n"
            "Safety reminders: Periodic kidney function and vitamin B12 checks during long-term use."
        ),
    ),
    MedGuide(
        key="statin",
        keywords=("atorvastatin", "rosuvastatin", "simvastatin", "lipitor", "crestor", "他汀"),
        title_zh="他汀類降膽固醇藥（Atorvastatin / Rosuvastatin / Simvastatin）",
        title_en="Statin Cholesterol Medication Guide",
        body_zh=(
            "【藥物類別】降血脂藥（保護心血管）\n\n"
            "【常見副作用與提醒】大多數人耐受良好；如出現持續不明原因的肌肉痠痛、無力或茶色小便，請聯絡醫生檢查。"
        ),
        body_en=(
            "Class: Lipid-Lowering Statin\n\n"
            "Reminders: Generally well tolerated; contact your doctor if you notice persistent unexplained muscle pain or weakness."
        ),
    ),
    MedGuide(
        key="amlodipine",
        keywords=("amlodipine", "norvasc", "氨氯地平"),
        title_zh="氨氯地平（Amlodipine）— 降血壓指南",
        title_en="Amlodipine — Blood Pressure Guide",
        body_zh=(
            "【藥物類別】鈣離子通道阻斷劑（降血壓藥）\n\n"
            "【常見副作用】輕微腳踝水腫、臉部微熱或頭暈；建議每日定時服用並定期量度血壓。"
        ),
        body_en=(
            "Class: Calcium Channel Blocker (blood pressure)\n\n"
            "Common side effects: Mild ankle swelling, flushing, or dizziness. Take at a steady time daily."
        ),
    ),
    MedGuide(
        key="arb_bp",
        keywords=("losartan", "valsartan", "irbesartan", "telmisartan", "candesartan", "氯沙坦"),
        title_zh="血管緊張素受體阻斷劑（Losartan / Valsartan 等）— 降血壓指南",
        title_en="ARB Blood Pressure Medication Guide",
        body_zh=(
            "【藥物類別】ARB 類降血壓及護腎藥\n\n"
            "【常見副作用與提醒】起身時偶有輕微頭暈；需按內科醫生指示定期抽血檢查腎功能及血鉀水平。"
        ),
        body_en=(
            "Class: ARB Blood Pressure / Kidney-Protective Medication\n\n"
            "Reminders: Rise slowly if dizzy; periodic kidney function and potassium checks are recommended."
        ),
    ),
    MedGuide(
        key="levothyroxine",
        keywords=("levothyroxine", "eltroxin", "thyroxine", "左甲狀腺素"),
        title_zh="左甲狀腺素（Levothyroxine）— 甲狀腺用藥指南",
        title_en="Levothyroxine — Thyroid Hormone Guide",
        body_zh=(
            "【藥物類別】甲狀腺素補充劑\n\n"
            "【重要服用貼士】建議早上**空腹以清水吞服**，服藥後隔 30–60 分鐘才進食早餐或飲咖啡／牛奶，並與鈣片／鐵丸隔開至少 4 小時，吸收最穩定。"
        ),
        body_en=(
            "Class: Thyroid Hormone Replacement\n\n"
            "Key tip: Take on an empty stomach with water 30–60 minutes before breakfast/coffee, and separate from calcium/iron by at least 4 hours."
        ),
    ),
    MedGuide(
        key="ppi",
        keywords=("omeprazole", "pantoprazole", "esomeprazole", "rabeprazole", "famotidine", "奧美拉唑"),
        title_zh="胃藥（Omeprazole / Pantoprazole / Famotidine）— 護胃指南",
        title_en="Acid-Suppressing Stomach Medication Guide",
        body_zh=(
            "【藥物類別】質子泵抑制劑（PPI）／抗胃酸藥\n\n"
            "【服用貼士】PPI 類（-prazole）通常於**早餐前約 30 分鐘空腹整粒吞服**效果最好，切勿咬碎。"
        ),
        body_en=(
            "Class: Acid-Suppressing Medication (PPI / H2 blocker)\n\n"
            "Tip: PPIs (-prazole) work best when swallowed whole ~30 minutes before breakfast."
        ),
    ),
)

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
    # Keep first 1-2 meaningful words for clean display/lookup
    words = s.split()
    return " ".join(w.capitalize() for w in words[:2])


def match_offline_guide(med_name: str) -> Optional[MedGuide]:
    """Return a built-in MedGuide if ``med_name`` matches any known keyword."""
    low = (med_name or "").lower()
    if not low.strip():
        return None
    for guide in MED_LIBRARY:
        for kw in guide.keywords:
            if kw in low:
                return guide
    return None


def _fetch_wikipedia_summary(term: str, lang_code: str = "zh", timeout: float = 4.0) -> Optional[tuple[str, str, str]]:
    """Privacy-safe lookup using ONLY the generic drug name on Wikipedia REST API.

    Returns ``(page_title, extract_text, url)`` or ``None`` if unavailable/offline.
    """
    slug = urllib.parse.quote(term.replace(" ", "_"))
    url = f"https://{lang_code}.wikipedia.org/api/rest_v1/page/summary/{slug}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "InnerCompass/0.4 (Local Bipolar Self-Care App)",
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

    # Not in built-in offline catalog -> try privacy-safe Wikipedia summary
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
        # Pure offline structured card so the user always gets an entry for their drug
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
