# Tool Gap — Bull slow trend full-session fixed-stop Coverage

## Observed stop

- Time: `2026-08-31T19:51:30.023999+08:00`
- Command: `backtest coverage`
- Run ID: `253f2c0444354a8cb1762ecdb30b7591`
- Error: `research_coverage_engine_invalid`
- Event counts read: no
- Performance read: no
- Final unseen history opened: no

The parent `tx-trend-following` Engine values one held contract from completed day close to completed day close. It cannot prove the new Exposure: post-close next-session entry, day/night fixed stop, closed-interval gap fill, held-contract session continuity, and stop-latched reset rearm.

## Required Coverage-only capability

Add `tx-trend-following-full-session-fixed-stop` as a research-only Coverage Engine for the exact TX/TMF `0.2.0` drafts. It must:

1. Reproduce the parent Bull-only SMA20>SMA120 and completed-Regime rule without changing windows, holding limit or expiry safety.
2. Enter at the first complete same-contract session open after the completed day signal: same-date night first, otherwise next available day session.
3. Preserve one explicit held contract; substitution and roll-open are forbidden.
4. Evaluate a fixed 1,200-point long stop in every complete night/day session. If session open is at or below stop, use the session open; otherwise a low touch is stop-evaluable at the stop price. Coverage may count touches and gaps but must not calculate PnL.
5. Evaluate completed-day Regime, SMA, 20-trading-day, expiry and front-contract exit conditions only after the day completes, then require the next tradable held-contract session open for exit.
6. After a stop, block reentry until a completed day observes Regime not Bull or SMA20<=SMA120; only a later Bull plus SMA20>SMA120 may rearm.
7. Count complete episodes, stop-evaluable episodes, normal-session stop touches, closed-gap stop exits, planned-loss overrun observations, reset observations, blocked immediate reentries, missing day/night segments, contract substitutions, expiry failures and sample-end open positions.
8. Enforce TX minimum 100 complete episodes, old-mechanism 50 and recent 30; enforce TMF minimum 12. Any incomplete open position or missing required stop segment fails Coverage.
9. Set `performance_metrics_calculated: false`, `signal_generated: false`, and all Strategy, Paper, Risk, Broker, Automation, Deployment and Live effects to none.

Only after both frozen Coverage drafts pass may a separate performance implementation be considered. Daily parent real-data metrics and every existing cross-session Engine must retain parity.

## Authority

The Owner delegated non-risk technical details to the Agent after approving the exact 12,000 TWD／1,200-point design. This authorizes the minimum Coverage-only implementation, but not Performance, Strategy registration, Paper activation, Risk-policy change or deployment.

## Resolution

Backtest Engine `2.5.0` now provides the exact Coverage-only state machine. TX Coverage passed with 193 complete episodes, including 133 old-mechanism and 60 recent episodes; stop touches were 2 and all integrity counts were zero. TMF Coverage had only 1 complete pre-holdout episode versus 12 required, so the research stopped before Performance. The Engine remains absent from `supported_strategies` and has no Signal, Paper, Risk, Broker, Automation, Deployment or Live authority.

Verification: Backtest 312 passed, Strategy 36 passed, all Go tests and `go vet` passed, and the unchanged parent daily Engine reproduced 23,412 net points across 208 round trips.
