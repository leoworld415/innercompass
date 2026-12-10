# InnerCompass（心內羅盤）

一款專為香港使用情境設計、著重私隱與本地儲存的雙語（繁體中文香港 / English）個人心理健康、情緒與用藥紀錄工具。以 Python（Flet 0.84 + SQLAlchemy + SQLite）結合 Android 原生模組開發，協助使用者日常追蹤日內情緒變化、準時服藥、管理醫管局（HA Go）配藥紀錄，並整理精神科覆診所需的結構化臨床摘要。

---

## ⚠️ 重要聲明（Disclaimers）

### 醫療免責聲明（Medical Disclaimer）
本應用程式及內置的藥物資訊、副作用紀錄與數據圖表**僅供個人日常紀錄及自我管理參考之用，並不構成任何專業醫療建議、診斷或治療方案**。任何用藥劑量調整、停藥或治療決定，請務必先諮詢註冊醫生或藥劑師的專業意見。如遇緊急情緒或健康危機，請立即尋求本地緊急支援（例如撒瑪利亞防止自殺會 `2389 2222`、醫管局精神健康專線 `2466 7350`）或前往急症室求助。

### 非官方聲明（Unofficial Tool Disclaimer）
本專案為獨立開發的開源軟件，**與香港醫院管理局（Hospital Authority, HA）或「HA Go」流動應用程式並無任何關聯、合作或授權關係**。程式內與醫管局紀錄格式相關的匯入功能，純粹為方便使用者整理個人已取得的紀錄檔案而設。

---

## ✨ 核心功能

- **日內三時段情緒與睡眠追蹤**：支援記錄**上午／下午／晚上**三時段情緒與全日綜合評分（1–5 分）、睡眠時數、生活備註與 15 項常見藥物副作用，並提供 1 年互動月曆、時間軸與快速補錄功能。
- **主動背景食藥與心情提醒（100% 離線）**：
  - 根據「我的藥物」中啟用的固定藥物時間（自動排除 PRN 按需要藥物）與提前提醒分鐘數，透過 Android 原生 `AlarmManager` 每日自動推播。
  - 內置每日 3 時段（上午 / 下午 / 晚上）主動心情記錄提醒，即使 App 完全關閉、手機鎖屏或重新開機後（`BootReceiver`）仍會準時觸發。
- **HA Go 配藥紀錄多圖離線 OCR 匯入**：內置離線 Google ML Kit 中英文文字辨識，可一次選取多張 HA Go 截圖自動拆分多種藥物、劑量、定時／需要時（PRN）標籤與時間，亦支援剪貼簿一鍵貼上及 `.txt` / `.json` / `.csv` 匯入。
- **自動配對藥物智庫與香港本地資源**：匯入或新增藥物後自動配對內置 41 種常見香港醫管局精神科及內科藥物指南（離線優先，並設 Wikipedia 通用藥名私隱安全補充），附香港心理支援熱線與機構資訊。
- **儀表板與醫生檢視報告（Doctor Review）**：提供 7 天／30 天／90 天／1 年趨勢圖、1 年情緒熱力圖、服藥依從率、波動指標與可列印 HTML 臨床覆診報告及 CSV 匯出。
- **私隱優先、硬體指紋鎖與雲端加密備份**：
  - **Local-first**：所有資料預設只存於手機本機 SQLite 資料庫，不依賴第三方伺服器。
  - **應用鎖與防截圖**：支援 **PBKDF2-HMAC-SHA256（200,000 次迭代 + 5 次錯誤鎖定）PIN 碼**、**Android Class 3 強生物辨識指紋解鎖**、背景自動上鎖與 **Android 防截圖隱私保護（`FLAG_SECURE`）**。
  - **AES-256 加密備份與 Google Drive 分享**：內置 14 天本地滾動自動備份、純 Python NIST FIPS-197 認證 **AES-256-CTR + HMAC-SHA256** 加密備份，以及一鍵透過系統分享表上傳至 Google Drive。
  - **超過一年舊資料一鍵清理**：清理前可先執行安全備份並預覽受影響筆數，清理時自動保留「我的藥物」清單並執行 SQLite `VACUUM` 釋放空間。

---

## 🛠️ 技術架構

- **前端與應用框架**：Python 3.10+ + [Flet 0.84](https://flet.dev/)
- **模組化目錄結構**：
  - `src/views/`：主頁面視圖（內觀、歷程、記錄、藥物中心、智庫、設定）。
  - `src/components/` & `src/components/dialogs/`：共用圖表卡片與獨立功能彈窗元件。
  - `src/data/`：外部化、按需載入的雙語翻譯 JSON（`i18n/en.json`、`i18n/zh_HK.json`）與離線藥物知識庫（`med_catalog.json`）。
  - `src/utils/`：分析引擎、HA Go 匯入器、AES-256 加密、PBKDF2 驗證、備份／還原、維護清理與原生橋接。
  - `tests/`：涵蓋加密向量、HA Go 解析、提醒排程、備份還原、一年清理、雙語對稱與 UI 煙霧測試的自動化測試套件。
- **本地資料庫**：SQLAlchemy 2.0 + SQLite（含 FTS5 全文檢索）
- **Android 原生擴充套件 (`packages/flet_mlkit_ocr`)**：
  - 透過 Dart / Kotlin 橋接 Google ML Kit 提供離線中英文 OCR。
  - 內部拆分為 `FletMlkitOcrPlugin.kt`（路由）、`BiometricHelper.kt`（Class 3 指紋與 `FLAG_SECURE`）、`BackupStorageHelper.kt`（MediaStore 下載與分享）、`ReminderScheduler.kt` / `ReminderReceiver.kt` / `BootReceiver.kt`（背景排程通知）。
- **CI/CD**：GitHub Actions（`.github/workflows/build-apk.yml` 與 `publish-release.yml`）自動執行單元測試閘門、以永久固定 Release Keystore 簽章打包 `arm64-v8a` APK 並附加至 GitHub Release。

---

## 🚀 本機開發與執行

### 環境需求
- Python 3.10 或以上
- （如需本地建置 Android APK）Flutter 3.41+、Java 17 及 Android SDK

### 安裝與啟動

```bash
# 1. 下載專案
git clone https://github.com/leoworld415/innercompass.git
cd innercompass

# 2. 建立並啟用虛擬環境（建議）
python -m venv .venv
source .venv/bin/activate  # Windows 請使用: .venv\Scripts\activate

# 3. 安裝相依套件
pip install -r requirements.txt

# 4. 執行自動化單元與介面測試
python -m unittest discover -s tests -v

# 5. 啟動桌面版應用程式
python main.py
```

### 建置與下載 Android APK
本專案已配置 GitHub Actions（`.github/workflows/build-apk.yml`），推送至主分支或手動觸發工作流程時會先執行自動化測試，再打包以固定正式金鑰簽章的 `arm64-v8a` APK（相容 Samsung Galaxy S25+ 及主流 64-bit Android 手機／平板）。你亦可在 GitHub 的 **Releases** 頁面直接下載最新版本安裝檔並無縫覆蓋升級。

---

## 🔒 私隱與資料安全

- 本應用程式**不會**收集、上傳或追蹤任何使用者的個人健康紀錄。
- 加密備份檔案採用本地 PBKDF2-HMAC-SHA256 + AES-256-CTR + Encrypt-then-MAC（HMAC-SHA256）保護，請妥善保管你設定的備份密碼；若遺失密碼，將無法還原已加密的備份檔案。

---

## 🤝 參與貢獻（Contributing）

歡迎任何形式的回饋與貢獻！你可以透過以下方式參與：
1. 在 [Issues](https://github.com/leoworld415/innercompass/issues) 回報 Bug 或提出功能建議。
2. Fork 本專案並提交 Pull Request（提交前請確保 `python -m unittest discover -s tests -v` 全數通過）。
3. 協助補充 `src/data/i18n/` 多語系翻譯、`src/data/med_catalog.json` 藥物條目或香港本地支援資源清單。

---

## 📄 授權條款（License）

本專案採用 [MIT License](LICENSE) 開源授權。
