# VPS Manager — 專案工作守則

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/vps-manager/AGENTS.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- 管理 API 可影響真實 VPS；權限、稽核及維護 gate 不可繞過。
- 測試禁止重啟真實服務、變更主機設定或寄出實際通知；使用 mock。
- 還原資料先核對停止程序與備份，不能為了測試覆寫正式 DB。

## 驗證與交付

`npm test`、`npm run build`；acceptance 含部署健康與備份回復，先閱讀 scripts/commercial-acceptance.sh 確認副作用及環境。

目前 vps-manager-web.service 與 vps-manager-collector.service 使用本目錄；公開入口 https://monitor.nex11.me。建置後按影響重啟對應服務並檢查健康及未登入權限。本目錄指引由 ai-manager 集中保存。
