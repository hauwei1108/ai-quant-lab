# Partitioned Intraday-Return Dispersion Snapshot Loader Gap

## Blocked research step

The frozen recent replication now has immutable partitions for 2019-01-02 through 2025-08-19. The previously
blocked 2024 and 2025-through-08-19 syncs both completed through Market CLI. No data from the 2025-08-20 through
2026-08-19 final holdout was requested or accessed.

All three frozen `backtest coverage` calls stop before event calculation with
`intraday_return_dispersion_bounded_snapshot_missing`. The loader currently requires calendar-contiguous requested
ranges when `required_dates` is absent, so normal year-boundary and holiday gaps between immutable partitions are
misclassified as missing coverage. The existing day-trading breadth and total-turnover loaders already support
required TX trading dates; the dispersion loader does not.

## Required capability

Backtest CLI must pass the frozen evaluation TX trading dates into the intraday-return dispersion loader and select
all immutable partitions that cover those required dates. It must still reject a missing required TX date, an
overlapping conflict, a hash mismatch, data beyond the frozen research end, or access to the sealed final holdout.
Direct FinMind API calls, manual JSONL construction and date removal remain forbidden.

Until resolved, the frozen combined and both recent-window Coverage runs cannot calculate event counts. This is a
loader capability gap, not evidence that the strategy has or lacks Edge. No performance, final-holdout access,
Strategy Library, Paper, Risk, Broker, Automation, deployment or Live effect is authorized.
