# AI Manager — 專案地圖

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| 管理畫面、Dashboard 與任務 Timeline | `static/index.html` | `server.py`、`task_titles.py`（既有標題顯示別名）、`docs/UI_CONTROL_CONSOLE.md` | tests/frontend_smoke.cjs、瀏覽器主要流程 |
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
| Codex 持續對話、即時串流、AI 提問與 tmux | `conversations.py` | `static/chat.js`、`static/chat.css`、`db.py`、`server.py`、`conversation_hook.py`、`docs/CODEX_CHAT.md` | tests/test_chat_stream.py、tests/test_conversations.py、tests/frontend_smoke.cjs、tests/chat_runtime_smoke.py --live |
| VPS CLI 執行、tmux 並行與 SSH 診斷 | `runner.py`、`terminals.py` | `scheduler.py`、`db.py`、`static/index.html` | tests/test_runner.py、tests/test_parallel.py、tests/parallel_smoke.py --live |
| 同專案並行隔離與任務分支 | `workspaces.py` | `db.py`、`conversations.py`、`backup.py` | tests/test_parallel.py、tests/parallel_smoke.py --live |
| Windows 桌面版與跨機器步驟 | `desktop/`、`desktop_api.py` | `desktop_worker.py`、`desktop_dispatch.py`、`db.py`、`docs/DESKTOP.md` | tests/test_desktop.py、desktop/npm test、Windows CI smoke |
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

正式入口 https://nex11.me/ai/；模板在 deploy/，目前服務工作目錄為本專案。程式部署按影響重啟 `ai-manager-web.service` 或 `ai-manager-scheduler.service`，先檢查執行中任務與租約，再驗證服務及頁面。純指引變更不重啟。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-10-06：主對話預算改為 1800 秒，新增限定 2026.9.8 的插件審批代理授權修補與回歸、備份還原說明。
- 2026-10-06：新增直接 tmux 外部紀錄的獨立資料/API/頁面與離線 SQLite 工具；完整分段、冪等續傳、120 KiB 補傳上限及安全回歸，部署待 h 驗收後安排。
- 2026-10-06：完成 OpenClaw main 完整執行權限驗收，補齊 deny 移除、熱載入失敗處理及主機 approvals 還原指引；入口與職責無變動。
- 2026-10-05：新增 worker-handoff 與 cloudflare-release-planning 管理者技能，官方文件導向提示詞與對話續接；五項精簡技能同步 OpenClaw。
- 2026-10-05：更新 OpenClaw 計畫確認後自主交付、互動式 tmux 與記憶規則；個人資料只留本機，共用模板與派工指引同步。
- 2026-10-05：記錄 Codex 0.159.1 隔離安裝與 appServer.command，預設改為 6.1 Sol／6 Sol fallback，補充代理覆蓋及 Gateway 驗收；入口與職責無變動。
- 2026-10-05：派工驗收後指引改為明確設定 600 秒並背景啟動，主對話預算 900 秒；紀錄工具補充更新必傳 project_id 的說明與回傳欄位，路徑與職責無變動。
- 2026-10-05：新增 OpenClaw 專案管理派工指引與 stdio MCP 紀錄橋接，只建立／更新既有專案草稿、不觸發執行器，加入隔離回歸測試。
- 2026-10-02：所有頁面統一 Codex 桌面風格；一般／桌面任務共用紀錄、輸入框與資訊側欄，static/chat.js 新增既有任務呈現，既有 API 與執行流程不變。
- 2026-10-01：記錄使用者桌面指派偏好：使用 MCP 建立指定本機機器與 cwd 的一般任務，由桌面端自行領取；不以監督父任務／直接資料庫操作替代，路徑與職責無變動。
- 2026-10-01：部署核對後修正 Nginx 成品上傳路徑的正規表示式引號，部署入口與職責無變動。
- 2026-10-01：新增 Windows 桌面安裝包、登入自動註冊、TOOLS.md 偵測與補充、GitHub 指定版本跨機器子工作及受認證成品分片上傳；新增桌面回歸、Windows CI 與部署入口。
- 2026-10-01：任務內新增 Codex 桌面版風格對話介面、SSE 串流、工具／修改項目、AI 提問回答與下一回合設定；新增 static/chat.js、static/chat.css 及對話串流回歸／原生測試入口。
- 2026-09-30：新增 ChatGPT 協調分工、難度／模型／推理強度選擇、持久階段交接與人工驗收；加入 MCP 2.0 事件入口、簽章 webhook／訂閱／投遞復原、既有 OAuth 授權沿用及模型能力查詢入口。
- 2026-09-30：既有任務新增 display_title 顯示別名，保留原始資料；sidebar 改為 workspace／右側歷史 flyout，手機使用工作控制台首頁、漢堡導覽與獨立分組歷史分頁，入口路徑無變動。
- 2026-09-30：任務總覽改為四階段生命週期；db.py／server.py 由 approved 事件提供真實人工驗收分類，conversations.py 追加訊息撤銷舊分類；左側依來源 workspace 摺疊分組、標題改短語 fallback，入口路徑無變動。
- 2026-09-30：一般 Task／API／MCP 新增 Codex 原生 Direct／Plan／Goal；slash 改用原生 RPC、保存 mode／Goal 事件及續行狀態，新增 docs/CODEX_NATIVE_MODES.md 與 native mode 回歸／真實測試入口。
- 2026-09-30：一般 VPS 任務改在獨立 tmux 執行，補 session／PID／SSH 診斷、原子並行上限、Git worktree 隔離與保留清理；新增 terminals.py、workspaces.py 及真實 systemd／tmux 隔離驗證入口。
- 2026-09-30：新增可擴充 Slash Command registry、前端選單與後端／MCP dispatch；/plan 使用原生規劃回合與唯讀權限，補收 plan 結果及回合 metadata，保留既有專案流程。
- 2026-09-30：首頁增量改為工作控制台與三類標題方塊，補足詳細資訊和事件流程；修正對話最新回覆顯示與空進度覆蓋成果，新增統一 AI 標題及回歸入口。
