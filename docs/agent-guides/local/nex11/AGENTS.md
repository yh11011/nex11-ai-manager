# NEX11 專案集合 — 專案工作守則

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/AGENTS.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- 此目錄是多專案入口；auth、word、daily、study、NexAlarm 等有獨立 Git 根，不能假定上層指引會自動進入它們的 Codex 上下文。
- 共享 auth 的跨服務 JWT／OAuth／API 契約變更先確認所有受影響消費端；服務埠以目前部署為準。
- cloud 與 mandarin-nepali 目前沒有獨立遠端，其指引由 ai-manager 集中版本控制。

## 驗證與交付

只執行受影響專案的驗證，跨服務契約變更才擴大。

進入目標專案查閱部署段；本層不提供一鍵重啟所有服務。
