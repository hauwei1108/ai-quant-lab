# Official US Close Research Data

- Date: 2026-08-12
- Status: accepted
- Decision owner: Human
- Scope: Research and deterministic backtesting only

## Decision

The Market CLI may synchronize completed daily closes for `SP500`, `NASDAQCOM`, and `VIX` under the single research product `US-RISK`. FRED public CSV is used for `SP500` and `NASDAQCOM`; Cboe's official historical CSV is used for `VIX`.

The human approved this source scope after plain-language Grill. The capability is read-only, requires no secret, and must not query an account or cause Signal, Paper, Risk, Broker, Order, or Live effects. A row exists only when all three sources have a complete positive close for the same US date. Missing or invalid data fails closed.

## Bounded impact check

- Market CLI: adds `data sync/status` support for `official-us-close / global-daily / US-RISK` behind the existing Market Tool seam.
- Backtest: may consume verified immutable snapshots for research-only engines.
- Agent Signal and Go Runtime: unchanged; this source is not available to either path.
- Risk, Broker, Execution, Reconciliation, Paper, Live, deployment, and Automation: unchanged.
- Secrets: none added. Existing secret policy is unchanged.
- Repository data: raw snapshots remain local and are not committed.

## Known limitation

Stable availability of all three completed values before every Taiwan day-session open is `UNKNOWN`. No Paper or Live design may assume operational availability until it is measured. Missing current data must result in cash.
