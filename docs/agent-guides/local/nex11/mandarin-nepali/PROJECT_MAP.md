# 中文 × नेपाली — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/mandarin-nepali/PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| 轉換 API 與頁面路由 | `app/main.py` | `static/index.html`、`static/review.html` | tests/test_api.py、test_result_review.py |
| 轉寫與發音對應 | `app/transcriber.py` | `app/mapping.py`、`app/data` | tests/test_transcriber.py、test_mapping.py |
| 翻譯與記憶 | `app/translator.py` | `app/translation_memory.py`、`app/pronunciation_memory.py` | API 測試與隔離記憶庫 |
| 語音驗證 | `app/speech_validator.py` | `app/phonetic_evaluator.py` | tests/test_phonetic_evaluator.py |
| 詞庫與預翻譯 | `scripts/build_1000_vocabulary.py` | `scripts/pretranslate.py`、`deploy` | tests/test_vocabulary_1000.py |

## 部署與交付入口

目前 mandarin-nepali.service 從本目錄監聽 8100，入口 https://chinese.nex11.me。程式更新重啟該服務並檢查 /health 與頁面；預翻譯是獨立服務，不因前端修改啟動。本目錄指引由 ai-manager 集中保存。

## 最近更新

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
