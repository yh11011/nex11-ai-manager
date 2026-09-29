# A1 Vocabulary 部署套件 — 專案工作守則

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/a1-vocab-prod/AGENTS.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- 此目錄是部署套件，應用原始碼在其他專案；先核對 compose 的 volume、image 及執行專案。
- 保留 localhost 綁定與資源限制；.env、備份、volume 資料不提交。
- deploy.sh 含 pull 與模型下載；不要把其外部下載當成無副作用驗證。

## 驗證與交付

`docker compose config --quiet` 驗證結構而不輸出解析後密鑰；部署後依 README 檢查各容器。

既有入口 deploy.sh；先確認此套件仍是欲更新的 compose project，再更新既有服務，保留 volumes。主機指引由 ai-manager 集中保存。
