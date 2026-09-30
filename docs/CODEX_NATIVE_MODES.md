# Codex 原生 Plan／Goal 整合

2026-09-30 在 VPS 實測 `codex-cli 0.159.2`。未更新 CLI，沿用既有登入、每 Task app-server、Unix socket JSON-RPC 與獨立 tmux。平台沒有新增自主 loop、步數限制、child task 或 checkpoint。

## 已核對的原生能力

核對 `codex --help`、`codex app-server --help`、`codex features list`，並由安裝中的 binary 執行 `codex app-server generate-ts --experimental --out /tmp/aim-codex-protocol`。`goals` 為 stable／true；`collaboration_modes` 已標為 removed／true，無須另開 feature flag。

| 使用者選擇 | 原生入口 | Manager 傳送內容 |
| --- | --- | --- |
| Normal / Direct | `turn/start` | `collaborationMode.mode="default"` |
| Plan | `thread/settings/update`／`turn/start` | `collaborationMode.mode="plan"`；`settings.developer_instructions=null` 採 Codex 內建規則 |
| Goal | `thread/goal/set` | `threadId`、使用者原文 `objective`、`status="active"`；不另送 `turn/start` |

Plan 的 mode settings 包含目前 CLI 回傳的 model 與使用者所選 reasoning effort。原生 Plan 不等於 read-only sandbox：本次移除 Manager 的 PLAN_INSTRUCTION 與額外 sandbox 切換，沿用既有持續對話執行權限；Plan 的工作規則交給 Codex。Manager 在 Plan 回合略過自己的審查／GitHub snapshot。

`/plan` 和 `/goal` **確實存在於這個版本的 TUI**，不是 `codex exec` 的 flags，也不是把 slash 字串送給模型。裸 `/plan` 只選擇並保留 Plan 模式；`/plan 目標` 同時提交原文。裸 `/goal` 開原生選單；`/goal 目標` 設定目標。網頁以底層 RPC 查詢 Goal 代替 TUI 選單。

`thread/goal/set` 設為 active 後，Codex Goal extension 自行啟動 idle turn，並決定續行、完成、阻塞及預算／用量停止。Manager 只處理事件、既有 workspace reservation、備份與呈現；不產生續行 prompt。活躍 Goal 在回合之間保留工作目錄／並行名額；暫停、清除或原生終止後釋放。`pause` 停止後續自動回合，目前回合要中止時使用既有 interrupt。

原生狀態直接保存：`active`、`paused`、`blocked`、`usageLimited`、`budgetLimited`、`complete`，以及 `objective`、`tokenBudget`、`tokensUsed`、`timeUsedSeconds`、時間戳。保存 `thread/goal/updated`、`thread/goal/cleared` 與 `thread/settings/updated`；TUI 切換也更新網頁狀態。重連讀取 thread 的 collaborationMode 與 goal/get；傳輸結果不明時核對原生持久狀態，不盲目重送 Goal。

官方與對應版本來源：

- [App Server](https://learn.chatgpt.com/docs/app-server)
- [Using Goals in Codex](https://developers.openai.com/cookbook/examples/codex/using_goals_in_codex)
- [0.159.2 TUI slash dispatch](https://github.com/openai/codex/blob/rust-v0.159.2/codex-rs/tui/src/chatwidget/slash_dispatch.rs)
- [0.159.2 Goal RPC processor](https://github.com/openai/codex/blob/rust-v0.159.2/codex-rs/app-server/src/request_processors/thread_goal_processor.rs)
- [0.159.2 原生續行](https://github.com/openai/codex/blob/rust-v0.159.2/codex-rs/ext/goal/src/runtime.rs)

## UI／API／MCP

一般 Task 第一頁選擇「Codex 模式」，快速發布與自訂發布都會帶入；預設 Direct。詳情顯示建立模式，持續對話區顯示目前 collaboration mode、Goal 狀態、目標與用量；技術紀錄保留完整原生設定。

`POST /ai/api/tasks` 與 `POST /ai/api/tasks/from-preset` 新增 `codex_mode` enum：`direct`、`plan`、`goal`。例如：

```json
{
  "title": "檢查測試結果",
  "prompt": "完成指定檢查並以測試結果驗證",
  "machine": "vps",
  "provider": "codex",
  "cwd": "/實際存在的工作專案",
  "codex_mode": "goal",
  "interactive": true,
  "backup": false
}
```

MCP `create_task`／`create_task_from_preset` 同樣在 `body.codex_mode` 傳入；schema 直接使用這兩個 API 的模型。讀取 `get_conversation` 取得 `native_mode`／`goal`；使用 `execute_task_command` 或 `send_conversation_message` 的 `text` 與唯一 `client_id` 控制：

| 指令 | RPC／行為 |
| --- | --- |
| `/plan` | 切換原生 Plan，不新增 AI 回合 |
| `/plan 目標` | 原生 Plan 新回合；後續訊息維持 Plan |
| `/default` | Manager 的快捷指令，呼叫原生 settings/update 選擇 Default；不宣稱是 Codex TUI slash |
| `/goal` | goal/get |
| `/goal 目標` | goal/set，使用原文目標 |
| `/goal pause` | goal/set status=paused |
| `/goal resume` | goal/set status=active |
| `/goal clear` | goal/clear |

Plan／Goal 需要 VPS、provider=codex、持續對話，`interactive` 省略時沿用現有自動啟用；明確 false 或其他機器／AI 回 400，不降級為自訂 prompt。`plan_only=true` 保留為持續對話 Plan 的舊 API 別名；既有完整專案的非互動研究／雙 AI planning phase 仍保留自己的用途，不宣稱是本次新增的原生模式。

## Migration 與限制

只新增 `tasks.codex_mode`、`conversations.native_mode`／`goal_json`。舊一般 Task 預設 Direct；已明確為 Plan 的 VPS 持續對話保留 Plan。controller_protocol=3 才接收新的原生 dispatch。部署只重連閒置舊控制器；正在執行的舊控制器保持原回合，待完成後更新，避免中斷 AI。

版本仍固定核對 0.159.2；RPC experimental 欄位可能隨升級變動。沒有 Windows／非互動 exec 的原生模式支援，也未加 Web 原生 Goal editor、budget editor 或 requestUserInput 表單；需要這些原生互動時從 tmux 接手。原生 Goal 可能因工具、模型、用量、預算或自身續行條件停止，即使目標尚未完成；Manager 不私自恢復或判定成功。網頁整體 Task 的等待／交付狀態與原生 Goal 狀態分開顯示。

## 驗證證據

`.venv/bin/python tests/native_modes_smoke.py --live` 使用隔離 DB／暫存 workspace，備份關閉，實際建立三個 Task：

| 模式 | Task ID | 證據 |
| --- | --- | --- |
| Direct | `25ee8f68dc099287` | turn/start mode=default，回傳 DIRECT_NATIVE_OK |
| Plan | `93a74bbe4350b5fb` | turn/start mode=plan、內建 developer instructions，回傳 PLAN_NATIVE_OK，沒有寫入目標檔 |
| Goal | `63e057eaabdd8e10` | 只有 settings/update 與 goal/set 啟動，寫入與 shell 驗證 GOAL_NATIVE_OK，原生狀態 complete |

三個 Task 的獨立 tmux 都驗證存活及關閉；RPC／原生事件／輸出存 `/tmp/ai-manager-native-modes.json`（私人執行紀錄不進 Git）。

另以 `--modes goal --goal-continuation --evidence /tmp/ai-manager-goal-continuation.json` 建立 `48b154c5a7818c62`：每回合只加入一行，原生自動續行直到兩行驗證完成。測試斷言至少兩個 completed turn，Manager 全程未呼叫 turn/start。

`tests/conversation_smoke.py --live` 另驗證首輪重連／steer、兩次追加、Plan 目標與裸模式切換、明確回復 Default、SSH tmux 輸入與關閉。單元／HTTP／MCP 測試覆蓋 mode enum、舊資料、原生事件、Goal pause、未知結果復原、續行與 finalize 競態；前端 smoke 覆蓋模式選項及 payload、桌面／手機與主要既有互動。

專案沒有獨立 lint／typecheck／build 設定；以完整 unittest、Python 編譯、Node 語法檢查、瀏覽器執行及差異檢查驗證。
