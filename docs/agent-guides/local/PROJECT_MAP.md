# 主機工作區 — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/./PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。現役運行專案全數集中於 `nex11/`，擱置與歷史封存專案集中於 `archive/`。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| NEX11 Portal | `nex11/portal` | — | 進入後讀專案 PROJECT_MAP.md |
| AI Manager | `nex11/ai-manager` | — | 進入後讀專案 PROJECT_MAP.md |
| NEX11 Auth | `nex11/auth` | — | 進入後讀專案 PROJECT_MAP.md |
| Study | `nex11/study` | — | 進入後讀專案 PROJECT_MAP.md |
| Note | `nex11/note` | — | 進入後讀專案 PROJECT_MAP.md |
| Message | `nex11/message` | — | 進入後讀專案 PROJECT_MAP.md |
| NexAlarm | `nex11/NexAlarm` | — | 進入後讀專案 PROJECT_MAP.md |
| Photo Edit MCP | `nex11/photo-edit-mcp` | — | 進入後讀專案 PROJECT_MAP.md |
| DB Manager | `nex11/db-manager` | — | 進入後讀專案 PROJECT_MAP.md |
| 台股研究系統 | `nex11/tw-stock-agent` | `nex11/obsidian-vault`（帳務） | 進入後讀專案 PROJECT_MAP.md |
| 資安學習 RAG 助教 | `nex11/cyber-rag` | — | 進入後讀專案 PROJECT_MAP.md |
| 跨 AI 倒三角協作工作流 | `nex11/ai-workflow` | — | 進入後讀專案 PROJECT_MAP.md |
| 維運巡檢工具 | `nex11/tools` | — | `nex11-registry-sync`、`nex11-git-audit`、`nex11-docs-sync` |
| 擱置與封存專案 | `archive/projects` | `archive/stale-copies`、`archive/data` | 僅封存查閱，非線上服務 |

## 部署與交付入口

此處 AGENTS.md／PROJECT_MAP.md 的版本來源在 `nex11/ai-manager/docs/agent-guides`；以 `sync.py --install` 同步，不提交整個 `/home/ubuntu`。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-12-25：新增 `nex11-docs-sync` 定期同步工具，於 NEX11 Note 建立 `30-Projects/NEX11-Agent與專案文件庫/` 納管 39 份全域與活躍專案 `.md`，並將 `NexAlarm` 與 `tw-stock-agent/openclaw-workspace` 的 `AGENTS.md` 改為繁體中文。
- 2026-12-25：完成全機目錄樹重整：所有現役運行專案（含 `cyber-rag`、`ai-workflow`）集中於 `nex11/`，移除家目錄 18 個歷史軟連結，擱置專案與舊副本統一歸檔至 `archive/`。
- 2026-12-14：新增 `ai-workflow` 跨 AI／跨平台倒三角協作工作流入口，並啟用雙端全域 Hooks、全域設計技能與家目錄 Git 硬封鎖。
- 2026-12-07：新增 NexIME 跨平台離線智慧注音輸入與跨端剪貼簿／詞庫接力專案入口（已封存至 `archive/projects/nex-ime`）。
- 2026-12-03：新增 Cyber-RAG 本地多源資安學習知識庫與 Ollama 助教入口（現位於 `nex11/cyber-rag`，僅限 SSH 通道 `127.0.0.1:8220`）。
- 2026-10-08：新增 DB Manager 獨立 SQLite 管理網站入口，僅限 SSH 通道使用。
- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
