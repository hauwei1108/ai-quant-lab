# TX–US linkage drift gate Coverage Tool Gap

## Need

The approved research method needs a deterministic, coverage-only Backtest CLI capability that:

1. loads bounded `TX` and `US-RISK` snapshots through their existing verified readers;
2. maps each completed US cash close only to the next eligible TX day;
3. calculates the frozen 20-day linkage features and the prior-only drift score in `research-plan.yaml`;
4. reports dates, coverage, missing mappings and `cash_only_research_gate` counts without PnL, direction, sizing, Signal, Strategy, Paper, Risk, Broker, Automation or Live effects.

## Blocking data-contract issue

The current `US-RISK` catalog has a snapshot beginning 2020-03-23 and ending after the plan's sealed final-history boundary. The existing loader opens the full snapshot before filtering dates. Therefore a Coverage command ending on 2025-08-19 would still inspect 2025-08-20 onward, violating the frozen `final_unseen_history` boundary.

The required first capability is a Market-owned immutable `US-RISK` slice whose source snapshot itself ends no later than the selected research end. It must be created without opening the sealed interval. Until that source contract exists, Backtest must reject this method rather than silently filter a file it has already read.

## Why the existing CLI is insufficient

`backtest health` confirms the existing engines can use TX and US-risk data for named strategy research, but it has no generic deterministic change-point or linkage-drift Coverage engine. Research Agent must not query local DuckDB directly or substitute an ad-hoc script. A new Backtest engine is only meaningful after the bounded US snapshot contract above exists.

## Stop condition

No Coverage or performance result has been produced. The method remains a research-only plan until the bounded US snapshot and Coverage capabilities are separately implemented and tested. It cannot affect any existing Experimental Paper strategy.
