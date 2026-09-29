# 中文 × नेपाली — 專案工作守則

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/mandarin-nepali/AGENTS.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

開工先讀同目錄的 `PROJECT_MAP.md`，依功能入口定位；共同合作方式、獨立判斷及交付規則由 `~/.codex/AGENTS.md` 管理。此檔只補充本專案規則。

## 特殊規則

- 保留中文與尼泊爾文 Unicode、音標及校正來源；發音近似提示不應宣稱等同母語音值。
- 翻譯記憶、校正資料與 state/ 是持久化資料；重建詞庫先檢查覆寫影響。
- 測試外部翻譯及語音服務使用 mock；付費呼叫與批次預翻譯不能作為普通健康檢查。

## 驗證與交付

`.venv/bin/python -m pytest -q`；變更轉寫時檢查 mapping、詞庫與音節複核。

目前 mandarin-nepali.service 從本目錄監聽 8100，入口 https://chinese.nex11.me。程式更新重啟該服務並檢查 /health 與頁面；預翻譯是獨立服務，不因前端修改啟動。本目錄指引由 ai-manager 集中保存。
