# AI Manager — 專案工作守則

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- API 模型與路由放 server.py；SQL 與狀態轉移放 db.py；工作流程放 workflows.py；執行邏輯放 runner.py／agent.py。
- Python 使用四空格、snake_case，配合現有風格。任務狀態、復原、認證、備份改動須有針對性回歸測試。
- 使用 unittest、TestClient、mock 及暫存資料庫；AI_MANAGER_DATA 不得指向正式資料做測試。
- 備份範圍變更先核對 backup.py 排除規則；認證環境檔、機器 token 與 data/ 不進 Git。

## 桌面任務指派偏好

- 使用者要求在電腦上的 Codex 執行工作時，透過 AI Manager MCP 建立一般任務，指定桌面端機器與該電腦的本機工作目錄，由桌面應用程式自行領取執行。
- 先用 MCP 查詢機器與工作環境；本機路徑未確認時，不以 VPS 路徑代替或自行假定。MCP 能力不可用時明確回報，不擅自改成直接寫資料庫或啟動臨時監督程序。
- 不以 VPS 父任務加桌面子工作取代使用者指定的桌面單機任務；跨機器子工作只用於確實需要 VPS 與桌面分段處理的工作。

## 驗證與交付

`.venv/bin/python -m unittest discover -s tests -v`。指引工具改動執行 `python3 docs/agent-guides/validate.py` 與 `python3 docs/agent-guides/sync.py --check`。

正式入口 https://nex11.me/ai/；模板在 deploy/，網頁服務由 systemd 指向 `/home/ubuntu/nex11/ai-manager-releases/` 獨立已提交版本，排程服務工作目錄為本專案。程式部署按影響重啟 `ai-manager-web.service` 或 `ai-manager-scheduler.service`，先檢查執行中任務與租約，再驗證服務及頁面。純指引變更不重啟。
