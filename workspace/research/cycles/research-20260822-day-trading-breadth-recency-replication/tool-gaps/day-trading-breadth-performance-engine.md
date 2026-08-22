# Day-Trading Breadth Costed-Performance Engine Tool Gap

## Current research state

The frozen recent-coverage design passed without changing its formula or thresholds:

- 2019-01-02 through 2025-08-19: 107 exact events, including 75 Bull-short and 32 Bear-long events;
- 2019-01-02 through 2021-12-30: 42 events, above the frozen per-window minimum of 12;
- 2022-01-03 through 2025-08-19: 64 events, above the frozen per-window minimum of 12.

No performance was calculated and the 2025-08-20 through 2026-08-19 final holdout remains sealed.

## Missing capability

`tx-taiwan-day-trading-breadth-overheat-reversal-intraday` is explicitly registered as coverage-only. Backtest CLI
cannot yet execute its frozen next-day, same-contract, day-open-to-day-close rule; apply 6 points per side and the
predeclared 8-points-per-side stress; or preserve per-window and per-Regime round trips, costs, drawdown and returns.

The next valid step requires a deterministic Backtest CLI performance implementation and golden tests. A notebook,
temporary script or direct database calculation is not an acceptable substitute. Until then the family is
`coverage_sufficient_waiting_backtest_capability`, not profitable, backtested, registered, qualified or Paper-ready.

No Strategy Library, Paper, Risk, Broker, Automation, deployment or Live effect is authorized.
