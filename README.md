# InnerCompass (心內羅盤)

Local-first bilingual (English / 繁體中文香港) Bipolar Disorder mood, sleep, medication, side-effect, and clinician-review tracking app built with Flet + SQLAlchemy + SQLite.

## Key Features
- **Daily Log & Quick Backfill**: 1-tap instant medication check-off (Scheduled & PRN / 需要時服用), mood (`1–5`), sleep hours, notes, medication side-effect logging (15 presets including rash safety notice), and rapid missed-day catch-up up to 1 year.
- **Medication Reminders & HA Go Import**: Live in-app reminder banner, desktop OS alerts, `.ics` daily calendar alarm export, HA-Go-style 3-tab Medication Hub (`配藥紀錄` / `我的藥物` / `用藥進度`), and offline HA Go text / `.txt` / `.json` / `.csv` importer.
- **1-Year History**: Interactive 12-month calendar + searchable/filterable timeline across 365 days.
- **Dashboard & Doctor Review**: Multi-range trends (`7D` / `30D` / `90D` / `1Y`), 1-year mood heatmap, clinical KPIs, polarity & streak analysis, automated pattern flags, side-effect rollups, and printable HTML Doctor Clinical Report + UTF-8-SIG CSV export.

## Build Android APK for Samsung Galaxy S25+ (`arm64-v8a`) via GitHub Actions
1. Create a **Private** repository on GitHub and push this folder (personal database files in `app_data/` are automatically excluded by `.gitignore`).
2. Open the repository on GitHub → **Actions** → **Build Android APK (Samsung S25+)** → click **Run workflow** (default `arm64-v8a`).
3. When the workflow finishes (~4–6 minutes), download the **`innercompass-arm64-v8a-apk`** artifact, unzip `innercompass.apk`, and install it on your Samsung Galaxy S25+.
4. Inside InnerCompass on your phone, go to **設定 → 匯入 HA Go 用藥資料** to either paste text copied from HA Go screenshots or import `hago_meds_import.json`.
