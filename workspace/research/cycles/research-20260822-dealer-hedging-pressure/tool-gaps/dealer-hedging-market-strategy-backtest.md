# Tool Gap: Dealer hedging pressure research seams

## Status

Resolved for read-only Research on 2026-08-22.

## Public capabilities added

- Market CLI normalizes exact dealer TX futures and TXO call/put rows as `TX-DEALER-HEDGING`.
- Backtest CLI deterministically evaluates prior-only dealer hedge-unwind rules.

The first frozen Discovery used these seams and was rejected for only 13 total, 5 long and 8 short trades. The temporary Strategy registration was removed, so no Strategy Library entry or lifecycle state remains. The retained Market and Backtest capabilities remain Research-only and grant no strategy lifecycle or trading authority.

## Required boundary

Any implementation must remain read-only Research, accept only dealer TX/TXO rows, use prior-only thresholds, enter the next complete TX day open, flatten at its close, and expose no Signal, Paper, Risk, Broker, Automation, deployment or Live authority.
