# Dashboard read model (contract v2)

internal/dashboard provides fixed-mode, GET-only daily and historical
projections. SQLite remains the source; the Dashboard does not trade, migrate,
write evidence, contact a broker or change runtime state. Every response carries
schema_version 2; the frontend validates it (`frontend/contract`) and reloads
once when a deploy changed the schema under an open page.

## Evidence acquisition

The Dashboard keeps a verified generation of the append-only Evidence between
requests (internal/dashboard/evidence_cache.go). Every request first probes the
Runtime store in one read transaction: the tail sequence and hash, the row at
the cached tail (its hash and content digest) and the rows after it, the schema
cookie, the append-only triggers, and the mutable cycles, schedules and alerts,
which are always read fresh. An unchanged tail reuses the generation; rows
appended after it are verified on arrival, continuing the hash chain; a lower
or rewritten tail (including a tail row replaced in place by INSERT OR REPLACE,
which fires no delete trigger), the first rows of a store that was empty when
its generation was built, a replaced or shrunk file, or a schema or trigger
change discards the generation and rebuilds it from the first row. A
generation discarded while a request probed is not served to that request. The
Operation Log is kept the same way by sequence, event id and row content. A
build is published only when it ran to completion within its memory budget,
ended at exactly the probed tail row and read exactly the rows the probe
counted; a canceled, partial or failed build is never served, and its request
probes again or returns 503 dashboard_unavailable. Once per minute of request
activity a revalidation tick compares each generation's row count up to its
tail with the store, which finds a row inserted into a sequence gap below the
tail (a plain INSERT, which no trigger refuses) or moved there by INSERT OR
REPLACE; that count scans an index of the whole table, too costly for every
request at production size. A store seen missing from its path or replaced is
forgotten, so a file restored there is built from its first row. Without the
append-only triggers nothing is kept: each request verifies every row itself,
one request at a time. The Dashboard starts the cold builds when it opens the
store; a cold build holds the single Evidence slot until it ends, and a history
request that arrives first waits for it (up to its deadline) instead of
starting another.

The Runtime's own record of a definitive chain failure (`<db>.chain-invalid.json`
beside the database, kept until the Owner repairs the data and removes it)
overrules this verification. While it stands, or cannot be checked, every route
and /status report the chain untrusted and add runtime_event_chain_invalid, even
when the rows verify on their own: a truncated chain, rebuilt from its first
row, does (internal/dashboard/chain_record.go).

A generation keeps derived structures, not rows: per Runtime row its sequence
and digest prefix; the rows other than Portfolio ledger events; the Portfolio
ledger fold (below); per date the aggregates the views read; and per Operation Log
trading date its row count, a chained digest and the execution-failure fold,
plus the rows that can change agent data. The rows a detailed day needs (its
timeline and session views: the date's ledger events and Operation Log rows) are
read on demand, bounded by the generation's tails, and checked against it; any
difference discards the generation and the request returns 503
dashboard_unavailable. A row rewritten at its own sequence below the tail
(INSERT OR REPLACE fires no delete trigger and leaves every count and the tail
unchanged) is found by revalidation. A detailed day load finds it too, but only
among the rows that load re-reads: the day's Portfolio ledger rows and
Operation Log rows. The day's other Runtime rows are served from the generation
as it was built, without a re-read, so only revalidation finds a rewrite of one
of them. Each revalidation tick also re-reads one chunk and compares it with
the generation: 20,000 Runtime rows, and whole Operation Log trading dates
until at least 50,000 rows. Such a row is found within about rows/20,000 + 1
minutes of requests in the Runtime store (about 13 minutes at 250,000 rows) and
rows/50,000 + 1 minutes in the Operation Log (about 14 minutes at 694,000
rows), and revalidation makes no progress while nobody reads the Dashboard, so
the first viewer after such a rewrite can still see the generation as it was
built, its integrity result included, until a pass reaches the row. A broken
chain stays visible as runtime_event_chain_invalid and an unknown
history.runtime_evidence_integrity.
Retained memory grows with trading days plus 16 bytes per Runtime row and is
bounded: a generation over its budget is not published, the Evidence routes
return 503 dashboard_unavailable, the journal records "dashboard evidence cache
over budget", and no build of that kind starts again until the store file or
its schema changes (a restart clears it). A build or revalidation that panics is
handled the same way and journaled as "dashboard evidence cache work panicked".
The budgets (Runtime 40 MiB, Operation Log 8 MiB, one day load 16 MiB, and the
model equity series 8 MiB within each Runtime generation) are per part: two
generations of each kind and two day loads account for at most 144 MiB, under
GOMEMLIMIT (192 MiB), leaving about 35 MiB for request work and the Paper
session observation, which is not yet bounded (issue #114). An equity series
over its budget stops collecting and only /portfolio/equity answers unavailable
(`equity.equity_capacity_exceeded`); the rest of the generation is unaffected.
That bound assumes at most two Runtime generations are alive at once. A third
is possible only briefly and is not counted: a request still projecting from a discarded
generation while its replacement is discarded too and another one is built.
The 10-second request deadline bounds how long a request keeps a discarded
generation, and GOMEMLIMIT is a soft limit (the collector works harder above
it; the container's hard limit is 256 MiB), so the overlap costs up to one more
Runtime budget and its equity series, 192 MiB accounted, for at most that
deadline.

At most two Evidence routes project at once. Builds, revalidation and the Paper
session observation share a separate single slot, and a request never waits for
a build while holding a slot; a Reader reopened after a store failure keeps both
and the verified generation. A request still waiting at its 10-second deadline
returns 504 request_timeout. /portfolio/positions reads the current day's
Operation Log rows fresh by the trading_date column.

## Portfolio ledger replay

The 200k model account (Paper only) is the Portfolio ledger: the
`tmf-paper-portfolio` ledger rows of the Runtime store. Every row is replayed in
sequence through the same transitions the writer uses (`multidaypaper`) and the
writer's checks are repeated: revision continuity, schedule and cycle, reason,
the field changes each transition may make, pending orders, the resulting state
and the pending order must equal what the row recorded, and a reused SnapshotID
must name the same snapshot (the last 256 are remembered). The first row that
fails, or the first break of the Runtime hash chain, is the trust cutoff: rows
from it on are not used, `integrity.ledger` is `untrusted` with
`untrusted_from_sequence` and `reason`, and every trading day from the cutoff's
day on is unknown. The cutoff's day is the failing row's cycle day, except that
it is never later than the last trusted row's day: the failing row's own cycle
is not verified, so it may belong to that day, which then cannot be shown
finished (a chain break uses the last trusted row's day too). A verified chain
without a trusted revision 1 is `unavailable`. Live has no model ledger.

`integrity` (every meta) holds `chain` (verified or untrusted; unavailable only
on /status when no verified generation could be read), `ledger` (verified,
untrusted or unavailable), `evidence_tail_sequence`, `untrusted_from_sequence`
and `reason`.

## Trading days

Dates are exchange trading days from the TAIFEX calendars in `rules/calendars`
(one file per year). The current day is the cycle trading day: it moves to the
next trading day at 15:00 Taipei, so a night session belongs to the next
trading day. A date in a year without a calendar falls back to the civil date
and is marked `trading_date.calendar_unavailable`; its weekdays are unknown.

## Round trips

A closed Portfolio round trip is one row (`source` portfolio_ledger, id
`portfolio:<open row sequence>`, `lifecycle` closed) keyed by lane, position id
and entry order id, from the confirmed open to the confirmed close. The lot
gives contract, side, quantity, entry price (index points), stop, planned loss
and holding days; the ledger does not keep the entry fill time, so `entry_at`
is null and `entry_recorded_at`/`entry_authorized_at` say when the open was
confirmed and authorized. Realized P&L is the ledger's, fees are the model
round-trip cost (`fee_basis` model_round_trip_cost). The exit trading day is
the trading day of the close intent's cycle; a close confirmed in a later cycle
keeps that day and lists `exit_trading_date.late_confirmation`. A fill whose
session does not belong to that day makes the row partial and both days
unknown (`exit_trading_date.fill_session_mismatch`). A multi-day trip is one
row on its exit day. An open lot (`lifecycle` open) is listed in every window
that ends on or after its entry day and on every day from its entry. Rows from
other programs (Agent observations, audits) keep `lifecycle` observation and
are never Portfolio performance.

## Day API

GET /history/day?trading_date=YYYY-MM-DD is the one route for a trading date's
views; an empty trading_date is the current cycle trading day (the civil date,
without an unknown field, when the calendar cannot resolve it; the frontend
always sends a date). It composes,
from one evidence snapshot, the views `today`, `position`, `pnl`, `timeline`,
`system_status` and `session`, the date's rows in the historical trade shape
(`trades`, with its own history meta). The day's
`system_status` takes the Operation Log mode-mismatch warnings from the whole
retained history.

The response and each view carry metadata: schema_version, fixed mode,
trading_date, unknown_fields, nullable evidence_as_of and integrity. Today
additionally includes:

- status: cash, long, short, holding, flat, completed, failed, incomplete, or null.
- execution: a plain-language message, nullable failed_stage/error_code and
  source timestamp.
- position: independent last-observed quantity, prices, P&L and as_of.
- advice: a separately recorded intraday advisory, or null. It is not an
  executed order or a replacement for the accepted premarket decision. The
  11:00 advisory is retired, so only days before its removal carry one.
- selection: the accepted premarket Selector proposal, bounded candidate list,
  TX-derived Regime, exact Selector hash/version match and, for days before
  the regime-shadow service was retired, its deterministic Regime audit. It remains separate from the final executable decision because a
  selected strategy can still become cash at its frozen Signal gate.

`judgments` lists the date's Operation Log `paper.strategy_judgment` rows in
record order (A1 of `workspace/plans/2026-11-09-strategy-plugin-and-logging.md`):
one premarket row per 08:15 candidate (`phase` premarket, `source`
runtime_intent, or fallback with `fallback_reason` when the premarket judgment
did not run) and one entry row per Host work that placed or declined an order
(`phase` entry, `source` host_work). Each row carries strategy_id,
strategy_version, lane (day or multi_day), optional raw_signal and
effective_signal (long, short or flat), `entered`, `reason` and `at`. Every
value is a fixed Runtime token; a premarket row never has `entered` true, and a
Host row whose order outcome is unknown says so in its reason rather than
claiming an entry. An empty list is a day without rows (every day before
2026-11-10, or a tick that left no judgment), not a cash day. A row the Runtime
could not write is not in the list; the Host's control events name it.

P&L responses carry evidence_status, evidence_message and source. On a Paper
date with a trusted ledger, realized P&L is the date's closed round trips and
the opening baseline is the ledger's; an untrusted ledger makes the date's P&L
unavailable (`portfolio.ledger_integrity`). Unrealized P&L needs a fresh mark (at
most 180 seconds old) for every open lot and no pending order; otherwise it is
null with `pnl.unrealized_mark` or `pnl.pending_order`. The day's position
(the today, position and session views) follows the same mark of the
requested cycle day: when it is not known, position.unrealized_pnl_twd is null,
verified is false and `position.unrealized_mark` is unknown; a held Portfolio
position's as_of is the capture time of the account snapshot that prices it,
not the time of a later ledger row. A snapshot captured after the time of the
read is no mark, for the current day or a past one. A past day's mark is its
day session close: a snapshot captured after that close is its mark only until
the next night session opens. A position outside the Portfolio ledger (an
Agent or Trial broker poll, a runtime Agent state, a legacy audit cycle) is
priced by its own observation time under the same rule; when that is no mark,
its unrealized P&L and current price (so the session's distance to the stop)
are null, and the day's P&L adds `pnl.unrealized_mark` (a verified realized day
becomes partial). The rule's pending order is an order of its cycle on that
date that no state names filled or cancelled after its intent or submission (a
reconcile that still names it submitted does not end it); a reconciled
`agent_end_of_day_safety_completed` ends the cycle's orders seen before it (the
safety run found the entry no longer working, or cancelled it, and the book
flat). As in the Portfolio rule the pending order comes first: a flat
observation while such an order is open is withheld too (pending_order, with
the day's current unrealized P&L null), since the order may have filled
since; any other flat observation is never withheld. A legacy audit cycle has no
pending order while it holds a lot: the Paper broker submits only on a flat
book with no working order, and its exits are fills.

Each position carries `mark_reason`, null unless its unrealized P&L is
withheld: pending_order, no_snapshot (no snapshot recorded after the last
change of the book, or no observation that prices the position: no observation
time, or one without a mark price or unrealized P&L), snapshot_after_now,
snapshot_stale (older than 180 seconds in a session), session_close_not_covered
(the polls from the mark to the close are missing, or a past day's mark was
taken from the next night session's open) or calendar_unavailable.
`mark_captured_at` is the time of the mark that prices a held book and
`mark_basis` its kind: `account_snapshot` for the Portfolio book,
`observation` for any other position. Both are null exactly together: for a
flat book (its 0 is proven by the ledger, not by a snapshot) and for a held
book without a mark. A broker profit/loss
observation is attributed to its declared trading_date even when it is
recorded the next morning. Partial or ambiguous broker results remain nullable.

Safety reconciliation alone does not set completed. Missing data does not imply
cash. Input/session failures remain visible even when exposure is safely zero.
Preparation and runtime events are available in the diagnostic timeline.

## Historical API

GET /history/performance, /history/trades and /history/strategies retain
named/custom inclusive ranges; a named range ends on the current cycle trading
day. Data status is complete, partial, unknown, unavailable or empty.

Performance is counted per trading day by the Owner day rules
(`workspace/decisions/2026-10-20-dashboard-performance-day-rules.md`). Each
daily point has `day_evidence`: closed (end-of-day marker), idle_flat or
proven_without_marker (no marker, but the ledger proves no day-lane lot and
no pending order at the end of the day, a later cycle has rows, the finalize
deadline has passed and no other program traded; a multi-day lot may be
held), in_progress (today before its finalize deadline, close + 75 minutes),
unknown (with `unknown_reason`: non_portfolio_trading_evidence when only the
other-program condition fails, day_not_closed for the other conditions),
pre_ledger (before the model ledger's first row; not performance) or future.
A paper-day.session Operation Log row counts as other-program evidence even
when its timestamp or details cannot be read. One whose trading_date is not a
date counts for the cycle day of its occurred_at (a date with surrounding space
for that date), also on /history/day and /portfolio/positions, and one that
cannot be placed leaves every day unknown. Only closed Portfolio
round trips on known days count. From the first unknown day on, cumulative
values are null and later known days are partial; window metrics cover the
known prefix (`known_through_trading_date`, `first_unknown_trading_date`).
`missing_dates` are the unknown trading days, not calendar dates without
observations. Trades of other programs and trades before the ledger are
excluded and counted (`non_portfolio_trades_excluded`,
`pre_ledger_trades_excluded`). Net realized P&L is realized minus the model
cost. Win rate, profit factor and average wins/losses use net trade results.
Realized-P&L drawdown is not account-equity drawdown. `current_unrealized_pnl_twd`
appears only when the window ends today and the mark is fresh.

Trades and strategies rows without a provable trading date are not placed on
a date; `undated_records` counts them. Partial observations do not silently
become verified performance; exit price never falls back to entry price.

## Portfolio, status and logs API

GET /portfolio/positions, /portfolio/equity, /status and /logs carry the common
metadata `schema_version`, `mode`, `generated_at`, nullable `evidence_as_of`,
`data_status`, `unknown_fields` and `integrity`. Each accepts only its own query
keys, each once (an unknown key is 400 unsupported_query_parameter, a bad value
400 invalid_request). Null is unknown or unavailable; 0 and [] appear only when
the evidence proves them.

/portfolio/positions is the book at the current cycle trading day, from the
latest trusted ledger row: `flat` (positions []) or `holding` when the ledger is
trusted through its tail with no pending order and no other program trading in
the Paper account today (a Trial context, a Paper day session, audited trades,
Agent fills); otherwise `unknown` with `status_reasons` pending_order or
non_portfolio_position_source (confirmed lots listed) or ledger_untrusted
(positions null, `last_verified_state` the last trusted book). No ledger rows on
a verified chain, and Live, are `unavailable`. Lots come only from the ledger
state. The account's unrealized P&L is the latest verified snapshot recorded
after the last change of the book: model equity − 320,000 − realized, with
`unrealized_status` known (at most 180 seconds old, in a session), zero_flat,
last_session_mark (outside every session, when the inner poll windows from the
snapshot to now miss at most 180 seconds: the equity route's trailing-gap rule),
stale or unknown (pending order, no snapshot, a snapshot captured after now, no
calendar). A past day's mark is checked the same way against that day's day
session close. `unrealized_reason` names why the value is withheld, with the
position's `mark_reason` values: snapshot_stale or session_close_not_covered
for stale; pending_order, no_snapshot, snapshot_after_now or
calendar_unavailable for unknown; null when the value is shown, and when the
mark was never classified (Live, an untrusted or unavailable ledger:
`status_reasons` names the cause). Per-lot marks are not
persisted: one lot takes the account value, lots of one contract and side share
the solved mark, any other book is null (`per_lot_mark_not_persisted`).

/portfolio/equity (`range` as history, `from`/`to` for custom, `max_points` 50
to 2000, default 500) is the model account's equity: `verified_snapshot` points
(each verified, reconciled snapshot a trusted row records, once) and
`flat_realized` points (floor(320,000 + realized) after a row that leaves the
book flat), unexposed runs of equal value kept as their two ends. The window is
the time of its cycles (from the night open before its first trading day to
15:00 of its last); `all` runs from the ledger start. While exposed, points more
than 180 seconds apart are a gap, and so is the stretch from the window start to
its first point when the book was exposed across it; a gap overlapping the inner
poll windows (day 08:50-13:40, night 15:03-04:47, pinned inside the Paper plan's
polls) by more than 180 seconds is missed: a null `gap` point,
`missed_gap_count`, and the drawdown is a `lower_bound`; other unobserved
exposed time is `scheduled_unobserved_seconds`. An exposed end is a trailing gap
(end_status stale, or last_session_mark outside the poll windows; current
drawdown null), and an untrusted ledger always ends in a missed gap. An exposed
end whose last point was captured after now (a clock ahead of the reader's) is
`end_status` unknown with `equity.end_after_now` (partial): `change_twd`,
`return_pct` and the current drawdown are null, while `end_equity_twd` and
`end_at` stay the recorded point. A flat end is current whatever its time. The high
water runs since the ledger start; the window drawdown restarts at the window's
first point. The summary is computed at full resolution; points are downsampled
deterministically to exact source values (missed gaps, segment ends, peak,
trough and the deepest drawdown since the ledger start and in the window with
their high waters kept, then M4-with-drawdown buckets; `budget_raised` or
`daily_fallback` when the kept points exceed the request; the daily fallback
still keeps the peak, trough and drawdown points).

/status always answers, also while the Runtime store is closed: the clock
(current cycle trading day and session from the calendars), the release the
runtime context binds (its `releases` row state; `corroborated` when the state is
canary and the latest trusted ledger row and worker receipt name the same
release) and image digests as `sha256:<hex>` only (the repository part is not
shown), the ledger's trust state, the latest run of each paper-portfolio.* and
paper-day.* command (started_without_terminal by sequence; for Portfolio
commands `last_outcome` from the trusted ledger actions and Risk rejections of
its cycle in its run window, `no_action` only after a clean exit on fresh,
verified evidence), the latest 20 alerts (never their payload; an alert,
release or schedule identifier outside the colon-free identifier pattern is
null) and the
Evidence cache (state, tails, retained bytes against the budgets, revalidation
passes). It never starts a cold build: it waits at most 2 seconds for a fresh
generation, then reports the current one as `unverified`. Host state and the
running images are not visible to the Dashboard and are always unknown fields.
No identifier, code or token that /status or /logs sends (release, alert,
schedule, cycle, event and component ids, stages, states, error and alert codes,
details tokens and contracts) may name an AWS resource or carry an AWS account
id: a value with an `arn:` prefix or a run of twelve consecutive digits is
null (a /logs column is also named in `invalid_fields`) or dropped from the
details, and a runtime context binding such a release id is invalid. SHA-256
digests are exempt, and so are event ids that are random hex: 32 lower-case
hex characters (the Operation Log's own ids) or `agent-paper-stage-` and 32
(the night diagnostic's batch id). Such an id names no account even when it
holds twelve digits by chance; any other event id is checked like an
identifier.

/logs (`limit` 1 to 500, default 100; `before_sequence`; `trading_date`) pages
the mode's Operation Log rows newest first in one read transaction, scanning at
most 50,000 sequences a page (`scan_truncated`, partial, and
`next_before_sequence` continues below). Replay rows are not listed but counted
(`mode_mismatch_rows`). A column that fails its check is null and named in
`invalid_fields` (`row_status` invalid). Details over 16 KiB are not read
(`omitted_size`); the rest pass the Host uploader's allowlist without the free
text rationale (`details_dropped_keys`, `details_redacted` for a writer-redacted
value). `completeness` is always unknown: the writer drops rows when its queue
is full, so a read page is `partial` (never complete or empty, also without
rows) with `logs.completeness` in `unknown_fields`.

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
The Portfolio ledger keeps no entry fill time. A ledger rewritten so that every
row still replays consistently cannot be told apart from the original; the
hash chain and revalidation are what detect that.
The read model exposes available fields and explains gaps; it does not infer
fills from market marks or net results from account-level daily totals.
Historical research predating the summary ledger may be absent.
Equity is the 200k model account's verified snapshots, not a broker account
statement; no cash-flow or paired AI outcome analysis is manufactured by this
Dashboard.
