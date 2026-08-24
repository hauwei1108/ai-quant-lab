# Tool Gap: Leveraged/inverse ETF attention Market and Backtest seams

status: resolved_coverage_only_capability_verified

The frozen Research Idea needs two registered, research-only capabilities that do not currently exist.

1. `market data sync/status` for dataset `leveraged-inverse-etf-attention` and product
   `TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION`. It must read FinMind Sponsor `TaiwanStockPrice`, preserve only
   exact securities `00631L` and `00632R`, and use only `Trading_money`. Every usable date must have one
   unique row for each ETF and positive trading money. It must store each component trading money, their sum,
   and `00631L / (00631L + 00632R)` as an immutable, resumable, next-trading-day-only research artifact.
   This quantity is trading attention and must never be labeled ETF net flow, subscription or redemption.
2. `backtest coverage` for `tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday`. It must use
   the prior 252 complete pair observations, excluding the signal day, with nearest-rank p20 and p80. A short
   event needs the current leveraged attention share strictly above p80, positive signal-day TX open-to-close,
   prior-completed Sideway Low/Normal and a safe next complete TX day. A long event is the symmetric p20 plus
   negative TX case. It reports only total, long, short and recent-window event counts without returns or PnL.
3. Only if Coverage passes 100 total, 20 each direction and 30 each recent window may a later separately
   bounded `backtest run` calculate the unchanged next-day open-to-close rule at 6 and 8 points per side.
   The 2025-08-20 through 2026-08-19 final holdout remains sealed until all pre-holdout gates pass.

Direct FinMind API, SDK or local-database bypass is forbidden. The capability does not authorize Strategy
Library registration, AWS Qualification, Paper, Risk, Broker, Automation, deployment or Live effects. It also
does not permit changing the ETF pair, Trading_money field, rolling window, p20/p80, TX confirmation, Sideway
Low/Normal scope, direction mapping, cost or falsification gates after any new ETF value or event count is seen.

Native precheck before any new ETF value, event count or performance result:

- `market data sync --dry-run` run `e7c6035279d0468f8606cba73a409934` stopped with
  `capability_unavailable`; no FinMind download occurred.
- `backtest coverage` run `c787fb3bb747413ba6bed69b892a3f35` stopped with
  `research_coverage_engine_invalid`; no event count, return or PnL was calculated.

Resolution:

- Registered Market sync/status now preserves exact-pair monthly immutable snapshots and omits incomplete pair
  dates as unusable observations. Connection resets are retried; component values and shares remain validated.
- Registered Backtest Coverage now counts the frozen nearest-rank Sideway reversal events without performance.
- Market 118 tests and Backtest 232 tests passed after implementation. The real pre-holdout run produced 76
  events, so the later performance capability was intentionally not implemented.
