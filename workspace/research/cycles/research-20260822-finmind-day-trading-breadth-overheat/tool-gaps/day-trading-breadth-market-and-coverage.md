# Tool Gap: Day-trading breadth Market and exact Coverage seams

status: resolved_2026-08-22

The frozen Research Idea needs two read-only public seams that the current registered CLI does not expose.

1. `market data sync/status` product `TAIWAN-DAY-TRADING-BREADTH`, built from FinMind Sponsor `TaiwanStockDayTrading` for one completed date at a time and the already immutable `positive_turnover_security_count` in `TAIWAN-TOP10-TURNOVER-CONCENTRATION`. It must write immutable research-only observations for `day_trading_participation_breadth`, preserve both source hashes, reject invalid or duplicate stock-date rows, and never expose the token. Reusing the existing denominator avoids a second TaiwanStockPrice download.
2. `backtest coverage` support for `tx-taiwan-day-trading-breadth-overheat-reversal-intraday`. It must count only exact Bull-short and Bear-long events with prior-only 252/126/0.80 thresholding, same explicit next-day TX contract, complete open/close, at most four calendar days gap, and more than three trading days to expiry.

The coverage seam must not calculate returns, PnL, Sharpe, costs, signals or positions. The Engine must remain unsupported by `backtest run` and `signal` until a later, separately authorized Backtest handoff.

Current evidence: `market health` run `e048d521bf0f48b4bdcda29d91bae9d7` has no day-trading product. `backtest coverage` run `9f3e0122df2146c7bf1a892075b370ff` failed before data access with `research_coverage_engine_invalid`. `market data status` run `cdfbc3e8ce17408386d9e675d40ad323` confirms the generic raw all-stock product has only one date, so the validated denominator must be reused from the existing turnover-concentration product. Direct FinMind API, SDK or local-database bypass is forbidden.

Research effect: exact event coverage is blocked. No Strategy Library registration, performance run, Validation, Paper, Risk, Broker, Automation, deployment or Live effect is authorized.

Resolution: the registered `market data sync/status` seam now writes immutable `TAIWAN-DAY-TRADING-BREADTH`
observations using the official `Volume`, `BuyAmount`, and `SellAmount` fields, and the registered coverage-only Backtest
Engine counts the exact symmetric events without performance. Market sync run `f0eb93ad621a409789cdb4be7b371232`
wrote 1,218 observations; coverage artifact `coverage/discovery.json` SHA-256
`bd61097221b65b4d86751e0989fd99b0cd1fcbfd55e84f8ae680ae513c1f990f` completed with 48 events and
`coverage_insufficient`. The research is no longer blocked; it is rejected by its frozen total-event gate.
