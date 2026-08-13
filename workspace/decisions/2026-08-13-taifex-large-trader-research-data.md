# TAIFEX large-trader research data

Date: 2026-08-13

Status: approved for implementation and research

Decision source: the user selected official TAIFEX futures and options large-trader data, prior-day-only decisions, local Discovery through 2022, and optional completed-night context with day-session-only exposure during the plain-language Grill.

## Decision

Add a read-only Market CLI contract for official TAIFEX TX futures and TXO options large-trader open interest. Research may use only the prior completed trading day's report to decide the next TX day session. Selected hypotheses may also use that report day's subsequently completed TX night return before the next day open; night orders and night holdings remain forbidden.

Local research may inspect observations no later than 2022-12-31. Data from 2023 onward remains sealed from this research family. Local results can reject ideas or nominate unchanged survivors, but only an AWS Development rerun may become formal Qualification evidence.

## Bounded impact check

- Permissions and capital: unchanged; this grants no Signal, Paper, Risk, Broker, Live, deposit, or position authority.
- Risk and execution: unchanged; any eventual strategy remains limited to one day-session round trip and same-day flat, and requires the existing Risk and Broker path.
- External contract: adds only the public TAIFEX futures and options CSV download endpoints behind Market CLI. Missing, conflicting, malformed, or incomplete daily identities fail closed.
- Data safety: local immutable snapshots are Git-ignored. Repository stores source code, tests, the current contract, and summarized research conclusions only.
- Deployment and Automation: unchanged. No schedule, Go Runtime, AWS runtime, Paper mainline, or Live setting is modified.
- Secrets: none required; account queries and Shioaji login are not used.

## Research controls

- Futures-only, options-only, and combined mechanisms are tested independently.
- The first batch is frozen before performance inspection; parameter grid search and post-result threshold or direction changes are forbidden.
- Discovery uses 2011-2018 and chronological local Validation uses 2019-2022 only for unchanged survivors.
- Strategy Qualification remains holistic across sample size, costs, chronological OOS behavior, drawdown, concentration, and statistical credibility.
