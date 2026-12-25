# 中文 × नेपाली — 專案地圖

版本來源：`/home/ubuntu/nex11/ai-manager/docs/agent-guides/local/nex11/mandarin-nepali/PROJECT_MAP.md`。修改來源後執行 `python3 /home/ubuntu/nex11/ai-manager/docs/agent-guides/sync.py --install` 同步；勿分別維護兩份。

路徑相對於本檔目錄。先按功能讀第一站，只有涉及跨模組才擴大；程式與地圖不符時以程式為準並更新。

| 功能 | 第一站 | 需要時再看 | 驗證入口 |
| --- | --- | --- | --- |
| 轉換 API 與頁面路由 | `app/main.py` | `static/index.html`、`static/review.html` | tests/test_api.py、test_result_review.py、tests/frontend_races.cjs |
| 轉寫與發音對應 | `app/transcriber.py` | `app/mapping.py`、`app/data` | tests/test_transcriber.py、test_mapping.py |
| 語言品質與評測 | `docs/LANGUAGE_QUALITY.md` | `evals/language_cases.json`、`scripts/evaluate_language.py` | tests/test_language_quality.py、tests/test_language_evaluation.py |
| 翻譯與記憶 | `app/translator.py` | `app/translation_memory.py`、`app/pronunciation_memory.py` | API 測試與隔離記憶庫 |
| 執行資料與測試隔離 | `app/settings.py` | `tests/conftest.py`、`docs/PROJECT_EVOLUTION.md` | tests/test_lifecycle.py |
| 語音與發音自檢 | `app/speech_validator.py` | `app/phonetic_evaluator.py`、`evals/pronunciation_cases.json`、`scripts/evaluate_pronunciation.py` | tests/test_phonetic_evaluator.py、tests/test_pronunciation_evaluation.py |
| 發音詞庫與生成管線 | `scripts/build_pronunciation_dictionary.py` | `app/pronunciation_dictionary.py`、`app/pronunciation_generator.py`、`app/pronunciation_target.py` | tests/test_pronunciation_dictionary.py、tests/test_pronunciation_generator.py |
| 詞庫與預翻譯 | `scripts/build_1000_vocabulary.py` | `scripts/pretranslate.py`、`deploy` | tests/test_vocabulary_1000.py |

## 部署與交付入口

目前 mandarin-nepali.service 從本目錄監聽 8100，入口 https://chinese.nex11.me。程式更新重啟該服務並檢查 /health 與頁面；預翻譯是獨立服務，不因前端修改啟動。本目錄指引由 ai-manager 集中保存。

## 最近更新

- 2026-10-18：完成發音詞庫離線管線（409 音節 + 1000 詞）、Needleman-Wunsch 全域音素動態規劃對齊、發音候選生成與審計檢查，詞庫版本及來源狀態標記整合進前端頁面。
- 2026-10-18：發音自檢新增全域音節對齊防錯位、獨立尼文字音素檢查（送氣/韻尾/介音/非法字）、負例測試基準與四級證據分類；正式服務未部署。
- 2026-10-18：語言品質隔離分支新增語境翻譯、人審歷程、發音來源隔離與評測入口；正式服務未部署。

每輪修改後核對並新增一筆，最多 20 筆，最新在前；純討論與唯讀查詢不新增。

- 2026-10-18：語音佇列滿載改回 503，新增 tests/test_queue_capacity.py；正常提交介面不變。
- 2026-10-18：校正 JSON 交易區段加鎖，新增 tests/test_correction_concurrency.py；API 入口不變。
- 2026-10-18：前端加入轉換版本與取消機制，新增 tests/frontend_races.cjs；頁面入口不變，瀏覽器驗收待補。
- 2026-10-18：隔離分支新增執行資料設定與測試隔離；語音工作改由 lifespan 啟停，正式服務尚未部署。

- 2026-09-29：核對功能入口、驗證與部署方式，建立精簡導航並統一 Codex 工作規則。
