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

包含 `/plan`、`/goal`、`/default`、`/status`、`/help`。只有首字元 `/name` token 是指令；網址、多段路徑與普通斜線仍是文字。選單支援上下鍵、Enter、Esc、滑鼠與觸控，保留 IME 組字行為。

一般 Task 第一頁新增 Direct／Plan／Goal 選擇，快速與自訂發布均傳 `codex_mode`；詳情顯示建立模式及 Codex 原生目前狀態。`/plan` 改為原生 mode dispatch，不附加 Manager 規劃規則或 sandbox；裸指令只切換並保留模式，附參數才提交新回合。`/default` 是 Manager 的 Default mode 快捷選擇。`/goal` 對應原生 goal/get/set/clear，Goal 的接續與停止由 Codex 執行。詳見 [原生模式機制、使用方法、限制與真實測試](CODEX_NATIVE_MODES.md)。

HTTP `/tasks/{id}/commands` 接受 text、client_id、confirmed；`/messages`、`/comments` 與 MCP 的 list_commands／execute_task_command／send_conversation_message 共用 registry。既有確認需求仍由後端驗證。

新增欄位為 tasks.codex_mode、conversations.native_mode／goal_json；controller_protocol=3 才接收新 dispatch。舊一般任務預設 Direct，已明確為 Plan 的 VPS 對話保留模式。接收器保存原生 plan 結果與 mode／Goal 事件；原生互動表單目前從 tmux 接手。部署只重連閒置控制器，保留正在執行的回合與 tmux。

## 資料限制

現有 API 沒有 CPU／RAM、精確執行百分比、結構化測試結果、單獨的 Result 欄位或完整 Git commit／備份歷史。Timeline 只呈現實際 events 與 AI 回報的計畫／實作／驗證／部署，不憑空推定做過測試。機器心跳只代表連線狀況；VPS 的 last_seen 是 API 合成時間，不能當成 scheduler 健康證明。CLI 預設模型未保存實際解析結果，顯示「CLI 預設」。

## 驗證

- `.venv/bin/python -m unittest discover -s tests -v`：隔離資料庫、mock AI 命名與外部副作用。
- `.venv/bin/python tests/conversation_smoke.py --live`：隔離 workspace、停用備份；首輪執行中重連與補充、連續兩個後續回合、/plan 目標與裸模式切換、守護檔與目錄不變、明確回復 Default、終端接手及關閉。
- `NODE_PATH=<已安裝 Playwright 的 node_modules> node tests/frontend_smoke.cjs`：所有 API mock；桌面／手機、分類、草稿、Timeline、獨立成果／錯誤、兩次追加訊息、輪詢與最新回覆可見性、指令選單、鍵盤／滑鼠／Esc、未知指令、普通斜線與手機規劃回合。截圖存至 `/tmp/ai-manager-*.png`。
- `.venv/bin/python tests/native_modes_smoke.py --live`：三種原生模式與 tmux；加 `--modes goal --goal-continuation` 驗證原生多回合續行。
- 靜態前端無 package.json、lint／typecheck／build 腳本；以 Node 語法檢查與瀏覽器實際執行驗證。


## 工作生命週期與人工驗收

首頁從左至右顯示「草稿 → 正在執行 → 已完成待審查 → 已審查確認」。
草稿仍是 `projects.status=draft`，沒有把已排隊任務假稱為草稿。
正在執行包含 queued、claimed、running、waiting_quota、upload_pending，以及尚待提交的對話訊息。
已完成待審查包含無錯誤的 waiting_review、waiting_input、delivered；最後一欄只採後端 `human_approved`。
此欄位由明確 approved 事件推導；新訊息、開始、結果、完成、補充、接續或錯誤事件均使舊驗收失效，心跳不影響。
驗收 API 使用單一資料庫交易檢查狀態並記錄事件；interactive 驗收保留 waiting_input，可繼續對話。
歷史已有 approved 事件可直接辨識，無須推測 delivered 或遷移狀態。

左側以來源 cwd（非隔離 execution_cwd）與 machine 作穩定分組鍵，Windows 路徑統一分隔符與大小寫。
資料夾可摺疊，輪詢保留開關狀態；無可識別絕對路徑的任務放入「其他」。
自動標題以短動作／對象詞組為目標，AI 產生 5–10 字，拒絕長句；fallback 優先辨識具體用途、移除口語與背景，限制 10 字並保留完整英文詞。
既有與新建手動標題不改寫，窄卡片單行省略，滑鼠提示與詳細頁保留完整標題。


## 短標題與跨裝置歷史導覽

所有既有任務的列表／詳細 API 額外提供 `display_title`：10 字內原樣顯示，長標題以 task_titles.py 的本機語意規則產生短名稱。
不修改資料庫的 title／prompt、不執行 backfill、不在輪詢呼叫 AI；完整 title 保留在 API、詳細頁與 tooltip，歷史搜尋仍比對完整 title／prompt。
桌面 sidebar 只列 workspace，hover 顯示右側 flyout，click 固定／關閉；可跨間距移入、點擊外部關閉、Esc 關閉並恢復焦點，亦支援鍵盤開啟、完整標題搜尋。
flyout 以 fixed 定位限制於 viewport，內部可捲動；更新保留所選 workspace 與搜尋。

650px 以下採不同資訊架構：首頁只顯示執行／排隊／需處理審查／失敗工作及簡要 machine 狀態。
漢堡選單提供獨立歷史／任務、Projects、Schedules 等分頁，不顯示 desktop sidebar 歷史或 Dashboard 草稿／完成歷史與專案排程摘要。
歷史分頁先選 workspace 再列任務，有返回專案與詳情返回入口；觸控流程不使用 hover／flyout。
