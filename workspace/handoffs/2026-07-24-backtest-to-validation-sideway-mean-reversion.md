---
handoff_id: tx-sideway-mean-reversion-backtest-to-validation-20260724
task_id: tx-sideway-mean-reversion-validation-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T00:11:28+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: ready
requires_human_approval: false
---

# TX Sideway Mean Reversion 正式回測交接

## 使用的資料與 Tool

- Market CLI `data status`：TX、FinMind、2010-01-04 至 2026-07-23、60,942 筆、3 個不可變分區。
- Backtest CLI Engine 1.4.0。
- Strategy：`tx-sideway-mean-reversion` 0.2.0。
- Strategy Library SHA-256：`403b29598e30374d73c2208f60cef7b7bcfad15682629c22ff73357f9bf861f0`。
- Regime Specification：`tx-daily-two-dimensional` 1.0.0。
- 基準 Run：`bt-ddad100d1f08c7a1bdbf`。
- Walk Forward Runs：`bt-f1339f0caddd343cd814`、`bt-cb66ba177ac4ec417048`、`bt-e3b5eebc5088ac04aa17`、`bt-6ec51c232f1656ef6806`。
- 參數穩定性 Runs：`bt-3f9d38586adb5f7830e9`、`bt-ddad100d1f08c7a1bdbf`、`bt-0c3872b7e92b97d1175c`。
- 成本壓力 Runs：`bt-ddad100d1f08c7a1bdbf`、`bt-861bedafb950f6bb5952`、`bt-611edb0a6f200ee13bb7`。

## 結論與證據

- 九個事前 Config 全部成功執行，策略已由 `idea` 轉為 `backtested`。
- 基準：總報酬 2.49%、Sharpe 0.057、最大回撤 -30.05%、118 次完整往返。
- 多單 58 次、空單 60 次；勝率 52.54%；平均持有 5.46 個交易期間。
- 禁止 Regime 與 uncertain Regime 曝險均為 0。
- Walk Forward 四窗報酬依序為 -3.67%、-11.87%、-3.26%、+23.44%。
- Lookback 15／20／30 報酬依序為 -4.92%、+2.49%、+30.19%。
- 單邊成本 2／4／8 點報酬依序為 +2.49%、-2.00%、-10.40%。
- 信心：高；所有 Run、Config、資料、策略與 Regime 雜湊已由 CLI 保存。

## 風險與假設

- 價格正規化報酬不是保證金或完整帳戶權益報酬。
- 每日最大成交量契約換月可能包含不可交易跳動。
- 長期正報酬高度依賴 2023–2026 時間窗與 Lookback 30，基準 Sharpe 偏低。
- 現實成本 4 點後報酬轉負，顯示成本韌性不足。

## 未完成事項

Validation Agent 尚未依 Policy 2.0 產生正式 Decision。

## 接收者下一步

使用基準 Run `bt-ddad100d1f08c7a1bdbf` 與固定 Plan 執行 `backtest validate`；不得修改任何門檻、參數、時間窗或方向。
