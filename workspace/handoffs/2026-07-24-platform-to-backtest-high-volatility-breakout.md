---
handoff_id: platform-to-backtest-high-volatility-breakout-20260724
task_id: platform-high-volatility-breakout-backtest-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T17:36:00+08:00
from_agent: Platform Agent
to_agent: Backtest Agent
status: ready
requires_human_approval: false
---

# High-Volatility Breakout Backtest Tool 已就緒

## 完成能力

- Backtest Engine 1.6.0 支援 `tx-high-volatility-breakout`。
- FinMind TX 主力序列使用真實 OHLC。
- Donchian、ATR、追蹤停損、最大持有與 Regime Exit 均有逐日狀態證據。
- 禁止 Regime 與 uncertain Regime 曝險可獨立稽核。
- 多空往返、方向損益、失敗突破比例與退出原因均為正式 Metrics。

## 測試

- Backtest：27/27。
- 新增驗證涵蓋 OHLC 選擇、無未來資訊、方向權限、退出優先序、禁止 Regime 零曝險與缺值停止。
- Validation 可依事前 Plan 檢查全部 Walk Forward 合計活動及多空最低往返數。

## 接收者下一步

Backtest Agent 應依已凍結 Candidate 建立基準、Walk Forward、參數穩定性與成本壓力 Config，再建立 Policy 2.0 Validation Plan。不得刪除績效較差的方向、期間或參數。
