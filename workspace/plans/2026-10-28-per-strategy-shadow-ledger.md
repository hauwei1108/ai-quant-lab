# 方案：每個 Paper 策略各自的影子帳本

狀態：**草案，等 Owner 核准**。本檔只是 plan-change 方案，不是 Decision，不授予任何 Paper／Live、Risk、Broker 或部署權限。

來源：2026-10-28 Owner 問「Freqtrade 那種一個 bot 跑一種策略的模式是不是比較好」，接著要求不受現有規則限制給出最佳改善建議，並說「你的建議我都接受」。建議共 5 項，本方案只做第 1 項；其餘 4 項開 issue（§8）。

## 1. 目標與完成條件

一句話目標：Paper 名單上的每個策略，不論當天有沒有被選中，每個交易日都留下一筆「如果只跑我會怎樣」的影子紀錄（進場與否、方向、進出價、扣成本後的虛擬損益）。影子紀錄不下單，不碰 Risk、Broker 和 1 口上限。

可觀察的完成條件：

1. 每個交易日收盤後，Runtime SQLite 對名單上的每個日盤策略（目前 3 個）與夜盤策略（1 個）各寫一筆影子紀錄。不進場的日子也要寫，並記下原因。缺資料時寫 `UNKNOWN` 和缺的項目，不補造。
2. 影子紀錄用的進場判斷，和回測、Paper 是同一份凍結程式（`backtest signal` 與統一策略介面）。出場規則、停損距離和成本讀同一份凍結配置。
3. 被選中、實際下了模擬單的策略，影子紀錄和實際 Paper 成交並列，差異（滑價、時間）分開列出，用來檢查影子紀錄準不準。
4. `aiql-agent-paper timeline <日期>` 或每日研究回顧裡看得到每個策略當天的影子結果，並可以依策略累計筆數與損益。
5. 零新增的下單路徑：影子程式碼沒有 Broker Tool、Risk Authorization 或委託能力。`safety-reviewer` 確認。
6. 在主機上至少跑過 1 個真實交易日，4 個策略都有影子紀錄。上線前這一項是 `not_observed`。

## 2. 已知事實

| 事實 | 來源 |
| --- | --- |
| 盤前選擇者是 AI（`gpt-5.6-sol`，經 Codex），依 Regime 規則從 `eligible=true` 的候選中挑一個，或選 cash；它在 rationale 用文字寫其他候選沒被選的原因 | `workspace/automation/selector/paper-selector-2.0.0.json`、`internal/paperday/daily_worker.go` |
| Runtime 只對**被選中**的策略重算凍結訊號（`DailySelection.BuildWithEvidence`），沒被選中的策略沒有算訊號，也沒有結構化紀錄 | `internal/paperday/daily_selection.go`、`cmd/quant-cloud-runtime/daily_selection.go:162` |
| 已有影子機制可以沿用：`regime_shadow` 每天用固定程式另算一次 Regime 並記錄，不影響選擇 | `internal/paperday/regime_shadow.go`、`internal/opsruntime/daily_selection.go` `RecordDailyRegimeShadow` |
| 已有每日研究回顧：`aiql-daily-review.timer` 平日 07:45 回顧前一個交易日的日盤、夜盤與多日部位，寫進 SQLite | `deploy/host/aiql-daily-review.timer`、`internal/opsruntime/portfolio_daily_review.go` |
| 日盤策略的執行契約都是：開盤後固定時間進場、固定點數保護停損、13:43 歸零、1 口。沒有停利，所以只用當日高低價判斷停損有沒有被碰到，不會有先後順序的問題 | `tools/ops/lib/daily_release.py`（`stop_distance_points`、`maximum_holding_trading_days: 1`）、各策略 hypothesis 的 `execution_contract` |
| 夜盤策略 `tmf-day-price-shock-night-reversal` 0.2.0：日盤出現極端波動時，同一交易日的夜盤反向進場，隔天 05:00 前歸零 | `strategies/library/tmf-day-price-shock-night-reversal/0.2.0.yaml` |

能力盤點：

| 能力 | 狀態 |
| --- | --- |
| 凍結訊號計算（每個策略） | 已實際觀察（被選中的策略每天會跑） |
| 對沒被選中的策略算訊號 | 尚未實作 |
| 用當日行情算虛擬出場與損益 | 尚未實作（回測引擎有，Paper 端沒接） |
| 影子結果寫入 SQLite、在 timeline 或回顧中呈現 | 尚未實作（可沿用 regime_shadow 與 daily review 的寫法） |

`UNKNOWN`：Paper 主機的 Runtime 在 07:45 回顧時，能不能拿到前一日 TMF 的分鐘 K 或日 K。這決定 §3.2 用哪個做法，是實作第一步要查的。

## 3. 設計

### 3.1 何時算

放進既有的 07:45 每日研究回顧，回顧前一個交易日（日盤與它之後的夜盤）。好處：不在盤中多跑任何東西，不和交易排程搶資源；當天的實際 Paper 成交此時已經對帳完成，可以並列比較。

### 3.2 怎麼算

對名單上每個策略：

1. 用那一天盤前的同一份輸入，呼叫 `strategy evaluate --purpose paper`（和被選中策略同一條路徑）得到凍結訊號：進不進場、方向、停損距離和不進場的原因。Regime 用固定程式的 `regime_shadow` 結果，不再呼叫 AI。
2. 有進場就算虛擬出場：
   - 做法 A（優先）：有分鐘 K 時，沿用該策略回測引擎的單日出場邏輯，和回測完全同一份程式。
   - 做法 B（備案）：只有日 K 時，以開盤價進場；如果當日不利方向的極值碰到停損，就以停損價出場，否則以收盤價出場。因為沒有停利，這個近似不會有先後順序的問題，但進出場時間和實際的 08:47、13:43 不同。紀錄上標 `approximation: daily_bar`。
3. 扣掉凍結配置中的來回成本，寫入 SQLite（新表 `paper_strategy_shadow`，以交易日、策略和版本為鍵，重跑會得到同一筆結果）。

### 3.3 呈現

- 每日研究回顧的每個策略各自新增一欄影子結果；被選中的策略並列實際成交。
- `timeline <日期>/shadow`：唯讀列出當天各策略的影子結果。
- `timeline shadow-summary`：唯讀，依策略累計筆數、勝率、淨損益與最大回撤。

### 3.4 不做的事

- 不改選擇者、不改 1 口上限、不改 Risk 或 Broker、不改任何策略版本或 `rules/` 綁定 SHA 的檔案。
- 影子結果不回饋給選擇者，也不自動改變策略的 Stage（之後如果要用影子紀錄當 Qualification 證據，另提方案）。
- 不補算上線之前的日子。

## 4. 驗證

- 單元測試：在一個策略會進場、一個不進場、一個缺資料的情況下，各寫出正確的影子紀錄；重跑結果相同；做法 B 的停損判斷。
- 一致性測試：拿 0.1.2 的回測期間任挑幾天，影子結果要等於回測當天的那一筆。
- `safety-reviewer`：確認影子路徑沒有任何下單、Risk 或 Broker 能力。
- 主機：新 Release 上線後的第一個交易日，隔天 07:45 回顧要有 4 筆影子紀錄（完成條件 6）。

## 5. 估工

- Agent 開發：約 1 到 2 天（查資料可用性、SQLite 表、回顧接線、timeline 查詢、測試）。
- Owner 主機操作：一次 Paper Release，約 30 分鐘（建映像、prepare、migrate），盤後做。
- 觀察：上線後 1 個交易日。

## 6. 需要 Owner 決定的事

只有核准本方案。資料可用性查完後，如果只能用做法 B，我會在 PR 說明，不另外問。

## 7. Rollback

影子功能不影響交易路徑。如果出問題，就回到上一個 Release（`migrate-daily` 到前一版）；SQLite 新表留著不影響舊版。

## 8. 其餘建議（開 issue，不在本方案範圍）

- 補在多頭、空頭行情會出手的日盤策略（研究）。
- 各策略自己的自動停用條件。
- 淨部位組合：多個策略同時跑，加總成目標淨部位，只下差額。需要放寬 1 口上限，等影子紀錄累積 1 到 2 個月再決定。
- 依風險分配口數。同上，等數字再決定。
