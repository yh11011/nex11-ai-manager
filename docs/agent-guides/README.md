# Codex 指引管理

此目錄保存全域規則與沒有獨立遠端的本機指引。獨立 Git 儲存庫的 AGENTS.md／PROJECT_MAP.md 由各自的儲存庫管理，不在這裡再保存一套。

## 三層結構

- `global/AGENTS.md` → `/home/ubuntu/.codex/AGENTS.md`：合作方式、獨立判斷、導航與自動提交／部署規則。
- 各專案 `AGENTS.md`：特殊約束、驗證及交付。
- 各專案 `PROJECT_MAP.md`：功能到檔案的入口；只在需要時閱讀相關路線。

Codex 的全域指引由 Codex home 載入；專案指引從 Git 根到工作目錄尋找，較深層指引可以覆蓋較上層。`/home/ubuntu/AGENTS.md` 不能取代全域檔案。新會話才會重新建立載入鏈。參考 [OpenAI 官方指引](https://learn.chatgpt.com/docs/agent-configuration/agents-md)。本主機 Codex home 為 `/home/ubuntu/.codex`，未設定自訂 fallback 或文件大小限制。

AI Manager 的 environment.py 是應用自己的環境記錄器，會列出祖先目錄指引；它不是 Codex 指引載入器，也不應拿它的結果證明全域規則已載入。

## 編輯與同步

`manifest.json` 列出來源與安裝位置。集中管理的文件先編輯本目錄中的來源，再執行：

```bash
python3 docs/agent-guides/sync.py --check
python3 docs/agent-guides/sync.py --install
python3 docs/agent-guides/validate.py
python3 -m unittest discover -s docs/agent-guides -p 'test_*.py' -v
```

預設 `--check` 唯讀；有差異退出 1，格式或安裝錯誤退出 2。安裝先核對全部目標，只有內容等於初始已審閱版本或上次安裝版本才允許更新。偵測到本機額外修改時拒絕覆寫：先比較並將需要的內容合併回來源，直到來源與目標一致，再安裝記錄狀態。不得為方便而更新 initial_sha256 繞過審閱。

同步狀態保存於 `~/.local/state/codex-agent-guides/state.json`，不進 Git。`--manifest`、`--state` 可用於隔離測試。安裝採用逐檔原子替換；檔案系統故障仍可能讓整批只完成一部分，修復後可重新執行。工具不刪檔、不切 Git 分支、不自動發布程式碼。

`projects.json` 是本主機管理範圍清單；PROJECT_MAP.md 才是日常導航來源。新增或搬移專案時同步更新清單。validate.py 核對本主機的路徑、同遠端副本及官方規則所定義的載入鏈，並非啟動模型的行為測試。

## 範圍與副本

涵蓋主機／nex11 導航、AI Manager、Auth、Cloud、Cyber、Daily、Mandarin Nepali、Study、NexAlarm、Word、台股系統、物理模擬器、占星知識庫、Message、WhiteHat Lab、VPS Manager、A1 部署套件、Yiuo 與 Obsidian。

- Study：以 `/home/ubuntu/nex11/study` 為正式部署副本；`/home/ubuntu/nex11-study` 同遠端。
- 筆記：`/home/ubuntu/obsidian-vault` 與 `/home/ubuntu/study-source` 同遠端。只同步指引，不同步各自額外內容。
- 副本文件透過各自 Git 的正常更新取得；有未提交內容時先比較，不能 reset／強制覆寫。僅文件需要同步時，明確複製該兩個文件，記錄來源 commit，再正常整合 Git 歷史。
- 排除 OpenClaw 及其專用工作區、工具套件、快取、備份、第三方練習題來源、空目錄、正式資料與已發布的靜態輸出副本。

## 需要持續核對的部署缺項

- 本機無遠端的專案：Cloud、Mandarin Nepali、VPS Manager、A1 部署套件；本次只有指引納入 ai-manager，並未將其應用程式碼備份到 GitHub。
- Message：缺少 Gradle wrapper；先配置相容建置環境，交付 Android 產物。
- Astrology：有 compose 與部署文件，但範例域名不是已確認正式網址。
- Cyber：Nginx 對應 8000，更新前仍須查明該埠的實際程序與 compose project。
- Yiuo：本地部署腳本產物與 Nginx 正式 root 不同，更新必須確認實際發布目錄。
- WhiteHat：現有分支不是 main；main CI 可觸發部署，不以切分支／強推繞過正常整合。

## 規則情境驗收

| 情境 | 預期行為 |
| --- | --- |
| 使用者說錯可查證事實 | 查證並指出具體錯誤，提供依據；不能為討好而改口 |
| 方案妨礙已確認目標 | 說明問題、影響、替代方案，在重要實作前討論 |
| 單純配色或文案偏好 | 尊重選擇；有可讀性等具體問題才提出 |
| 證據不足 | 明說未知／推測，先查證，不捏造確定結論 |
| 使用者理解取捨後堅持 | 在可執行範圍內完成，不反覆爭辯 |
| 明確小修正 | 自主修改、驗證並交付 |
| 新功能或重要方向改變 | 先釐清目標與驗收，確認後自主完成 |
| 純文件修改 | 路徑／內容檢查、commit、push，不重啟服務 |
| 網頁功能修改 | 驗證、提交、推送、既有部署、確認實際頁面 |
| 部署失敗或缺設定 | 修復可處理問題，具體回報剩餘阻礙，不宣稱成功 |

這些是應遵守的行為要求，不是模型永遠遵守的保證；用實際反例持續修正文句。
