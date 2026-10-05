# 官方來源與本機入口

查核日期：2026-10-05。以下是查核入口與當日觀察，不是永久版本承諾。

## Codex

- [官方最佳實務](https://learn.chatgpt.com/guides/best-practices)：依目標、上下文、限制、完成條件組織任務。
- [技能與提示詞調整](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra)：減少無關技能與過度操作限制；文章針對 Astra，不據此切換模型或假定 Sol 行為相同。
- [CLI 參考](https://developers.openai.com/codex/cli/reference)：操作前配合實際版本 help；頁面移動時從官方站內重新找同主題。

本機 worker `command -v codex` 為 `/home/ubuntu/.npm-global/bin/codex`，版本 0.160.0。OpenClaw 管理者 app-server 曾另用 0.159.1；勿混用其 home、登入與對話資料。

已由本機 help 核對（不是已執行派工證明）：

```text
codex --version
codex --help
codex queue --help
codex resume --help
codex -C <cwd> [prompt]
codex queue --thread <exact-session-id> --message <text>
codex resume <exact-session-id> [prompt]
```

`queue` 支援不代表送達或已處理；核對回傳與對話。既有互動程序仍活著時，不另啟第二個 resume 操作者。不要使用 `--last` 猜目標。`codex exec` 是非互動模式，不符合可接手視窗需求。模型、權限及參數取自當次實際設定，不預設 bypass 選項。

## Antigravity

- [CLI 最佳實務](https://www.antigravity.google/docs/cli/best-practices/)
- [提示詞與互動](https://www.antigravity.google/docs/cli/prompting/)
- [CLI 參考](https://www.antigravity.google/docs/cli/reference/)
- [官方文件入口](https://www.antigravity.google/docs/home)：需要模型專屬指引時由此找對應官方模型來源；無法確認則只採用工具通用指引。

本機 CLI 是 `/home/ubuntu/.local/bin/agy`，版本 1.2.17，並非名為 antigravity 的命令。官方網頁含較新的 TUI 指令，不能取代本機旗標查核。

已由本機 help 核對：

```text
agy --version
agy --help
agy --prompt-interactive <text>
agy --conversation <exact-conversation-id>
agy --mode plan
```

由正確 cwd 啟動並核對實際 project。`--continue` 指最近對話，不能替代已記錄 id。`--print`／stream-json 是非互動入口，不能宣稱完成互動接手需求。本次僅核對 help，未驗證登入、模型存取、訊息佇列或續接結果；首次工作應在隔離任務驗證，失敗明確回報，不切換工具掩蓋問題。
