# AI Manager — Android 原生手機版 (`android/`)

## 架構與定位

Android 原生手機版（`me.nex11.aimanager`）以 Kotlin 與 Jetpack Compose 實作，連接 `https://nex11.me/ai/api/*`，提供在手機上隨時掌握進度、回答 AI 提問、持續與 Codex 對話及下載跨機器步驟成品的能力：

- **安全憑證保存 (`AuthSessionStore`)**：使用 `EncryptedSharedPreferences` 保存 `ai_session` Cookie 與伺服器網址，並於每次 API 請求自動附帶 `Cookie` 與同源 `Origin` header，完整遵循後端認證與 CSRF 保護。
- **即時串流與對話控制 (`SseConversationClient` & `TaskDetailScreen`)**：支援 `/ai/api/tasks/{id}/conversation/stream` 長連線、游標續接與快照版本防倒退，即時呈現工具呼叫明細、送達證據、回答 `item/tool/requestUserInput` 提問、核准命令／檔案權限，並支援切換 `Direct / Plan / Goal` 模式與模型。
- **背景與前景狀態通知 (`NotificationHelper` & `TaskNotificationWorker`)**：針對「AI 提問／權限請求 (`ai_questions`)」、「完成待驗收 (`task_reviews`)」、「任務失敗或送達待確認 (`task_alerts`)」建立獨立通知頻道，點擊通知直接開啟對應任務。
- **跨機器成品與 APK 下載 (`ArtifactDownloader`)**：支援從任務詳情直接下載 Windows 桌面端產出的成品（如 `.apk`）並驗證 SHA-256，儲存至手機 `Downloads/AI-Manager/` 後可直接呼叫系統安裝器。

## 建置與發布流程

1. **Windows 桌面端建置與單元測試**：
   在 `android/` 目錄執行：
   ```bat
   gradlew.bat testDebugUnitTest assembleDebug
   ```
   產出 APK 位於 `android/app/build/outputs/apk/debug/app-debug.apk`。
2. **VPS 發布至下載入口**：
   使用 `deploy/publish-mobile.py` 驗證 APK 檔頭與 40 字元 Git commit SHA 後發布至 `data/mobile-release/`：
   ```bash
   .venv/bin/python deploy/publish-mobile.py /path/to/app-debug.apk --commit $(git rev-parse HEAD) --version 1.0.0
   ```
3. **下載入口**：
   - 網頁端：`https://nex11.me/ai/#devices`（「裝置與 CLI → Android 手機版」）點擊「下載 Android 手機版 APK」（`GET /ai/api/mobile/apk`）。
   - 手機 App 內：「管理設定 → 裝置與更新」一鍵檢查並下載最新 APK。
