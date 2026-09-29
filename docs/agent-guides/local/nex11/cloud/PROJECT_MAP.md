# Cloud Drive — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/cloud/PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| 畫面 | `templates/browse.html` | `static/js/app.js`、`static/css` | tests/test_basic.py 與瀏覽器 |
| 上傳、下載、搜尋、搬移 | `app/files.py` | `app/folders.py`、`app/utils.py` | tests/test_basic.py |
| 登入與 JWT | `app/auth.py` | `app/jwt_utils.py`、`app/config.py` | tests/test_basic.py |
| 公開分享 | `app/shares.py` | `schema.sql` | 分享權限、到期與密碼 |
| Google Drive 匯入 | `app/gdrive.py` | `app/config.py` | mock OAuth 與下載 |
| 資料模型與初始化 | `schema.sql` | `app/database.py`、`app/__init__.py` | 暫存資料庫測試 |

## 部署與交付入口

目前 `cloud-drive.service` 從本目錄啟動 gunicorn，公開入口 https://cloud.nex11.me。更新後重啟該服務，檢查登入、列表與測試檔操作。本目錄無獨立 Git 遠端，指引來源由 ai-manager 集中保存。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
