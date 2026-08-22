# Partitioned Snapshot Calendar-Gap Tool Gap (Resolved)

Resolution status: `resolved_in_development` on 2026-08-22. Backtest now selects partition chains by the
evaluation period's required TX dates rather than every calendar date, still anchors the warm-up partition, and
rejects any missing required evaluation row. The original CLI reproduction now completes successfully. Targeted
Backtest regression: 150 tests passed.

## Research blocker

The frozen day-trading-breadth recency replication requires coverage from 2018-01-02 warm-up through
2025-08-19 evaluation data while keeping 2025-08-20 onward sealed. Market CLI successfully persisted:

- one immutable 2019-01-02 through 2021-12-30 day-trading-breadth snapshot with 731 observations;
- one immutable 2022-01-03 through 2025-08-19 day-trading-breadth snapshot with 879 observations;
- matching immutable turnover-denominator snapshots through 2025-08-19.

`backtest coverage` nevertheless returns `day_trading_breadth_bounded_snapshot_missing`. The shared
`select_bounded_snapshot_ranges()` advances its cursor by one calendar day and therefore rejects otherwise complete
immutable partitions separated by weekends, year-end holidays or other non-trading days.

## Reproduction

```text
python tools/backtest/bin/backtest.py coverage \
  --candidate workspace/research/cycles/research-20260822-day-trading-breadth-recency-replication/candidates/tx-taiwan-day-trading-breadth-overheat-recent-replication-0.1.0.yaml \
  --data TX \
  --config workspace/research/cycles/research-20260822-day-trading-breadth-recency-replication/configs/recent-combined.yaml \
  --output workspace/research/cycles/research-20260822-day-trading-breadth-recency-replication/coverage/recent-combined.json
```

Observed error: `day_trading_breadth_bounded_snapshot_missing` before any event or performance result.

## Why a larger replacement download is not a valid workaround

An official Market CLI attempt to create one 2018-01-02 through 2025-08-19 turnover-denominator snapshot consumed
the FinMind Sponsor hourly allowance and ended with HTTP 402 at `api_requests_used=6009`, leaving no immutable
snapshot. The already persisted smaller snapshots are complete and hash-bound; manually concatenating them would
bypass the registered Market CLI contract.

## Required capability

Backtest's bounded immutable snapshot selector must accept a chain whose gaps contain no required market trading
observations, while continuing to reject overlaps, missing required dates, mutable selectors, identity drift,
manifest drift and duplicate conflicting observations. A versioned explicit snapshot-bundle seam is also acceptable.

This capability does not grant performance, Strategy Library, Paper, Risk, Broker, Automation, deployment or Live
effect. The research cycle remains exploratory and separately blocked on a missing costed-performance engine.
