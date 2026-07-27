---
tool_gap_id: backtest-term-structure-carry-20260724
created_at: 2026-07-24T18:03:00+08:00
reported_by: Research Agent
task_id: research-tx-term-structure-carry-2026-07-24
status: resolved
severity: blocking
resolved_at: 2026-07-24T18:11:00+08:00
---

# Backtest CLI 缺少期限結構 Calendar Spread 狀態機

## 現有能力

`backtest health` 回傳 Engine 1.6.0，只支援：

- `tx-trend-following`
- `tx-sideway-mean-reversion`
- `tx-sideway-confirmed-reversion`
- `tx-high-volatility-breakout`

## 缺少能力

`tx-term-structure-carry 0.1.0` 需要：

- 使用與 Market CLI 一致的相鄰月份選約與日盤結算價。
- 每個決策日只用過去合格觀察計算滾動分位。
- 一比一 long／short Calendar Spread 兩腿持倉與點數損益。
- 對持有的契約月份逐腿標記，禁止月份替代、補值與單腿裸露。
- 流動性、月份組合、Regime、最長持有與至少一日 re-arm 現金狀態。
- 進場／退出各兩腿的成本與方向別、Regime 別、換月事件統計。

## 邊界

Research Agent 不得直接讀資料建立臨時回測，也不得修改 Candidate。Platform 任務須先定義 CLI 契約、固定測試及完整性失敗行為，通過後才能回到 Backtest Agent 執行。

## 解決結果

Backtest Engine 已升級至 1.7.0，並新增：

- 與 Market CLI 一致的相鄰月份選約及日盤結算曲線。
- 排除訊號日與未來資料的滾動分位。
- 一比一 long／short Calendar Spread 狀態、逐腿標記與每 leg-side 成本。
- 流動性、Regime、換月、最長持有與 pair-change 現金狀態。
- 持有腿缺價硬性停止、單腿裸露零容忍及完整往返證據。

驗證：

- Backtest CLI 測試：32/32 通過。
- `backtest health`：Engine 1.7.0、`tx-term-structure-carry` 與 `calendar_spread_state_aware=true`。
- Platform 階段未執行正式歷史回測，也未查看策略績效。
