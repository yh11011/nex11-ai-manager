---
name: cloudflare-release-planning
description: 規劃 Cloudflare 網站發佈、交接部署任務及驗收成果；實作與部署操作優先交給 Codex／Antigravity。
---

# Cloudflare 發佈規劃與驗收

這是管理者按需讀取的規劃技能。先讀目標專案地圖與部署入口，辨識現行 Tunnel／Workers／Pages、發佈來源及公開網址；保持既有架構，不因技能推薦重建 Tunnel 或遷移平台。

## 交接給 worker

- 交代已確認目標、主機／帳戶／環境、既有服務、待部署版本、驗收條件及可回復版本；查不到的列為調查項，不猜測。
- Cloudflare 管理操作依使用者規則：有 Wrangler 設定的專案用其既有版本與流程，否則用 `cf` CLI 並先查 help；Tunnel connector 服務依既有 cloudflared 設定。CI 會部署時只追蹤結果，不重複部署。
- Tunnel 工作可讓 Codex 讀本機 `/home/ubuntu/.codex/skills/deploy-web-cloudflare-tunnel/SKILL.md` 及其 runbook；Workers 工作按需讀 `/home/ubuntu/.agents/skills/wrangler/SKILL.md`、`/home/ubuntu/.agents/skills/workers-best-practices/SKILL.md`。先確認 worker 所在主機有檔案；遠端缺失時提供相關官方頁與本次要求，不宣稱已載入。這些實作技能不必全部加入管理者目錄。
- 已確認工作包含既有部署時沿用授權；新平台、費用、資料破壞或安全權限變更依 project-manager 討論。規劃本身不會授權發佈。
- 發佈前核對 build、Git 差異與服務實際工作目錄，保留回復步驟；勿把未驗證修改一起上線。憑證不放提示詞、日誌或 Git。

## 管理者驗收

要求 worker 交付 commit／實際發佈版本、網址、服務或部署識別、檢查結果及回復方式，並自行核對可取得的證據。

Tunnel／SPA 按實際架構驗證 HTTPS 首頁、深層路由、當前靜態資源與快取、API 路由及登入邊界、服務持續運行。受保護 API 的預期 401 僅證明該邊界，不代表登入流程通過。Workers／Pages 核對目標環境、部署版本、bindings 與主要功能；程式回復不代表資料也回復。UI 變更需實際互動證據；只有 HTTP 200 或部署命令成功不足以結案。

需要新選型、變動中的參數或故障排查時，只取相關官方文件並核對專案版本：

- [Tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/)
- [Wrangler](https://developers.cloudflare.com/workers/wrangler/)
- [Cloudflare 產品文件](https://developers.cloudflare.com/)

來源：從本機 deploy-web-cloudflare-tunnel 的規劃與驗收需求整理，2026-10-05；具體部署步驟仍由 worker 使用原技能與專案流程。
