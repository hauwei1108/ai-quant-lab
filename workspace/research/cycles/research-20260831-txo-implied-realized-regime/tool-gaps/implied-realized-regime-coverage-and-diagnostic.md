# Tool Gap — TXO implied/realized Regime Coverage and diagnostic

## Observed stop

- Time: `2026-08-31T16:56:37.630613+08:00`
- Attempted command: `backtest regime-coverage`
- Run ID: `b7122a3415bf423da3e4dfc0107c674b`
- Error: `invalid_input`
- Ratio or outcome counts read: no
- Trend-efficiency or range metrics read: no
- Strategy performance read: no
- Final unseen history opened: no

Backtest has dense read-only TX and TXO loaders plus the frozen ATM-pair evaluator, but no market-Regime research command. A Schema-v5 Strategy Candidate is intentionally not used because this study creates no direction, position, return or Strategy lifecycle effect.

## Required capability

Add two research-only commands:

1. `backtest regime-coverage --plan <frozen_plan.yaml> --output <coverage.json>`
2. `backtest regime-diagnostic --plan <same_frozen_plan.yaml> --coverage <passed_coverage.json> --output <diagnostic.json>`

The Coverage command must:

- accept only the frozen `txo-implied-realized-trend-efficiency-regime@0.1.0` plan;
- reuse the exact 15–45 calendar-day monthly ATM Call＋Put selection, 0.5% maximum moneyness error, positive settlement prices and minimum one-lot OI per leg from the existing ATM implied-move family;
- compute TX `volatility20` exactly as Market CLI: 20 simple close-to-close returns, sample standard deviation, annualized by `sqrt(252)`;
- scale realized volatility by `sqrt(option_calendar_days_to_expiry / 365)` and divide implied-move fraction by that positive finite value;
- calculate prior-only linear-interpolation p20/p80 from at most 252 ratio observations after at least 126, excluding the current ratio;
- require the next complete same-TX-contract day, at most four calendar days, expiry-safe by more than three trading days, and complete positive OHLC;
- count total ratio-ready outcomes, high and low states, and each state in both frozen recent windows;
- enforce total 1,000, high 150, low 150, and each state/window 60 before any diagnostic outcome is released;
- output `performance_metrics_calculated: false`, `strategy_signal_generated: false` and all authority effects as none.

The Diagnostic command must verify exact Plan and passed Coverage hashes before it can return only:

- high/low median next-day directional efficiency `abs(close-open)/(high-low)`;
- high/low median next-day normalized range `(high-low)/open`;
- the same fixed differences in each recent window;
- deterministic pass/fail against the frozen 0.05 efficiency gap, 10% range ratio and same-sign window gates.

It must not return trade direction, strategy return, PnL, cost-adjusted metrics, win rate, Sharpe, position, order, Strategy registration, Signal, Paper, Risk, Broker, Automation, Deployment or Live effects. Data after `2025-08-19` must remain inaccessible until unchanged pre-holdout stages pass. Parent ATM Bear Coverage and every existing Backtest Engine must retain real-data parity.

## Resolution

The Owner explicitly approved both no-PnL commands. Backtest Engine `2.4.0` now provides hash-bound `regime-coverage` and `regime-diagnostic`; neither command supports Strategy performance, direction, Signal, Paper or Live.

- Backtest tests: 308 passed.
- Strategy tests: 36 passed.
- Parent ATM Bear real-data parity: 39 events and 1,537 paired observations.
- Coverage: 1,023 ratio-ready outcomes; high 237, low 224; all gates passed.
- Diagnostic: rejected; directional-efficiency difference 0.0328 below 0.05 and normalized-range ratio 0.9416 below 1.10.
- Strategy PnL, Signal, Strategy registration, Paper, Risk, Broker, Automation, Deployment and Live effects: none.
