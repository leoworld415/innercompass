"""Seed the Wisdom Vault with bipolar-specific reference material.

Content is summarised from public health-info sources (Mind HK, NHS,
SAMHSA). It is NOT medical advice and is flagged as such. Users can edit
or delete any entry after first run.
"""
from __future__ import annotations

from database import get_session
from models import WisdomEntry


SEED_ENTRIES: list[tuple[str, str, str]] = [
    ("Bipolar Disorder — the basics", "Condition",
     "Bipolar disorder is a mood condition that cycles between depressive "
     "and elevated (manic or hypomanic) states. Bipolar I involves full "
     "manic episodes; Bipolar II involves hypomania plus major depression.\n\n"
     "Tracking mood, sleep, and medication daily helps you and your "
     "psychiatrist spot early warning signs before a full episode hits."),

    ("Early warning signs of a manic episode", "Warning signs",
     "Common early signs include:\n"
     "- Sleeping less without feeling tired\n"
     "- Racing thoughts or rapid speech\n"
     "- Sudden new projects, spending, or risky decisions\n"
     "- Unusual irritability or euphoria\n"
     "- Increased sociability beyond your baseline\n\n"
     "If you notice three or more for more than two days, contact your "
     "psychiatrist — early intervention shortens the episode."),

    ("Early warning signs of a depressive episode", "Warning signs",
     "Watch for:\n"
     "- Low mood lasting most of the day, most days\n"
     "- Loss of interest in things you usually enjoy\n"
     "- Sleeping too much or too little\n"
     "- Feeling worthless, guilty, or hopeless\n"
     "- Trouble concentrating\n"
     "- Thoughts of self-harm — call a crisis line immediately if this appears."),

    ("Lithium — common side effects", "Medication",
     "Lithium is a mood stabiliser used in bipolar disorder.\n\n"
     "Common effects: fine tremor of the hands, increased thirst, more "
     "frequent urination, mild nausea, weight change, and tiredness.\n\n"
     "Serious warning signs (call your doctor): coarse tremor, confusion, "
     "severe diarrhoea or vomiting, blurred vision, muscle twitching — "
     "these may indicate toxicity. Blood tests monitor your lithium level."),

    ("Lamotrigine — common side effects", "Medication",
     "Lamotrigine helps prevent bipolar depression.\n\n"
     "Common: headache, dizziness, nausea, double vision, tiredness.\n\n"
     "Serious warning (stop and seek urgent care): any skin rash in the "
     "first 8 weeks — rarely this signals Stevens-Johnson syndrome. The "
     "slow dose titration is specifically to reduce this risk."),

    ("Valproate — things to know", "Medication",
     "Valproate (sodium valproate, Depakote) is an effective mood "
     "stabiliser but carries significant risks for people who can become "
     "pregnant — it causes birth defects and developmental problems. "
     "Discuss contraception with your psychiatrist before starting.\n\n"
     "Common effects: weight gain, hair thinning, tremor, drowsiness, "
     "nausea. Liver function is monitored via blood tests."),

    ("Desvenlafaxine (SNRI) — 常見副作用與須知", "Medication",
     "Desvenlafaxine（去甲文拉法辛，屬 SNRI 抗抑鬱藥，常為緩釋片 50mg）"
     "用於改善抑鬱或焦慮症狀，通常需每日定時服用以維持穩定血藥濃度。\n\n"
     "常見副作用：\n"
     "- 噁心、口乾、頭暈、出汗／盜汗\n"
     "- 失眠或嗜睡、疲倦\n"
     "- 性功能障礙（性慾減低或難以達致高潮）\n"
     "- 少數人可能血壓輕微上升\n\n"
     "重要注意事項：\n"
     "- 切勿自行突然停藥或漏服多日，否則容易出現停藥反應（如頭暈、腦內觸電感、煩躁、噁心）。\n"
     "- 躁鬱症患者服用抗抑鬱藥期間，請密切記錄情緒與睡眠；若出現睡眠減少仍精力過剩、思緒飛快或異常亢奮，請盡早聯絡精神科醫生評估。"),

    ("Lorazepam（需要時服用 PRN）— 須知與注意事項", "Medication",
     "Lorazepam（勞拉西泮，屬苯二氮䓬類鎮靜／抗焦慮藥，常見 1mg 藥片）"
     "常用作「需要時服用（PRN）」，協助短期紓緩急性焦慮、緊張或嚴重失眠。\n\n"
     "常見副作用：\n"
     "- 嗜睡、鎮靜感、朝早昏沉\n"
     "- 頭暈、肌肉無力、反應變慢或專注力下降\n"
     "- 短暫記憶模糊\n\n"
     "安全提醒：\n"
     "- 服藥後請避免駕駛、操作機械或飲酒。\n"
     "- 長期頻密使用可能產生耐受性或依賴性。使用「需要時」標記記錄實際服用日子，覆診時有助醫生判斷整體焦慮與睡眠控制情況，切勿自行加量。"),

    ("Quetiapine（思樂康／低劑量需要時服用）— 常見副作用與須知", "Medication",
     "Quetiapine（喹硫平，常見 25mg 藥片）在精神科具多重用途：低劑量（如 25mg）常作「需要時」幫助睡眠或平靜情緒，中高劑量則用於穩定躁鬱症情緒。\n\n"
     "常見副作用：\n"
     "- 明顯睡意、翌日朝早昏沉／難醒\n"
     "- 口乾、鼻塞、便秘\n"
     "- 起身時頭暈（姿位性低血壓）— 建議由床邊慢慢坐起再站立\n"
     "- 食慾增加或體重變化（長期服用時醫生可能會安排定期檢查血糖及血脂）\n\n"
     "若朝早昏沉影響日常工作或出現心悸、異常不適，請記錄於副作用並於覆診時向醫生反映。"),

    ("Xigduo XR (Dapagliflozin + Metformin XR) — 常見副作用與須知", "Medication",
     "Xigduo XR（複方控糖緩釋片，10mg/1000mg）含 Dapagliflozin（SGLT2 抑制劑）及 Metformin XR（二甲雙胍緩釋劑），用於控制二型糖尿病血糖。\n\n"
     "服藥要點：\n"
     "- 建議晚餐時隨餐整粒吞服，以減少腸胃不適；切勿咬碎、壓碎或剝開緩釋藥片。\n"
     "- 每日保持足夠水分攝取。\n\n"
     "常見副作用：\n"
     "- 尿頻、口渴（因藥物透過尿液排出多餘糖分）\n"
     "- 輕微腸胃不適、噁心或稀便（初期較常見）\n"
     "- 泌尿道或私密部位感染風險略增（如排尿刺痛、痕癢請告知醫生）\n"
     "- 偶有起身頭暈\n\n"
     "重要提醒：\n"
     "- 若出現持續嘔吐／腹瀉導致脫水、異常疲倦、氣促或腹痛，請盡快求醫；手術或顯影劑檢查前請告知醫生你正服用此藥。\n"
     "- 覆診精神科及內科時，記緊向兩科醫生同時出示完整用藥清單，方便跟進血糖及代謝指標。"),

    ("Sleep hygiene — the single biggest lever", "Coping strategies",
     "Sleep is one of the strongest predictors of mood stability in "
     "bipolar disorder. Short sleep can trigger hypomania; oversleeping "
     "accompanies depression.\n\n"
     "Practical anchors:\n"
     "- Same wake time every day, including weekends\n"
     "- No caffeine after lunch\n"
     "- No screens 30 minutes before bed\n"
     "- A dark, cool bedroom\n"
     "- If you can't sleep in 20 minutes, get up and do something dull"),

    ("5-4-3-2-1 grounding technique", "Coping strategies",
     "When thoughts feel out of control:\n\n"
     "Name **5** things you can see.\n"
     "Name **4** things you can feel.\n"
     "Name **3** things you can hear.\n"
     "Name **2** things you can smell.\n"
     "Name **1** thing you can taste.\n\n"
     "This pulls attention back to the present moment and calms the "
     "autonomic nervous system within minutes."),

    ("Creating a crisis plan", "Coping strategies",
     "Write this down while you're well — it'll be hard to think clearly "
     "in crisis:\n\n"
     "1. Three people I can call (with phone numbers)\n"
     "2. My psychiatrist's after-hours contact\n"
     "3. Local crisis hotline (see Settings → HK Resources)\n"
     "4. Things that have helped me calm down before\n"
     "5. Things to avoid when unwell (alcohol, driving, big decisions)\n"
     "6. Which A&E to go to and how to get there\n\n"
     "Share it with one trusted person."),

    ("This is information, not medical advice", "Disclaimer",
     "The notes in this Wisdom Vault are general public information. "
     "They are not a substitute for assessment, diagnosis, or treatment "
     "by a qualified psychiatrist or doctor. Always follow your "
     "clinician's specific instructions regarding your medication and "
     "care plan."),
]


def seed_wisdom_if_empty() -> None:
    """Insert SEED_ENTRIES on first run, and ensure newly added medication guides exist."""
    with get_session() as s:
        existing_titles = {row[0] for row in s.query(WisdomEntry.title).all()}
        if not existing_titles:
            for title, category, content in SEED_ENTRIES:
                s.add(WisdomEntry(title=title, category=category, content=content))
            return
        # Non-destructively add newly introduced medication reference guides
        # (only for entries not already present in the DB).
        new_med_titles = {
            "Desvenlafaxine (SNRI) — 常見副作用與須知",
            "Lorazepam（需要時服用 PRN）— 須知與注意事項",
            "Quetiapine（思樂康／低劑量需要時服用）— 常見副作用與須知",
            "Xigduo XR (Dapagliflozin + Metformin XR) — 常見副作用與須知",
        }
        for title, category, content in SEED_ENTRIES:
            if title in new_med_titles and title not in existing_titles:
                s.add(WisdomEntry(title=title, category=category, content=content))
