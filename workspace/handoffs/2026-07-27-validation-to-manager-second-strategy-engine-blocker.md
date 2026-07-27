---
handoff_id: validation-to-manager-second-strategy-engine-blocker-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T12:46:11+08:00
from_agent: Validation Agent and Research Agent
to_agent: AI Hedge Fund Manager
status: platform_development_decision_required
requires_human_approval: true
---

# 第二個TMF策略已到Engine決策點

## 本輪結論

`tmf-bull-low-prior-day-carry-intraday 0.1.0`被探索性拒絕，不能進入Paper。現行已登錄Engine沒有另一個同時符合下列條件的候選：

- 與期限結構Carry不同或真正互補。
- 一口TMF符合20萬元帳戶。
- 日內收盤歸零。
- 有確定性Backtest及Signal Runtime。
- 能沿用現有Paper Broker與對帳鏈。

## 已排除的路線

- TMF Directional Carry：既有Baseline總報酬約-10.43%、Sharpe -0.427。
- TMF High-Volatility Breakout：總報酬約-5.87%、Sharpe -0.297。
- TMF Confirmed Reversion：適用Regime觀察為0。
- TMF Bull Low Intraday Carry：總報酬約-9.15%、Sharpe -1.955。
- 多日Trend、Mean Reversion與Breakout：缺少Paper Signal Runtime，且跨日持有不符合現行EOD-flat安全鏈。
- Calendar Spread：需要兩腿且缺少Paper Runtime，不符合目前一口總契約上限。

## 最佳下一研究方向

既有研究已選出`index-prior-day-price-shock-intraday-reversal`：

- 使用前一完整日盤的價格衝擊與真實波幅。
- 下一完整日盤採反向open-to-close。
- 收盤強制歸零。
- 訊號不使用期限結構，能真正分散現行Carry。
- TMF既有日線OHLC資料足以研究。

目前阻塞是缺少獨立Backtest／Signal Engine，詳見：

`workspace/tool-gaps/2026-07-25-prior-day-price-shock-intraday-reversal-engine.md`

## 待批准

是否允許下一階段進入平台開發模式，先定義並實作`tx-prior-day-price-shock-intraday-reversal` CLI Engine與Golden Tests。批准只代表建立研究Tool，不代表策略通過、進入Paper或交易。

