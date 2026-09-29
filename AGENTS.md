# AI Manager — 專案工作守則

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- API 模型與路由放 server.py；SQL 與狀態轉移放 db.py；工作流程放 workflows.py；執行邏輯放 runner.py／agent.py。
- Python 使用四空格、snake_case，配合現有風格。任務狀態、復原、認證、備份改動須有針對性回歸測試。
- 使用 unittest、TestClient、mock 及暫存資料庫；AI_MANAGER_DATA 不得指向正式資料做測試。
- 備份範圍變更先核對 backup.py 排除規則；認證環境檔、機器 token 與 data/ 不進 Git。

## 驗證與交付

`.venv/bin/python -m unittest discover -s tests -v`。指引工具改動執行 `python3 docs/agent-guides/validate.py` 與 `python3 docs/agent-guides/sync.py --check`。

正式入口 https://nex11.me/ai/；模板在 deploy/，目前服務工作目錄為本專案。程式部署按影響重啟 `ai-manager-web.service` 或 `ai-manager-scheduler.service`，先檢查執行中任務與租約，再驗證服務及頁面。純指引變更不重啟。
