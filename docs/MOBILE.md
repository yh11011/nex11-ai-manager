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

## FCM 背景通知（設定後啟用）

`mobile_push.py` 每五秒掃描實際 pending／uncertain 請求，以請求 ID 與狀態去重，透過 FCM 通知手機；不修改任務狀態。失敗保留重試，失效 token 移除。裝置註冊綁定登入 session 到期時間，登出撤銷；過期後需重新登入。推播只含通用文案與任務 ID，不傳送問題、回答或憑證。通知只是提醒，送達與接續仍以任務詳情為準。

啟用步驟：

1. 在 Firebase Console 建立專案，新增 Android 應用程式 `me.nex11.aimanager`，下載設定至本機 `android/app/google-services.json`（已排除 Git 與工作備份）。
2. 確認 Firebase Cloud Messaging API 已啟用，建立具發送權限的服務帳戶；私鑰 JSON 保存於 Git 與工作目錄外，權限設為 600。
3. 安裝 requirements.txt，於 web service 的環境設定 `AI_MANAGER_FIREBASE_CREDENTIALS` 為該私鑰絕對路徑，再依既有流程重啟 web service。
4. 帶設定檔建置 APK、安裝並登入，允許通知。使用隔離測試任務確認背景收到提醒、點入正確任務、回答後接續，以及新問題再次通知。

沒有設定檔時 APK 仍可建置並沿用輪詢；伺服器未設定憑證時不發送推播。FCM 仍受手機網路、通知權限及系統限制影響，不能保證零延遲；使用者強制停止 App 後需重新開啟。後端發送成功只代表 FCM 接受，並非手機已顯示。正式設定及真機驗收完成前，不視為即時通知已上線。

## 外出接手（1.1.0）

- 首頁分開顯示決策待辦、異常與完成待驗收；待辦以分頁 `/mobile/attention` 補齊，不受最近 200 個任務限制。點通知優先顯示對應問題，已失效通知顯示最新狀態，可切到下一個待處理任務。
- 一般問題答案與選項使用加密本機佇列，連線後由 WorkManager 再讀請求與版本後送出。後端交易核對版本，既有 response hash 確保相同回答重試不重複執行；不同答案、過期及 uncertain 請求停止補送。權限與外部表單不自動補送，私密問題不保存離線答案。
- `/mobile/tasks/{task_id}/answers/{request_id}` 分開回報伺服器保存、執行器確認、同回合確認後的新執行事件；送出成功不代表任務已接續。工作台目前回報接收狀態，不推測後續執行證據。
- 每個待辦事件 ID 只提醒一次；FCM 使用高優先級 data message，由 App 與輪詢共用去重。裝置 token 更新替換舊註冊，後端持久化投遞紀錄與退避重試。一般完成回合不推播；背景補送仍受 Android 網路與排程限制。
- 首頁顯示推播設定與註冊狀態，提供系統通知設定和測試通知。伺服器未設定 Firebase 時清楚顯示輪詢模式。
- `.github/workflows/android.yml` 僅執行 Android 建置與單元測試，產物屬 CI 驗證用，不能直接替代既有簽章發布。正式 APK 仍由既有簽章環境建置、核對憑證後使用既有發布腳本。

本輪不修改任務執行／等待生命週期、不自動重跑失敗任務。控制器重連使舊問題失效時，由待辦與送達狀態明確呈現，舊授權不套用至新請求。Firebase 專案設定、真機背景通知／鍵盤／放大字體驗收仍需完成，沒有連接真機時不宣稱這些項目已通過。
