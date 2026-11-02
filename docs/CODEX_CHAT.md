# Codex 任務即時對話

所有頁面共用 Codex 桌面版風格的配色、導覽、字級、表單與卡片，包含首頁、歷史、任務建立、專案、排程、用量、設定、裝置與登入頁。所有任務內頁使用中央紀錄、底部輸入框與可開關的任務資訊側欄。

VPS Codex 持續對話保留原生即時串流與回合設定；一般任務、其他 AI 與 Windows 任務以既有輪詢呈現要求、補充、進度、成果與錯誤，沿用原補充要求 API，不顯示不支援的回合設定或建立對話串流。

## 畫面與操作

- 中央為連續對話，底部固定輸入框。Enter 送出、Shift+Enter 換行；中文輸入法組字不會送出。
- 模型、推理強度與 Direct／Plan／Goal 位於輸入框工具列。設定在空閒邊界套用；執行中顯示「下一回合套用」。送訊息前先等待設定保存。
- AI 回覆逐段呈現；命令、工具進度、工作計畫與檔案修改可展開。Markdown 使用 DOM 安全呈現，程式碼可複製，不執行回覆中的 HTML。
- AI 問題可選答案或自行輸入；不預選、不自動提交。核准請求遵守 Codex 提供的選項；權限核准僅能允許原請求的範圍。
- 停止按鈕停止目前回合並保留已生成內容。關閉整個對話、恢復、人工驗收、備份、成果與 SSH 接手位於「任務資訊」。
- 左側導覽可收合，手機使用抽屜。閱讀舊訊息時不搶捲動，可按「回到最新訊息」。
- 網頁與終端共用同一個 Codex thread；關閉瀏覽器不會停止 VPS 任務。

## 接口與持久化

`GET /ai/api/tasks/{task_id}/conversation` 包含既有狀態及 messages，並增加 items、requests、cursor、pending_settings、applied_settings。

`GET /ai/api/tasks/{task_id}/conversation/stream?after={cursor}` 使用 SSE：

- cursor 為 0 時，先發 `snapshot`（items、requests、messages、cursor）。快照和 cursor 在同一個 SQLite 讀取交易取得。
- `update` 包含 item、delta、request、settings 或 state。持久事件帶遞增 `id`；state 為目前狀態投影，沒有事件 ID。
- 重連取 query cursor 與 `Last-Event-ID` 較大值補讀；客戶端忽略已套用事件。完成 item 校正增量文字，重複完成通知不新增事件。
- 每 15 秒 heartbeat 並重新驗證登入；認證失效發 `auth-expired`。所有讀寫接口沿用 owner 驗證與瀏覽器來源限制。
- 禁止代理緩衝及快取，使用 `X-Accel-Buffering: no`。

`POST /ai/api/tasks/{task_id}/conversation/requests/{request_id}/answer` 接收 `{ "result": ... }`。提問使用 Codex 原生 answers 格式；命令／檔案核准使用 decision；權限核准使用 accept／decline，伺服器轉換成原請求權限；MCP elicitation 使用 action／content。

`PUT /ai/api/tasks/{task_id}/conversation/settings` 接收 model（nullable）、effort（nullable）與 mode（direct／plan／goal）。可用清單存在時檢查模型與推理強度；RPC 拒絕設定時保留可用對話並回報錯誤。切換離開仍活動的 Goal 時，在空閒邊界先暫停 Goal。

新增 conversation_items、conversation_events、conversation_requests 及 conversations 的設定欄位，採新增式 migration。資料仍存於 AI_MANAGER_DATA；不改備份範圍，不加入 Git。

## 復原與請求狀態

提問依 pending → answered → sending → sent → resolved 處理。回答 ID 可重送相同內容，但不重送 Codex RPC。連線、回合或對話失效時標為 expired；送出失敗且結果不明時標為 uncertain，不自動重試。

互動請求綁定 task、thread、turn 與控制器連線。終端回答後收到 serverRequest/resolved，網頁移除舊問題。快照與串流不包含回答內容；控制器送出回答後清除暫存 response。

CONTROLLER_PROTOCOL 7 使用既有 idle 邊界升級機制，運行中控制器不被重啟。舊對話從 Codex 歷史重建 items；已接受的回合不重新執行。模型內部原始思考不作為對話項目保存或顯示。

## 驗證

- `.venv/bin/python -m unittest discover -s tests -v`：含 tests/test_chat_stream.py 的串流、真實 HTTP SSE、重連、請求回答、設定競態與認證回歸；全部使用暫存資料與 mock AI。
- `NODE_PATH=/home/ubuntu/nex11/word/node_modules node tests/frontend_smoke.cjs`：隔離 API 與 EventSource，驗證桌面／手機、串流、提問、Markdown 安全、鍵盤與既有流程。截圖寫入 /tmp/ai-manager-chat-desktop.png 與 /tmp/ai-manager-chat-mobile.png。
- `.venv/bin/python tests/chat_runtime_smoke.py --live`：選用真實 Codex 與既有 CLI 登入，僅使用暫存資料／工作目錄，確認回合結束前收到增量、Plan 提問可由控制器回答，以及 thread 保留。無正式任務或 GitHub 備份副作用。

## 訊息送達與待回答提醒

每則使用者訊息保留 Manager 接收、提交中、Codex 接受、失敗或結果不確定的標示，與原生 userMessage 合併後仍顯示。`dispatch_kind` 記錄 `start`／`steer`／`control`，`accepted_at` 記錄取得接受證據的時間；舊資料缺值時不推測。RPC 回應或帶有訊息識別碼的歷史只證明接受，不代表理解或完成。結果不明不自動重送；控制器重連會重新核對歷史。

回答卡片經 answered／sending／sent 持續顯示傳遞狀態，resolved／expired 收合保留紀錄，uncertain 保留待確認提示。resolved 表示 Codex 已結束提問，可能由終端處理，不宣稱一定是網頁答案被採用。狀態轉移不得覆蓋已結束的提問；回答 API 回傳 `cursor`，避免舊輪詢或晚到事件讓已回答問題重新變成待回答。答案內容不加入快照或事件。

任務頁固定顯示待回答／待確認提示與跳轉；列表及首頁提供 `pending_request_count`、`uncertain_request_count`、`uncertain_message_count`。第一版只有站內提醒，關閉網頁不發送通知。

訊息新增／變更以資料庫 trigger 寫入同交易的 `message` 事件；對話狀態變更以 `invalidate` 事件推進版本，涵蓋閒置升級前的舊控制器。快照包含同一讀取交易內的對話狀態與 cursor；state 投影亦帶 cursor，前端拒絕舊投影，但不因此跳過尚未接收的 item 事件。具名 `heartbeat` 每 15 秒更新連線標示，45 秒未收到更新提示資訊可能過期；連線狀態與工作狀態分開。

Controller protocol 6 沿用閒置邊界更新。對話 app-server 與 tmux 可用 `AI_MANAGER_CODEX_BIN` 指定獨立 CLI，避免全域升級破壞固定的 0.159.2 協定；未設定仍使用 PATH 的 codex。部署模板指定：

```sh
npm install --prefix /home/ubuntu/.local/share/ai-manager/codex-0.159.2 --no-audit --no-fund --ignore-scripts @openai/codex@0.159.2
```

安裝後先以 `AI_MANAGER_CODEX_BIN=/home/ubuntu/.local/share/ai-manager/codex-0.159.2/node_modules/.bin/codex .venv/bin/python tests/chat_runtime_smoke.py --live` 驗證隔離工作目錄的追加訊息、控制器重連及 Plan 提問回答，再依既有服務部署流程設定同名環境變數。全域 CLI 與一般批次任務不切換版本。

## 傳送前的設定確認與任務草稿

設定保存失敗時阻止訊息送出，保留選擇與原文並提供「重試保存設定」；保存成功後仍由使用者送出，不自動執行先前被擋住的訊息。等待設定時鎖定按送出當下的文字，後續輸入不會被混入該次要求或被較慢的成功回應清掉。

草稿、設定保存佇列、送出狀態與訊息重試編號依任務區隔；切換任務載入期間停用舊輸入框，避免對著舊畫面送到新任務。等待設定期間離開頁面會保留草稿並取消尚未發出的送出；已發出的請求仍等待回應，但不干擾另一個任務的文字或詳情載入。相同任務、相同文字的失敗重試沿用 client_id。

以上草稿與尚未確認的送出編號只留在目前頁面的記憶體，切換任務可保留，整頁重新整理或關閉頁面不保留。已被 Manager 接收的訊息仍由後端持久保存。沒有將輸入內容寫入 localStorage。

驗證：`NODE_PATH=/home/ubuntu/nex11/word/node_modules node tests/chat_submission_smoke.cjs`，隔離模擬設定失敗、慢速保存／傳送、跨任務切換與重試；不寫正式任務。可設定 `AI_MANAGER_SMOKE_ORIGIN=https://nex11.me` 驗證公開版靜態介面，API 仍全部攔截模擬。

## 已確認的模型切換與 Skills 側欄

輸入框的「模型切換時機」可選下回合或立即停止並接續；設定頁可儲存全站單一 owner 的預設，預設為 `next_turn`。`GET/PUT /ai/api/preferences` 讀寫 `model_switch_default`（`next_turn`／`immediate`）。對話設定 PUT 增加同值的 `apply_when`；省略時使用儲存的預設。設定保存只表示 Manager 收到，實際生效以 Codex 設定回報為準。

模型設定使用唯一 request_id，持久記錄 queued／interrupting／applying／applied／failed 與錯誤；快速重選相同值也不能讓舊回應清掉新要求。`thread/settings/update` 的空回應只代表接收，控制器最多等待十秒，以 `thread/settings/updated` 的實際模型、推理強度及協作模式核對；同值重送可沿用本次連線已確認的設定。初次連線與復原從 thread/start／resume 回應取得實際設定，applied_settings 增加 source=codex 與 verified_at。

待切換或切換失敗期間，新訊息保留在佇列，不 steer 到舊模型；下一回合明確傳入 model、effort 與 collaborationMode。立即切換先中斷目前回合，確認新設定後才接續；已有待送訊息時使用那些訊息，否則新增一則不重複既有操作的接續要求。Goal 使用原生 /goal resume，不替換既有目標。使用者另外按停止會取消自動接續。失敗保留選擇和錯誤，可在網頁重試，沒有靜默退回舊模型。控制器 protocol 7 仍僅在閒置時升級。

右側「任務資訊／Skills」的頂部提供使用證據。`conversation_skills.py` 只根據成功且具 read commandAction 的 SKILL.md 讀取紀錄，或 userMessage 中結構化 skill 載入項目推導；不把模型自述、可用清單、搜尋或失敗命令視為使用。可能隱藏讀取失敗的 shell 串接命令也不採計。這是可觀測到的指引讀取／載入，不保證涵蓋所有 skill 使用。

對話快照增加 skills；即時 skill_usage 事件與原始 item 同交易保存。側欄按路徑分組，保留回合及證據連結，重連由既有 items 重建，沒有掃描或執行紀錄中的檔案路徑。舊對話有相符的工具紀錄也能呈現；沒有證據時不推測。模型清單與配額查詢使用服務指定的 AI_MANAGER_CODEX_BIN，避免與對話執行器版本不同。

額外驗證：tests/test_conversation_skills.py、tests/test_chat_stream.py 覆蓋證據去重、錯誤與新舊設定競態；frontend_smoke.cjs 覆蓋切換時機、預設保存、未確認提示、側欄與手機。`AI_MANAGER_CODEX_BIN=<固定 CLI> .venv/bin/python tests/model_switch_runtime_smoke.py --live` 在隔離工作目錄以兩個模型實際切換，核對 rollout 的 turn_context.model、立即接續只發生一次，並驗證 skill 讀取及重連保留。

介面依固定 0.159.2 產生的 JSON Schema 與實測確認；[官方 App Server 說明](https://learn.chatgpt.com/docs/app-server) 提供 skills 載入與事件背景。
