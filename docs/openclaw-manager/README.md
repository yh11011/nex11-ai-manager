# OpenClaw 專案管理者

OpenClaw 2026.9.8 以 Discord 收取工作，使用 ChatGPT 登入與 agent 隔離的 Codex 原生執行環境。直接呼叫 Codex／Antigravity。2026-10-05 使用者已將合作方式改為先確認開發計畫，再自主完成範圍內派工、驗證、提交、推送與既有部署；重大變更及高風險例外依工作區 AGENTS.md。

## Codex 版本與 Sol 模型

2026-10-05 核對：外掛 `@openclaw/codex@2026.9.7`／`2026.9.8` 內附 Codex 0.158.0；同一 ChatGPT 憑證使用 0.158.0 呼叫 6.1 Sol 被拒絕，主機 0.160.0 則成功。依使用者選擇另行安裝 0.159.1，透過外掛支援的 `appServer.command` 指定，保留外掛套件原始依賴與主機 Codex。

```sh
npm install --prefix /home/ubuntu/.openclaw/tools/codex-0.159.1 --no-audit --no-fund @openai/codex@0.159.1
openclaw config set plugins.entries.codex.config.appServer.command /home/ubuntu/.openclaw/tools/codex-0.159.1/node_modules/.bin/codex
```

更新 AppArmor 中對應版本的 bubblewrap 路徑後重啟 Gateway。全域與 `main` 預設統一使用 `openai/gpt-6.1-sol`，fallback 為 `openai/gpt-6-sol`。CLI `models set` 只改全域，代理設定可覆蓋它；必須核對兩處。驗收用 Gateway 的新對話、不指定 `--model`，檢查實際回傳模型及 fallbackAttempts；`agent exec` 的獨立成功不足以證明 Discord 使用的 Codex runtime 成功。

## 直接 tmux 紀錄（2026-10-06）

h 直接操作 Codex CLI 的新工作使用專案根目錄 `work_records.py`：獨立私人 SQLite 日誌、長文分段、明確認證補傳及 AI Manager 外部紀錄頁。操作、安全限制、Codex 0.160.1 來源與 128k 公開入口相容性見 [外部工作紀錄](../EXTERNAL_WORK_RECORDS.md)。目前仍只落地，不登入、不連線、不搬移舊日誌；不新增 AI Manager task/project，也不發布／協調派工。管理者 h 驗收後安排部署，本輪不自行重啟服務。

## 既有紀錄介面（保留相容）

`recorder.py` 為 stdio MCP，只公開 `record_work` 與 `read_work`。透過既有受認證 HTTP API 建立／更新專案草稿，從不發布或建立執行任務。草稿的 `idea` 保存帶有 `openclaw-external-work-v1` 標記的工作日誌；狀態只是紀錄，不構成授權。每項工作由 proposed 開始；拒絕更新其他草稿或已發布專案。超過草稿大小限制時明確要求另建續篇。

2026-10-05 使用者選擇暫緩 AI Manager 登入，現用 `OPENCLAW_RECORDS_MODE=local`。紀錄保存於 `~/.openclaw/workspace/work-records`，不發出 AI Manager HTTP 請求；工具回傳 `storage=local`、`synchronized=false`。既有 MCP 仍保持此設定；新直接 tmux 工作依上述獨立外部紀錄流程，在明確要求且完成認證後逐筆補傳，不以移除 local 設定將長對話寫進專案草稿。本機舊紀錄不會自動同步。兩個紀錄工具可自動執行，但不授權任何派工。

使用既有 `client.py` 的裝置登入設定（`~/.config/ai-manager/client.json`），不在此保存憑證。主機內部可使用 `http://127.0.0.1:8170`；人員認證頁仍為 https://nex11.me/ai/#devices 。MCP 啟動命令：

```sh
/home/ubuntu/nex11/ai-manager/.venv/bin/python /home/ubuntu/nex11/ai-manager/docs/openclaw-manager/recorder.py
```

## 工作區與既有環境限制

角色與穩定記憶位於 `~/.openclaw/workspace`。`workspace/AGENTS.md`、`workspace/SOUL.md` 為共用規則來源；其餘身分、使用者與記憶檔為不含私人資料的初始化模板，不可覆蓋既有本機內容。個人資料只在本機維護、不回填 Git。派工 skill 的版本來源為本目錄 `skills/project-manager/SKILL.md`，安裝時複製到工作區。`config.example.json` 為不含憑證的設定範例。專案資料、Codex／Antigravity 個人狀態與 AI Manager 資料不屬於 OpenClaw 重置範圍。

2026-10-05 使用者明確授權 main 完整命令執行權限。OpenClaw 2026.9.8 使用 tools.exec.mode=full（等效 security=full、ask=off），host=gateway；agents.entries.main.tools.exec 同樣設定。主機 approvals 的 agents.main 必須同時為 security=full、ask=off、askFallback=full，不可只關閉 Discord execApprovals 通知。主機文件現存共享 SQLite，由 openclaw approvals CLI 管理，不直接修改資料庫。

Codex app-server 保留 agent home、原有 executable 與 clearEnv，使用官方支援的 mode=yolo、approvalPolicy=never、sandbox=danger-full-access。保留 Discord 使用者白名單、Gateway password 認證與 loopback 綁定、既有網路限制、tools.elevated.enabled=false；不更動全機 AppArmor、sudoers 或 root 權限。完整執行僅使用現有 OS 帳號權限。移除全域 tools.deny 的 write/edit/apply_patch 限制；這些名稱不在 OpenClaw 的 audited safe-deny 清單，保留它們會觸發 Codex restricted native surface，不能只設定 appServer sandbox 就宣稱完整權限。若另有 agent/provider/run 層級的明確限制，仍須逐一核對有效政策。

### 套用與還原

設定範例不包含主機 approvals 資料；部署時先以 openclaw approvals get --gateway --json 匯出 snapshot，保留其 file 內容作為還原檔，僅更新 agents.main 的三個政策欄位，保留 socket、其他代理與 allowlist，使用 openclaw approvals set --gateway --file 匯入。Gateway 使用 openclaw config patch --file 更新；將舊 security/ask 移除，以 mode=full 取代，不混用兩種格式。patch 的省略欄位不會刪除既有值；若原本有上述 tools.deny，須明確移除相應項目，不可誤刪其他有意保留的限制。僅在 deny 完全由這三項組成時，使用 openclaw config unset tools.deny。

本次備份：/home/ubuntu/.openclaw/backups/main-full-20261005T195000Z（私人、不進 Git）。還原主機政策：openclaw approvals set --gateway --file /home/ubuntu/.openclaw/backups/main-full-20261005T195000Z/exec-approvals.json。還原 Gateway 設定：先備份當前設定，再將該備份的 openclaw.json 複製回 /home/ubuntu/.openclaw/openclaw.json，執行 openclaw config validate，等待熱載入；如需重啟先核對執行中工作。整份還原會撤回備份後其他設定修改，須先比較差異。

驗證 openclaw approvals get --gateway --json 的 agent:main effectivePolicy 為 full/off，再執行 tmux -V、tmux list-sessions、codex --version、codex login status、git status；登入僅讀取狀態，不輸出 auth.json 或憑證。app-server 原生權限於下一回合 start/resume/turn 套用，既有執行中回合不強制中斷。下一回合須確認實際環境為 approval_policy=never、sandbox_mode=danger-full-access，而非僅查設定檔。

若 config reload 因 retained Codex work 超過等待期限而失敗，舊 plugin generation 會繼續執行；不得宣稱熱載入成功。先核對現有工作，待該回合結束後從外部終端執行 openclaw plugins reload codex --wait，再做新回合驗收；不要從需要被 reload 的同一 Codex 回合內等待自己的工作結束，也不為此關閉既有 tmux session。

2026-10-06 驗收：main effectivePolicy 為 security=full、ask=off、askFallback=full；新回合原生環境為 never/danger-full-access。五項唯讀命令均成功，未再出現 operator.approvals 阻擋；既有 15 個 tmux session 保留。PATH 的 codex --version 與 appServer.command 可能指向不同安裝，須分別核對，不以 PATH 版本推斷 app-server 版本。

Codex bridge 的未指定工具逾時為 90 秒，且包含等待人工確認。派工 skill 要求每次 exec 明確指定 `timeoutSeconds: 600`，worker 使用 background 啟動；主對話預算為 1800 秒（2026-10-06 使用者授權調整為 30 分鐘）。工具確認最多等待 10 分鐘，超時先核對狀態再重試，不能因為 Discord 卡片仍可見就假定命令仍等待中。

### 插件審批的代理授權修補（2026-10-06）

OpenClaw 2026.9.8 的 synthetic agent dispatch 仍可能繼承已結束 request scope 的 hasCurrentClientAuthority，導致 plugin.approval.request 在派送前回報 Gateway client authority closed。主機套用 `patches/approval-runtime-authority.py`：僅對持有內部 runtime identity 的 synthetic plugin.approval.request／waitDecision，改用 Gateway validateAgentRuntimeApprovalAuthority 即時驗證。保留明確指定的 callback、scoped client、其他方法、原有 caller/context/signal/operator 與插件身分檢查；授權失效或缺少 validator 一律拒絕。

修補器先跑 15 項授權回歸、3 項實際 dispatch resolver 整合檢查及版本形狀核對，再備份並修改單一安裝檔；執行 `sudo python3 docs/openclaw-manager/patches/approval-runtime-authority.py --apply`。不帶 --apply 可驗證修補及 JavaScript 語法。這是本機修補，npm 更新可能覆蓋；不符合指定檔名／程式形狀時停止，重新核對上游版本。備份在 `/usr/lib/node_modules/openclaw/dist/server-plugin-in-process-dispatch-B5twfTO5.mjs.backup-20261006T154627Z`；還原時複製回同名 .mjs 並於無活動工作時重啟 openclaw-gateway。此修補不自動批准、套用或重試先前失敗的 skill 提案。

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
