# TX Trend-Following research evidence gap

Status: resolved by Backtest Engine 1.47.0.

The registered `tx-trend-following` engine now preserves complete round trips, holding duration, exit reasons, period-level evidence, Regime trade attribution, and explicit held-contract prices. Contract changes force an exit and a cash period; missing held-contract prices fail closed; same-period reversal and contract substitution are forbidden.

Research effect: the evidence blocker is removed. A separately frozen slow moving-average Regime Specialist may now proceed through coverage, registration, historical backtest, and independent validation without treating this Tool Gap as investment evidence.

Paper, Risk, Broker, Automation, and Live effect: none.
