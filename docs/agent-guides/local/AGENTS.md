# 主機工作區 — 專案工作守則

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/./AGENTS.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步。

開工先讀同目錄的 `PROJECT_MAP.md` 依功能入口定位；全域合作原則與硬防線由 `ai-workflow`（`~/.gemini/AGENTS.md` ／ `~/.codex/AGENTS.md`）管理。

## 特殊邊界

- 跨專案工作先從地圖選目標，只讀相關專案指引；OpenClaw、工具快取、備份、正式資料及第三方來源不在自有專案指引範圍。
- 本目錄的 Git 提交／推送已由 `.git/hooks/pre-commit` 硬性封鎖；各獨立儲存庫在自己的根目錄提交。
