# 主機工作區 — 專案工作守則

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/./AGENTS.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- 本目錄有 Git metadata 但未設定遠端；不可把整個家目錄 git add／push。各獨立儲存庫在自己的根目錄提交。
- 跨專案工作先從地圖選目標；只讀相關專案指引。OpenClaw、工具快取、備份、正式資料及第三方來源不在自有專案指引範圍。
- 全域行為由 ~/.codex/AGENTS.md 提供；本檔不應覆蓋獨立儲存庫的規則。

## 驗證與交付

依目標專案的地圖與驗證命令執行；主機目錄本身沒有統一產品測試。

此處 AGENTS.md／PROJECT_MAP.md 的版本來源在 nex11/ai-manager/docs/agent-guides；以 sync.py 同步，不提交整個 /home/ubuntu。
