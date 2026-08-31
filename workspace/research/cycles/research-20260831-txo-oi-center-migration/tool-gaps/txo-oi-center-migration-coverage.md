# Tool Gap: TXO OI-center migration Coverage

Status: resolved by Backtest Engine 2.1.0 and verified by Coverage run `26288d774c3741849dcb453e1136ed5e`.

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

Completion evidence:

- Shared OI-chain tests verify paired Call／Put arithmetic, unique maximum parity, weighted center, expiry selection and duplicate-leg rejection.
- Dynamic tests verify Bull-up long, Bear-down short, Sideway cash, same-contract migration and zero performance output.
- `coverage/pre-holdout.json` has SHA-256 `188ed7ad6bc293c6c6f81897a48cf5aaadafc95c51dab3af2edc001db371b744`, `performance_metrics_calculated=false`, `future_option_observations_used=0` and `signal_generated=false`.
