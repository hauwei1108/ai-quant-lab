# TX／TXO dealer-volume concentration Tool Gap

## Required public seams

- Market CLI range sync for TX and TXO dealer-volume rows into the local research DuckDB, with immutable batch hashes, date／product／session identity, overlap conflict rejection and missing-date disclosure.
- Market CLI status for the paired dataset.
- Backtest CLI coverage-only engine for prior-only TX and TXO day-session HHI 60th-percentile agreement, prior-completed Sideway Low／Normal, signal-day TX reversal direction, same-contract expiry-safe next-day execution and two recent-window counts.

## Safety

Coverage must not calculate PnL, generate signals, register or upgrade a Strategy, read the final holdout, alter Paper, call Risk or Broker, or change AWS／Automation／Live.
