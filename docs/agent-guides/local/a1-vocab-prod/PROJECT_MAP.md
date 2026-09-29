# A1 Vocabulary 部署套件 — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/a1-vocab-prod/PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| 容器服務與端口 | `docker-compose.yml` | `README.md` | docker compose config --quiet |
| 更新部署 | `deploy.sh` | `docker-compose.yml` | compose ps 與健康檢查 |
| 備份 | `scripts/host-backup.sh` | `README.md` | 隔離目錄檢查備份內容 |
| 監控 | `monitor.sh` | `swap-setup.sh` | 先讀腳本，避免調整主機 swap |

## 部署與交付入口

既有入口 deploy.sh；先確認此套件仍是欲更新的 compose project，再更新既有服務，保留 volumes。主機指引由 ai-manager 集中保存。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
