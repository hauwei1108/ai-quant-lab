# Tool Gap: Cross-sectional dispersion Market and exact Coverage seams

status: resolved_2026-08-22

The frozen Research Idea needs two read-only public seams that the current registered CLI does not expose.

1. `market data sync/status` product `TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION`, built from FinMind Sponsor
   `TaiwanStockPrice` for one completed date at a time. It must keep only numeric four-digit securities with finite
   positive open and close, calculate each open-to-close return, then persist the cross-sectional median and median
   absolute deviation as immutable research-only observations. Duplicate stock-date rows, invalid required values or
   fewer than 500 eligible securities reject the whole day. The Token must never be exposed.
2. `backtest coverage` support for `tx-taiwan-cross-sectional-coherence-continuation-intraday`. It must count only
   exact Bull-long and Bear-short events with prior-only 252/126/0.30 lower-tail thresholding, same explicit next-day
   TX contract, complete open/close, at most four calendar days gap, and more than three trading days to expiry.

The coverage seam must not calculate returns, PnL, Sharpe, costs, signals or positions. The Engine must remain
unsupported by `backtest run` and `signal` until a later, separately authorized Backtest handoff.

Current evidence: `market health` run `ab393414711f4f99963b67e25ba13cce` has no dispersion product;
`market data status` run `e2db1b083f4f4eb3a018f0e73ae58f8e` confirms the generic raw all-stock product has
only one date. Direct FinMind API, SDK or local-database bypass is forbidden.

Research effect: exact event coverage is blocked. No Strategy Library registration, performance run, Validation,
Paper, Risk, Broker, Automation, deployment or Live effect is authorized.

Resolution: the registered `market data sync/status` seam now writes immutable
`TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION` observations, and the registered coverage-only Backtest Engine counts
the exact aligned events without performance. Market sync run `07bf9117f1734d46ba1cd1c02dbb6c44` wrote 2,208
observations; coverage artifact `coverage/discovery.json` SHA-256
`6873a75108e7cd56b1cbd73c093b6e00a71693ef1d0d7826143c730353f06a38` completed with 82 events and
`coverage_insufficient`. The research is no longer blocked; it is rejected by its frozen total and short-event gates.
