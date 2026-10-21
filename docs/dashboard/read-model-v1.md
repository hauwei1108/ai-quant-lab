# Dashboard read model

internal/dashboard provides fixed-mode, GET-only daily and historical
projections. SQLite remains the source; the Dashboard does not trade, migrate,
write evidence, contact a broker or change runtime state.

## Evidence acquisition

Every request reads the retained Runtime evidence and Operation Log afresh and
verifies the Runtime hash chain from the Runtime's persisted verification mark
(the sidecar beside the database) or from the prefix this reader verified on an
earlier request; evidence rows themselves are never cached between requests. One
acquisition runs at a time per server (the Paper session observation shares the
slot, and a Reader reopened after a store failure keeps the same slot), so
concurrent requests queue instead of each holding a full copy. A
request still waiting at its 10-second deadline returns 504 request_timeout.
Within one request the evidence is grouped by date once and each Portfolio
ledger event is decoded once.

## Daily API

GET /today, /position, /pnl, /trades, /timeline and /system-status retain the
same-origin API routes. /history/day composes those projections and the current
session details from one evidence snapshot.

Response metadata includes schema_version, fixed mode, trading_date,
unknown_fields and nullable evidence_as_of. Today additionally includes:

- status: cash, long, short, holding, flat, completed, failed, incomplete, or null.
- execution: a plain-language message, nullable failed_stage/error_code and
  source timestamp.
- position: independent last-observed quantity, prices, P&L and as_of.
- advice: a separately recorded intraday advisory, or null. It is not an
  executed order or a replacement for the accepted premarket decision.
- selection: the accepted premarket Selector proposal, bounded candidate list,
  TX-derived Regime, exact Selector hash/version match and deterministic Regime
  audit. It remains separate from the final executable decision because a
  selected strategy can still become cash at its frozen Signal gate.

P&L responses carry evidence_status, evidence_message and source. A broker
profit/loss observation is attributed to its declared trading_date even when it
is recorded the next morning. An available, unambiguous empty Simulation ledger
proves zero realized P&L and fees; it does not prove current position or
unrealized P&L. A complete tagged round trip contributes gross realized P&L and
known fees/tax. Partial or ambiguous broker results remain nullable.

Safety reconciliation alone does not set completed. Missing data does not imply
cash. Input/session failures remain visible even when exposure is safely zero.
Preparation and runtime events are available in the diagnostic timeline.

## Historical API

GET /history/bounds, /history/performance, /history/trades,
/history/strategies and /history/operations retain named/custom inclusive
ranges. Data status is complete, partial or empty. Missing dates are calendar
dates without observations, not a list of proven missing trading sessions.

Performance uses complete verified round trips. Net realized P&L is realized
minus known fees. Win rate, profit factor, average wins/losses and trade outcome
classification use net trade results. Realized-P&L drawdown is not account-equity
drawdown. Observation counts distinguish observed dates, completed daily runs,
completed cash days, failed days and dates with computable P&L.

Trades retain complete/partial status and nullable fields. Later observations
can enrich the same cycle/effect instead of being discarded as duplicates.
Entry average is not used as exit price. net_pnl_twd is exposed only when
corresponding realized P&L and fees are known. Partial observations do not
silently become verified performance.

## Strategy research

The strategies response includes:
- strategies: range-filtered Paper/live trading statistics.
- library: the deployed version's strategy definitions and matching state.
- research: separately sourced Development summaries, available/unavailable/
  integrity_failed, nullable total_records and latest 200 trials.

RepositoryRoot and optional ResearchDBPath are explicit reader configuration.
Library paths stay under an os.Root and match the declared ID/version. Research
queries open read-only and verify the stored payload SHA-256 and
authority_effect=none. Live mode does not read this research source.
Research point results and Paper TWD results are not combined.

## Remaining data boundaries

Agent observations can lack actual exit fills, fees and realized trade P&L.
The read model exposes available fields and explains gaps; it does not infer
fills from market marks or net results from account-level daily totals.
Historical research predating the summary ledger may be absent.
No account-equity/cash-flow/initial-capital contract or paired AI outcome
analysis is manufactured by this Dashboard.
