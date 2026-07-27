---
handoff_id: confirmed-reversion-backtest-to-validation-20260724
task_id: tx-confirmed-reversion-validation-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T00:42:05+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: ready
requires_human_approval: false
---

# TX Sideway 反轉確認均值回歸正式回測交接

## 使用的資料與 Tool

- Market CLI：TX、FinMind、2010-01-04 至 2026-07-23、60,942 筆、3 個不可變分區。
- Backtest CLI Engine 1.5.0。
- Strategy：`tx-sideway-confirmed-reversion` 0.1.0。
- Strategy Library SHA-256：`af5eabec70c68e029957cdd3abd665fb6e821056c60660cb79070daac903dc8d`。
- Regime Specification：`tx-daily-two-dimensional` 1.0.0。
- 基準 Run：`bt-aa7b497a7c5aa6faedc8`。
- Walk Forward Runs：`bt-c4d90b2d3695369504d4`、`bt-39e24a14fd1a6670e95c`、`bt-dcd877efd6e5cdb59804`、`bt-88e18f7f64c5fbfd345e`。
- 參數穩定性：8 個事前固定 Run。
- 成本壓力：`bt-aa7b497a7c5aa6faedc8`、`bt-75175b0e7b2cec4064d8`、`bt-7d6ab7afdbcfe39477bc`。

## 結論與證據

- 十四個事前 Config 全部成功執行，策略已由 `idea` 轉為 `backtested`。
- 基準：總報酬 +13.55%、Sharpe 0.366、最大回撤 -8.01%、27 次完整往返。
- 多單 15 次、空單 12 次；勝率 74.07%；平均持有 4.74 個期間。
- 58 次 armed、27 次確認進場，確認率 46.55%；平均確認延遲 2.85 個期間。
- Regime Arm Cancel 比例 34.48%，持倉 Regime Exit 比例 40.74%。
- 禁止與 uncertain Regime 曝險均為 0。
- Walk Forward 四窗報酬依序為 +0.80%、-1.81%、+11.31%、+3.07%。
- 四窗完整往返依序為 9、9、6、3，全部低於事前最低 10。
- 八個參數版本完整期間報酬全部為正。
- 單邊成本 2／4／8 點報酬依序為 +13.55%、+12.37%、+10.04%。
- 信心：高；所有 Strategy、Config、Regime、資料與 Run 雜湊均由 CLI 保存。

## 風險與假設

- 2010–2026 資料曾用於提出新 Idea，不是完全未見資料。
- 交易活動顯著下降，時間窗樣本可能不足以證明可重複性。
- 價格正規化報酬不是保證金或完整帳戶權益報酬。
- 每日最大成交量契約換月可能包含不可交易跳動。

## 未完成事項

Validation Agent 尚未依 Policy 2.0 產生正式 Decision。

## 接收者下一步

使用基準 Run `bt-aa7b497a7c5aa6faedc8` 與已封存 Plan 執行 `backtest validate`；不得修改活動門檻或隱藏資料重用。
