# Tool Gap: foreign-options agreement multi-day coverage

Status: resolved by Backtest Engine 2.0.0 and verified by Coverage run `8073d3615ea84b51acd02b8ec304801a`.

## Blocked research step

The frozen hypothesis `tx-foreign-options-agreement-multiday-persistence@0.1.0` cannot run its performance-free Coverage gate through the registered Backtest CLI.

`backtest health` at `2026-08-31T10:35:01+08:00` reports `tx-foreign-positioning-global-intraday`, but no registered foreign-positioning multi-day engine. Reusing the intraday engine would incorrectly count overlapping daily signals as separate day-flat trades and cannot verify held-contract identity, weekend crossings, fixed entry stop, maximum holding or opposite-signal exit.

No Coverage, return, PnL, win rate or final holdout content was read for the new holding rule.

## Minimum required registered capability

Add research-only engine `tx-foreign-positioning-agreement-multiday` to `backtest coverage` before any performance run. It must:

- reuse the parent strategy's prior-only foreign futures position, futures change, foreign TXO confirmation and opening-gap calculations without threshold changes;
- validate the frozen entry-stop parameter but conservatively count overlap without reading post-entry prices or evaluating stop touches;
- accept the frozen five-trading-day, no-roll, no-stacking and no-same-day-reversal state machine;
- use one explicit held near contract and reject substitution;
- map each completed institutional observation and prior completed Regime only to information available before entry;
- count non-overlapping complete round trips, long/short counts, historical/recent counts, weekend crossings, expiry exits, forbidden Regime entries and end-of-sample open positions;
- calculate no returns, prices after exit, PnL, win rate, Sharpe or best-trade statistic;
- keep the final 2025-08-20 through 2026-08-19 holding-rule period sealed;
- expose no Signal Runtime, Strategy lifecycle, Paper, Risk, Broker, Automation, deployment or Live capability.

The CLI must fail closed on missing institutional dates, missing Regime, incomplete daily OHLC, ambiguous contract identity, expiry-calendar uncertainty or future-reference use. Direct API, SDK, DuckDB or ad-hoc scripts are forbidden substitutes.

## Completion check

The gap is resolved only when `backtest health` advertises the engine as Coverage-only, target tests prove zero performance fields and future-reference rejection, and the unchanged frozen hypothesis can produce one immutable Coverage artifact under the Repository CLI contract.

Completion evidence:

- `backtest health` advertises `tx-foreign-positioning-agreement-multiday` only in `coverage_only_engines`.
- Target tests verify non-overlap, opposite-signal exit, no same-day reversal, no contract substitution, uncertain-Regime exit, closed-session counting, duplicate-date rejection and parent-signal batch parity.
- `coverage/pre-holdout.json` has SHA-256 `bcad25c5871b8e14b4bf3195345c6fde467f854e53796b85035777f88b72c97b`, `performance_metrics_calculated=false`, `future_price_observations_used=0` and `signal_generated=false`.
