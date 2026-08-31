# Tool Gap — Bull opening VWAP plus excessive positive opening-gap veto Coverage

## Observed stop

- Time: `2026-08-31T14:14:37.504260+08:00`
- Command: `backtest coverage`
- Run ID: `968226de9efb49c185035e39df2305da`
- Error: `research_coverage_engine_invalid`
- Event counts read: no
- Performance read: no
- Final unseen history opened: no

The frozen Candidate `tx-bull-opening-vwap-excessive-positive-gap-veto@0.1.0` requires an exact interaction engine. The current Backtest CLI supports the parent VWAP Coverage and a 70th-percentile opening-gap guard inside the foreign-positioning family, but it does not support this frozen 80th-percentile Bull VWAP veto. Reusing the foreign engine would also add institutional, night-session, stop and contract-selection rules that are not part of this hypothesis.

## Minimum approved capability still required

Add research-only Coverage engine `tx-bull-opening-vwap-excessive-positive-gap-veto-intraday`. It must:

1. Reuse the exact 08:46–09:15 HLC3-volume VWAP calculation and Bull-only prior-Regime rule from `tx-regime-opening-vwap-acceptance-intraday`.
2. For every complete TXFR1 minute day, use the completed 08:46 bar open and the previous complete daily front-contract close only when both daily observations use the same explicit contract and are at most four calendar days apart.
3. Build each historical gap as an absolute return. For each execution day, use only the previous 252 valid gaps, require at least 126, exclude the current gap and calculate the 80th percentile with the existing linear-interpolation method.
4. Count the signed current gap strictly above that prior-only absolute-gap threshold as a vetoed conflict. Negative, zero and non-excessive valid gaps retain the base long. Gap data cannot create shorts, reverse direction, add size or change confidence.
5. Require complete minute bars through 13:45 and a valid same-contract gap history. Missing, ambiguous, stale or contract-change observations mean cash.
6. Count recent windows only when the execution date is inside the window and all required threshold inputs are prior-only.
7. Report at least: raw Bull VWAP opportunities, threshold-ready opportunities, retained longs, vetoed conflicts, missing-history cash, contract/gap cash, recent-window retained counts, recent-window veto counts, and `future_gap_observations_used: 0`.
8. Enforce the frozen gates: retained total at least 100, each recent window at least 30 retained events, and at least 20 vetoed conflicts.
9. Set `performance_metrics_calculated: false`, `signal_generated: false` and all Strategy, Paper, Risk, Broker, Automation, Deployment and Live effects to none.

The public verification seam is the existing `backtest coverage` command. Parent VWAP real-data count must remain 197 and the foreign-positioning behavior must remain unchanged. No `run`, performance, Signal, Strategy registration, Paper or deployment support is authorized by this Tool Gap.

## Resolution

The Owner explicitly approved the exact Coverage-only implementation in the current thread. Backtest Engine `2.3.0` now exposes the engine only through `backtest coverage`; it remains absent from `supported_strategies` and `RESEARCH_HYPOTHESIS_ENGINES`.

- Full Backtest tests: 302 passed.
- Strategy tests: 36 passed.
- Parent real-data parity: opening VWAP 197; prior OI-veto retained 72 and vetoed 2.
- Frozen combined Coverage run: `c7f0bd50b6174ad7ac91ed85b42752cf`.
- Result: retained 171, both recent windows passed, but only 15 veto conflicts versus 20 required; Coverage insufficient.
- Performance, Signal, Strategy registration, Paper, Risk, Broker, Automation, Deployment and Live effects: none.
