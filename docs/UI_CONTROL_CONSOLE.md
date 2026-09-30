# AI 工作控制台

保留單檔 HTML/CSS/JavaScript、既有建立流程、專案、排程、設定、額度與 SSH 對話接手。沿用 `/tasks`、`/tasks/{id}`、`/events`、`/conversation`、`/machines`、`/projects`、`/schedules`，沒有新增資料表或變更狀態定義；Slash Command 在既有對話表增補回合設定欄位。

## 首頁分類與資料範圍

- 正在執行：tasks.status 為 running／claimed。
- 我的草稿：projects.status 為 draft。草稿保存 title、idea、建立與更新時間；發布後才設定 machine、cwd、presets 並產生工作任務。queued 是已發布待執行的任務，不是草稿。
- 已完成／已交付：delivered；或沒有 error 的 waiting_input（interactive 回合已完成，仍可追加訊息）。新回合開始後回到 running，離開完成分類。
- 三分類依 status 判斷，不以 phase 判定是否完成；phase 顯示在詳細頁。每類先顯示六筆，其他筆數可展開；首頁另保留統計、可展開任務列表、機器及專案排程摘要。
- 任務與專案各受既有 API 最近 200 筆限制，非全歷史統計。草稿沒有 creator 欄位；目前管理 API 只允許 yh owner，因此沿用單一擁有者模型。

## 後續對話與顯示修正

確認既有前端每五秒輪詢，沒有因 waiting_input 停止；後端 queued → turn/start → item/completed → finalizing → idle 的多輪流程在隔離 Codex 實測可正常接收。原回報的每個歷史情境無法逐一重現，不能認定後端一定漏寫。

可驗證的缺陷：對話視窗有高度限制，舊版重繪後沒有捲到最新訊息；純進度 assistant 訊息經 clean_output 後為空字串，也會覆蓋 tasks.output。現在初次開啟、使用者送出及原本閱讀底部時追蹤最新訊息；手動往上讀時保留位置，可點「查看最新回覆」。成果與 error 分開顯示。

後端只用非空實質回覆更新 output，不由訊息內容重設任務生命週期；完成事件若帶有 items，補寫其內容並沿用 client_id 去重。原生 Plan mode 的最終輸出是 type=plan，現已和 agentMessage 一起保存；先前只接收 agentMessage 會漏掉規劃結果。新增每回合 Started 與完成後備份事件，供 Timeline 使用。前端避免重疊 refresh，忽略較舊的詳細頁回應，維持任務切換的一致性。

## 自動標題

一般、preset、interactive 與 MCP 建立均在 db.create_task 統一處理：保留手動標題；省略、null 或空白則呼叫 task_titles.generate_title。使用現有已登入的 Codex CLI，暫存工作目錄、ephemeral、read-only 與 JSON schema，請 AI 濃縮完整描述為 5–10 字具體繁體中文標題。只做命名，不執行使用者描述的工作。

CLI 失敗、超過 30 秒、JSON 無效、長度不符或空泛標題時，使用本機 fallback：移除常見開頭請求語，取第一句前 10 字；空描述才用「未命名工作」。fallback 是截取，不保證語義濃縮或剛好 5 字。AI 命名會使用既有 CLI 額度並讓發布多等待一次短請求。

## Slash Command

`slash_commands.py` 是唯一 registry／parser／dispatcher。每個 Command 定義名稱、描述、參數 schema、handler、context、availability_check 與 requires_confirmation。前端只從 `/commands` 取得選單及提示，最後由後端驗證並執行；不以選單狀態取代真實任務狀態。

第一版包含 `/plan`、`/status`、`/help`。只有首字元的 `/name` token 是指令；支援參數，未知名稱回 400 並列出指令。一般網址、訊息內的斜線、`/tmp/repo` 等多段路徑不當成指令。選單支援上下鍵、Enter 套用、Esc、滑鼠與觸控；IME 組字期間不攔截 Enter。

- 建立任務：`/plan <目標>` 去掉 command token，沿用 tasks.plan_only=1；略過審查與備份。不帶目標的 `/plan` 在輸入介面表示選擇規劃模式，需補目標才能發布。一般與 preset API 也接受 plan_only=true。
- 既有 interactive：`/plan <目標>` 產生帶 command=plan、plan_only=1 的佇列訊息；裸 `/plan` 使用原任務 prompt 為目標。執行中只排隊，等目前回合完成才開新回合，因 turn/steer 不支援 sandbox／模式變更。
- 新回合以 collaborationMode.mode=plan 與 sandboxPolicy.type=readOnly 執行，停用該回合 review／backup，不只傳送原始字串。turn_plan_only 與 phase 記錄實際設定；原任務 base plan_only 不被改寫。下一個一般回合明確恢復原任務的 mode／sandbox，避免 Codex 的 sticky turn settings 汙染後續行為。
- 新建 plan-only 任務的後續回合維持規劃；既有一般任務的單次 `/plan` 不會永久改為規劃任務。Slash `/plan` 目前支援 Codex；非持續對話任務不能藉 comment 切換執行中的權限。
- 一般 Codex runner／Windows agent 的 plan_only 也改用 read-only config，移除 bypass sandbox；保留既有完整專案的雙 AI 規劃工作流程。
- 原生 CLI 收到 plan 時可能顯示「是否實作」對話框；SSH 接手時可按 Esc 關閉，再輸入下一則訊息。網頁下一回合不會自動接受該對話框。
- 接收器保存 type=plan 的權威完成結果；不能用 PlanDelta 拼接或最後一則 commentary 代替它。
- `/status`／`/help` 直接由後端回傳資料，不新增 AI 回合。

HTTP `/tasks/{id}/commands` 接受 text、client_id、confirmed；舊 `/messages`、`/comments` 同樣經後端解析。MCP 新增 list_commands／execute_task_command，既有 send_conversation_message 也遵循相同規則。未來副作用指令須設定 requires_confirmation，後端在缺少 confirmed 時回 409 confirmation_required，前端先顯示確認再 dispatch。

新增指令：在 registry 增加 Command，提供 handler 與 context／可用性檢查，設定參數 schema／確認需求，再新增 API 及瀏覽器回歸案例；前端不需要另寫名稱判斷。

資料庫只做可重複的加欄位遷移：conversation_messages.command／plan_only、conversations.turn_plan_only／controller_protocol。既有資料保留；舊控制器版本不接受 `/plan`，避免將指令用舊流程當普通文字發送。部署重載控制器只重連到既有 app-server，不停止 AI server／tmux、不重送已接受的訊息。

回合設定依據 [OpenAI 官方 App Server 文件](https://learn.chatgpt.com/docs/app-server#turns)，並核對安裝中的 Codex 0.159.2 experimental JSON schema。

## 資料限制

現有 API 沒有 CPU／RAM、精確執行百分比、結構化測試結果、單獨的 Result 欄位或完整 Git commit／備份歷史。Timeline 只呈現實際 events 與 AI 回報的計畫／實作／驗證／部署，不憑空推定做過測試。機器心跳只代表連線狀況；VPS 的 last_seen 是 API 合成時間，不能當成 scheduler 健康證明。CLI 預設模型未保存實際解析結果，顯示「CLI 預設」。

## 驗證

- `.venv/bin/python -m unittest discover -s tests -v`：隔離資料庫、mock AI 命名與外部副作用。
- `.venv/bin/python tests/conversation_smoke.py --live`：隔離 workspace、停用備份；首輪執行中重連與補充、連續兩個後續回合、兩種 /plan、守護檔與目錄不變、回復普通模式、終端接手及關閉。
- `NODE_PATH=<已安裝 Playwright 的 node_modules> node tests/frontend_smoke.cjs`：所有 API mock；桌面／手機、分類、草稿、Timeline、獨立成果／錯誤、兩次追加訊息、輪詢與最新回覆可見性、指令選單、鍵盤／滑鼠／Esc、未知指令、普通斜線與手機規劃回合。截圖存至 `/tmp/ai-manager-*.png`。
- 靜態前端無 package.json、lint／typecheck／build 腳本；以 Node 語法檢查與瀏覽器實際執行驗證。
