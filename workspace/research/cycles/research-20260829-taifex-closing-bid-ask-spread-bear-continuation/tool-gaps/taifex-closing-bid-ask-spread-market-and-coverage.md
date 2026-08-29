# TAIFEX Closing Bid–Ask Spread Tool Gap

## Need

The approved hypothesis requires two deterministic, research-only capabilities:

1. ~~Market CLI data sync from official TAIFEX `DailyMarketReportFut` historical daily report for explicit TX monthly contracts and the regular day session, preserving final best bid and best ask.~~ Resolved by the bounded `taifex / closing-bid-ask` adapter and real official probe.
2. Backtest Coverage-only calculation of the frozen prior-only 80th-percentile spread event in Bear, with same-contract next-day day-session execution checks and no PnL.

## Required source integrity

- The Market adapter must reject rows missing either final best bid or final best ask, nonpositive prices, ask below bid, unknown contract month, mixed sessions or a response date that differs from the requested date.
- The adapter must store only official read-only research snapshots; it cannot use FinMind tick price/volume or broker live quotes as a substitute.
- The official report finalizes after the session; its exact historical publication time is UNKNOWN, so all results remain exploratory-only and decision use is conservatively next-trading-day-only.

## Stop condition

Until both capabilities exist and the exact data coverage is checked, no performance result, Strategy registration, Paper, Risk, Broker, Automation or Live effect is permitted.
