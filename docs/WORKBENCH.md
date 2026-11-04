# Codex 統籌工作台

在「Projects／專案」輸入目標、驗收標準及 VPS 工作專案，按「啟動 Codex 統籌」。主對話由 Codex 維持；各階段可選 Codex 或 Antigravity。對話上方可切換主對話與階段工作，查看實際選用模型、強度及送達狀態。

簡單工作允許直接執行，由統籌檢查證據後完成；較複雜工作須先規劃、接受計畫、執行及審查。不是每個任務都固定使用兩個 AI。每階段最多重試兩次、審查修正最多兩輪、總階段最多 50 個。模型選擇限於該機器的能力清單，明確設定優先。

Codex 使用既有 App Server；Antigravity 使用 ACP v1（已實測 1.5.0），沿用本機登入。模型、思考強度及模式須由原生設定回報確認，不靜默退回其他模型。Antigravity 補充要求在下一回合送入，權限請求及 `elicitation/create` 表單可於網頁回答。請求綁定連線，過期／送達不明不重送；原始 thought chunks 不保存。一般非工作台任務仍用原 CLI 執行路徑。

VPS 為預設。必須使用電腦的步驟（例如 ADB 實機測試）仍由既有 desktop_dispatch 流程處理；保留來源 commit、租約及成果回傳機制。新版桌面代理每 15 分鐘回報本機模型能力，舊版未回報時不推測可用模型。

## 停止與接手

「停止整個工作」停止派工、取消排隊訊息、要求執行中的回合停止並取消桌面步驟。恢復只喚醒統籌核對現況，不直接重跑原步驟。程序失聯時保留不確定性；存活程序未核對前不釋放工作目錄鎖。

Codex 保留既有 tmux／同一 App Server 對話。Antigravity 需先停止工作台並等待原程序退出，再按「以 tmux 接手同一對話」；控制權及目錄鎖保留在終端。離開 Antigravity 後按「交回網頁」，再恢復統籌。返回後須核對對話及實際檔案，不能把舊成果當成人工接手後的最新結果。

工作台在統籌完成後保留歷史，人工驗收仍是獨立動作。舊階段交棒後不接受追加指令；改向主對話提出後續要求。

## 接口與資料

- `POST /ai/api/workbenches`：title、idea、acceptance、cwd，原子建立專案與 Codex 統籌對話。
- `POST /ai/api/workbenches/{project_id}/{stop|resume}`：控制整體接力。
- `GET /ai/api/tasks/{task_id}/workbench`：工作台、階段、決策及補充訊息狀態。
- `POST /ai/api/tasks/{task_id}/workbench-message`：text、client_id，供 Antigravity 追加回合；Codex 沿用原 messages 接口。
- `POST /ai/api/tasks/{task_id}/workbench-requests/{request_id}/answer`：result，僅接受原請求選項或通過 schema 驗證的回答。
- `POST /ai/api/tasks/{task_id}/workbench-terminal/{takeover|return}`：終端控制權移轉。
- `POST /ai/api/desktop/model-capabilities`：機器認證下回報本機 Codex、Antigravity 模型與強度。

新增 workbenches、workbench_inputs、workbench_requests；階段、決策與操作去重沿用 project_stages／project_decisions／project_operations。通知與版本游標在同一交易保存。統籌目錄位於 AI_MANAGER_DATA/coordinators，沿用 data 排除規則，不改備份範圍。

`workbench.py inspect/decide --task TASK_ID` 是給本機統籌的工具；不是對外公開派工接口。決策模型與執行器分離，未來可替換為低 token 選擇器；jov 方案尚未導入。原生用量可取得時保留於事件，不推估缺失用量。

## 驗證

- `.venv/bin/python -m unittest discover -s tests -v`
- `NODE_PATH=/home/ubuntu/nex11/word/node_modules node tests/workbench_smoke.cjs`
- `NODE_PATH=/home/ubuntu/nex11/word/node_modules node tests/frontend_smoke.cjs`
- `.venv/bin/python tests/antigravity_runtime_smoke.py --live`：隔離資料驗證 ACP 設定、串流、追加回合、原生提問回答及同一對話續接。
- `AI_MANAGER_CODEX_BIN=<固定CLI> .venv/bin/python tests/workbench_runtime_smoke.py --live`：隔離資料、工作目錄與無備份 worker，驗證真實統籌派工、交棒及完成。

上線前確認活動任務、租約、服務來源版本及共用工作目錄的其他變更。新版入口僅在後端 `/me` 宣告 workbench 能力後顯示，避免舊後端提前露出新操作。

參考：[Codex App Server](https://learn.chatgpt.com/docs/app-server)、[Antigravity ACP](https://antigravity.google/docs/cli/acp/)、[ACP v1](https://agentclientprotocol.com/protocol/v1/initialization)。
