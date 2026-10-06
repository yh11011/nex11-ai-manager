# tmux 外部工作紀錄

使用者／h 直接在 tmux 操作 Codex CLI；AI Manager 只接收與展示工作日誌。外部紀錄使用 `ext-<32 位 hex>`，存放於獨立資料表，不是 task、project、草稿或執行佇列。沒有派工、發布、協調、恢復、停止 CLI 的操作；既有任務與專案流程保留。

## 目前使用方式：本機離線

`work_records.py` 是標準 Python 本機工具，不啟動 Codex、不控制 tmux、不讀取登入設定。預設將私人 SQLite 日誌保存在 `~/.openclaw/workspace/work-records/direct-tmux/`（目錄 0700、檔案 0600）。`init`、`append`、`collect`、`show` 都不發送 HTTP，也不呼叫 AI Manager MCP。現有 `recorder.py` 的 local 日誌保持原狀，不自動搬移或匯入。

先由操作者核對自己的 tmux session／數字 window index／pane ID、cwd 及 Codex 對話 UUID，再建立紀錄。以下均為虛構值；替換後執行，不可把其他工作或私人舊日誌當示範資料。

```sh
python3 work_records.py init \
  --id ext-11111111111141118111111111111111 \
  --title '修正範例專案' --cwd /absolute/project \
  --conversation-id 22222222-2222-4222-8222-222222222222 \
  --session h-example --window 0 --pane '%1' \
  --launch-command 'codex resume 22222222-2222-4222-8222-222222222222'
```

可省略 `--id` 產生 UUID；保存回傳 ID，後續使用同一 ID。重試 `init` 時明確傳相同 ID 及 metadata，否則會建立不同紀錄。metadata 不可改寫；工作改用另一對話、cwd 或 tmux 入口時，另建紀錄並以事件記下關聯 ID。session 名稱支援英數、底線、連字號；不支援自訂 tmux socket。啟動命令是操作者填寫的原文，工具不執行它，也不從程序參數推測它。

手動附加完整文字由 stdin 輸入；訊息 ID 由呼叫者保存並重用，避免重複追加。不要將憑證放在提示詞或命令中。

```sh
printf '%s\n' '使用者確認後開始處理。' | python3 work_records.py append \
  ext-11111111111141118111111111111111 --kind event --message-id approval-1
printf '%s\n' '已完成測試，等待管理者驗收。' | python3 work_records.py append \
  ext-11111111111141118111111111111111 --kind status --state blocked --message-id review-1
python3 work_records.py show ext-11111111111141118111111111111111
```

`kind` 為 user、assistant、event、status；status 可用 unknown、running、waiting_input、blocked、completed、failed、interrupted。文字不截斷，按 16,384 字元切段，無單一 60k 日誌限制；狀態說明最多一段，長說明另加 event。`show` 只顯示 metadata、來源游標及最後成功補傳位置，不輸出對話全文。需要檢視全文可在本機以 SQLite 唯讀工具按 `entries.seq` 讀取 `payload`；不要將私人 spool 放進 repo。

## 收集 Codex 0.160.1 文字對話

2026-10-06 實際核對 PATH CLI 為 `codex-cli 0.160.1`，同版本 rollout 有 `session_meta`、`response_item` 的 user／assistant message、`event_msg` 的生命週期事件。本次只檢查版本與結構鍵名，沒有匯入私人原文。回歸 fixture 使用合成內容。

```sh
python3 work_records.py collect ext-11111111111141118111111111111111 \
  --source 2026/10/06/rollout-2026-10-06T12-00-00-22222222-2222-4222-8222-222222222222.jsonl
```

- 只接受 `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` 內明確指定的相對路徑；拒絕絕對路徑、`..`、symlink／hardlink、非一般檔案、錯誤版本、對話 ID／cwd 不符。逐層以 `O_NOFOLLOW` 開啟，不掃描其他 session，不讀 `auth.json`。
- 只保存 user／assistant message 的 input_text／output_text；不保存 developer／system、reasoning、tool input/output、帳戶資訊、world_state。圖片或未知訊息內容會明確失敗，不悄悄丟棄部分訊息。
- `task_started` → running；`task_complete` → waiting_input（只表示本輪結束）；`turn_aborted` → interrupted。completed 必須由操作者明確記錄整項工作完成；沒有新事件時不推測程序仍活著，也不以補傳時間當活動時間。
- 每次最多處理 1,000 完整 JSONL 行，單行最多 32 MiB；超過單行限額會拒絕該批，不截斷。`remaining_bytes` 大於 0 時可以再次 collect；末尾半行必須等 CLI 寫完，不要無限快速重試。
- 來源 inode、已讀 offset、已讀內容 SHA-256 與新段落同交易保存。中斷後重試不重複收集；來源被替換、縮短或已讀部分改寫時拒絕續接。collect 只做單次擷取，可由操作者在回合後重複執行；不安裝 worker／背景監控。
- 本機先對整則文字檢查已知私鑰／API token 特徵，再切段；API 保留同訊息末端掃描狀態，阻擋跨多段、多批特徵。拒絕而非自動遮蔽／改寫全文。此檢查不是通用祕密辨識器：不要在來源貼憑證，明確補傳前仍應確認記錄範圍；未知格式的密鑰不保證被辨識。

## 未來登入後明確補傳

目前維持暫緩登入與離線；不要自動執行下列命令，也不要反覆要求登入。h 確認已有 owner CLI token 且要補傳這一筆時，透過私人環境注入 `AI_MANAGER_RECORDS_TOKEN`，再明確執行：

```sh
python3 work_records.py sync ext-11111111111141118111111111111111 --url https://nex11.me
```

工具不自動登入，不讀 token 設定檔，不追蹤 HTTP redirect；只接受明確 HTTPS origin。缺 token 時在連線前失敗；401／403 等失敗保留已提交本機資料，不循環登入。首次 sync 綁定 origin，避免同一日誌誤送其他伺服器。

先以固定 ID 冪等 PUT 建立 metadata，再核對遠端序號與前綴 SHA-256；只送未確認段落，POST 回覆遺失時，下次由遠端游標續傳。不同內容使用同 ID／seq 回 409，整批回滾。每批最多 64 段，且**實際 UTF-8 JSON request body 不超過 120 KiB**，符合既有公開 `/ai/` 128k 上限；控制字元 JSON escaping 也納入計算。API 額外有 2 MiB body、64 段／批、16,384 字元／段上限。單段最壞 JSON 編碼仍低於 120 KiB。不修改 Nginx 或放寬任何主機限制。

`synchronized=true` 表示該次快照截至 `synced_through` 的內容已確認；後續本機追加會讓 `show` 回報 false。不代表仍持續連線，也不代表 CLI 正在執行。

## API 與畫面

| 介面 | 行為 |
| --- | --- |
| `PUT /ai/api/external-records/{id}` | 建立不可變 metadata；完全相同重送回傳現況 |
| `POST /ai/api/external-records/{id}/entries` | 按 seq 連續追加；同序號只容許完全相同內容 |
| `GET /ai/api/external-records?offset=0&limit=40` | 所有者範圍的分頁列表 |
| `GET /ai/api/external-records/{id}` | 入口、最後來源狀態、收到更新時間及續傳游標 |
| `GET /ai/api/external-records/{id}/entries?after=0&limit=32` | 段落分頁；next_after／has_more |

使用既有 owner cookie／owner CLI bearer token。非 owner、機器 token、已撤銷 token 不可用；目前是單一 owner 產品，owner cookie 與 owner CLI token 共享相同 owner scope。cookie 寫入另需同源 Origin，CSRF 不可省略；輸入未知欄位被拒絕，驗證錯誤不回顯原始敏感內容。

導覽「外部工作紀錄」與一般任務分開，提供標題／目錄／session／對話 ID 搜尋（已載入範圍）、載入更多、詳細 metadata 與完整文字段落。所有命令與訊息用 textContent 顯示；attach 只複製、不執行。來源觀察時間與收到更新時間分開，提醒不是即時連線狀態。按重新整理才更新，不自動輪詢外部紀錄。

現有服務從工作目錄讀 static；因此新導覽以 `/me` 的 `capabilities.external_records` 為開關，舊後端未重啟前保持隱藏，避免顯示無法使用的新入口。這不等於已部署後端。

## 驗證與部署

```sh
AI_MANAGER_DATA="$(mktemp -d /tmp/ai-manager-external-tests.XXXXXX)" .venv/bin/python -m unittest discover -s tests -v
NODE_PATH=/tmp/ai-manager-browser-check/node_modules node tests/frontend_smoke.cjs
```

測試使用隔離 DB、合成 session、TestClient 與 mock API，不能指向正式資料。smoke 截圖包含 `/tmp/ai-manager-external-mobile.png`、`/tmp/ai-manager-external-desktop.png`。

本版不自行重啟服務。由管理者 h 驗收後核對正式執行中任務、租約、工作目錄與提交，再安排既有部署，無須重問 y。只需 `ai-manager-web.service` 啟動時建立獨立新表；scheduler 沒有程式變更，通常不必重啟。新表為 additive migration；不重寫舊 tasks／projects。未重啟前不得聲稱後端功能已部署，部署後仍需 h 核對公開入口與認證功能，不得以實際私人舊日誌驗證上傳。
