# 2024 Intraday-Return Dispersion Sync Tool Gap

## Blocked research step

The frozen recent replication requires immutable `TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION` observations
through 2025-08-19. Market CLI successfully persisted 2019-2021, 2022 and 2023 partitions with 1,216 total new
observations. It did not access the 2025-08-20 through 2026-08-19 final holdout.

The first 2022-01-03 through 2025-08-19 sync returned `internal_error` without diagnostic details. A single planned
narrow retry was split by year: 2022 and 2023 succeeded, but 2024-01-02 through 2024-12-31 returned the same
`internal_error`. Immediately after failure the Sponsor entitlement still had 2,150 requests remaining, so quota
exhaustion does not explain the result.

## Required capability

Market CLI must expose the failing date/provider response category or complete the immutable 2024 and 2025-through-
08-19 partitions. Blind retries, direct FinMind API calls, partial in-memory results, manual JSONL construction and
date removal are forbidden.

Until resolved, the frozen combined and second-window coverage cannot run. This is `blocked_data_tool_gap_before_coverage`,
not evidence that the strategy has or lacks Edge. No performance, final-holdout access, Strategy Library, Paper,
Risk, Broker, Automation, deployment or Live effect is authorized.
