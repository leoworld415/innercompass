# InnerCompass iOS 分支建置與安裝指南

本分支（`ios`）為 **InnerCompass（心內羅盤）** 加上完整的 **iOS 原生 Swift 層（iOS 15.5+，支援 iPhone 與 iPad）** 及 GitHub Actions macOS Xcode 自動化打包流程。

## iOS 原生功能支援一覽
與 Android 版共享相同的 Python 業務邏輯與 Dart 橋接介面（`com.leochoi.innercompass/native`）：
- **Face ID / Touch ID 生物辨識解鎖**（`BiometricHelper.swift`，使用 Apple `LocalAuthentication`）
- **多工切換器隱私防窺模糊遮罩**（`BiometricHelper.swift`，背景切換自動加上 `UIBlurEffect`）
- **100% 離線主動背景通知**（`ReminderScheduler.swift`，使用 `UNUserNotificationCenter` 每日重複 `UNCalendarNotificationTrigger`，關 App、鎖屏及重開機後仍準時響鈴）
- **HA Go 多圖離線中英文 OCR**（Google ML Kit on-device `TextRecognitionChinese`）
- **AES-256 加密備份與一鍵分享**（`BackupStorageHelper.swift`，寫入 iOS **「檔案 (Files) → 我的 iPhone → InnerCompass」** 並開啟原生 `UIActivityViewController` 分享至 iCloud Drive / Google Drive / AirDrop，支援 iPad Popover）

## 取得 `.ipa` 安裝檔（兩種方式）

### 方式 A：免費個人安裝（無需付費 Apple Developer 帳號）
每次推送至 `ios` 分支，GitHub Actions（`macos-latest`）會自動建置並上傳未簽章的 **`innercompass-ios-unsigned.ipa`**：
1. 到 GitHub Repository → **Actions** → **Build iOS IPA (iPhone / iPad)** → 下載最新 Artifact `innercompass-ios-ipa` 並解壓出 `innercompass-ios-unsigned.ipa`。
2. 在 Windows / Mac 上使用免費工具 **[Sideloadly](https://sideloadly.io/)**、**[AltStore](https://altstore.io/)** 或 **SideStore**，以你的個人免費 Apple ID 簽章並安裝至 iPhone / iPad（免費 Apple ID 需每 7 天自動續簽一次）。
3. 首次打開前到 iPhone **「設定 → 一般 → VPN 與裝置管理」** 信任自己的開發者憑證即可使用。

### 方式 B：長期簽章 `.ipa`（持有付費 Apple Developer 帳號，1 年免續簽 / TestFlight）
在 GitHub Repository → **Settings → Secrets and variables → Actions** 加入以下 Secrets 後，重新觸發 `Build iOS IPA` 就會自動產出正式簽章的 `innercompass-ios-signed.ipa`：
- `APPLE_CERT_P12_BASE64`：Distribution / Ad-Hoc `.p12` 憑證的 Base64 編碼
- `APPLE_CERT_PASSWORD`：`.p12` 憑證密碼
- `APPLE_PROVISIONING_PROFILE_BASE64`：對應 `com.leochoi.innercompass` 的 `.mobileprovision` Base64 編碼
- `APPLE_TEAM_ID`：10 碼 Apple Developer Team ID
- `APPLE_SIGNING_CERTIFICATE`（選填）：指定憑證名稱（例如 `Apple Distribution: ...`）
