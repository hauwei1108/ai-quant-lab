# TX–US linkage drift gate Coverage Tool Gap

## Need

The approved research method needs a deterministic, coverage-only Backtest CLI capability that:

1. loads bounded `TX` and `US-RISK` snapshots through their existing verified readers;
2. maps each completed US cash close only to the next eligible TX day;
3. calculates the frozen 20-day linkage features and the prior-only drift score in `research-plan.yaml`;
4. reports dates, coverage, missing mappings and `cash_only_research_gate` counts without PnL, direction, sizing, Signal, Strategy, Paper, Risk, Broker, Automation or Live effects.

## Why the existing CLI is insufficient

`backtest health` confirms the existing engines can use TX and US-risk data for named strategy research, but it has no generic deterministic change-point or linkage-drift Coverage engine. Research Agent must not query local DuckDB directly or substitute an ad-hoc script.

## Stop condition

No Coverage or performance result has been produced. The method remains a research-only plan until a bounded CLI capability is separately implemented and tested. It cannot affect any existing Experimental Paper strategy.
