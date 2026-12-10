"""Tiny i18n layer for InnerCompass.

* Active language is held in a module-level cache and persisted in the
  ``app_settings`` table so it survives restarts.
* ``t(key)`` returns the translation for the active language, falling back
  to English then to the key itself.
* ``set_language(code)`` updates both the in-memory cache and the DB.
* ``register_listener(fn)`` lets ``main.py`` rebuild the UI when the user
  switches languages.

This is intentionally tiny — no gettext, no .po files, just two dicts.
"""
from __future__ import annotations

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

_active: str = DEFAULT
_listeners: list[Callable[[str], None]] = []

# All UI strings live here. Keys use a dotted namespace so the call sites
# remain self-documenting ("log.save" rather than a magic number).
STRINGS: dict[str, dict[str, str]] = {
    # --- App shell / lock screen --------------------------------------
    "app.title":               {"en": "InnerCompass",                              "zh-HK": "心內羅盤"},
    "app.unlock.subtitle":     {"en": "Enter your PIN to continue",                "zh-HK": "請輸入 PIN 碼以繼續"},
    "app.unlock.placeholder":  {"en": "Enter PIN",                                  "zh-HK": "輸入 PIN 碼"},
    "app.unlock.button":       {"en": "Unlock",                                     "zh-HK": "解鎖"},
    "app.unlock.error":        {"en": "Incorrect PIN. Try again.",                  "zh-HK": "PIN 碼錯誤，請再試一次。"},

    # --- Bottom nav ---------------------------------------------------
    "nav.dashboard":           {"en": "Dashboard",                                  "zh-HK": "內觀"},
    "nav.history":             {"en": "History",                                    "zh-HK": "歷程"},
    "nav.log":                 {"en": "Log",                                        "zh-HK": "記錄"},
    "nav.wisdom":              {"en": "Wisdom",                                     "zh-HK": "智庫"},
    "nav.settings":            {"en": "Settings",                                   "zh-HK": "設定"},

    # --- Dashboard: common & range / mode selectors -------------------
    "dashboard.title":              {"en": "Dashboard",                            "zh-HK": "內觀"},
    "dashboard.mode.overview":      {"en": "Overview",                             "zh-HK": "個人概覽"},
    "dashboard.mode.doctor":        {"en": "Doctor Review",                        "zh-HK": "醫生檢視"},
    "dashboard.range.7d":           {"en": "7D",                                   "zh-HK": "7 天"},
    "dashboard.range.30d":          {"en": "30D",                                  "zh-HK": "30 天"},
    "dashboard.range.90d":          {"en": "90D",                                  "zh-HK": "90 天"},
    "dashboard.range.1y":           {"en": "1 Year",                               "zh-HK": "1 年"},
    "dashboard.period_label":       {"en": "{start} → {end}",                      "zh-HK": "{start} → {end}"},

    "dashboard.empty.heading":      {"en": "No logs in this period",               "zh-HK": "此期間暫無記錄"},
    "dashboard.empty.subtitle":     {"en": "Tap Log to record today, or choose a wider range (e.g. 1 Year) to review past entries.",
                                     "zh-HK": "點「記錄」填寫今天，或切換更長時段（如 1 年）檢視過往記錄。"},
    "dashboard.empty.has_older":    {"en": "You have older logs outside this range. Try switching to 1 Year or History.",
                                     "zh-HK": "你在更早的日期有記錄，可切換至「1 年」或「歷程」檢視。"},
    "dashboard.empty.switch_1y":    {"en": "View 1 Year",                          "zh-HK": "檢視 1 年記錄"},

    "dashboard.stat.avg_mood":      {"en": "Avg mood",                             "zh-HK": "平均情緒"},
    "dashboard.stat.avg_sleep":     {"en": "Avg sleep",                            "zh-HK": "平均睡眠"},
    "dashboard.stat.days_logged":   {"en": "Days logged",                          "zh-HK": "記錄天數"},
    "dashboard.stat.adherence":     {"en": "Med adherence",                        "zh-HK": "服藥率"},

    "dashboard.section.mood.title":         {"en": "Mood trend",                   "zh-HK": "情緒趨勢"},
    "dashboard.section.mood.subtitle.daily":{"en": "Daily score: 1 (very low) → 5 (very high).",
                                             "zh-HK": "每日評分：1（極低）→ 5（極高）。"},
    "dashboard.section.mood.subtitle.weekly":{"en": "Weekly averages across the last 90 days.",
                                              "zh-HK": "過去 90 天的每週平均情緒。"},
    "dashboard.section.mood.subtitle.monthly":{"en": "Monthly averages over the past 12 months.",
                                               "zh-HK": "過去 12 個月的每月平均情緒。"},
    "dashboard.section.sleep.title":        {"en": "Sleep trend",                  "zh-HK": "睡眠趨勢"},
    "dashboard.section.sleep.subtitle":     {"en": "Hours per night (dashed line = 7h reference; <5h flagged).",
                                             "zh-HK": "每晚小時數（參考 7 小時；少於 5 小時標示為睡眠不足）。"},
    "dashboard.section.distribution.title": {"en": "Mood distribution",            "zh-HK": "情緒分佈"},
    "dashboard.section.distribution.subtitle": {"en": "Share of logged days across mood states.",
                                                "zh-HK": "各情緒狀態佔已記錄天數的比例。"},
    "dashboard.section.heatmap.title":      {"en": "1-Year mood overview",         "zh-HK": "一年情緒月覽"},
    "dashboard.section.heatmap.subtitle":   {"en": "Each square is one day. Tap any month to open in History.",
                                             "zh-HK": "每一格代表一天。點擊月份可於「歷程」詳查。"},
    "dashboard.section.adherence.title":    {"en": "Medication adherence",         "zh-HK": "藥物服用率"},
    "dashboard.section.adherence.subtitle": {"en": "{taken} of {expected} scheduled doses taken ({pct}).",
                                             "zh-HK": "已服用 {taken} / {expected} 次指定劑量（{pct}）。"},
    "dashboard.section.adherence.none":     {"en": "No medications tracked yet. Add them in Settings → Medications.",
                                             "zh-HK": "尚未設定追蹤藥物，請到「設定 → 藥物」加入。"},
    "dashboard.section.notes.title":        {"en": "Recent notes",                 "zh-HK": "最近的註記"},
    "dashboard.section.notes.subtitle":     {"en": "Showing {shown} of {total} note(s) in this period.",
                                             "zh-HK": "顯示此期間 {total} 條註記中最近 {shown} 條。"},
    "dashboard.section.notes.view_all":     {"en": "Browse all in History",        "zh-HK": "於歷程檢視全部"},

    # --- Doctor Review mode -------------------------------------------
    "doctor.banner.title":          {"en": "Doctor Clinical Review",               "zh-HK": "醫生臨床檢視摘要"},
    "doctor.banner.subtitle":       {"en": "Structured summary for psychiatric consultation ({start} to {end}).",
                                     "zh-HK": "供精神科覆診參考之結構化摘要（{start} 至 {end}）。"},
    "doctor.export.button":         {"en": "Export Report",                        "zh-HK": "匯出報告"},
    "doctor.export.dialog_title":   {"en": "Save Doctor Clinical Report (HTML)",   "zh-HK": "儲存醫生臨床檢視報告（HTML）"},
    "doctor.export.success":        {"en": "Doctor report saved to {path}",        "zh-HK": "醫生報告已儲存至 {path}"},
    "doctor.export.failed":         {"en": "Could not save report: {err}",         "zh-HK": "報告儲存失敗：{err}"},
    "doctor.disclaimer":            {"en": "Self-reported patient log data. Pattern indicators are observational only and not a clinical diagnosis.",
                                     "zh-HK": "以上為使用者自我記錄數據。趨勢提示僅作客觀觀察參考，並非臨床診斷。"},

    "doctor.kpi.mood_range":        {"en": "Mood avg (range)",                     "zh-HK": "情緒均值（範圍）"},
    "doctor.kpi.volatility":        {"en": "Volatility / Swings",                  "zh-HK": "波動度 / 劇變"},
    "doctor.kpi.volatility.sub":    {"en": "SD {sd} • {swings} swings",            "zh-HK": "標準差 {sd} • {swings} 次大波動"},
    "doctor.kpi.sleep_profile":     {"en": "Sleep avg",                            "zh-HK": "平均睡眠"},
    "doctor.kpi.sleep_sub":         {"en": "<5h: {short}d • >10h: {long}d",        "zh-HK": "<5小時: {short}天 • >10小時: {long}天"},
    "doctor.kpi.adherence":         {"en": "Med adherence",                        "zh-HK": "整體服藥率"},
    "doctor.kpi.coverage":          {"en": "Logged {logged}/{total}d ({pct}%)",    "zh-HK": "已記錄 {logged}/{total} 天（{pct}%）"},

    "doctor.polarity.title":        {"en": "Mood polarity & streaks",              "zh-HK": "情緒極性分佈與持續天數"},
    "doctor.polarity.subtitle":     {"en": "Low (1–2) vs Stable (3) vs Elevated (4–5).",
                                     "zh-HK": "低落（1–2）對比平穩（3）對比高漲（4–5）。"},
    "doctor.polarity.low":          {"en": "Low (1–2)",                            "zh-HK": "低落 (1–2)"},
    "doctor.polarity.stable":       {"en": "Stable (3)",                           "zh-HK": "平穩 (3)"},
    "doctor.polarity.high":         {"en": "Elevated (4–5)",                       "zh-HK": "高漲 (4–5)"},
    "doctor.streak.low":            {"en": "Longest low streak: {n}d ({range})",   "zh-HK": "最長低落連續：{n} 天（{range}）"},
    "doctor.streak.high":           {"en": "Longest elevated streak: {n}d ({range})",
                                     "zh-HK": "最長高漲連續：{n} 天（{range}）"},
    "doctor.streak.none":           {"en": "No multi-day low or elevated streaks detected.",
                                     "zh-HK": "此期間未見連續多日之低落或高漲情況。"},

    "doctor.flags.title":           {"en": "Clinical pattern observations",        "zh-HK": "臨床趨勢觀察提示"},
    "doctor.flags.subtitle":        {"en": "Key mood, sleep, and adherence signals in this period.",
                                     "zh-HK": "此期間的情緒、睡眠及服藥重點觀察。"},
    "doctor.flags.empty":           {"en": "No notable warning patterns detected in this period.",
                                     "zh-HK": "此期間未發現明顯警訊趨勢。"},
    "doctor.flag.short_sleep_elevated": {
        "en": "{n} night(s) combined short sleep (<5h) with elevated mood (≥4) — review for hypomanic/manic risk.",
        "zh-HK": "共有 {n} 晚同時出現睡眠不足（<5 小時）與情緒高漲（≥4），建議評估輕躁／躁狂風險。",
    },
    "doctor.flag.short_sleep": {
        "en": "{n} night(s) with short sleep (<5 hours).",
        "zh-HK": "共有 {n} 晚睡眠少於 5 小時。",
    },
    "doctor.flag.long_sleep": {
        "en": "{n} night(s) with extended sleep (>10 hours).",
        "zh-HK": "共有 {n} 晚睡眠超過 10 小時。",
    },
    "doctor.flag.high_streak": {
        "en": "Elevated mood streak: {n} consecutive days (score ≥4) from {start} to {end}.",
        "zh-HK": "情緒高漲持續 {n} 天（評分 ≥4）：{start} 至 {end}。",
    },
    "doctor.flag.low_streak": {
        "en": "Low mood streak: {n} consecutive days (score ≤2) from {start} to {end}.",
        "zh-HK": "情緒低落持續 {n} 天（評分 ≤2）：{start} 至 {end}。",
    },
    "doctor.flag.rapid_swings": {
        "en": "{n} rapid mood shift(s) (≥2-point change within 3 days).",
        "zh-HK": "偵測到 {n} 次急劇情緒波動（3 天內變化 ≥2 級）。",
    },
    "doctor.flag.low_adherence": {
        "en": "Lower adherence for {med}: {pct} of expected doses taken.",
        "zh-HK": "{med} 服藥率偏低：已服 {pct} 之預期劑量。",
    },
    "doctor.flag.low_coverage": {
        "en": "Sparse logging: {logged} of {total} days recorded — interpret averages with caution.",
        "zh-HK": "記錄覆蓋率偏低（{logged}/{total} 天），解讀平均值時請留意。",
    },
    "doctor.flag.stable_pattern": {
        "en": "Predominantly stable mood, regular sleep, and strong medication adherence in this period.",
        "zh-HK": "此期間情緒以平穩為主，睡眠規律且服藥依從性良好。",
    },

    "doctor.meds.title":            {"en": "Medication regimen & adherence",       "zh-HK": "用藥清單與依從性"},
    "doctor.meds.subtitle":         {"en": "Scheduled medications (adherence %) & PRN rescue usage.",
                                     "zh-HK": "定時藥物依從率及需要時（PRN）藥物使用次數。"},
    "doctor.meds.doses":            {"en": "{taken}/{expected} doses",             "zh-HK": "{taken}/{expected} 次"},
    "doctor.meds.prn_heading":      {"en": "As-needed (PRN) medications",          "zh-HK": "需要時服用藥物（PRN）"},
    "doctor.meds.prn_used":         {"en": "Used {used}d / {total}d",              "zh-HK": "使用 {used} 天 / {total} 天"},
    "doctor.flag.frequent_prn": {
        "en": "Frequent PRN use for {med}: taken on {used} of {total} days — review symptom control.",
        "zh-HK": "需要時藥物 {med} 使用較頻密：{total} 天內服用了 {used} 天，建議醫生評估症狀控制情況。",
    },

    "doctor.table.title":           {"en": "Period summary table",                 "zh-HK": "分期臨床數據表"},
    "doctor.table.subtitle.monthly":{"en": "Month-by-month mood, sleep, and adherence overview.",
                                     "zh-HK": "按月整理的情緒、睡眠及服藥統計。"},
    "doctor.table.subtitle.weekly": {"en": "Week-by-week mood, sleep, and adherence overview.",
                                     "zh-HK": "按週整理的情緒、睡眠及服藥統計。"},
    "doctor.table.col.period":      {"en": "Period",                               "zh-HK": "時段"},
    "doctor.table.col.logged":      {"en": "Days",                                 "zh-HK": "天數"},
    "doctor.table.col.mood":        {"en": "Mood (Min–Max)",                       "zh-HK": "情緒 (低–高)"},
    "doctor.table.col.sleep":       {"en": "Sleep",                                "zh-HK": "睡眠"},
    "doctor.table.col.meds":        {"en": "Meds",                                 "zh-HK": "服藥"},

    "doctor.entries.title":         {"en": "Notable & flagged entries",            "zh-HK": "重點與異常日誌"},
    "doctor.entries.subtitle":      {"en": "Filter logs to inspect symptoms, triggers, and clinical notes.",
                                     "zh-HK": "篩選記錄以檢視症狀、誘因及每日註記。"},
    "doctor.entries.filter.notes":  {"en": "With notes",                           "zh-HK": "有註記"},
    "doctor.entries.filter.low":    {"en": "Low (1–2)",                            "zh-HK": "低落 (1–2)"},
    "doctor.entries.filter.high":   {"en": "Elevated (4–5)",                       "zh-HK": "高漲 (4–5)"},
    "doctor.entries.filter.sleep":  {"en": "Sleep <5h",                            "zh-HK": "睡眠 <5h"},
    "doctor.entries.filter.all":    {"en": "All",                                  "zh-HK": "全部"},
    "doctor.entries.empty":         {"en": "No entries match this filter.",        "zh-HK": "沒有符合此篩選條件的記錄。"},
    "doctor.entries.edit_btn":      {"en": "Open in Log",                          "zh-HK": "前往記錄"},

    # --- 1-Year History view ------------------------------------------
    "history.title":                {"en": "1-Year History",                       "zh-HK": "一年歷程"},
    "history.subtitle":             {"en": "{logged} day(s) logged over the past 12 months",
                                     "zh-HK": "過去 12 個月共記錄 {logged} 天"},
    "history.mode.calendar":        {"en": "Calendar",                             "zh-HK": "月曆檢視"},
    "history.mode.timeline":        {"en": "Timeline",                             "zh-HK": "時間軸"},
    "history.month.prev":           {"en": "Previous month",                       "zh-HK": "上個月"},
    "history.month.next":           {"en": "Next month",                           "zh-HK": "下個月"},
    "history.month.summary":        {"en": "{logged}d logged • Avg mood {mood} • Avg sleep {sleep}",
                                     "zh-HK": "已記 {logged} 天 • 均情緒 {mood} • 均睡眠 {sleep}"},
    "history.month.empty":          {"en": "No entries logged in this month.",     "zh-HK": "本月暫無記錄。"},
    "history.weekdays":             {"en": "M,T,W,T,F,S,S",                        "zh-HK": "一,二,三,四,五,六,日"},
    "history.legend.note_dot":      {"en": "Dot = note",                           "zh-HK": "圓點 = 有註記"},
    "history.detail.no_entry":      {"en": "No mood entry recorded for this date.",
                                     "zh-HK": "當日沒有情緒記錄。"},
    "history.detail.log_btn":       {"en": "Add entry for this day",               "zh-HK": "補填當日記錄"},
    "history.detail.edit_btn":      {"en": "Edit in Daily Log",                    "zh-HK": "於每日記錄編輯"},
    "history.detail.sleep":         {"en": "Sleep: {val}",                         "zh-HK": "睡眠：{val}"},
    "history.detail.meds":          {"en": "Medications: {taken}/{total} taken",   "zh-HK": "藥物：已服 {taken}/{total}"},
    "history.detail.notes_label":   {"en": "Notes",                                "zh-HK": "註記"},
    "history.search.hint":          {"en": "Search notes across the past year…",   "zh-HK": "搜尋過去一年的註記內容…"},
    "history.filter.all":           {"en": "All",                                  "zh-HK": "全部"},
    "history.filter.low":           {"en": "Low (1–2)",                            "zh-HK": "低落"},
    "history.filter.neutral":       {"en": "Neutral (3)",                          "zh-HK": "平穩"},
    "history.filter.high":          {"en": "Elevated (4–5)",                       "zh-HK": "高漲"},
    "history.filter.notes":         {"en": "Notes only",                           "zh-HK": "僅有註記"},
    "history.timeline.count":       {"en": "Showing {shown} of {total} matching day(s)",
                                     "zh-HK": "顯示 {total} 筆符合記錄中的 {shown} 筆"},
    "history.timeline.load_more":   {"en": "Show more entries",                    "zh-HK": "顯示更多記錄"},
    "history.timeline.empty":       {"en": "No entries found in the past year matching your filters.",
                                     "zh-HK": "過去一年中找不到符合條件的記錄。"},

    # --- Log view -----------------------------------------------------
    "log.title":               {"en": "Daily Log",                                   "zh-HK": "每日記錄"},
    "log.date.today_badge":    {"en": "Today",                                       "zh-HK": "今日"},
    "log.date.jump_today":     {"en": "Back to Today",                               "zh-HK": "返回今日"},
    "log.date.prev_tooltip":   {"en": "Previous day",                                "zh-HK": "前一天"},
    "log.date.next_tooltip":   {"en": "Next day",                                    "zh-HK": "後一天"},
    "log.date.picker_title":   {"en": "Pick a date",                                 "zh-HK": "選擇日期"},
    "log.date.cancel":         {"en": "Cancel",                                      "zh-HK": "取消"},
    "log.date.confirm":        {"en": "OK",                                          "zh-HK": "確定"},
    "log.date.viewing_past":   {"en": "Viewing past entry — edits will update this day.",
                                "zh-HK": "正在檢視過往記錄—儲存將更新當日資料。"},
    "log.mood.heading":        {"en": "How are you today?",                         "zh-HK": "今天感覺如何？"},
    "log.mood.heading_past":   {"en": "Mood on this day",                           "zh-HK": "當日情緒狀態"},
    "log.sleep.heading":       {"en": "Hours slept last night",                     "zh-HK": "昨晚睡眠小時"},
    "log.sleep.heading_past":  {"en": "Hours slept",                                "zh-HK": "當日睡眠小時"},
    "log.sleep.hint":          {"en": "e.g. 7.5 (hours)",                           "zh-HK": "例如 7.5（小時）"},
    "log.sleep.suffix":        {"en": "hours",                                      "zh-HK": "小時"},
    "log.notes.heading":       {"en": "Notes",                                      "zh-HK": "註記"},
    "log.notes.hint":          {"en": "Anything worth remembering about today…",
                                "zh-HK": "今天有什麼值得記下的？"},
    "log.meds.heading":        {"en": "Today’s medications",                   "zh-HK": "今日藥物"},
    "log.meds.heading_past":   {"en": "Medications on this day",                    "zh-HK": "當日藥物"},
    "log.meds.empty":          {"en": "No medications yet — tap Manage to add your daily dose & reminder.",
                                "zh-HK": "尚未設定藥物—按「管理藥物」即可快速加入及開啟服藥提示。"},
    "log.meds.autosave_hint":  {"en": "Tap to mark taken — saves immediately, no mood required.",
                                "zh-HK": "一按即記錄已服，毋須先填情緒或按儲存。"},
    "log.meds.mark_all":       {"en": "Mark all taken",                             "zh-HK": "全部已食"},
    "log.meds.manage":         {"en": "Manage",                                     "zh-HK": "管理藥物"},
    "log.meds.taken_toast":    {"en": "✓ Recorded {name} as taken.",                "zh-HK": "✓ 已記錄服用 {name}。"},
    "log.meds.untaken_toast":  {"en": "Unchecked {name}.",                          "zh-HK": "已取消 {name} 服藥標記。"},

    # --- Side Effects -------------------------------------------------
    "se.section.title":        {"en": "Side effects after medication",              "zh-HK": "服藥後副作用"},
    "se.section.add_btn":      {"en": "+ Side effect",                              "zh-HK": "+ 記錄副作用"},
    "se.section.empty":        {"en": "No side effects logged for this day.",       "zh-HK": "當日未有記錄副作用。"},
    "se.med_btn":              {"en": "Side effect",                                "zh-HK": "副作用"},
    "se.dialog.title":         {"en": "Log side effect",                            "zh-HK": "記錄服藥後副作用"},
    "se.dialog.med_label":     {"en": "Related medication",                         "zh-HK": "相關藥物"},
    "se.dialog.med_general":   {"en": "General / Not sure which medication",        "zh-HK": "一般／不確定哪隻藥物"},
    "se.dialog.symptoms_label":{"en": "Select symptoms (tap one or more)",          "zh-HK": "選擇出現嘅症狀（可多選）"},
    "se.dialog.custom_label":  {"en": "Other symptom (optional)",                   "zh-HK": "其他症狀（選填）"},
    "se.dialog.custom_hint":   {"en": "e.g. blurred vision, dry eyes",              "zh-HK": "例如：視線模糊、眼乾"},
    "se.dialog.severity_label":{"en": "Severity",                                   "zh-HK": "嚴重程度"},
    "se.dialog.notes_label":   {"en": "Details (optional)",                         "zh-HK": "補充細節（選填）"},
    "se.dialog.notes_hint":    {"en": "e.g. started 1 hour after dose",             "zh-HK": "例如：食藥後約 1 小時出現"},
    "se.dialog.error_empty":   {"en": "Please select at least one symptom or type one.",
                                "zh-HK": "請先揀選至少一項症狀或自行填寫。"},
    "se.dialog.urgent_rash":   {"en": "Skin rash notice: if you take Lamotrigine or notice spreading rash/fever, seek urgent medical evaluation promptly.",
                                "zh-HK": "皮膚出疹提示：如正服用 Lamotrigine 或出疹擴散／發燒，請盡快求醫評估。"},
    "se.dialog.severe_warn":   {"en": "Severe side effects should be discussed with your doctor or pharmacist promptly.",
                                "zh-HK": "如副作用屬嚴重程度，建議盡快聯絡醫生或藥劑師評估。"},
    "se.saved_toast":          {"en": "✓ Logged {n} side effect(s).",               "zh-HK": "✓ 已記錄 {n} 項副作用。"},
    "se.delete_tooltip":       {"en": "Remove side effect",                         "zh-HK": "刪除副作用記錄"},

    "se.severity.mild":        {"en": "Mild",                                       "zh-HK": "輕微"},
    "se.severity.moderate":    {"en": "Moderate",                                   "zh-HK": "中等"},
    "se.severity.severe":      {"en": "Severe",                                     "zh-HK": "嚴重"},

    "se.preset.drowsiness":        {"en": "Drowsiness / Fatigue",                     "zh-HK": "嗜睡／疲倦"},
    "se.preset.morning_grogginess":{"en": "Morning grogginess",                       "zh-HK": "朝早昏沉／難醒"},
    "se.preset.tremor":            {"en": "Hand tremor",                              "zh-HK": "手震"},
    "se.preset.nausea":            {"en": "Nausea / GI upset",                        "zh-HK": "噁心／腸胃不適"},
    "se.preset.thirst":             {"en": "Thirst / Dry mouth",                       "zh-HK": "口渴／口乾"},
    "se.preset.frequent_urination": {"en": "Frequent urination",                       "zh-HK": "尿頻"},
    "se.preset.dizziness":          {"en": "Dizziness",                                "zh-HK": "頭暈"},
    "se.preset.sweating":          {"en": "Sweating / Night sweats",                  "zh-HK": "出汗／盜汗"},
    "se.preset.headache":          {"en": "Headache",                                 "zh-HK": "頭痛"},
    "se.preset.weight_appetite": {"en": "Appetite / Weight change",                 "zh-HK": "食慾／體重變化"},
    "se.preset.brain_fog":       {"en": "Brain fog / Poor focus",                   "zh-HK": "腦霧／難集中"},
    "se.preset.restlessness":       {"en": "Restlessness",                             "zh-HK": "坐立不安"},
    "se.preset.insomnia":           {"en": "Trouble sleeping",                         "zh-HK": "失眠／難入睡"},
    "se.preset.sexual_dysfunction": {"en": "Sexual dysfunction",                       "zh-HK": "性功能障礙"},
    "se.preset.rash":               {"en": "Skin rash",                                "zh-HK": "皮膚出疹"},

    "doctor.se.title":         {"en": "Reported medication side effects",           "zh-HK": "已記錄藥物副作用"},
    "doctor.se.subtitle":      {"en": "{total} report(s) across {days} day(s) in this period.",
                                "zh-HK": "此期間共 {days} 天錄得 {total} 次副作用報告。"},
    "doctor.se.empty":         {"en": "No medication side effects reported in this period.",
                                "zh-HK": "此期間未有記錄藥物副作用。"},
    "doctor.se.count_meta":    {"en": "{n}x • Max: {sev}",                          "zh-HK": "{n} 次 • 最高：{sev}"},
    "doctor.flag.urgent_se":   {"en": "Urgent/severe side effect reported ({symptom}) — {n} report(s); review medication tolerability.",
                                "zh-HK": "曾記錄嚴重／需注意副作用（{symptom}）共 {n} 次，建議醫生檢視藥物耐受性。"},
    "doctor.flag.recurring_se":{"en": "Recurring medication side effects: {n} total reports (most frequent: {top}).",
                                "zh-HK": "重複出現藥物副作用共 {n} 次（最常見：{top}）。"},
    "doctor.entries.filter.se":{"en": "Side effects",                               "zh-HK": "有副作用"},
    "history.filter.se":       {"en": "Side effects",                               "zh-HK": "有副作用"},
    "history.detail.se_label": {"en": "Side effects",                               "zh-HK": "服藥後副作用"},

    # --- Medication Reminders -----------------------------------------
    "reminder.banner.title":        {"en": "Time for your medication",              "zh-HK": "夠鐘食藥喇"},
    "reminder.banner.due_count":    {"en": "{n} dose(s) due now",                   "zh-HK": "有 {n} 項藥物待服用"},
    "reminder.banner.take_btn":     {"en": "Taken",                                 "zh-HK": "已食藥"},
    "reminder.banner.take_all_btn": {"en": "All taken",                             "zh-HK": "全部已食"},
    "reminder.banner.snooze_btn":   {"en": "Snooze {m}m",                           "zh-HK": "遲 {m} 分鐘"},
    "reminder.status.due_now":      {"en": "Due now ({time})",                      "zh-HK": "夠鐘食藥（{time}）"},
    "reminder.status.overdue":      {"en": "Overdue by {dur} ({time})",             "zh-HK": "已過 {dur}（{time}）"},
    "reminder.status.upcoming":     {"en": "Next at {time} (in {dur})",             "zh-HK": "下一劑 {time}（還有 {dur}）"},
    "reminder.status.snoozed":      {"en": "Snoozed until {until}",                 "zh-HK": "已延遲至 {until} 提醒"},
    "reminder.status.taken_at":     {"en": "Taken at {time}",                       "zh-HK": "已於 {time} 服用"},
    "reminder.status.taken":        {"en": "Taken",                                 "zh-HK": "已服用"},
    "reminder.status.all_done":     {"en": "All scheduled doses taken today ✓",     "zh-HK": "今日所有藥物已服用 ✓"},
    "reminder.dialog.title":        {"en": "Medication Reminder",                   "zh-HK": "用藥提示"},
    "reminder.dialog.body":         {"en": "It’s time to take your scheduled medication:",
                                     "zh-HK": "現在是預定服藥時間："},
    "reminder.dialog.later":        {"en": "Dismiss",                               "zh-HK": "稍後"},
    "reminder.test.title":          {"en": "InnerCompass — Active Reminder Test",   "zh-HK": "心內羅盤—主動通知測試"},
    "reminder.test.body":           {"en": "Proactive notifications are working! You will be alerted for medications and mood check-ins even when the app is closed.",
                                     "zh-HK": "主動手機通知正常運作！即使關掉 App，到點仍會主動提醒你食藥同記錄心情。"},

    "settings.row.reminders.title":    {"en": "Proactive Med & Mood Reminders",     "zh-HK": "主動食藥與心情提醒"},
    "settings.row.reminders.subtitle": {"en": "Background phone alerts for doses & AM/PM/Night mood check-ins.",
                                        "zh-HK": "關 App 亦會主動推送食藥提示及每日心情日誌提醒。"},
    "settings.reminders.title":        {"en": "Proactive Med & Mood Reminders",     "zh-HK": "主動食藥與心情日誌提醒"},
    "settings.reminders.scheduled_count":{"en": "🔔 {n} daily phone notification(s) active (alerts even when app is closed)",
                                          "zh-HK": "🔔 已排程 {n} 個每日手機主動通知（關掉 App 亦會準時響）"},
    "settings.reminders.perm_btn":     {"en": "Enable & Sync Phone Notifications",  "zh-HK": "允許並同步手機主動通知"},
    "settings.reminders.perm_ok":      {"en": "✓ Notifications enabled! Synced {n} daily alarm(s).",
                                        "zh-HK": "✓ 已授權通知並同步 {n} 個每日主動提醒！"},
    "settings.reminders.perm_denied":  {"en": "Notification permission denied. Please allow notifications for InnerCompass in phone Settings.",
                                        "zh-HK": "未獲手機通知權限，請於系統設定允許 InnerCompass 顯示通知。"},
    "settings.reminders.perm_desktop": {"en": "Phone background alarms run on Android mobile.",
                                        "zh-HK": "手機背景主動推送適用於 Android 版本。"},
    "settings.reminders.test_sent_android":{"en": "✓ Sent real notification to your phone status bar!",
                                            "zh-HK": "✓ 已發送真實通知到手機狀態列，請向下拉查看！"},
    "settings.reminders.mood_heading": {"en": "Daily Mood Check-in Reminders",      "zh-HK": "每日心情日誌主動提示"},
    "settings.reminders.mood_enable":  {"en": "Proactively remind me to log mood",  "zh-HK": "啟用每日主動提醒輸入心情"},
    "settings.reminders.mood_am":      {"en": "Morning mood check-in",              "zh-HK": "上午心情提示"},
    "settings.reminders.mood_pm":      {"en": "Afternoon mood check-in",            "zh-HK": "下午心情提示"},
    "settings.reminders.mood_eve":     {"en": "Evening mood & sleep summary",       "zh-HK": "晚上心情與睡眠總結"},
    "settings.reminders.med_heading":  {"en": "Daily Medication Dose Reminders",    "zh-HK": "每日定時食藥主動提示"},
    "settings.reminders.samsung_tip":  {"en": "Samsung tip: For exact-to-the-minute alerts while locked, set InnerCompass battery to “Unrestricted” in phone Settings.",
                                        "zh-HK": "Samsung 貼士：如想鎖屏時更準時彈出通知，可於手機「應用程式 → InnerCompass → 電池」設為「不受限制」。"},
    "settings.reminders.enable":       {"en": "Enable medication reminders",        "zh-HK": "開啟定時食藥提示"},
    "settings.reminders.sound":        {"en": "Play alert sound",                   "zh-HK": "提示音效"},
    "settings.reminders.lead_label":   {"en": "Remind me before scheduled time",    "zh-HK": "提早多久提醒"},
    "settings.reminders.lead_0":       {"en": "On time",                            "zh-HK": "準時"},
    "settings.reminders.lead_min":     {"en": "{m} min",                            "zh-HK": "早 {m} 分"},
    "settings.reminders.per_med":      {"en": "Active medication schedule",         "zh-HK": "各藥物提醒開關"},
    "settings.reminders.no_meds":      {"en": "Add a medication first to schedule reminders.",
                                        "zh-HK": "請先新增藥物以設定服藥提示。"},
    "settings.reminders.test_btn":     {"en": "Send Test Phone Notification",       "zh-HK": "發送測試通知到手機狀態列"},
    "settings.reminders.ics_btn":      {"en": "Export to Phone Calendar (.ics)",    "zh-HK": "匯出至手機日曆提醒 (.ics)"},
    "settings.reminders.ics_hint":     {"en": "Tip: While InnerCompass is open, reminders pop up automatically. Importing the .ics file into Apple / Google Calendar adds daily phone alarms even when the app is closed.",
                                        "zh-HK": "貼士：開啟心內羅盤時會自動彈出提示；匯入 .ics 檔到 Apple／Google 日曆即可在關閉 App 時都準時收到手機每日響鬧提示。"},
    "settings.reminders.ics_dialog":   {"en": "Save daily medication reminders (.ics)",
                                        "zh-HK": "儲存每日用藥日曆提醒 (.ics)"},
    "settings.reminders.ics_success":  {"en": "Calendar alarms saved to {path}",    "zh-HK": "日曆提醒已儲存至 {path}"},
    "settings.reminders.ics_empty":    {"en": "No active medications with reminders enabled.",
                                        "zh-HK": "未有已開啟提示的進行中藥物。"},

    "settings.dialog.med_form.pick_time":   {"en": "Pick time",                     "zh-HK": "選擇時間"},
    "settings.dialog.med_form.presets":     {"en": "Quick times",                   "zh-HK": "常用時間"},
    "settings.dialog.med_form.preset_morn": {"en": "Morning",                       "zh-HK": "早上"},
    "settings.dialog.med_form.preset_noon": {"en": "Noon",                          "zh-HK": "中午"},
    "settings.dialog.med_form.preset_eve":  {"en": "Evening",                       "zh-HK": "傍晚"},
    "settings.dialog.med_form.preset_bed":  {"en": "Bedtime",                       "zh-HK": "睡前"},
    "settings.dialog.med_form.reminder_on": {"en": "Remind me at this time",        "zh-HK": "到達此時間提醒我食藥"},
    "log.save":                {"en": "Save today’s log",                      "zh-HK": "儲存今日記錄"},
    "log.save_past":           {"en": "Save entry",                                 "zh-HK": "儲存當日記錄"},
    "log.error.no_mood":       {"en": "Please tap a mood button first.",            "zh-HK": "請先選擇一個情緒選項。"},
    "log.error.invalid_sleep": {"en": "Sleep hours must be a number between 0 and 24.",
                                "zh-HK": "睡眠小時須為 0 至 24 之間的數字。"},
    "log.success":             {"en": "✓ Saved. Take care of yourself today.", "zh-HK": "✓ 已儲存。今天記得好好照顧自己。"},
    "log.success_past":        {"en": "✓ Saved entry for {date}.",                  "zh-HK": "✓ 已儲存 {date} 的記錄。"},
    "log.save_next_missed":    {"en": "Save & next missed",                         "zh-HK": "儲存並補下一日"},

    # --- Backfill / Catch-up ------------------------------------------
    "backfill.btn":            {"en": "Backfill",                                   "zh-HK": "補記"},
    "backfill.btn_count":      {"en": "Backfill ({n})",                             "zh-HK": "補記 ({n})"},
    "backfill.title":          {"en": "Backfill missed days",                       "zh-HK": "補記過往日子"},
    "backfill.subtitle":       {"en": "Tap a mood icon to log instantly, or tap Full to add sleep, meds, side effects & notes.",
                                "zh-HK": "一按情緒圖示即可快速補記，或按「詳填」補填睡眠、藥物、副作用及註記。"},
    "backfill.range.7d":       {"en": "Last 7d",                                    "zh-HK": "過去 7 天"},
    "backfill.range.14d":      {"en": "Last 14d",                                   "zh-HK": "過去 14 天"},
    "backfill.range.30d":      {"en": "Last 30d",                                   "zh-HK": "過去 30 天"},
    "backfill.pick_any":       {"en": "Pick any date (up to 1 year)",               "zh-HK": "自選過去一年任何日期"},
    "backfill.auto_meds":      {"en": "Also mark active medications as taken",      "zh-HK": "快速補記時同時標記進行中藥物已服"},
    "backfill.full_btn":       {"en": "Full",                                       "zh-HK": "詳填"},
    "backfill.all_caught_up":  {"en": "All caught up! Every day in this window is logged ✓",
                                "zh-HK": "呢段時間已經全部填齊 ✓"},
    "backfill.saved_quick":    {"en": "✓ Backfilled {date}.",                       "zh-HK": "✓ 已補記 {date}。"},

    # --- Mood scale ---------------------------------------------------
    "mood.very_low":           {"en": "Very Low",                                   "zh-HK": "極低"},
    "mood.low":                {"en": "Low",                                         "zh-HK": "低"},
    "mood.neutral":            {"en": "Neutral",                                     "zh-HK": "中性"},
    "mood.high":               {"en": "High",                                        "zh-HK": "高"},
    "mood.very_high":          {"en": "Very High",                                   "zh-HK": "極高"},

    # --- Wisdom Vault -------------------------------------------------
    "wisdom.title":            {"en": "Wisdom Vault",                               "zh-HK": "智慧庫"},
    "wisdom.search.hint":      {"en": "Search side-effects, strategies, warning signs…",
                                "zh-HK": "搜尋副作用、應對策略、警訊…"},
    "wisdom.empty":            {"en": "No matches. Try a broader term, or tap + to add a note.",
                                "zh-HK": "沒有結果。試試更廣泛的關鍵詞，或按 + 新增註記。"},
    "wisdom.add.tooltip":      {"en": "Add a note",                                  "zh-HK": "新增註記"},
    "wisdom.add.title":        {"en": "Add a note",                                  "zh-HK": "新增註記"},
    "wisdom.add.title_field":  {"en": "Title",                                       "zh-HK": "標題"},
    "wisdom.add.category_field":{"en": "Category",                                   "zh-HK": "分類"},
    "wisdom.add.category_hint":{"en": "e.g. Coping, Medication",                     "zh-HK": "例如：應對策略、藥物"},
    "wisdom.add.content_field":{"en": "Content (Markdown-ish)",                      "zh-HK": "內容（支援 Markdown）"},
    "wisdom.add.error_required":{"en": "Title and content are required.",            "zh-HK": "標題及內容為必填項目。"},
    "wisdom.cancel":           {"en": "Cancel",                                      "zh-HK": "取消"},
    "wisdom.save":             {"en": "Save",                                        "zh-HK": "儲存"},
    "wisdom.delete_tooltip":   {"en": "Delete this entry",                           "zh-HK": "刪除本條註記"},

    # --- Settings -----------------------------------------------------
    "settings.title":          {"en": "Settings",                                    "zh-HK": "設定"},
    "settings.row.medications.title":    {"en": "Medications & Dispensing",          "zh-HK": "配藥紀錄與我的藥物"},
    "settings.row.medications.subtitle": {"en": "Dispensing records, scheduled & PRN meds, progress.",
                                          "zh-HK": "檢視配藥紀錄、定時／需要時藥物及用藥進度。"},
    "settings.row.hago_import.title":    {"en": "Import HA Go Medications",          "zh-HK": "匯入 HA Go 用藥資料"},
    "settings.row.hago_import.subtitle": {"en": "Import HA Go screenshots (built-in OCR), paste text, or pick a file.",
                                          "zh-HK": "直接匯入 HA Go 截圖（內置離線 OCR）、貼上文字或檔案。"},

    # --- HA Go Importer -----------------------------------------------
    "hago.btn":                  {"en": "Import HA Go (Picture OCR)",                "zh-HK": "匯入 HA Go（截圖 OCR）"},
    "hago.title":                {"en": "Import HA Go Dispensing Data",              "zh-HK": "匯入 HA Go 用藥資料"},
    "hago.tip":                  {"en": "Tap “Import Picture(s) — Built-in OCR” to pick 1 or more HA Go screenshots from Gallery. On-device offline OCR will extract every medication into separate entries automatically.",
                                  "zh-HK": "按「匯入截圖（內置 OCR）」可一次選擇 1 張或多張 HA Go 配藥紀錄截圖，App 會離線自動辨識並將多隻藥物分別加入「我的藥物」！"},
    "hago.ocr_btn":              {"en": "Import Picture(s) (OCR)",                   "zh-HK": "匯入 HA Go 截圖（內置 OCR）"},
    "hago.ocr_dialog":           {"en": "Select HA Go screenshot(s)",                "zh-HK": "選擇 HA Go 配藥紀錄截圖（可多選）"},
    "hago.ocr_busy":             {"en": "Running offline OCR on image {cur}/{total}…",
                                  "zh-HK": "正在離線辨識第 {cur}/{total} 張截圖…"},
    "hago.ocr_desktop_note":     {"en": "Built-in image OCR runs on Android/iOS. On desktop, please paste text or import a file.",
                                  "zh-HK": "內置截圖 OCR 適用於手機版；電腦版請直接貼上文字或匯入檔案。"},
    "hago.ocr_error":            {"en": "Image OCR failed: {err}",                   "zh-HK": "圖片辨識失敗：{err}"},
    "hago.clip_btn":             {"en": "Paste from Clipboard & Parse",              "zh-HK": "一鍵從剪貼簿貼上並辨識"},
    "hago.clip_empty":           {"en": "Clipboard is empty.",                       "zh-HK": "剪貼簿內沒有文字。"},
    "hago.paste_label":          {"en": "Recognized / Pasted HA Go text",            "zh-HK": "辨識結果／貼上 HA Go 文字"},
    "hago.paste_hint":           {"en": "Paste copied HA Go text here (or use Picture OCR / Clipboard button above)…",
                                  "zh-HK": "喺度貼上複製嘅 HA Go 文字（或用上方「匯入截圖 OCR」／「一鍵貼上」）…"},
    "hago.parse_btn":            {"en": "Parse & preview text",                      "zh-HK": "辨識下方文字並預覽"},
    "hago.file_btn":             {"en": "Import file (.txt/.json/.csv)",             "zh-HK": "從檔案匯入（.txt/.json/.csv）"},
    "hago.file_dialog":          {"en": "Choose HA Go / InnerCompass file",          "zh-HK": "選擇 HA Go 或備份檔案"},
    "hago.sync_meds_cb":         {"en": "Also sync into My Medications & reminders", "zh-HK": "同時更新「我的藥物」及提醒設定"},
    "hago.confirm_btn":          {"en": "Confirm import",                            "zh-HK": "確認匯入"},
    "hago.preview_header":       {"en": "Detected {recs} record(s), {meds} medication(s):",
                                  "zh-HK": "已辨識 {recs} 份配藥紀錄、共 {meds} 種藥物："},
    "hago.error.empty":          {"en": "No medications detected. Pick HA Go screenshot(s) or paste text containing drug names.",
                                  "zh-HK": "未能辨識藥物資料。請選擇 HA Go 截圖，或貼上包含藥名嘅文字。"},
    "hago.error.file":           {"en": "Could not read file: {err}",                "zh-HK": "無法讀取檔案：{err}"},
    "hago.success":              {"en": "✓ Imported {recs} record(s) & synced {meds} medication(s).",
                                  "zh-HK": "✓ 已匯入 {recs} 份配藥紀錄並更新 {meds} 種藥物。"},
    "hago.success_with_wisdom":  {"en": "✓ Imported {recs} record(s), {meds} med(s) & added {articles} Wisdom guide(s)!",
                                  "zh-HK": "✓ 已匯入 {recs} 份配藥紀錄、{meds} 種藥物，並自動加入 {articles} 篇智庫文章！"},
    "log.mood.intraday_title":   {"en": "Time-of-day mood (optional: Morning / Afternoon / Evening)",
                                  "zh-HK": "分段情緒（選填：上午／下午／晚上）"},
    "log.mood.intraday_hint":    {"en": "Tap to record mood shifts within the same day (tap again to clear).",
                                  "zh-HK": "如同一日內情緒起伏（如上午好、下午差、晚上轉平），可按時段記錄（再按取消）。"},
    "log.mood.slot.morning":     {"en": "AM",                                        "zh-HK": "上午"},
    "log.mood.slot.afternoon":   {"en": "PM",                                        "zh-HK": "下午"},
    "log.mood.slot.evening":     {"en": "Night",                                     "zh-HK": "晚上"},
    "log.mood.intraday_swing":   {"en": "Intra-day shift ±{delta}",                  "zh-HK": "日內波動 ±{delta}"},
    "doctor.flag.intraday_swings":{"en": "Intra-day mood shifts (≥2-point change within a day) on {n} day(s).",
                                   "zh-HK": "有 {n} 天出現明顯日內情緒波動（同一日內上午／下午／晚上相差 ≥ 2 分）。"},
    "wisdom.filter.my_meds":     {"en": "My Meds",                                   "zh-HK": "我用緊嘅藥"},
    "wisdom.filter.all":         {"en": "All",                                       "zh-HK": "全部"},
    "wisdom.filter.medication":  {"en": "Medications",                               "zh-HK": "藥物資料"},
    "wisdom.filter.other":       {"en": "Mood & Care",                               "zh-HK": "情緒與照顧"},
    "wisdom.badge.my_med":       {"en": "My Med",                                    "zh-HK": "我的藥物"},
    "wisdom.sync_btn":           {"en": "Auto-add guides for my medications",        "zh-HK": "自動配對並加入我的藥物文章"},
    "wisdom.sync_busy":          {"en": "Matching articles for your medications…",   "zh-HK": "正在為你的藥物配對智庫文章…"},
    "wisdom.sync_done":          {"en": "✓ Added {n} new medication guide(s) to Wisdom Vault!",
                                  "zh-HK": "✓ 已自動加入 {n} 篇與你用藥相關的智庫文章！"},
    "wisdom.sync_none":          {"en": "All your active medications already have guides in Wisdom Vault.",
                                  "zh-HK": "你現時服用中的所有藥物已在智庫內有對應文章。"},
    "settings.export.hago_json": {"en": "Medications & Dispensing Bundle (JSON)",    "zh-HK": "用藥與配藥紀錄備份（JSON，方便過機）"},
    "medhub.meds.ocr_shortcut":  {"en": "Batch Import (Picture OCR)",                "zh-HK": "截圖批量匯入（OCR）"},

    # --- Medication Hub (HA Go style: 配藥紀錄 / 我的藥物 / 用藥進度) ---
    "med.badge.scheduled":          {"en": "Scheduled",                              "zh-HK": "定時服用"},
    "med.badge.prn":                {"en": "PRN / As needed",                        "zh-HK": "需要時服用"},
    "med.prn.tap_if_needed":        {"en": "As needed — tap if taken",               "zh-HK": "需要時服用—有食先按"},
    "medhub.title":                 {"en": "Medications & Dispensing",               "zh-HK": "用藥管理"},
    "medhub.tab.dispensing":        {"en": "Dispensing",                             "zh-HK": "配藥紀錄"},
    "medhub.tab.meds":              {"en": "My Meds",                                "zh-HK": "我的藥物"},
    "medhub.tab.progress":          {"en": "Progress",                               "zh-HK": "用藥進度"},
    "medhub.group.scheduled":       {"en": "Scheduled daily medications",            "zh-HK": "定時服用藥物"},
    "medhub.group.prn":             {"en": "As-needed (PRN) medications",            "zh-HK": "需要時服用藥物（PRN）"},
    "medhub.disp.subtitle":         {"en": "Clinic dispensing snapshots",            "zh-HK": "專科門診配藥紀錄"},
    "medhub.disp.add_btn":          {"en": "Record visit",                           "zh-HK": "新增紀錄"},
    "medhub.disp.empty":            {"en": "No dispensing records yet. Tap Record visit to save a clinic prescription snapshot.",
                                     "zh-HK": "暫無配藥紀錄。按「新增紀錄」即可儲存每次覆診嘅配藥單。"},
    "medhub.disp.prev":             {"en": "Previous record",                        "zh-HK": "上一個紀錄"},
    "medhub.disp.next":             {"en": "Next record",                            "zh-HK": "下一個紀錄"},
    "medhub.disp.latest_badge":     {"en": "Latest",                                 "zh-HK": "最新紀錄"},
    "medhub.disp.footer_warning":   {"en": "If in doubt, please consult your doctor, pharmacist, or healthcare professional.",
                                     "zh-HK": "如有疑問，請向你的醫生、藥劑師或有關醫護人員查詢。"},
    "medhub.disp.add_title":        {"en": "Add dispensing record",                  "zh-HK": "新增配藥紀錄"},
    "medhub.disp.snapshot_hint":    {"en": "Saves a snapshot of your current active medications for this clinic visit.",
                                     "zh-HK": "將會把你現時進行中的藥物儲存為是次門診的配藥紀錄快照。"},
    "medhub.disp.field_date":       {"en": "Dispense date (YYYY-MM-DD)",             "zh-HK": "配藥日期（YYYY-MM-DD）"},
    "medhub.disp.field_clinic":     {"en": "Clinic / Department",                    "zh-HK": "診所／專科部門"},
    "medhub.disp.clinic_hint":      {"en": "e.g. Li Ka Shing Specialist Clinic / Psychiatry",
                                     "zh-HK": "例如：李嘉誠專科診所 / 精神科-成人科"},
    "medhub.disp.err_clinic":       {"en": "Please enter the clinic name.",          "zh-HK": "請填寫診所／專科名稱。"},
    "medhub.disp.err_date":         {"en": "Date must be YYYY-MM-DD.",               "zh-HK": "日期格式須為 YYYY-MM-DD。"},
    "medhub.progress.today_heading":{"en": "Today’s doses (tap to mark taken)",      "zh-HK": "今日用藥進度（一按記錄）"},
    "medhub.progress.30d_heading":  {"en": "Last 30 days overview",                  "zh-HK": "過去 30 天統計"},
    "settings.dialog.med_form.instructions":      {"en": "Label instructions (optional)",
                                                   "zh-HK": "服藥指示（選填）"},
    "settings.dialog.med_form.instructions_hint": {"en": "e.g. Take 2 tablets at night",
                                                   "zh-HK": "例如：口服晚上一次，每次兩粒"},
    "settings.dialog.med_form.prn_hint":          {"en": "PRN meds won’t trigger overdue alarms or reduce your adherence %. Tap only when you take a dose.",
                                                   "zh-HK": "「需要時服用」不會晚晚響鬧催食，亦不會因無食而扣服藥率；只需在實際服用當日點按記錄。"},
    "settings.row.pin.title":            {"en": "App Lock & Privacy (Fingerprint / PIN)",
                                          "zh-HK": "應用程式鎖與私隱（指紋／PIN／防偷窺）"},
    "settings.row.pin.subtitle":         {"en": "Fingerprint unlock, PBKDF2 PIN, auto-lock & Privacy Screen.",
                                          "zh-HK": "指紋解鎖、強化 PIN 鎖定、背景自動上鎖與隱藏多工預覽。"},
    "settings.row.export.title":         {"en": "Backup, Restore & Doctor Report",   "zh-HK": "備份、還原與醫生報告"},
    "settings.row.export.subtitle":      {"en": "Full JSON backup/restore, Doctor HTML report, or CSV.",
                                          "zh-HK": "一鍵完整備份／還原（JSON）、醫生報告（HTML）或 CSV。"},
    "settings.row.cleanup.title":        {"en": "Clean Up Old Data (> 1 Year)",      "zh-HK": "清理超過 1 年的舊資料"},
    "settings.row.cleanup.subtitle":     {"en": "Free space by removing logs older than 365 days.",
                                          "zh-HK": "一鍵檢視並安全清理早於 365 天的舊情緒／服藥紀錄。"},
    "settings.row.resources.title":      {"en": "HK Emergency Resources",            "zh-HK": "香港緊急資源"},
    "settings.row.resources.subtitle":   {"en": "Hotlines and psychiatric hospitals.",
                                          "zh-HK": "熱線與精神科醫院。"},
    "settings.row.language.title":       {"en": "Language",                          "zh-HK": "語言"},
    "settings.row.language.subtitle":    {"en": "English / 繁體中文",                "zh-HK": "English / 繁體中文"},
    "settings.footer":         {"en": "InnerCompass is local-first. Nothing leaves this device unless you explicitly export.",
                                "zh-HK": "心內羅盤採本地儲存，除非你主動匯出，資料不會離開本裝置。"},

    # --- Settings: Medications dialog --------------------------------
    "settings.dialog.medications.title":     {"en": "Medications",                   "zh-HK": "藥物"},
    "settings.dialog.medications.subtitle":  {"en": "Manage your medications",       "zh-HK": "管理你的藥物"},
    "settings.dialog.medications.add":       {"en": "+ Add",                         "zh-HK": "+ 新增"},
    "settings.dialog.medications.empty":     {"en": "No medications yet. Tap + to add one.",
                                              "zh-HK": "尚未加入藥物。按 + 新增。"},
    "settings.dialog.medications.close":     {"en": "Close",                         "zh-HK": "關閉"},
    "settings.med.active":                   {"en": "Active",                        "zh-HK": "進行中"},
    "settings.med.inactive":                 {"en": "Inactive",                      "zh-HK": "已停用"},
    "settings.med.edit_tooltip":             {"en": "Edit",                          "zh-HK": "編輯"},
    "settings.med.deactivate_tooltip":       {"en": "Deactivate",                    "zh-HK": "停用"},
    "settings.med.reactivate_tooltip":       {"en": "Reactivate",                    "zh-HK": "重新啟用"},
    "settings.med.delete_tooltip":           {"en": "Delete",                        "zh-HK": "刪除"},
    "settings.dialog.med_form.title_add":    {"en": "Add medication",                "zh-HK": "新增藥物"},
    "settings.dialog.med_form.title_edit":   {"en": "Edit medication",               "zh-HK": "編輯藥物"},
    "settings.dialog.med_form.name":         {"en": "Name",                          "zh-HK": "名稱"},
    "settings.dialog.med_form.name_hint":    {"en": "e.g. Lamotrigine",              "zh-HK": "例如：Lamotrigine"},
    "settings.dialog.med_form.dosage":       {"en": "Dosage",                        "zh-HK": "劑量"},
    "settings.dialog.med_form.dosage_hint":  {"en": "e.g. 200 mg",                   "zh-HK": "例如：200 毫克"},
    "settings.dialog.med_form.time":         {"en": "Time (HH:MM)",                  "zh-HK": "時間（HH:MM）"},
    "settings.dialog.med_form.time_hint":    {"en": "e.g. 08:00",                    "zh-HK": "例如：08:00"},
    "settings.dialog.med_form.error_required":{"en": "All three fields are required.",
                                               "zh-HK": "三個欄位皆為必填。"},
    "settings.dialog.med_form.error_time":   {"en": "Time must be valid 24-hour HH:MM (00:00–23:59).",
                                              "zh-HK": "時間須為有效 24 小時制 HH:MM（00:00–23:59）。"},

    # --- Settings: PIN dialog ----------------------------------------
    "settings.dialog.pin.title.set":      {"en": "Set a PIN",                        "zh-HK": "設定 PIN 碼"},
    "settings.dialog.pin.title.change":   {"en": "Change PIN",                       "zh-HK": "更改 PIN 碼"},
    "settings.dialog.pin.current":        {"en": "Current PIN",                      "zh-HK": "現有 PIN 碼"},
    "settings.dialog.pin.new":            {"en": "New PIN",                          "zh-HK": "新 PIN 碼"},
    "settings.dialog.pin.confirm":        {"en": "Confirm new PIN",                  "zh-HK": "確認新 PIN 碼"},
    "settings.dialog.pin.error.length":   {"en": "PIN must be 4–6 digits.",     "zh-HK": "PIN 碼須為 4–6 位數字。"},
    "settings.dialog.pin.error.match":    {"en": "PINs do not match.",               "zh-HK": "兩次輸入的 PIN 碼不一致。"},
    "settings.dialog.pin.error.current":  {"en": "Current PIN is incorrect.",        "zh-HK": "現有 PIN 碼錯誤。"},
    "settings.dialog.pin.remove":         {"en": "Remove PIN",                       "zh-HK": "移除 PIN 碼"},
    "settings.dialog.pin.cancel":         {"en": "Cancel",                           "zh-HK": "取消"},
    "settings.dialog.pin.save":           {"en": "Save",                             "zh-HK": "儲存"},

    # --- Biometric, Lockout, Privacy Screen & Auto-Backup ------------
    "app.unlock.subtitle_bio":            {"en": "Unlock with your fingerprint or backup PIN.",
                                           "zh-HK": "請使用指紋或備援 PIN 碼解鎖。"},
    "app.unlock.bio_btn":                 {"en": "Unlock with Fingerprint",          "zh-HK": "使用指紋解鎖"},
    "app.unlock.bio_title":               {"en": "Unlock InnerCompass",              "zh-HK": "解鎖心內羅盤"},
    "app.unlock.bio_subtitle":            {"en": "Verify your fingerprint to view your private health log.",
                                           "zh-HK": "請驗證指紋以開啟你的私密健康紀錄。"},
    "app.unlock.bio_cancel":              {"en": "Use PIN",                          "zh-HK": "改用 PIN 碼"},
    "app.unlock.bio_unavailable":         {"en": "Strong fingerprint not available; please use PIN.",
                                           "zh-HK": "未能使用強生物辨識指紋，請輸入 PIN 碼。"},
    "app.unlock.bio_lockout":             {"en": "Too many fingerprint attempts. Please use your PIN.",
                                           "zh-HK": "指紋嘗試次數過多，請改用 PIN 碼解鎖。"},
    "app.unlock.bio_failed":              {"en": "Fingerprint verification cancelled or failed.",
                                           "zh-HK": "指紋驗證未完成或已取消。"},
    "app.unlock.error_attempts":          {"en": "Incorrect PIN ({rem} attempt(s) left before 30s cooldown).",
                                           "zh-HK": "PIN 碼錯誤（再錯 {rem} 次將暫時鎖定 30 秒）。"},
    "app.unlock.locked_out":              {"en": "Too many incorrect PINs. Please wait {secs}s and try again.",
                                           "zh-HK": "PIN 碼錯誤次數過多，請等候 {secs} 秒後重試。"},
    "settings.security.pin_hint":         {"en": "PIN is protected with PBKDF2-SHA256 & 5-attempt lockout cooldown.",
                                           "zh-HK": "PIN 碼採用 PBKDF2-SHA256 強化保護，連續錯 5 次自動冷卻鎖定 30 秒。"},
    "settings.security.extra_heading":    {"en": "Biometric & Privacy Controls",     "zh-HK": "指紋解鎖與防偷窺設定"},
    "settings.security.bio_label":        {"en": "Fingerprint unlock (Strong Biometrics)",
                                           "zh-HK": "啟用指紋解鎖（僅限強生物辨識／超聲波指紋）"},
    "settings.security.bio_need_pin":     {"en": "Please set a 4–6 digit backup PIN first, then enable Fingerprint.",
                                           "zh-HK": "請先設定 4–6 位備援 PIN 碼並儲存，再開啟指紋解鎖。"},
    "settings.security.bio_mobile_only":  {"en": "Fingerprint unlock is available on Android mobile.",
                                           "zh-HK": "指紋解鎖僅適用於 Android 手機版。"},
    "settings.security.bio_not_enrolled": {"en": "No strong fingerprint enrolled in phone settings.",
                                           "zh-HK": "手機尚未登錄指紋，請先到系統設定新增指紋。"},
    "settings.security.bio_verify_title": {"en": "Confirm Fingerprint Unlock",       "zh-HK": "確認啟用指紋解鎖"},
    "settings.security.bio_verify_sub":   {"en": "Scan your fingerprint to activate biometric lock.",
                                           "zh-HK": "請驗證一次指紋以啟用指紋解鎖。"},
    "settings.security.bio_on":           {"en": "✓ Fingerprint unlock enabled.",    "zh-HK": "✓ 已啟用指紋解鎖。"},
    "settings.security.bio_off":          {"en": "Fingerprint unlock disabled.",     "zh-HK": "已停用指紋解鎖。"},
    "settings.security.autolock_label":   {"en": "Auto-lock when leaving app (>15s)",
                                           "zh-HK": "切換到背景超過 15 秒自動重新上鎖"},
    "settings.security.privacy_label":    {"en": "Privacy Screen (hide Recent Apps & block screenshots)",
                                           "zh-HK": "隱私防偷窺畫面（隱藏多工縮圖及禁止截圖）"},
    "settings.security.privacy_hint":     {"en": "Tip: Turn off Privacy Screen temporarily if you want to take a screenshot.",
                                           "zh-HK": "提示：如需擷取畫面，可隨時暫時關閉「隱私防偷窺畫面」。"},
    "settings.security.privacy_on":       {"en": "✓ Privacy Screen enabled (FLAG_SECURE).",
                                           "zh-HK": "✓ 已開啟隱私防偷窺畫面。"},
    "settings.security.privacy_off":      {"en": "Privacy Screen disabled.",         "zh-HK": "已關閉隱私防偷窺畫面。"},
    "settings.security.pin_saved":        {"en": "✓ App Lock PIN saved.",            "zh-HK": "✓ 已儲存應用程式鎖 PIN 碼。"},
    "settings.security.pin_removed":      {"en": "App Lock PIN & Fingerprint removed.",
                                           "zh-HK": "已移除 PIN 碼與指紋鎖。"},
    "settings.autobackup.heading":        {"en": "Automatic Backup (Local + Downloads)",
                                           "zh-HK": "自動備份（本機 14 天快照＋下載資料夾）"},
    "settings.autobackup.enable":         {"en": "Enable automatic backup",          "zh-HK": "啟用自動備份"},
    "settings.autobackup.freq_label":     {"en": "Backup frequency",                 "zh-HK": "自動備份頻率"},
    "settings.autobackup.freq.daily":     {"en": "Daily",                            "zh-HK": "每日"},
    "settings.autobackup.freq.weekly":    {"en": "Weekly",                           "zh-HK": "每週"},
    "settings.autobackup.freq.on_save":   {"en": "On save",                          "zh-HK": "每次儲存"},
    "settings.autobackup.mirror_dl":      {"en": "Also save copy to Download/InnerCompass (survives uninstall)",
                                           "zh-HK": "同步存一份到「下載/InnerCompass」（重裝亦保留）"},
    "settings.autobackup.last":           {"en": "Last auto-backup: {ts}",           "zh-HK": "上次自動備份：{ts}"},
    "settings.autobackup.dl_path":        {"en": "Phone copy: {path}",               "zh-HK": "手機備份位置：{path}"},
    "settings.autobackup.never":          {"en": "No auto-backup yet (will run automatically).",
                                           "zh-HK": "尚未執行自動備份（即將自動建立）。"},
    "settings.autobackup.run_now":        {"en": "Run Auto-Backup Now",              "zh-HK": "立即執行一次自動備份"},
    "settings.autobackup.now_done":       {"en": "✓ Auto-backup saved ({loc})",      "zh-HK": "✓ 自動備份已完成（{loc}）"},
    "settings.autobackup.snaps_heading":  {"en": "Recent local snapshots (1-tap restore):",
                                           "zh-HK": "最近本機自動備份快照（一鍵還原）："},
    "settings.autobackup.no_snaps":       {"en": "No local snapshots yet.",          "zh-HK": "暫無自動備份快照。"},
    "settings.autobackup.restore_snap":   {"en": "Restore",                          "zh-HK": "還原"},
    "settings.autobackup.share_drive":    {"en": "Share / Upload to Google Drive",   "zh-HK": "一鍵分享／上傳到 Google Drive"},
    "settings.autobackup.share_chooser":  {"en": "Save backup to Google Drive",      "zh-HK": "選擇 Google Drive 上傳備份"},
    "settings.autobackup.share_opened":   {"en": "Opened Share Sheet — select Google Drive to save.",
                                           "zh-HK": "已開啟分享選單，請點選 Google Drive 儲存備份。"},
    "settings.autobackup.share_opened_enc":{"en": "🔒 AES-256 encrypted backup ready — select Google Drive.",
                                            "zh-HK": "🔒 已以 AES-256 加密備份檔，請點選 Google Drive 上傳。"},
    "settings.autobackup.drivesync_tip":  {"en": "Tip: For hands-free Google Drive sync, point Autosync / DriveSync to Download/InnerCompass (enable AES-256 encryption above first!).",
                                           "zh-HK": "自動同步貼士：建議先開啟上方 AES-256 加密，再喺手機用 Autosync / DriveSync 指向 Download/InnerCompass，即可全自動加密同步至 Google Drive！"},
    "settings.backup.enc_status_on":      {"en": "🔒 AES-256 Backup Encryption: ON (safe for Google Drive)",
                                           "zh-HK": "🔒 AES-256 備份加密：已開啟（安全放上 Google Drive）"},
    "settings.backup.enc_status_off":     {"en": "🔓 Backup Encryption: OFF (plain JSON)",
                                           "zh-HK": "🔓 備份加密：未開啟（明文 JSON，放雲端建議先加密）"},
    "settings.backup.enc_btn":            {"en": "Set / Change AES-256 Backup Password",
                                           "zh-HK": "設定／更改 AES-256 備份加密密碼"},
    "settings.backup.enc_dialog_title":   {"en": "AES-256 Backup Password",          "zh-HK": "設定 AES-256 備份加密密碼"},
    "settings.backup.enc_dialog_hint":    {"en": "All automatic & manual JSON backups will be AES-256 encrypted before saving to Downloads or Google Drive. Remember this password — it is required when restoring on a new phone!",
                                           "zh-HK": "設定後，所有自動備份、下載資料夾副本及分享到 Google Drive 的備份都會先於本機以 AES-256 加密。請務必牢記此密碼（換機還原時必須輸入）！"},
    "settings.backup.enc_new_pwd":        {"en": "Backup password (min 4 chars)",    "zh-HK": "備份加密密碼（最少 4 個字元）"},
    "settings.backup.enc_confirm_pwd":    {"en": "Confirm backup password",          "zh-HK": "確認備份加密密碼"},
    "settings.backup.enc_pwd_short":      {"en": "Password must be at least 4 characters.",
                                           "zh-HK": "密碼須為最少 4 個字元。"},
    "settings.backup.enc_pwd_mismatch":   {"en": "Passwords do not match.",          "zh-HK": "兩次輸入的密碼不一致。"},
    "settings.backup.enc_saved":          {"en": "🔒 AES-256 backup encryption enabled!",
                                           "zh-HK": "🔒 已啟用 AES-256 自動備份加密！"},
    "settings.backup.enc_removed":        {"en": "Backup encryption disabled.",      "zh-HK": "已關閉備份加密。"},
    "settings.backup.enc_disable":        {"en": "Disable encryption",               "zh-HK": "關閉加密"},
    "settings.backup.enc_prompt_title":   {"en": "Decrypt Encrypted Backup",         "zh-HK": "解鎖加密備份檔"},
    "settings.backup.enc_prompt_sub":     {"en": "This backup is AES-256 encrypted. Enter your backup password to restore.",
                                           "zh-HK": "此備份檔已以 AES-256 加密，請輸入備份加密密碼進行還原。"},
    "settings.backup.enc_enter_pwd":      {"en": "Backup encryption password",       "zh-HK": "備份加密密碼"},
    "settings.backup.enc_wrong_pwd":      {"en": "Incorrect password or corrupted backup file.",
                                           "zh-HK": "密碼錯誤或備份檔已損毀。"},
    # --- Settings: Clean up data older than 1 year -------------------
    "settings.cleanup.title":             {"en": "Clean Up Data Older Than 1 Year",  "zh-HK": "清理超過 1 年的舊資料"},
    "settings.cleanup.desc":              {"en": "Remove historical logs older than 365 days and compact the local database.",
                                           "zh-HK": "清除超過 365 天的舊日常紀錄並壓縮本機資料庫以釋放空間。"},
    "settings.cleanup.none_found":        {"en": "✓ No data older than {cutoff}. Everything is within the past year.",
                                           "zh-HK": "✓ 目前沒有早於 {cutoff} 的舊資料（所有紀錄均在近 1 年內）。"},
    "settings.cleanup.found_header":      {"en": "Records older than {cutoff}:",     "zh-HK": "找到早於 {cutoff} 的舊紀錄："},
    "settings.cleanup.count_moods":       {"en": "• Mood & sleep logs: {n}",         "zh-HK": "• 情緒與睡眠日誌：{n} 筆"},
    "settings.cleanup.count_med_logs":    {"en": "• Daily dose check-offs: {n}",     "zh-HK": "• 每日服藥打卡紀錄：{n} 筆"},
    "settings.cleanup.count_se":          {"en": "• Side-effect logs: {n}",          "zh-HK": "• 藥物副作用紀錄：{n} 筆"},
    "settings.cleanup.count_disp":        {"en": "• Clinic dispensing records (optional): {n}",
                                           "zh-HK": "• 門診配藥單紀錄（選刪）：{n} 份"},
    "settings.cleanup.include_disp":      {"en": "Also delete old clinic dispensing records ({n})",
                                           "zh-HK": "一併刪除超過 1 年的門診配藥紀錄（{n} 份）"},
    "settings.cleanup.backup_first":      {"en": "Create an automatic backup first (recommended)",
                                           "zh-HK": "清理前先自動建立一份完整備份（強烈建議）"},
    "settings.cleanup.safe_note":         {"en": "Safe: Your active medications, Wisdom Vault, reminders & settings will NEVER be deleted.",
                                           "zh-HK": "安心提示：你現時「我的藥物」、智庫文章、提醒與設定絕不會被刪除。"},
    "settings.cleanup.confirm_btn":       {"en": "Clean Up Old Data",                "zh-HK": "確認清理舊資料"},
    "settings.cleanup.backing_up":        {"en": "Creating safety backup before cleanup…",
                                           "zh-HK": "正在建立清理前安全備份…"},
    "settings.cleanup.deleting":          {"en": "Cleaning up old records & compacting database…",
                                           "zh-HK": "正在清理舊紀錄並壓縮資料庫…"},
    "settings.cleanup.done":              {"en": "✓ Cleaned up {total} record(s) older than {cutoff}.",
                                           "zh-HK": "✓ 已清理 {total} 筆早於 {cutoff} 的舊紀錄並壓縮資料庫。"},

    # --- Settings: Export & Full Backup/Restore ----------------------
    "settings.export.dialog_title":   {"en": "Export InnerCompass data",            "zh-HK": "匯出心內羅盤資料"},
    "settings.export.choice_title":   {"en": "Backup, Restore & Export",            "zh-HK": "備份、還原與匯出"},
    "settings.export.choice_subtitle":{"en": "Back up or restore all data (moods, meds, wisdom) in one file, or export a report.",
                                       "zh-HK": "一鍵完整備份／還原所有紀錄（情緒、睡眠、藥物、智庫），或匯出醫生報告。"},
    "settings.backup.full_export":    {"en": "Full Backup — All Data (JSON)",       "zh-HK": "完整備份—全部資料（JSON，一鍵過機）"},
    "settings.backup.full_restore":   {"en": "Restore from Backup File (JSON)",     "zh-HK": "從備份檔一鍵還原（JSON）"},
    "settings.backup.restore_dialog": {"en": "Select InnerCompass backup (.json)",  "zh-HK": "選擇心內羅盤備份檔（.json）"},
    "settings.backup.restore_success":{"en": "✓ Restored {moods} mood day(s), {meds} med(s) & {wisdom} Wisdom article(s)!",
                                       "zh-HK": "✓ 已還原 {moods} 天情緒記錄、{meds} 種藥物及 {wisdom} 篇智庫文章！"},
    "settings.backup.restore_failed": {"en": "Restore failed: {err}",               "zh-HK": "還原失敗：{err}"},
    "settings.export.report_90d":     {"en": "Doctor Report — Last 90 Days (HTML)", "zh-HK": "醫生臨床報告—過去 90 天（HTML）"},
    "settings.export.report_1y":      {"en": "Doctor Report — Last 1 Year (HTML)",  "zh-HK": "醫生臨床報告—過去 1 年（HTML）"},
    "settings.export.full_csv":       {"en": "Full Raw Data Backup (CSV)",          "zh-HK": "完整原始資料備份（CSV）"},
    "settings.export.success":        {"en": "Exported to {path}",                  "zh-HK": "已匯出至 {path}"},
    "settings.export.failed":         {"en": "Export failed: {err}",                "zh-HK": "匯出失敗：{err}"},

    # --- Settings: HK Resources dialog -------------------------------
    "settings.resources.title":          {"en": "Hong Kong Emergency Resources",     "zh-HK": "香港緊急資源"},
    "settings.resources.warning":        {"en": "If you are in immediate danger, call 999 (Hong Kong emergency services).",
                                          "zh-HK": "若處於即時危險狀況，請立即致電 999（香港緊急服務）。"},
    "settings.resources.section.hotlines":  {"en": "24-hour hotlines",               "zh-HK": "24 小時熱線"},
    "settings.resources.section.hospitals": {"en": "Psychiatric hospitals",          "zh-HK": "精神科醫院"},
    "settings.resources.section.online":    {"en": "Information & community",        "zh-HK": "資訊與社群"},
    "settings.resources.call_tooltip":   {"en": "Call {phone}",                      "zh-HK": "致電 {phone}"},
    "settings.resources.web_tooltip":    {"en": "Open website",                      "zh-HK": "開啟網站"},
    "settings.resources.close":          {"en": "Close",                             "zh-HK": "關閉"},
    "settings.resources.error":          {"en": "Could not open link: {err}",        "zh-HK": "無法開啟連結：{err}"},

    # --- Settings: Language dialog -----------------------------------
    "settings.dialog.language.title":    {"en": "Language",                          "zh-HK": "語言"},
    "settings.dialog.language.subtitle": {"en": "Choose the display language.",      "zh-HK": "選擇顯示語言。"},
}


# --- Public API ---------------------------------------------------------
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
    entry = STRINGS.get(key)
    if entry is None:
        return key
    text = entry.get(_active) or entry.get(LANG_EN) or key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, IndexError):
            return text
    return text
