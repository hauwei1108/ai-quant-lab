# Tool Gap — Bull opening VWAP plus prior-day OI-center veto Coverage

## Observed stop

- Time: `2026-08-31T11:50:40.903235+08:00`
- Command: `backtest coverage`
- Run ID: `d7d8b293e5384c308c02177d299e3e0b`
- Error: `research_coverage_engine_invalid`
- Event counts read: no
- Performance read: no
- Final unseen history opened: no

The frozen Candidate `tx-bull-opening-vwap-oi-center-downward-veto@0.1.0` requires an exact interaction engine. The current Backtest CLI supports the parent VWAP Coverage and the parent OI-center Coverage separately, but cannot join a prior-day OI observation to the next execution day's minute VWAP event without changing the tested mechanism.

## Minimum approved capability still required

Add research-only Coverage engine `tx-bull-opening-vwap-oi-center-downward-veto-intraday`. It must:

1. Reuse the exact 08:46–09:15 HLC3-volume VWAP calculation and Bull-only rule from `tx-regime-opening-vwap-acceptance-intraday`.
2. Reuse the exact paired Call-plus-Put OI weighted center, monthly 5–20 calendar-day contract selection, same-contract comparison, four-calendar-day maximum gap and normalized `-0.25%` inclusive downward threshold from `txo-oi-center-migration-regime-continuation-intraday`.
3. Use only the prior completed TXO position observation and prior completed Regime for an execution-day 09:16 decision. No execution-day option observation is allowed.
4. Require a valid OI migration observation for each otherwise valid Bull VWAP opportunity. Missing, ambiguous, unpaired, contract-mismatched or stale OI data means cash.
5. Count a valid migration at or below `-0.0025` as a vetoed conflict. Count every other valid migration as a retained long. The OI input cannot create shorts, reverse direction, add size or change confidence.
6. Require the prior-day TX contract, execution-day TX contract and selected TXO underlying contract to remain consistent and expiry-safe. Both source and execution dates must remain inside the applicable evaluation or recent window.
7. Report at least: raw Bull VWAP opportunities, valid OI-filter opportunities, retained longs, vetoed conflicts, missing/invalid-filter cash, contract/expiry/gap cash, recent-window retained counts, recent-window veto counts, and `future_option_observations_used: 0`.
8. Enforce the frozen gates: retained total at least 100, each recent window at least 30 retained events, and at least 20 vetoed conflicts.
9. Set `performance_metrics_calculated: false`, `signal_generated: false` and all Strategy, Paper, Risk, Broker, Automation, Deployment and Live effects to none.

The public verification seam is the existing `backtest coverage` command. Existing parent-engine real-data counts must remain unchanged. No `run`, performance, Signal, Strategy registration, Paper or deployment support is authorized by this Tool Gap.

## Resolution

The Owner explicitly approved the exact Coverage-only implementation in the current thread. Backtest Engine `2.2.0` now exposes the engine only through `backtest coverage`; it remains absent from `supported_strategies` and `RESEARCH_HYPOTHESIS_ENGINES`.

- Targeted and full Backtest tests: 297 passed.
- Strategy tests: 36 passed.
- Parent real-data parity: opening VWAP 197 events; OI-center migration 97 events.
- Frozen combined Coverage run: `2af69cbc01b54cddab400c8e0bd8a2ba`.
- Result: 72 retained events and 2 vetoed conflicts; Coverage insufficient.
- Performance, Signal, Strategy registration, Paper, Risk, Broker, Automation, Deployment and Live effects: none.
