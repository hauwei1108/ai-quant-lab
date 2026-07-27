---
handoff_id: validation-to-research-tmf-multi-strategy-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T12:10:34+08:00
from_agent: Validation Agent
to_agent: Research Agent and Review Agent
status: no_candidate_qualified
requires_human_approval: false
---

# TMF多策略探索判定

## 結論

本輪兩個Candidate均保持`backtested`，沒有任何策略取得`validated_candidate`、Paper或Live資格。

## High-Volatility Breakout

- 判定：`exploratory_rejected_no_aggregate_edge`。
- 總報酬約-5.87%、Sharpe -0.297、6筆完整往返且沒有空單，失敗突破率83.33%。
- 0.1.0停止後續評估，不得透過調整參數或挑選期間救回。

## Sideway Confirmed Reversion

- 判定：`insufficient_regime_coverage`。
- 375筆評估觀察中沒有`Sideway × Low/Normal`，因此沒有armed、進場或交易。
- 維持版本凍結；等待新的前瞻Regime證據。任何改變適用Regime的做法都是新假設。

## 研究含義

- 「把TX策略換成TMF就能增加可用策略」的假設不成立。
- 下一輪優先尋找不同經濟機制與更符合TMF實際Regime分布的日內策略，不以這兩個版本做小幅調參。
- 現行`tmf-prior-day-carry-intraday 0.1.0` Experimental Paper完全不受影響。

## 未完成事項

- 兩個既有Engine沒有Strategy Runtime的Paper Signal CLI。
- 兩個策略均跨日持有，與目前`end_of_day_flat` Paper Context不相容。
- 上述缺口只在未來新Candidate先取得研究資格後才值得進入平台開發評估。

