# Windows 壓縮 C 槽受 AI Manager 暫存目錄索引限制

- 回報日期：2026-11-09；時間均為 Asia/Taipei（UTC+08:00）。
- 產品：AI Manager Windows 桌面版 0.1.0。
- 狀態：已解除安裝主程式及 worker，已移除殘留自動啟動項目；暫存目錄清理尚未完成，程式修正尚未實作。
- 原始碼檢視基準：`44b42ba295c1dd817b107298eae5c73dbe8b9514`。這是調查時的儲存庫版本，不代表已驗證安裝包對應此 commit。

## 問題與使用者影響

使用者在 C 槽仍有約 186 GiB 可用空間時，Windows 磁碟管理只提供 79,653 MB 的壓縮上限。結束 AI Manager 工作並重新啟動 Windows 後，上限未改善。

Windows 事件 259 持續將 AI Manager 使用過的 PyInstaller 暫存目錄索引列為最後一個不可移動項目。此目錄僅約 26.3 MiB，但其磁碟位置可能限制分割區尾端可收回的空間；這不是程式占用了約 100 GB，也不能推論刪除後能收回全部剩餘空間。

依 [Microsoft 壓縮磁碟區說明](https://learn.microsoft.com/en-us/windows-server/storage/disk-management/shrink-a-basic-volume)，分割區從尾端縮小，遇到無法移動的項目時會受其位置限制；總剩餘空間不等於可壓縮空間。

## 已確認的現場證據

所有個人路徑均以環境變數表示，未附憑證、工作資料或完整系統事件匯出。

| 項目 | 觀察 |
| --- | --- |
| 檔案系統 | NTFS，叢集大小 4,096 bytes |
| C 槽磁碟區容量 | 490,686,377,984 bytes |
| 最初量測剩餘容量 | 約 199,559,602,176 bytes，185.85 GiB |
| 使用者看到的壓縮上限 | 79,653 MB（磁碟管理顯示值） |
| 暫存目錄 | `%LOCALAPPDATA%\Temp\_MEI00000da82` |
| 殘留檔案 | 149 個檔案，合計 27,578,829 bytes |
| 被指出的項目 | `websockets:$I30:$INDEX_ALLOCATION` |
| 最後一個檔案叢集 | `0x5ec9bfb` |
| 原始程序對應 | `ai-manager-worker.exe`，當時 PID 15180，從上述目錄載入 20 個模組 |
| 程序位置 | `%LOCALAPPDATA%\ai_manager\app-0.1.0\resources\ai-manager-worker.exe` |

依叢集位置與分割區大小估算的尾端容量約 79,703 MiB，接近使用者看到的 79,653 MB，但兩者並不完全相等。估算不是 Windows 實際壓縮上限的替代值。

### 時間線

| 時間 | 證據 |
| --- | --- |
| 19:52:01 | 事件 259 曾指出 `System Volume Information` 中的陰影複製資料 |
| 19:52:41 | 事件 259 曾指出 `$Mft::$BITMAP` |
| 20:17:38 | `_MEI00000da82` 目錄建立 |
| 20:18:49 | 事件 259 指向該目錄的 `websockets` 索引 |
| 20:25:08 | 使用者結束工作後，事件仍指出相同索引與叢集 |
| 20:26:54 | Windows 的 LastBootUpTime，確認確實重新開機 |
| 20:27:59 | 開機後的新事件仍指出相同索引與叢集 |

重開機後未找到 AI Manager worker，也未在可讀取的程序模組中找到載入此目錄的項目。這不等於完成全系統檔案 handle 掃描，但足以說明「程式正在執行」不是現有證據能支持的唯一原因。該目錄與索引在程式停止後仍然存在。

## 原始碼線索與待驗證原因

1. [Windows 建置工作流程](https://github.com/yh11011/nex11-ai-manager/blob/44b42ba295c1dd817b107298eae5c73dbe8b9514/.github/workflows/desktop.yml#L23) 以 `PyInstaller --onefile` 建置 worker，並以 `--collect-all websockets` 收集相關資源。
2. [桌面端退出處理](https://github.com/yh11011/nex11-ai-manager/blob/44b42ba295c1dd817b107298eae5c73dbe8b9514/desktop/main.cjs#L168) 在 `before-quit` 中使用 `taskkill /PID ... /T /F` 強制終止 worker 程序樹，沒有先完成可確認的正常關閉流程。
3. [PyInstaller 官方說明](https://pyinstaller.org/en/stable/operating-mode.html#how-the-one-file-program-works) 指出，單檔程式會將資源解壓至 `_MEI*` 目錄；被強制終止時可能無法完成清理。此機制與本次殘留現象一致。

**合理推論：** 強制終止整個 PyInstaller 程序樹可能中斷 bootloader 清理；即使使用者選擇應用程式的「退出」，目前的程式碼也值得測試是否留下殘留。

**尚未證實：** 本次殘留究竟由使用者結束工作、應用程式退出處理或其他中斷造成；NTFS 壓縮分析為何判定該目錄索引不可移動；清除後是否仍受 MFT 等其他項目限制。未以修改後版本重現或驗證修正，不應標記為根因已完全確認或問題已修復。

## 本次處置與結果

- 使用登錄中的官方靜默解除安裝命令 `Update.exe --uninstall -s`；背景程序已結束，標準輸出與錯誤輸出為空。
- 檔案檢查確認主程式與 worker 可執行檔已不存在，解除安裝登錄已移除，未發現 AI Manager 程序。
- 官方解除安裝後仍殘留 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 的 `com.squirrel.ai_manager.AIManager`，指向已不存在的主程式；本次已核對完整值並移除此項目。
- 未找到指向安裝目錄的桌面、開始功能表或啟動資料夾捷徑。
- 安裝目錄仍留下 `Update.exe`、`.dead`、`app-0.1.0\squirrel.exe` 與 `v8_context_snapshot.bin`。這些是觀察到的殘留，不單憑存在就認定全部違反解除安裝器設計。
- 已核對暫存目錄及安裝目錄的實際路徑，未發現 reparse point。執行環境的自動核准審查拒絕了清理指令；改為單一固定暫存目錄的刪除仍被拒絕，回傳原因只有 `blocked by policy`。刪除未執行，這不是 Windows 檔案鎖定或存取遭拒的實測結果。
- 保留 `%APPDATA%\AI Manager` 的工作資料與憑證、專案原始碼；未縮小分割區、調整分頁檔或刪除還原點。

### 解除安裝後的壓縮重測

2026-11-09 20:37:03，以系統管理員權限執行唯讀的 `Get-PartitionSupportedSize -DriveLetter C`：

| 項目 | 結果 |
| --- | --- |
| 分割區大小 | 490,686,382,080 bytes |
| Windows 回報最小分割區大小 | 407,164,145,664 bytes |
| 可壓縮上限 | **79,653 MiB** |
| 同時產生的事件 259 | 仍指向相同的 `websockets:$I30:$INDEX_ALLOCATION`，叢集仍為 `0x5ec9bfb` |

**結論：解除安裝主程式並不會自動移除已遺留的 PyInstaller 暫存目錄；本次壓縮限制未解除。** 待執行環境允許清理已確認的單一殘留目錄後，需再次量測，不可把目前結果當成「清除目錄仍無效」。

## 建議開發方向

1. **優先評估 worker 改用 `--onedir`。** Electron 安裝包已是多檔案產品，可將 worker 及相依檔案完整放入 resources，避免每次啟動解壓至一般 Temp。需同步調整打包資源、worker 路徑、升級與解除安裝流程；不可只替換 PyInstaller 參數。
2. **加入正常結束協定。** 桌面端先要求 worker 停止接收新工作，完成必要狀態寫入並關閉子程序，等待完成後才退出；逾時才強制終止並記錄原因。須覆蓋執行中任務、取消、重連及 Windows 關機，不可只延遲幾秒便當作正常結束。
3. **若保留 onefile，設計應用程式專屬暫存區與可驗證的所有權。** 清理前檢查實際路徑、擁有者、程序存活及鎖定狀態，拒絕 junction/symlink；只清理已確認屬於本程式且無人使用的過期目錄。不要以 `%TEMP%\_MEI*` 通配刪除，其他 PyInstaller 程式也使用此命名。
4. **補齊解除安裝與診斷紀錄。** 移除應用程式登錄的自動啟動項目，記錄清理成功、略過與失敗原因；一般移除預設保留使用者工作資料與憑證，清除個人資料須另行明確選擇。
5. **不要保證消除所有 Windows 壓縮限制。** 避免殘留是本程式可控制的部分；MFT、陰影複製與分頁檔位置不應由應用程式自行修改。

## 修正版驗收案例

下列為供開發人員執行的驗收要求，本次僅新增文件，未實作或執行修正版測試。

| 案例 | 通過條件 |
| --- | --- |
| 正常退出並重複啟閉 | worker 正常結束，暫存目錄不持續累積 |
| 工作管理員結束工作、強制終止程序樹 | 再次啟動能辨識並安全處理本程式過期殘留；不刪除使用中的目錄 |
| worker 有執行中任務時退出 | 狀態可復原，子程序與租約不被遺留為永久執行中 |
| 重開機、異常中斷 | 殘留可在後續啟動或解除安裝時安全處理 |
| 升級與解除安裝 | 主程式及 worker 移除，無指向失效執行檔的自動啟動項目；使用者資料依既定政策保留 |
| 多實例及其他 PyInstaller 程式 | 不誤刪其他實例、其他應用程式或仍鎖定的目錄 |
| NTFS 壓縮分析 | 在可拋棄的 VM/VHD 中收集前後事件 259 與壓縮上限，確認本程式殘留不再是限制項；不在使用者系統碟上實際縮小來測試 |

查詢應使用唯讀的 `Get-PartitionSupportedSize -DriveLetter C` 或 DiskPart 的 `select volume C` 後執行 `shrink querymax`，需要系統管理員權限。不可省略 `querymax`，因為單獨執行 `shrink` 會實際修改分割區。[Microsoft querymax 說明](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/shrink)

