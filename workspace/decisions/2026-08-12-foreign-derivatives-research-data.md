# Foreign Derivatives Research Data

- Date: 2026-08-12
- Status: accepted
- Decision owner: Human
- Scope: Research and deterministic backtesting only

## Decision

The Market CLI may synchronize foreign institutional TX futures and TXO call/put positioning from FinMind under the research product `TX-INSTITUTIONAL`. The human approved use of these historical data after plain-language Grill.

The adapter accepts only complete foreign-investor rows, normalizes provider identities behind the existing Market Tool seam, and requires one TX futures, one TXO call, and one TXO put observation for each retained date. Duplicate identities, missing fields, invalid values, or empty results fail closed. The capability uses the existing `FINMIND_TOKEN`; it must not query an account or cause Signal, Paper, Risk, Broker, Order, or Live effects.

## Bounded impact check

- Market CLI: adds `data sync/status` support for `finmind / institutional-derivatives / TX-INSTITUTIONAL` behind the existing public seam.
- Backtest: adds one research-only engine that can consume verified immutable institutional and US-close snapshots.
- Agent Signal and Go Runtime: unchanged; neither path can call the new research engine.
- Risk, Broker, Execution, Reconciliation, Paper, Live, deployment, and Automation: unchanged.
- Secrets: no new secret. Existing `FINMIND_TOKEN` injection and no-`.env` policy remain unchanged.
- Repository data: raw snapshots remain local and ignored; only source, tests, active contract, and summarized research conclusions are committed.

## Known limitations

FinMind documents approximate daily update times, but stable same-day operational availability is `UNKNOWN`. Foreign derivatives positioning can represent hedging as well as directional conviction. Neither limitation may be silently converted into a Paper or Live assumption; missing or stale evidence results in cash.
