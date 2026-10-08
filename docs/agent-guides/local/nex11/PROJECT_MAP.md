# NEX11 專案集合 — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| AI Manager | `ai-manager` | — | 專案自己的測試／部署入口 |
| NEX11 Auth | `auth` | — | 專案自己的測試／部署入口 |
| Cloud Drive | `cloud` | — | 專案自己的測試／部署入口 |
| CyberLearn | `cyber` | — | 專案自己的測試／部署入口 |
| Daily | `daily/Desktop/work/project/daily` | — | 專案自己的測試／部署入口 |
| 中文 × नेपाली | `mandarin-nepali` | — | 專案自己的測試／部署入口 |
| Study | `study` | — | 專案自己的測試／部署入口 |
| NexAlarm | `NexAlarm` | — | 專案自己的測試／部署入口 |
| Word | `word` | — | 專案自己的測試／部署入口 |
| DB Manager | `db-manager` | — | SSH 本機 SQLite 管理；專案自己的測試／部署入口 |

## 部署與交付入口

進入目標專案查閱部署段；本層不提供一鍵重啟所有服務。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-10-08：新增 DB Manager 獨立 SQLite 管理網站入口，僅限 SSH 通道使用。
- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
