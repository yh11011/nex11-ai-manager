# 在網頁版 ChatGPT 使用 AI Manager

MCP URL：`https://nex11.me/ai/mcp`。使用 Streamable HTTP、OAuth Authorization
Code + S256 PKCE 與動態客戶端註冊（DCR），沿用現有 NEX11 持有人帳號。
不需要 OpenAI API key、固定 bearer token 或本機 CLI。

## 建立連線

1. 在 ChatGPT Settings → Security and login 開啟 Developer mode。
2. 前往 Plugins，按加號新增連線。名稱填 `NEX11 AI Manager`；說明可填
   `查詢與管理 AI 任務、持續對話、完整專案、排程及 AI 預設。`
3. Connection 填 `https://nex11.me/ai/mcp`，認證選 OAuth，使用動態註冊。
   若畫面提供選填 client ID／secret，留空，不填 NEX11 帳密或固定 token。
4. 在 NEX11 AI Manager 授權頁登入既有持有人帳號，核對權限，再按「登入並授權」。
5. 確認工具清單包含下列 37 個工具；開新對話，從工具選單加入本服務。

介面名稱可能隨版本不同；Developer mode 的可用性取決於 ChatGPT 帳號與工作區政策。
工具或 schema 更新後，在連線管理頁按 Refresh，再開新對話。

## 可以使用的功能

| 功能 | MCP 工具 |
| --- | --- |
| 搜尋與讀取 | `search`、`fetch` |
| 工作專案／機器 | `list_workspaces`、`list_machines` |
| 任務查詢 | `list_tasks`、`get_task`、`get_task_events` |
| 建立／補充任務 | `create_task`、`create_task_from_preset`、`add_task_comment` |
| 斜線指令 | `list_commands`、`execute_task_command` |
| 任務操作 | `cancel_task`、`resume_task`、`approve_task` |
| 持續對話 | `get_conversation`、`send_conversation_message`、`control_conversation` |
| 完整專案 | `list_projects`、`get_project`、`create_project`、`update_project`、`publish_project` |
| 專案方向與結果 | `approve_project_direction`、`revise_project_direction`、`resolve_project` |
| 排程 | `list_schedules`、`get_schedule_runs`、`create_schedule`、`disable_schedule` |
| AI 預設 | `list_ai_presets`、`create_ai_preset`、`update_ai_preset`、`delete_ai_preset` |
| 模型／用量 | `list_codex_models`、`get_current_quota`、`get_quota_history` |

工具沿用網站的 Pydantic 模型及工作流程驗證。需要 body 的操作以 `body` 物件傳入網站原有
欄位；清單回傳 `{items: [...]}`；所有工具提供 JSON 文字與 structuredContent。
任務與專案清單僅回傳摘要，完整 prompt、output、idea、plan 使用詳情工具取得。

- 建立任務前先讀工作專案與 AI 預設；cwd 使用真實存在的專案目錄。
- 一般任務可使用 `create_task_from_preset`；未指定 preset_id 時採網站預設。
- 建立任務、發布專案或恢復任務可能立即啟動 AI 工作、修改檔案及執行已設定的備份。
- 專案先保存草稿，發布後仍會等待使用者確認規劃方向；工具不繞過這個流程。
- `control_conversation` 支援 `interrupt`、`recover`、`close`。
- `create_task`／`create_task_from_preset` 的 `body.codex_mode` 接受 direct（預設）、plan、goal；原生 Plan／Goal 需要 VPS Codex 持續對話。
- `/plan` 切換並保留 Codex 原生規劃模式；`/goal` 支援目標、pause／resume／clear 或留空查詢；`/default` 選回原生 Default。使用 execute_task_command 或 send_conversation_message 共用 dispatch。詳見 [原生模式與實測](CODEX_NATIVE_MODES.md)。
- `send_conversation_message` 重試同一則訊息須沿用 client_id。
- 新建任務／專案／排程沒有重送去重；回應不明時先查詢清單，避免重複建立。
- `approve_task` 是使用者驗收結果，`approve_project_direction` 是接受專案方向，
  不應由模型自行推定；寫入工具已標示為寫入／可能具破壞性，讓 ChatGPT 使用其確認流程。
- MCP 不開放登入憑證、裝置授權、機器 token 或 agent 內部執行 API。

## 授權與部署

Issuer：`https://nex11.me/ai`；Resource：`https://nex11.me/ai/mcp`。

- 授權伺服器 discovery：`/.well-known/oauth-authorization-server/ai`。
- Protected resource discovery：`/.well-known/oauth-protected-resource/ai/mcp`。
- `/ai/.well-known/oauth-authorization-server` 與
  `/ai/.well-known/oauth-protected-resource` 亦提供相同 metadata。
- 未授權 MCP 請求回傳 401，WWW-Authenticate 指向 protected resource discovery。
- `ai.read` 允許查詢；寫入另要求 `ai.write`。預設授權兩者，唯讀客戶端可只要求 `ai.read`。
- 僅網站已限定的持有人可授權；OAuth token 與網站／CLI／機器 token 分開。
- Access token 一小時到期；refresh token 30 天到期、每次使用輪替，可縮減 scope，不能增加。
- Token 僅保存雜湊；授權請求由伺服器保存並綁定安全 cookie，表單不能竄改 callback 或 scope。
- 授權頁允許跳回該次已驗證的 callback origin；授權成功後表單即失效，不重複送出。
- 工具存取紀錄僅保存 client_id、工具名、時間與結果，不保存帳密或工具輸入。

服務沿用 `ai-manager-web.service`，MCP session manager 由 FastAPI lifespan 管理。
新增 SQLite 表使用 `CREATE TABLE IF NOT EXISTS`，不改既有任務資料；OAuth 表位於原本
被 Git／備份排除的 `data/tasks.sqlite3`。本次無備份範圍變更。

部署時先安裝 requirements，在現有 nex11.me Nginx server block 內加入
`deploy/nginx-ai-mcp.locations.conf` 的兩個精確路由，檢查 `nginx -t` 後 reload Nginx，
核對租約／執行中任務後只重啟 web service，scheduler 不需重啟。

## 驗證

`.venv/bin/python -m unittest discover -s tests -v`

`tests/test_mcp.py` 使用暫存 SQLite、模擬帳號驗證及實際 MCP HTTP 請求。
涵蓋 initialize、工具 schema、讀寫權限、任務／專案／排程操作、對話訊息去重、
HTTPS callback、state、PKCE、資源綁定、授權碼單次使用、refresh 輪替、縮減權限、
撤銷與到期、表單竄改及非持有人拒絕。沒有啟動 scheduler、正式 AI 或備份。

部署後核對公開 discovery、401 challenge、網站首頁及健康端點。
這些檢查不代表已完成你 ChatGPT 帳號內的登入授權或模型工具選擇驗收；
連線後可先詢問「列出我的 AI 任務與狀態」，再在指定專案測試你真正要執行的工作。

## 官方依據

- [Connect and test your plugin](https://developers.openai.com/plugins/deploy/connect-chatgpt)
- [Authentication](https://developers.openai.com/plugins/build/auth)
