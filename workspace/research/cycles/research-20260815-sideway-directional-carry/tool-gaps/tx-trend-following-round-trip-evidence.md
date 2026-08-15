# TX Trend-Following research evidence gap

Status: recorded, not fixed in this research task.

The registered `tx-trend-following` engine calculates aggregate daily performance and regime attribution, but it does not preserve complete round trips, holding duration, or exit reasons for a multi-day stateful strategy. The current Backtest Agent contract requires those fields before the engine can support a new formal multi-day Candidate.

Research effect: the slow moving-average regime-specialist idea is not selected or backtested in this cycle. This is not evidence that the investment hypothesis fails; its status remains blocked by insufficient backtest evidence.

Paper, Risk, Broker, Automation, and Live effect: none.
