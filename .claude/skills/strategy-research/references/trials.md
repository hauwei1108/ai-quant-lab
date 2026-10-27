# 研究試驗紀錄

選擇偏誤分析需要知道總共試過什麼，而不只是留下來的結果。

## 要記什麼

每個試驗的最小身分、家族、參數與資料指紋、結果摘要，以及知識截止時間。

## 正式紀錄在哪

- Development 環境的 `backtest run` 把成功與完整性失敗 Run 的最小摘要，追加到 Paper 主機 Development 容器內的 append-only SQLite（`/var/lib/aiql/research-trials.sqlite3`），與可丟棄的回測明細分開。它不寫 Paper／Live 資料庫、不改策略狀態；保存失敗會明確回報，不覆寫既有 Run。
- 清除回測明細不會遺失正式紀錄。
- 本機探索不建立永久 SQLite。`--trial-ledger <path>` 只用於有界 QA，工作結束後由產生它的工作移除。

## 查詢與匯入

- `backtest trial-history --run <reference-run> --as-of <含時區 ISO-8601>`：跨版本查同一家族、同期間、商品與成本條件的已記錄試驗。
- `backtest trial-history --import-existing [--dry-run]`：匯入目前仍存在的 Run 摘要，不重跑回測、不改來源。匯入不能補造已遺失的試驗，也不能證明試驗彼此獨立。

## 揭露

- 歷史缺口必須揭露。不得以目前剩餘檔案數冒充完整試驗次數；Run 數也不是獨立試驗數。
- `historical_coverage_complete=false` 時 DSR 為 `null`，沿用 `needs_prospective_evidence`。`conditional_dsr_on_recorded_runs` 只能當診斷，不是完整的多重試驗校正。
- 研究週期紀錄要列出全部 Idea、未選原因與 Trial 數（[funnel.md](funnel.md) 步驟 9）。

## 資料重用

- 研究前讀過同一家族或 Library 的歷史結果時，`evaluation_use` 只能是 `exploratory_only` 或 `prospective_required`，不得把相同歷史資料稱為獨立 OOS。三種用途的定義見 `rules/research-sample-recency.md`。
- 資料重用必須在研究週期紀錄中揭露；揭露不合格時 `strategy register` 會拒絕。
