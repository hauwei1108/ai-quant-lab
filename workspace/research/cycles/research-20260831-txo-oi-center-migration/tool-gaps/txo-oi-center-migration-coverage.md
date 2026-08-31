# Tool Gap: TXO OI-center migration Coverage

## Blocked research step

The frozen hypothesis `txo-oi-center-migration-regime-continuation@0.1.0` has no registered `backtest coverage` engine. Existing `txo-oi-strike-magnet-sideway-reversion-intraday` enforces a unique maximum-OI strike, current-price distance and Sideway reversion, so reusing it would test a different mechanism.

No dynamic migration event count, return, PnL, win rate or final holdout content has been read.

## Minimum required registered capability

Add Coverage-only engine `txo-oi-center-migration-regime-continuation-intraday`. It may reuse the existing immutable TXO option-chain loader and expiry validation, but must independently enforce:

- nearest monthly contract 5–20 calendar days from expiry;
- at least ten strikes that each have both Call and Put open interest;
- combined OI weighted-center formula over the entire paired-strike chain;
- consecutive complete observations of the same option contract;
- absolute normalized center migration at least 0.25% of current completed TX settlement;
- Bull-up long and Bear-down short only, with all other combinations cash;
- next complete TX day, same explicit contract, maximum four-calendar-day gap, at least three trading days to expiry and day-close flat;
- total, long, short and both frozen recent-window event counts with no performance fields;
- final 2025-08-20 through 2026-08-19 period sealed.

The engine must report chain-ready dates, same-contract migration-ready dates, below-threshold dates, Regime mismatch cash, contract-change cash, expiry cash and missing execution cash. It must calculate no return, PnL, win rate, Sharpe, best trade or Signal.

Direct provider API, SDK, DuckDB or ad-hoc scripts are forbidden substitutes.

## Completion check

The gap is resolved only when `backtest health` advertises this engine only under `coverage_only_engines`, target tests prove weighted-center arithmetic, same-contract pairing, prior-day Regime use, final-holdout rejection and zero performance fields, and the unchanged Candidate can create one immutable Coverage artifact.
