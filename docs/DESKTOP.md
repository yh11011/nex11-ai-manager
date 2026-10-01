# Windows 桌面版

桌面版使用 https://nex11.me/ai/ 的同一個管理介面與任務資料；VPS 保留任務調度和原任務，Windows 只執行派給它的步驟。第一版支援 Windows x64，必須連接現有 VPS，尚未支援離線獨立管理或桌面畫面點按。

## 安裝與使用

在網站「裝置與 CLI」下載 Windows 安裝程式，安裝後登入同一個帳號。電腦會自動註冊，不需要配對碼。應用程式自行包含 Python 執行環境；Git、Codex 與建置工具需依「本機設定與工具」的引導安裝並登入。安裝工具後重新啟動應用程式，讓它取得更新的 PATH。

私人 GitHub 專案建議先執行 `gh auth login`、`gh auth setup-git`。Android 專案依其 Gradle Wrapper、JDK、SDK 與授權要求設定；工具版本檢查成功不代表所有專案均可建置。

AI 使用最高權限 CLI 模式，不逐次詢問；實際 Windows 權限仍是目前登入帳號。關閉視窗縮至系統匣，背景繼續接收工作；選單「退出」會停止程序。預設登入 Windows 後啟動，可在本機設定關閉。

本機憑證透過 Electron safeStorage 加密，僅傳入背景程序 stdin。網站首頁可撤銷或重新授權電腦；撤銷後，這個安裝身分不能透過重新登入自行解除撤銷。重新連接會換發憑證；正在執行的步驟會停止，需核對保留的工作紀錄。卸載應用程式後，專案成果與工作紀錄保留在使用者資料目錄，可先由設定頁開啟資料夾取回。

第一版未購買 Windows 程式碼簽章憑證；安裝包沒有發行者簽章。更新以重新下載安裝方式進行。

## 使用者指定桌面執行

使用者要求讓電腦上的 Codex 執行時，應透過 AI Manager MCP 的 `list_machines`、`list_workspaces` 確認機器與本機工作環境，再用 `create_task` 建立一般任務，設定桌面端 `machine`、該電腦的 `cwd` 與 `provider=codex`。桌面應用程式會自行領取工作。

這類任務不建立 VPS 監督父任務，不直接寫資料庫，也不以跨機器子工作代替。MCP 能力不可用或本機工作目錄未確認時，先明確回報缺少的資訊；下節的子工作流程適用於真正需要跨機器分段處理的工作。

## 工具與步驟

兩邊各自生成 `TOOLS.md`，每 15 分鐘更新；桌面可手動重新檢查。`TOOLS.notes.md` 保存人工補充，重新偵測不會覆寫它。文件列出偵測時間、工具版本、執行入口與用途；不掃描或上傳憑證檔。人工補充請勿含密碼或 token。

VPS 任務的初始指示會提供 `desktop_dispatch.py`，一般 CLI 與持續對話共用：

```bash
.venv/bin/python desktop_dispatch.py tools
.venv/bin/python desktop_dispatch.py dispatch \
  --task TASK_ID --machine DESKTOP_NAME \
  --repository https://github.com/OWNER/REPO --commit FULL_COMMIT_SHA \
  --key build-apk-v1 --reason '所需工具僅在 Windows 可用' \
  --instruction '建置並驗證 APK，回報驗證結果' \
  --artifact 'app/build/outputs/apk/**/*.apk' --wait
.venv/bin/python desktop_dispatch.py jobs --task TASK_ID
.venv/bin/python desktop_dispatch.py wait JOB_ID
```

AI 應先查清單，優先 VPS；不能只因登入或設定失敗就切換機器。必要原始碼先提交並推送 GitHub，再指定完整 commit。Windows 每個步驟建立獨立 clone 與 `ai-desktop/JOB_ID` 分支，只有需要回傳的原始碼變更才推送該分支並回報 result_commit，由 VPS 明確檢查與整合。憑證不在兩台機器之間搬移。第一版不自動處理 submodule／Git LFS，專案若依賴它們，需在子工作說明中指定初始化與驗證。

使用相同 request key 重試相同步驟，避免重複派送。電腦離線時保持排隊；租約逾時後只允許原機器核對日誌，不盲目重跑 AI。建置完成後的斷線只重試上傳；未知中斷會回報失敗並保留目錄，AI 必須檢查副作用再派新步驟。最高權限模式不代表可以假定任何外部操作可安全重試。

原任務取消或對話停止會取消本機步驟。仍有待執行步驟時禁止原任務交付與人工驗收。子工作一次只佔一個本機槽位，與舊代理的一般任務互斥。

## API 與成果

- Owner 認證：`POST /ai/api/desktop/register`、`GET /ai/api/tools`、`GET/POST /ai/api/tasks/{id}/desktop-jobs`、`POST /ai/api/desktop/machines/{name}/enable`。
- 機器認證：`POST /ai/api/desktop/tools`、`POST /ai/api/desktop/claim`、`GET /ai/api/desktop/jobs`、`GET /ai/api/desktop/jobs/{id}`、`POST .../{id}/heartbeat`、`POST .../{id}/finish`。
- 上傳：`PUT /ai/api/desktop/jobs/{id}/artifacts/{filename}`，指定 `run_id`、`sha256`、`offset`、`total`；每片最多 8 MiB，每檔最多 512 MiB。重送同一片必須內容一致；全檔 SHA-256 通過才建立成果紀錄。未完成片段保留供重試。
- Owner 下載：`GET /ai/api/desktop/artifacts/{id}`、`GET /ai/api/desktop/installer`。下載需登入，沒有公開私人檔案。

每次本機步驟回傳預期成品及 `step-report.txt`，報告包含來源版本與 AI 驗證摘要；完整 CLI 診斷保留在本機。成果存於 VPS data/，與原始碼 GitHub 備份分開；此輪不變更 backup.py 排除規則。

## 建置、部署與驗證

GitHub Actions 的 Windows desktop installer 工作會在 Windows runner 封裝 PyInstaller worker、執行 worker 自我檢查與 Electron smoke，再用 Electron Forge 製作安裝程式。它上傳私人 Actions artifact，不公開儲存庫內容。每次發行核對 CI head SHA 與成功狀態，下載該版 artifact，再執行：

```bash
.venv/bin/python deploy/publish-desktop.py /path/to/Setup.exe --commit FULL_VERIFIED_SHA
```

安裝包以受認證下載入口交付；此操作不需重啟服務。API 更新則依專案部署規則重啟 web／scheduler。Nginx 需在 nex11.me 既有 server 區塊加入 `deploy/nginx-desktop.locations.conf`，只對成品上傳路徑放寬至 9 MiB，使用 8 MiB 分片避免大型 APK 受代理單次請求限制。檢查 `nginx -t` 後 reload。

回歸入口：完整 unittest、`desktop/npm test`、`desktop/npm run smoke`、既有前端 smoke。測試使用暫存資料與 mock GitHub／AI；測試 fixture APK 不是實際建置成果。Windows CI smoke 驗證真實 Electron 啟動、登入後註冊、加密儲存與設定頁隔離，但仍需使用者電腦完成乾淨安裝、工具登入與真實 APK 建置驗收。
