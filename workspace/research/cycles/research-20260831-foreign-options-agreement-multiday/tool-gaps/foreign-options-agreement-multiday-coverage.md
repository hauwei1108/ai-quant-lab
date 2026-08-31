# Tool Gap: foreign-options agreement multi-day coverage

## Blocked research step

The frozen hypothesis `tx-foreign-options-agreement-multiday-persistence@0.1.0` cannot run its performance-free Coverage gate through the registered Backtest CLI.

`backtest health` at `2026-08-31T10:35:01+08:00` reports `tx-foreign-positioning-global-intraday`, but no registered foreign-positioning multi-day engine. Reusing the intraday engine would incorrectly count overlapping daily signals as separate day-flat trades and cannot verify held-contract identity, weekend crossings, fixed entry stop, maximum holding or opposite-signal exit.

No Coverage, return, PnL, win rate or final holdout content was read for the new holding rule.

## Minimum required registered capability

Add research-only engine `tx-foreign-positioning-agreement-multiday` to `backtest coverage` before any performance run. It must:

- reuse the parent strategy's prior-only foreign futures position, futures change, foreign TXO confirmation and opening-gap calculations without threshold changes;
- accept the frozen five-trading-day, fixed-entry-stop, no-roll, no-stacking and no-same-day-reversal state machine;
- use one explicit held near contract and reject substitution;
- map each completed institutional observation and prior completed Regime only to information available before entry;
- count non-overlapping complete round trips, long/short counts, historical/recent counts, weekend crossings, expiry exits, forbidden Regime entries and end-of-sample open positions;
- calculate no returns, prices after exit, PnL, win rate, Sharpe or best-trade statistic;
- keep the final 2025-08-20 through 2026-08-19 holding-rule period sealed;
- expose no Signal Runtime, Strategy lifecycle, Paper, Risk, Broker, Automation, deployment or Live capability.

The CLI must fail closed on missing institutional dates, missing Regime, incomplete daily OHLC, ambiguous contract identity, expiry-calendar uncertainty or future-reference use. Direct API, SDK, DuckDB or ad-hoc scripts are forbidden substitutes.

## Completion check

The gap is resolved only when `backtest health` advertises the engine as Coverage-only, target tests prove zero performance fields and future-reference rejection, and the unchanged frozen hypothesis can produce one immutable Coverage artifact under the Repository CLI contract.
