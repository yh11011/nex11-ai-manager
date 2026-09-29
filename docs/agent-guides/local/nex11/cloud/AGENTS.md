# Cloud Drive — 專案工作守則

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/cloud/AGENTS.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- SQLite 儲存 metadata，實體檔以 UUID 存在 storage/；改顯示名稱不可搬動底層 blob。
- 保留根資料夾不可刪改、分享只指向一個檔案或資料夾、跨帳號隔離及重名處理。
- 登入支援 JWT 與 session；共享使用者 id 不得隨意重編。
- 測試 fixture 已 mock auth 登入，無須啟動正式 auth。OAuth 憑證、client_secret 檔、storage/ 與資料庫不得提交。

## 驗證與交付

`.venv/bin/python -m pytest tests/`；tests/test_basic.py 使用暫存 DB／儲存目錄及 mock 認證。

目前 `cloud-drive.service` 從本目錄啟動 gunicorn，公開入口 https://cloud.nex11.me。更新後重啟該服務，檢查登入、列表與測試檔操作。本目錄無獨立 Git 遠端，指引來源由 ai-manager 集中保存。
