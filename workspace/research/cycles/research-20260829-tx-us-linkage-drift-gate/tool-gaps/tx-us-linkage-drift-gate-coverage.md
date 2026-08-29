# TX–US linkage drift gate Coverage Tool Gap

## Need

The approved research method needs a deterministic, coverage-only Backtest CLI capability that:

1. loads bounded `TX` and `US-RISK` snapshots through their existing verified readers;
2. maps each completed US cash close only to the next eligible TX day;
3. calculates the frozen 20-day linkage features and the prior-only drift score in `research-plan.yaml`;
4. reports dates, coverage, missing mappings and `cash_only_research_gate` counts without PnL, direction, sizing, Signal, Strategy, Paper, Risk, Broker, Automation or Live effects.

## Resolved data-contract issue

The current `US-RISK` catalog had a snapshot beginning 2020-03-23 and ending after the plan's sealed final-history boundary. The existing loader would have opened the full snapshot before filtering dates. A new Market CLI read-only official-US request, explicitly bounded to `2016-08-12` through `2025-08-19`, created immutable snapshot `17221c5fd9304372841e37cc661132c3` (SHA-256 `7fcc1e3e1a8de2537d834cc8be73d49b3b2354c46aef9d79d5d8f9b936f0b8d1`) without accessing the sealed interval.

Backtest now selects only immutable TX and US-RISK source snapshots whose requested range itself ends no later than the selected research end. It rejects a future-ending US snapshot rather than silently filtering a file it has already read.

## Why the existing CLI is insufficient

`backtest drift-coverage` now provides the required deterministic, no-PnL calculation. It has targeted regression tests for prior-only calculation, coverage-only effects and rejection of a future-ending US snapshot.

## Stop condition

Coverage completed with 124 historical-mechanism and 79 recent-OOS cash-only observations, both above the fixed 40-observation minimum. No performance result has been produced. The method remains research-only until a human selects a named non-Paper benchmark for a separately governed comparison; it cannot affect any existing Experimental Paper strategy.
