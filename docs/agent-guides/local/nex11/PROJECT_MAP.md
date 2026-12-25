# NEX11 專案集合 — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。本目錄僅保留**現役運行中專案與必要執行期工具**；擱置與已停用專案位於 `/home/ubuntu/archive/`。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| NEX11 Portal | `portal` | — | 專案自己的測試／部署入口 |
| AI Manager | `ai-manager` | `ai-manager-releases` | 專案自己的測試／部署入口 |
| NEX11 Auth | `auth` | — | 專案自己的測試／部署入口 |
| Study | `study` | — | 專案自己的測試／部署入口 |
| Note | `note` | — | 專案自己的測試／部署入口 |
| Message | `message` | — | 專案自己的測試／部署入口 |
| NexAlarm | `NexAlarm` | — | 專案自己的測試／部署入口 |
| Photo Edit MCP | `photo-edit-mcp` | — | 專案自己的測試／部署入口 |
| DB Manager | `db-manager` | — | SSH 本機 SQLite 管理；專案自己的測試／部署入口 |
| 台股研究系統 | `tw-stock-agent` | `obsidian-vault` | 專案自己的測試／部署入口 |
| 資安學習 RAG 助教 | `cyber-rag` | — | SSH 本機 `127.0.0.1:8220` |
| 跨 AI 協作工作流 | `ai-workflow` | — | 全域外掛、Hooks 與 Git Guard |
| 維運巡檢工具 | `tools` | — | `nex11-registry-sync`、`nex11-git-audit` |

## 部署與交付入口

進入目標專案查閱部署段；本層不提供一鍵重啟所有服務。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-12-25：重整為純現役運行專案集合（併入 `cyber-rag`、`ai-workflow`），已停用與擱置專案移至 `/home/ubuntu/archive/`。
- 2026-10-08：新增 DB Manager 獨立 SQLite 管理網站入口，僅限 SSH 通道使用。
- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
