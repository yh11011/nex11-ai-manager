# AI Manager — 專案地圖

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| 多步驟計畫引擎、Antigravity Hub 原生對話橋接、ACP 與自動交接 | `plans.py`、`antigravity_hub.py`、`hub_bridge.py`、`antigravity.py`、`antigravity_artifacts.py` | `db.py`、`scheduler.py`、`runner.py`、`model_capabilities.py`、`deploy/install-hub-bridge.py` | tests/test_hub_bridge.py、tests/test_plans_and_pwa.py |
| 跨裝置進度同步、專用同步分支與 Windows 輕量代理 | `git_sync.py`、`agent.py` | `plans.py`、`antigravity.py`、`server.py`、`scheduler.py`、`deploy/install-windows.ps1` | tests/test_multi_device_sync.py |
| 精簡響應式控制台、PWA 與 VAPID Web Push | `static/index.html`、`static/app.js`、`web_push.py` | `static/app.css`、`static/manifest.webmanifest`、`static/sw.js`、`server.py`、`backup.py` | tests/test_plans_and_pwa.py、瀏覽器桌面／手機實測 |
| 通用標準 MCP（17 工具）與 OAuth 2.1 | `mcp_app.py`、`mcp_transport.py`、`oauth.py` | `mcp_events.py`、`server.py`、`db.py`、`antigravity_artifacts.py` | tests/test_mcp.py、tests/test_mcp_events.py、tests/test_plans_and_pwa.py |
| 安全直接終端命令執行與稽核日誌 | `command_exec.py` | `server.py`、`mcp_app.py`、`db.py` | tests/test_command_exec.py |
| 管理畫面、Dashboard 與任務 Timeline（舊版相容路由） | `server.py` | `task_titles.py`、`docs/UI_CONTROL_CONSOLE.md` | tests/test_state.py |
| tmux 外部工作紀錄（只收錄、不派工） | `work_records.py`、`external_records.py` | `db.py`、`server.py`、`static/external-records.js`、`static/external-records.css`、`docs/EXTERNAL_WORK_RECORDS.md` | tests/test_external_records.py、tests/frontend_smoke.cjs |
| 工作專案選單 | `static/index.html` | `server.py` 的 `/workspaces`、`AI_MANAGER_PROJECT_ROOT` | tests/test_state.py、頁面選單互動 |
| 設定頁與任務預設 | `static/index.html` | `server.py`、`db.py` | 預設 API 測試與頁面互動 |
| 登入、裝置認證及 API | `server.py` | `db.py`、`tests/test_state.py` | tests/test_state.py |
| ChatGPT MCP、OAuth 與 MCP Events | `mcp_app.py`、`mcp_transport.py`、`mcp_events.py` | `oauth.py`、`server.py`、`db.py`、`docs/CHATGPT_MCP.md` | tests/test_mcp.py、tests/test_mcp_events.py |
| 斜線指令與 Codex 原生模式 | `slash_commands.py` | `server.py`、`db.py`、`conversations.py`、`runner.py`、`static/index.html` | tests/test_slash_commands.py、tests/test_native_modes.py、tests/frontend_smoke.cjs、tests/native_modes_smoke.py --live |
| 任務自動標題 | `task_titles.py` | `db.py` 的 create_task、`server.py` | tests/test_task_titles.py、tests/test_state.py |
| 任務狀態、租約與復原 | `db.py` | `scheduler.py`、`tests/test_state.py` | tests/test_state.py |
| ChatGPT 自主分工與模型能力 | `workflows.py`、`model_capabilities.py` | `server.py`、`db.py`、`static/index.html` | tests/test_coordination.py、tests/frontend_smoke.cjs |
| 專案流程與定期任務 | `workflows.py` | `server.py`、`scheduler.py`、`tests/test_workflows.py` | tests/test_workflows.py |
| 階段進度與重要進展 | `runner.py` 的 `TaskProgress` | `agent.py`、`static/index.html` | tests/test_runner.py、頁面紀錄分流 |
| Codex 持續對話、即時串流、AI 提問與 tmux | `conversations.py` | `static/chat.js`、`static/chat.css`、`db.py`、`server.py`、`conversation_hook.py`、`docs/CODEX_CHAT.md` | tests/test_chat_stream.py、tests/test_conversations.py、tests/frontend_smoke.cjs、tests/chat_submission_smoke.cjs、tests/chat_runtime_smoke.py --live |
| Codex 統籌工作台與 Antigravity ACP | `workbench.py`、`antigravity.py` | `db.py`、`model_capabilities.py`、`static/workbench.js`、`docs/WORKBENCH.md` | tests/test_workbench.py、tests/workbench_smoke.cjs、tests/workbench_runtime_smoke.py --live |
| 模型切換確認、切換預設與 Skills 使用證據 | `conversations.py`、`conversation_skills.py` | `db.py`、`server.py`、`static/chat.js`、`docs/CODEX_CHAT.md` | tests/test_chat_stream.py、tests/test_conversation_skills.py、tests/model_switch_runtime_smoke.py --live、tests/frontend_smoke.cjs |
| VPS CLI 執行、tmux 並行與 SSH 診斷 | `runner.py`、`terminals.py` | `scheduler.py`、`db.py`、`static/index.html` | tests/test_runner.py、tests/test_parallel.py、tests/parallel_smoke.py --live |
| 同專案並行隔離與任務分支 | `workspaces.py` | `db.py`、`conversations.py`、`backup.py` | tests/test_parallel.py、tests/parallel_smoke.py --live |
| Windows 桌面版與跨機器步驟 | `desktop/`、`desktop_api.py` | `desktop_worker.py`、`desktop_dispatch.py`、`db.py`、`docs/DESKTOP.md` | tests/test_desktop.py、desktop/npm test、Windows CI smoke |
| Android 原生手機版 | `android/`、`desktop_api.py`、`mobile_push.py` | `deploy/publish-mobile.py`、`static/index.html`、`backup.py`、`docs/MOBILE.md` | tests/test_mobile_push.py、tests/test_desktop.py、tests/test_backup.py、android/gradlew testDebugUnitTest assembleDebug |
| 工具 Markdown 清單 | `tool_inventory.py` | `scheduler.py`、`desktop_worker.py`、`TOOLS.notes.md`（data／本機執行資料） | tests/test_desktop.py |
| Windows 代理 | `agent.py` | `deploy/install-windows.ps1`、`tests/test_runner.py` | tests/test_runner.py |
| 工作備份 | `backup.py` | `tests/test_backup.py` | tests/test_backup.py |
| 配額、用量歷史與模型 | `quota.py` | `server.py`、`db.py`、`static/index.html` | tests/test_quota.py、tests/test_state.py |
| 管理 CLI | `taskctl.py` | `client.py` | taskctl.py --help |
| OpenClaw 直接派工指引與外部工作紀錄 | `docs/openclaw-manager/README.md` | 同目錄 recorder.py、skills/（管理、worker 提示詞與 Cloudflare 規劃）、patches/（指定版本的本機 runtime 修補） | tests/test_openclaw_recorder.py；OpenClaw health／MCP probe；patches/approval-runtime-authority.py |
| 環境與指引記錄 | `environment.py` | `runner.py`、`agent.py` | 核對 manifest；這是應用記錄，不代表 Codex 真正載入鏈 |
| 全域指引與本機同步 | `docs/agent-guides/README.md` | `docs/agent-guides/sync.py`、`docs/agent-guides/validate.py`、`docs/agent-guides/ROLLOUT.md` | sync.py --check；validate.py |
| 服務部署 | `deploy` | `README.md` | systemctl status 與 /ai/ |

## 部署與交付入口

正式入口 https://nex11.me/ai/；模板在 deploy/。網頁服務由 systemd release.conf 指向 `/home/ubuntu/nex11/ai-manager-releases/8666683` 已提交版本；資料庫沿用本專案 data/，專案根目錄固定 `/home/ubuntu/nex11`。排程服務仍使用本專案。程式部署按影響重啟 `ai-manager-web.service` 或 `ai-manager-scheduler.service`，先檢查執行中任務與租約，再驗證服務及頁面。純指引變更不重啟。

## 最近更新

- 2026-12-25：徹底修復協作瓶頸並深度整合 Antigravity 原生能力（`antigravity_artifacts.py`、`hub_bridge.py`、`antigravity_hub.py`、`plans.py`、`git_sync.py`、`db.py`、`runner.py`、`antigravity.py`、`model_capabilities.py`、`oauth.py`、`server.py`、`mcp_app.py`）：Hub Bridge 追蹤 `transcript.jsonl` 背景任務與執行中子代理防止提早誤判完工並回寫 `token_usage` 與 `live_steps`；修正明確 `cwd` 永遠優先於 `repo_key` 並排除 `*-releases/*` 快照；新增 `git_sync_mode`（預設 `auto`：純 VPS 單機不切分支、不自動 commit 草稿）且 `plan_only` 唯讀步驟跳過前置同步；MCP 擴充至 17 工具（新增 `answer_step_request`、`read_step_artifact`、`list_hub_conversations`、`send_hub_message`），`list_models` 附即時 `agy usage` 配額與斜槓／Skills／Agents 能力清單，`create_plan` 支援 `engine`/`add_dirs`/`agent` 與 `::` 命名空間技能智慧雙軌路由，消除外部 OAuth 重複 introspection 並精簡 `get_plan` 預設載荷。

- 2026-12-25：新增受五層安全黑名單保護的直接終端命令執行功能（`command_exec.py`、`db.py`、`server.py`、`mcp_app.py`、`tests/test_command_exec.py`）：無 Shell 執行（`shell=False`）、防串接／替換／混淆繞過、敏感檔案與 symlink 保護、輸出脫敏與乾淨子行程環境、破壞性 Git 攔截、工作目錄邊界、逾時行程群組中止、64 KiB 輸出截斷、`terminal_blacklist.json` 附加黑名單與 `terminal_audit` 稽核紀錄；新增 `POST /ai/api/terminal/exec`、`GET /ai/api/terminal/audit` 與 MCP 工具 `run_terminal_command`（工具總數 12→13）。

- 2026-12-25：修復排隊死鎖並強化安全多任務並行（`db.py`、`workspaces.py`、`scheduler.py`、`plans.py`、`git_sync.py`、`hub_bridge.py`、`conversations.py`、`tests/test_parallel.py`）：於鎖定／同步／Hub 專案偵測一致忽略祖先 `/home/ubuntu/.git` 與無初始 commit 倉庫對子目錄的膨脹、區分受管理隔離子目錄避免誤撞、`workspace_locks` 新增 `lock_mode` 支援 `plan_only` 唯讀任務並行、修正 `scheduler.tick()` 與 `conversations.sweep()` 保留明確阻塞任務 ID 與防排頭阻塞、補齊 `reconcile()` 孤兒與過期對話僵屍鎖回收（保留 `finalizing`/`finalize_failed` 復原鎖）及 `cancel_plan()` 清鎖。

- 2026-12-21：新增 Antigravity Hub Sidecar 原生對話橋接（`hub_bridge.py`、`antigravity_hub.py`、`deploy/install-hub-bridge.py`、`tests/test_hub_bridge.py`），讓 VPS 計畫步驟優先直接建立為 Antigravity App 原生專案對話（Hub 離線或續接舊 CLI 對話時自動回退 `agy acp`）；於 `db.py`、`plans.py`、`server.py`、`mcp_app.py`、`static/app.js` 開放 `hub_project_mode` 選擇（未註冊目錄可選 `outside_of_project` 未歸類對話或 `create_project` 獨立建專案）。

- 2026-12-20：計畫的工作目錄改為可選（`plans.py`、`static/app.js`、`mcp_app.py`、`tests/test_plans_and_pwa.py`）；未指定 cwd／repo_key 時，在 `data/plan-workspaces/<plan_id>` 自動建立獨立空白 Git 工作區，避免誤抓父層 repo 而被目錄鎖卡住。

- 2026-12-17：比照 `study/mcp` 將 `https://nex11.me/ai/mcp` 的 OAuth 2.1 委派給 `https://login.nex11.me`（`oauth.py`、`mcp_app.py`、`mcp_transport.py`、`tests/test_mcp.py`），透過 loopback `/oauth/introspect-ai` 僅放行擁有者帳號，同時保留既有本地 OAuth token 雙軌相容。

- 2026-12-17：重寫網頁控制台 UI 為 Braun／Teenage Engineering 精密工業儀表板風格（`static/index.html`、`static/app.css`、`static/app.js`、`static/manifest.webmanifest`），並修正 MCP OAuth 連線：將 `oauth.py` 的 `ISSUER` 收斂為根網域 `https://nex11.me`（同時暴露 `/.well-known/oauth-authorization-server` 與 `Cache-Control: no-store`、修正 `mcp_app.py` `securitySchemes`、補上 Nginx 根路徑 discovery 與 `proxy_buffering off`）。

- 2026-12-17：OAuth 2.1 DCR 補齊 `client_secret_post`、`client_secret_basic` 與 RFC 9207 `iss` 回傳（`oauth.py`、`tests/test_mcp.py`），並於 `mcp_transport.py` 修正無憑證請求的 401 `WWW-Authenticate`（移除 `error="invalid_token"`，依 RFC 6750 §3.1 僅回傳 `resource_metadata`），部署網頁服務至 `c904dc4`。

- 2026-12-17：新增 VPS 與 Windows 筆電跨裝置進度同步與自動接力：新增 `git_sync.py`（Git remote 自動配對、`ai-sync/<plan_id>` 專用同步分支、安全備份 ref 與 Antigravity 前置合併）、抽象 `antigravity.py` 支援 `RemoteACPBackend`、升級 `plans.py` 步驟級裝置指定／`auto` 智慧分派／`waiting_device` 等待上線與隨時改派、擴充 `agent.py` 與 `deploy/install-windows.ps1` 定時回報工具與專案狀態、更新 PWA 裝置即時狀態列與同步總覽，補齊 `tests/test_multi_device_sync.py`。

- 2026-12-16：第一階段回歸初衷重構：新增多步驟計畫自動交接引擎（`plans.py`）、解耦 Antigravity ACP 雙向互動（`antigravity.py`）、收斂通用標準 MCP（12 工具、支援多網頁 AI 來源）、新增 VAPID Web Push（`web_push.py`）與可安裝手機 PWA 控制台（`static/index.html`、`static/app.js`、`static/sw.js`、`static/manifest.webmanifest`），並補齊 `tests/test_plans_and_pwa.py`。

- 2026-11-14：網頁部署至獨立已提交版本 04ff47e，避免載入開發中修改；保留原資料庫與專案根目錄。

- 2026-11-14：工作專案選單新增 VPS 資料夾建立與使用中／封存分區、封存恢復 API；入口仍為 server.py 與 static/index.html。

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-11-08：Android 外出接手新增加密回答佇列、版本核對與接續證據、工作台表單、通知健康與事件去重；新增 Android CI 建置驗證，Firebase 與真機驗收待完成。
- 2026-11-08：新增 Android FCM 裝置註冊與背景通知服務、請求去重與失敗重試；首頁待辦優先，修正完成回合通知分類。Firebase 設定與真機驗收待完成。
- 2026-11-05：修復 /ai/assets/ 靜態資源未放行工作台資源（workbench.js/css）導致前端 404 的問題；conversations 相容非 POSIX 環境並補齊資源回歸測試。
- 2026-11-04：補齊工作台完成後的主對話收尾回歸，避免將正常完成摘要誤當成停止工作；路徑與職責不變。
- 2026-11-04：新增 Codex 統籌工作台、Antigravity ACP 原生互動與 tmux 接手；加入桌面模型能力回報、交接／停止防重與隔離實測。
- 2026-11-04：新增 Android 原生手機版（android/）、APK 發布腳本 deploy/publish-mobile.py、/ai/api/mobile/* 認證下載路由與備份排除規則，補齊單元與回歸測試。
