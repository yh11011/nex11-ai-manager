# OpenClaw 專案管理者

OpenClaw 2026.9.8 以 Discord 收取工作，使用 ChatGPT 登入與 agent 隔離的 Codex 原生執行環境。直接呼叫 Codex／Antigravity。2026-10-05 使用者已將合作方式改為先確認開發計畫，再自主完成範圍內派工、驗證、提交、推送與既有部署；重大變更及高風險例外依工作區 AGENTS.md。

## Codex 版本與 Sol 模型

2026-10-05 核對：外掛 `@openclaw/codex@2026.9.7`／`2026.9.8` 內附 Codex 0.158.0；同一 ChatGPT 憑證使用 0.158.0 呼叫 6.1 Sol 被拒絕，主機 0.160.0 則成功。依使用者選擇另行安裝 0.159.1，透過外掛支援的 `appServer.command` 指定，保留外掛套件原始依賴與主機 Codex。

```sh
npm install --prefix /home/ubuntu/.openclaw/tools/codex-0.159.1 --no-audit --no-fund @openai/codex@0.159.1
openclaw config set plugins.entries.codex.config.appServer.command /home/ubuntu/.openclaw/tools/codex-0.159.1/node_modules/.bin/codex
```

更新 AppArmor 中對應版本的 bubblewrap 路徑後重啟 Gateway。全域與 `main` 預設統一使用 `openai/gpt-6.1-sol`，fallback 為 `openai/gpt-6-sol`。CLI `models set` 只改全域，代理設定可覆蓋它；必須核對兩處。驗收用 Gateway 的新對話、不指定 `--model`，檢查實際回傳模型及 fallbackAttempts；`agent exec` 的獨立成功不足以證明 Discord 使用的 Codex runtime 成功。

## 紀錄介面

`recorder.py` 為 stdio MCP，只公開 `record_work` 與 `read_work`。透過既有受認證 HTTP API 建立／更新專案草稿，從不發布或建立執行任務。草稿的 `idea` 保存帶有 `openclaw-external-work-v1` 標記的工作日誌；狀態只是紀錄，不構成授權。每項工作由 proposed 開始；拒絕更新其他草稿或已發布專案。超過草稿大小限制時明確要求另建續篇。

2026-10-05 使用者選擇暫緩 AI Manager 登入，現用 `OPENCLAW_RECORDS_MODE=local`。紀錄保存於 `~/.openclaw/workspace/work-records`，不發出 AI Manager HTTP 請求；工具回傳 `storage=local`、`synchronized=false`。未來完成既有裝置登入並驗證後，才移除此環境設定切換遠端；本機舊紀錄不會自動同步。兩個紀錄工具可自動執行，但不授權任何派工。

使用既有 `client.py` 的裝置登入設定（`~/.config/ai-manager/client.json`），不在此保存憑證。主機內部可使用 `http://127.0.0.1:8170`；人員認證頁仍為 https://nex11.me/ai/#devices 。MCP 啟動命令：

```sh
/home/ubuntu/nex11/ai-manager/.venv/bin/python /home/ubuntu/nex11/ai-manager/docs/openclaw-manager/recorder.py
```

## 工作區與既有環境限制

角色與穩定記憶位於 `~/.openclaw/workspace`。`workspace/AGENTS.md`、`workspace/SOUL.md` 為共用規則來源；其餘身分、使用者與記憶檔為不含私人資料的初始化模板，不可覆蓋既有本機內容。個人資料只在本機維護、不回填 Git。派工 skill 的版本來源為本目錄 `skills/project-manager/SKILL.md`，安裝時複製到工作區。`config.example.json` 為不含憑證的設定範例。專案資料、Codex／Antigravity 個人狀態與 AI Manager 資料不屬於 OpenClaw 重置範圍。

以下是先前的環境配置紀錄，不是新的逐項請示政策；技能安裝不代表已重新核實或調整所有執行權限。高層授權已更新，實際工具仍可能要求確認，交由管理者執行前查核並提出必要設定方案，不宣稱兩者已一致。

Codex app-server 使用 agent home，native sandbox 為 read-only，approvalPolicy 為 on-request、reviewer 為 user；Gateway exec 採 allowlist 且 ask on-miss，只有 `/usr/bin/` 下的 cat、ls、head、tail、pwd 預先允許，其他命令需人工確認，無確認時拒絕。本次未更改命令執行允許清單；未來調整需具體查核並依安全權限規則確認。Discord 私訊提供人工確認。技能清單見下方「管理者技能」；關閉自主 skill workshop、dreaming 與 heartbeat。不預設外部 embedding API；穩定記憶先使用文件，按需讀取。

停用管理者的直接 write、edit、apply_patch 工具，避免 Gateway 檔案工具繞過原生沙箱。在上述限制仍有效時，自行修改需透過可用的 Gateway 命令及其實際確認流程；本機工作紀錄僅由上述限定用途的 MCP 工具寫入。

Codex bridge 的未指定工具逾時為 90 秒，且包含等待人工確認。派工 skill 要求每次 exec 明確指定 `timeoutSeconds: 600`，worker 使用 background 啟動；主對話預算為 900 秒。工具確認最多等待 10 分鐘，超時先核對狀態再重試，不能因為 Discord 卡片仍可見就假定命令仍等待中。

上下文使用 Codex 原生壓縮，任務各自建立 worker 對話。管理者依專案地圖按需載入，不預先合併各專案指令。不得將壓縮摘要或 AI Manager 紀錄當作新工作的授權。

Ubuntu 的全域 `kernel.apparmor_restrict_unprivileged_userns=1` 保持啟用。本機 `codex-bwrap.apparmor` 僅為已核對的管理者／worker Codex bubblewrap 路徑允許 user namespace，安裝於 `/etc/apparmor.d/openclaw-codex-bwrap`。更新 CLI 後如二進位路徑改變，重新核對再修正該檔；不以關閉全域限制或停用沙箱解決。

## 驗證

```sh
.venv/bin/python -m unittest discover -s tests -p test_openclaw_recorder.py -v
openclaw config validate
openclaw skills list
openclaw mcp doctor work-records --probe
openclaw health
```

實際派工測試只用隔離臨時專案；驗證未確認計畫不啟動、計畫確認後範圍內不逐項重問，並查核互動式 tmux、追加訊息辨識、結果及紀錄。這輪文件更新未啟動 worker 或測試實際佇列；正式 Discord 載入與環境能力仍需驗證。

## 管理者技能

2026-10-05 依使用者要求維持五個可見技能：project-manager、worker-handoff、cloudflare-release-planning、github、tmux。前兩個負責工作管理與官方文件導向的派工溝通，Cloudflare 技能只負責規劃與驗收；完整部署、Wrangler、瀏覽器等實作技能留給 worker 按需使用。

版本來源為本目錄 `skills/`，完整複製各技能目錄（含 references）至 `~/.openclaw/workspace/skills/`，並以 OpenClaw config set 更新 `agents.defaults.skills`，保留其他設定。不可覆蓋私人身分、記憶或工作日誌。驗證 config validate、skills --agent main --json list 及 health；模型可見不等於每回合都讀取，現有對話須以實際技能快照為準。

提示詞以官方文件與本機 help 為依據，記錄查核日期及適用版本；新版本／工具或操作失敗再查。此次查核 Codex 0.160.0、agy 1.2.17 的互動與續接入口，未將 help 成功描述為登入或完整派工測試通過。

本次安裝驗證：三個工作區技能格式通過、安裝副本與來源一致、相對引用存在，OpenClaw config validate 與 health 通過，main 清單確認五個技能 eligible/modelVisible 均為 true，設定熱載入無需重啟。全域 sync.py --check 通過；validate.py 在既有台股專案路徑別名（/home/ubuntu/tw-stock-agent 與 /home/ubuntu/nex11/tw-stock-agent）處拋出 ValueError，未改動該跨專案工具。未執行真實 worker 派工或外部部署。
