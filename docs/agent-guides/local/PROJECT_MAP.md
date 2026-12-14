# 主機工作區 — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/./PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| AI Manager | `nex11/ai-manager` | — | 進入後讀專案 PROJECT_MAP.md |
| NEX11 Auth | `nex11/auth` | — | 進入後讀專案 PROJECT_MAP.md |
| Cloud Drive | `nex11/cloud` | — | 進入後讀專案 PROJECT_MAP.md |
| CyberLearn | `nex11/cyber` | — | 進入後讀專案 PROJECT_MAP.md |
| Daily | `nex11/daily/Desktop/work/project/daily` | — | 進入後讀專案 PROJECT_MAP.md |
| 中文 × नेपाली | `nex11/mandarin-nepali` | — | 進入後讀專案 PROJECT_MAP.md |
| Study | `nex11/study` | — | 進入後讀專案 PROJECT_MAP.md |
| NexAlarm | `nex11/NexAlarm` | — | 進入後讀專案 PROJECT_MAP.md |
| Word | `nex11/word` | — | 進入後讀專案 PROJECT_MAP.md |
| 台股研究系統 | `tw-stock-agent` | — | 進入後讀專案 PROJECT_MAP.md |
| Dzhanibekov 模擬器 | `dzhanibekov-simulator` | — | 進入後讀專案 PROJECT_MAP.md |
| 占星知識庫與應用 | `astrology-knowledge-base` | — | 進入後讀專案 PROJECT_MAP.md |
| Message Android | `message` | — | 進入後讀專案 PROJECT_MAP.md |
| WhiteHat Lab | `whitehat-lab` | — | 進入後讀專案 PROJECT_MAP.md |
| VPS Manager | `vps-manager` | — | 進入後讀專案 PROJECT_MAP.md |
| DB Manager | `nex11/db-manager` | — | 進入後讀專案 PROJECT_MAP.md |
| 資安學習 RAG 助教 | `cyber-rag` | — | 進入後讀專案 PROJECT_MAP.md |
| A1 Vocabulary 部署套件 | `a1-vocab-prod` | — | 進入後讀專案 PROJECT_MAP.md |
| 活動靜態網站 | `yiuo` | — | 進入後讀專案 PROJECT_MAP.md |
| Obsidian 筆記庫 | `obsidian-vault` | — | 進入後讀專案 PROJECT_MAP.md |
| 跨平台離線智慧輸入與接力 | `nex-ime` | — | 進入後讀專案 PROJECT_MAP.md |
| 跨 AI 倒三角協作工作流 | `ai-workflow` | — | 進入後讀專案 PROJECT_MAP.md |

## 部署與交付入口

此處 AGENTS.md／PROJECT_MAP.md 的版本來源在 nex11/ai-manager/docs/agent-guides；以 sync.py 同步，不提交整個 /home/ubuntu。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-12-14：新增 `ai-workflow` 跨 AI／跨平台倒三角協作工作流入口，並啟用雙端全域 Hooks、全域設計技能與家目錄 Git 硬封鎖。
- 2026-12-07：新增 NexIME 跨平台離線智慧注音輸入與跨端剪貼簿／詞庫接力專案入口（`nex-ime`）。
- 2026-12-03：新增 Cyber-RAG 本地多源資安學習知識庫與 Ollama 助教入口（`cyber-rag`，僅限 SSH 通道 `127.0.0.1:8220`）。
- 2026-10-08：新增 DB Manager 獨立 SQLite 管理網站入口，僅限 SSH 通道使用。
- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
