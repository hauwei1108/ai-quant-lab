# TAIFEX Closing Bid–Ask Spread Tool Gap

## Need

The approved hypothesis requires two deterministic, research-only capabilities:

1. ~~Market CLI data sync from official TAIFEX `DailyMarketReportFut` historical daily report for explicit TX monthly contracts and the regular day session, preserving final best bid and best ask.~~ Resolved by the bounded `taifex / closing-bid-ask` adapter, owner-provided official annual ZIP importer and immutable 2018-2024 snapshots.
2. ~~Backtest Coverage-only calculation of the frozen prior-only 80th-percentile spread event in Bear, with same-contract next-day day-session execution checks and no PnL.~~ Resolved by `tx-taifex-closing-bid-ask-spread-bear-continuation-intraday`; the 2019-2024 pre-holdout coverage result is insufficient (48 vs 80 events), so it must not receive a performance run.

## Required source integrity

- The Market adapter must reject a selected explicit monthly contract with nonpositive prices or ask below bid, an unknown session, or a response date that differs from the requested date. Unquoted far-month or calendar-spread rows are outside the strategy's front-contract exposure and are recorded as excluded rather than invented as prices.
- The adapter must store only official read-only research snapshots; it cannot use FinMind tick price/volume or broker live quotes as a substitute.
- The official report finalizes after the session; its exact historical publication time is UNKNOWN, so all results remain exploratory-only and decision use is conservatively next-trading-day-only.

## Public-history delivery

The one-day official probe and the first 35-trading-day batch passed. The source then returned HTTP 429 after paced retries and a cooling interval. The Repository Owner supplied the official annual archives; the Market CLI now admits one named annual CSV per archive, verifies its SHA-256, preserves only complete day-session explicit TX monthly quotes and stores immutable research-only snapshots. The current date-query adapter remains bounded and fail-closed; it is not used for bulk retries.

## Stop condition

Both capabilities now exist and the exact coverage failed. No performance result, Strategy registration, Paper, Risk, Broker, Automation or Live effect is permitted for this frozen rule.
