# Tool Gap: Weak-close breadth Market and Backtest seams

status: open

The frozen Research Idea needs registered read-only Market and Backtest seams that are not currently available.

1. `market data sync/status` product `TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH`, built from FinMind Sponsor `TaiwanStockPrice` for one completed date at a time. For numeric four-digit securities with positive `high`, `low`, `close` and `high > low`, it must store the eligible count, the count with `(close-low)/(high-low) <= 0.20`, their ratio, source identity/hash, and a next-trading-day-only availability boundary. A date with fewer than 500 eligible securities is unusable. Observations are immutable and research-only; the token must never be exposed.
2. `backtest coverage` support for `tx-taiwan-weak-close-breadth-bear-continuation-intraday`. It must count only exact Bear-short events whose prior completed weak-close share is at or above a prior-only 252-observation 80th percentile after at least 126 prior observations, whose same signal-day TX open-to-close return is negative, and whose next complete explicit near-contract day is safe to trade. Coverage must report combined-recent and each recent-window counts without returns or PnL.
3. Only after Coverage passes its fixed 60/20/20 gate may `backtest run` calculate the frozen open-to-close short under 6- and 8-point-per-side costs, recent-window robustness, and PnL without the largest winner. The sealed final holdout remains inaccessible until every prior gate passes unchanged.

Direct FinMind API, SDK or local-database bypass is forbidden. This gap does not authorize Strategy Library registration, AWS Qualification, Paper, Risk, Broker, Automation, deployment or Live effects.

Current native evidence:

- 2026-08-24 12:21:04+08:00, `market data sync --dry-run` run `caff1b6e3e2e492a9b52a5bad40bebc5` rejected the frozen dataset/product before any download with `capability_unavailable`.
- 2026-08-24 12:21:09+08:00, `backtest coverage` run `1bf5677b1a4642bc8a505bc5f1a410d8` rejected the frozen Candidate before any data, event count or performance access with `research_coverage_engine_invalid`.
- The generic `TAIWAN-STOCK-DAILY-ALL` immutable store currently has only one date, so it cannot support the frozen history.

Therefore Coverage and performance remain unknown. No threshold has been changed and the sealed final holdout has not been opened.
