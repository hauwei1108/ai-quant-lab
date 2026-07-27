---
tool_gap_id: prior-day-price-shock-intraday-reversal-engine-20260725
created_at: 2026-07-25T13:15:08+08:00
reported_by: Research Agent
task_id: autonomous-strategy-research
status: identified_not_approved_for_platform_work
severity: optional_research
---

# 缺少前一日價格衝擊、次日日內反轉 Engine

## 研究目的

建立與現行期限結構 Carry 不同的第二策略機制：以前一個完整日盤已知的價格報酬與真實波幅判斷是否發生短期過度反應，在下一個完整日盤以反向部位測試 open-to-close 的回復，並於當日收盤歸零。

這是價格行為／流動性反轉假設，不使用近月／次近月期限結構作為訊號，因此可作為現行策略家族之外的分散研究方向。

## 缺少能力

目前 `backtest` CLI 沒有可登錄的 Engine 能同時做到：

- 只使用訊號日及以前資料，計算前一日報酬、ATR或真實波幅的歷史分位。
- 在事前允許的 Market Regime 中，把極端上漲映射為次日日內空單、極端下跌映射為次日日內多單。
- 固定使用訊號日明確 near 契約在下一完整日盤的 open-to-close，收盤後部位歸零。
- 保存方向別完整往返、成本、到期安全、換月現金期、禁止／uncertain Regime零曝險及無隔夜曝險證據。

既有 `tx-prior-day-carry-intraday` Engine 的訊號是期限結構分位，不能用 Config 改造成價格衝擊反轉；這樣做會把投資判斷藏進 Tool，並污染家族試驗紀錄。

## 所需 CLI 契約

- 新的獨立 `engine_id`，名稱與規則不得冒用既有 Carry Engine。
- Config 事前凍結：報酬視窗、衝擊分位、ATR／真實波幅視窗、適用 Regime、成本、到期安全距離及資料期間。
- 訊號只能使用前一完整日盤及以前資料；下一日 open、close 或報酬不得進入訊號。
- 執行日明確契約缺少 open／close、換月或到期不安全時維持現金或 fail-closed，不得替換、補值或使用 settlement。
- `signal` 只能預覽下一完整日盤的方向與明確契約，不建立委託。
- Golden Tests 必須包含無未來資訊、收盤歸零、禁止 Regime 零曝險、換月現金期及缺價硬失敗。

## 邊界

本輪不修改 Tool、不建立 Candidate、不建立 Config、不執行 Backtest，也不影響目前 TMF Experimental Paper。若未來明確進入平台開發模式，應先完成 CLI 契約與測試，再由新的 Research Cycle 重新選擇；因研究團隊已看過現有歷史摘要，完成後的歷史結果只能是 `exploratory_only` 或 `prospective_required`。
