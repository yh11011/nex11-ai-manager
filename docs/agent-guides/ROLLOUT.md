# 2026-09-29 指引交付紀錄

## 已完成

- 全域指引已安裝到 /home/ubuntu/.codex/AGENTS.md，包含獨立判斷、具體異議、替代方案與承認不確定的規則。
- 23 個專案／導航／副本範圍各有 AGENTS.md 及 PROJECT_MAP.md；13 份集中來源（含全域檔）已安裝並一致。
- 同步工具 6 項回歸測試通過；23 個範圍的路徑、同遠端副本內容、文件大小與載入鏈靜態檢查通過。
- 核對 84 個原有追蹤檔案變更，內容未被本次工作改動。
- 所有提交只含本次指引、地圖及同步／驗證工具。

## GitHub 提交

| 儲存庫 | 分支 | 已推送提交 |
| --- | --- | --- |
| auth | main | [a414850](https://github.com/yh11011/nex11-auth/commit/a4148507604f9d6d29da63593514f0ac31588b29) |
| cyber | main | [7109649](https://github.com/yh11011/Cybersecurity-study_web/commit/7109649e5a55bea3c4d9e4df58fa6864fe65493f) |
| daily | main | [9c04f2a](https://github.com/yh11011/daily-task-tracker/commit/9c04f2af34a635058507215986e8522ff633080e) |
| study | main | [2a8f7ad](https://github.com/yh11011/nex11-study/commit/2a8f7ad084633b9653127b948ce99f19535e1242) |
| NexAlarm | chore/github-open-source-readiness | [a995097](https://github.com/yh11011/NexAlarm/commit/a99509741dda4230228667a34af78d43e93846c5) |
| word | main | [6ae8cfb](https://github.com/yh11011/English_Word/commit/6ae8cfbcae6916b6beb2048aef84f30be35e36f3) |
| tw-stock-agent | main | [53832c1](https://github.com/yh11011/tw-stock-agent/commit/53832c1d05e06ed68aafeaecb8bbc8b69afe891f) |
| dzhanibekov-simulator | main | [59e909e](https://github.com/yh11011/IYPT2026-7/commit/59e909e6d66d4a654f9710ea6207fd38c97bf348) |
| astrology-knowledge-base | master | [3fe2c02](https://github.com/yh11011/astrology-knowledge-base/commit/3fe2c02051b5393c744315a6d045091db2e6f078) |
| message | main | [0330097](https://github.com/yh11011/message/commit/03300974647d00b5592d43a0bf66823c0e17c14d) |
| whitehat-lab | agent/add-ci-cd | [0c698e0](https://github.com/yh11011/ctf-lab/commit/0c698e0bb42d4a012854723f815ed746074ebc00) |
| yiuo | main | [f159fc8](https://github.com/yh11011/yiuo/commit/f159fc8103332cdb3ab7e73a2e05fac94c1c2502) |
| obsidian-vault | main | [28960f4](https://github.com/yh11011/obsidian-vault/commit/28960f48011fe26aedb15cecac52cb948f159031) |
| ai-manager（含全域與本機集中來源） | main | 本紀錄與文件同次提交，見 git log |

## 既有分支與副本的保留方式

- 台股專案原本有未推送的功能提交 7559d1a；本次從 origin/main 建立獨立工作樹，只發布兩份文件。原工作分支與其他程式修改保持原狀。
- Obsidian 工作副本落後遠端；同樣從 origin/main 發布指引，不為文件同步而拉入或覆寫筆記內容。
- nex11-study 與 study-source 的兩份指引已安裝，分別由 Study／Obsidian 同遠端提交保存；副本的 Git 歷史未強制同步。
- 因保留原分支歷史，上述工作副本可能仍顯示指引為未提交或未追蹤；其內容已由表中遠端提交保存。下次整合先比較這兩份文件，勿把本機其他工作 reset 掉。
- Cyber 原 SSH 認證失敗；以單次 Git URL rewrite 經同一遠端 HTTPS 推送成功，沒有修改永久遠端設定。

## 部署與驗證界線

- 此次未變更產品程式、重啟服務或手動部署。IYPT 儲存庫既有 push workflow 自動發布 GitHub Pages，已成功：[執行紀錄](https://github.com/yh11011/IYPT2026-7/actions/runs/36593318821)。
- 地圖依本機現有程式與部署核對。部分專案原本包含未提交／未追蹤的程式檔；本次保留它們，fresh clone 的檔案不一定與主機相同，不宣稱本次完成全部產品原始碼備份。
- 沒有獨立遠端的應用程式碼仍未上傳；這些專案的指引已由 ai-manager 保存。具體部署缺項見 README.md。
- 載入鏈檢查依官方探索規則建立，沒有啟動另一個模型做人格評分；指引不能保證每次回答一定符合。開新 Codex 會話可重新載入完整規則。
