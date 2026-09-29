# VPS Manager — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/vps-manager/PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| 儀表板 | `src/app/dashboard.tsx` | `src/app/page.tsx` | npm test；npm run build |
| API 與管理操作 | `src/app/api` | `src/lib/auth.ts`、`src/lib/auth-security.ts`、`src/lib/audit.ts` | auth、audit 測試 |
| 採集與警報 | `src/collector/worker.ts` | `src/lib/collector.ts`、`src/lib/alerts.ts`、`src/lib/notifications.ts` | alerts、notifications 測試 |
| 資料、設定及回復 | `src/lib/db.ts` | `src/lib/settings.ts`、`scripts/backup-db.ts`、`scripts/restore-db.ts` | backup／restore 隔離驗證 |
| 部署及驗收 | `deploy` | `scripts/commercial-acceptance.sh`、`README.md` | npm run acceptance |

## 部署與交付入口

目前 vps-manager-web.service 與 vps-manager-collector.service 使用本目錄；公開入口 https://monitor.nex11.me。建置後按影響重啟對應服務並檢查健康及未登入權限。本目錄指引由 ai-manager 集中保存。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
