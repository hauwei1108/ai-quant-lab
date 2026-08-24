# Tool Gap: Margin-short covering breadth Market and Backtest seams

status: resolved_for_coverage_research

The frozen Research Idea needs two registered, research-only capabilities that do not currently exist.

1. `market data sync/status` for dataset `margin-short-covering-breadth-four-digit` and product
   `TAIWAN-MARGIN-SHORT-COVERING-BREADTH`. It must read FinMind Sponsor
   `TaiwanDailyShortSaleBalances` one completed date at a time, keep only `^[1-9][0-9]{3}$` stock IDs,
   and use only `MarginShortSalesShortSales` and `MarginShortSalesShortCovering`. For every date it must
   preserve covering-stock count, new-shorting-stock count, active count, covering breadth, source identity
   and hashes. Equal quantities do not enter the denominator; fewer than 100 active securities is unusable.
   Artifacts are immutable, next-trading-day-only, local research-only and never qualification eligible.
2. `backtest coverage` for `tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday`. It must count
   only exact events where covering breadth is strictly above 0.50, signal-day TX open-to-close is positive,
   prior-completed Regime is Bear, and the next complete explicit near-contract day is executable and safe.
   It must report the 2019-2022 and 2023-2025 counts without returns or PnL.
3. Only if Coverage passes the frozen 60 total and 20 per-window gates may `backtest run` calculate the exact
   next-day open-to-close long under 6- and 8-point-per-side costs. The 2025-08-20 through 2026-08-19 final
   holdout remains sealed until all pre-holdout gates pass unchanged.

Direct FinMind API, SDK or local-database bypass is forbidden. This gap does not authorize Strategy Library
registration, AWS Qualification, Paper, Risk, Broker, Automation, deployment or Live effects. It also does
not permit changing the 0.50 breadth rule, 100 active-stock minimum, Bear-long direction, sample windows,
costs or falsification gates after event counts are visible.

Native precheck evidence before any new data, event count or performance result:

- `market data sync --dry-run` run `67243e8fd10747b389521a802f3e5fbc` stopped with
  `capability_unavailable`; no FinMind download occurred.
- `backtest coverage` run `925838270ca04aa1a7c7f9775484a330` stopped with
  `research_coverage_engine_invalid`; no event count or PnL was calculated.

Resolution:

- The registered Market sync/status contract and the registered Backtest coverage-only engine were added
  test-first. Market 114 tests and Backtest 231 tests passed.
- FinMind sync produced 80 immutable monthly partitions with 1,610 daily observations from 2019-01-02
  through 2025-08-19. Market status run: `12e9af1fd6974232bc40d41c8b82016d`.
- Native coverage run `c04de0deb6e041e49956a2ecc2d84b58` produced artifact SHA-256
  `1b071ea55528e209065b95d8ac5d6afe63602eff330a0ad52f6cdc73349fcc70` and rejected the hypothesis
  before performance: 42 exact events total, 35 in recent_oos_1 and 7 in recent_oos_2.
- Because the frozen coverage gates failed, the conditional performance engine was deliberately not added,
  no return or PnL was calculated, and the final holdout remained sealed.
