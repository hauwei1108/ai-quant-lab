# Phase 2a design, revision 2: Paper Dashboard backend data and contract v2

The design can be implemented once the Owner answers two questions. Q1 covers days that have no 200k ledger. Q2 covers days that have no end-of-day marker. Paths are relative to `/home/user/ai-quant-lab/`. Nothing was edited and nothing was run against AWS.

## 0. Facts from the code that shape this design

**F0. Base and concurrent work**
- `claude/dashboard-freqtrade-shell` (5e6def16) was merged into main by PR #111 (bb06b5cc). Main (ec0f9983) also contains PR #112, the probe (440937fb) (`git log origin/main`).
- Between the shell branch and main, only these files differ: `docs/dashboard/web-v1.md`, `frontend/README.md`, `scripts/dashboard.mjs` and `scripts/dashboard.test.mjs` (`git diff --stat`). Every citation under `internal/`, `cmd/` and `deploy/` therefore holds for both.
- While this revision was being written, the shared checkout switched to `claude/dashboard-history-perf` (at ec0f9983). It now has an untracked `internal/dashboard/home_load_test.go` (917 lines), gated by `AIQL_DASHBOARD_LOAD` (`home_load_test.go:31-49`). This is concurrent work on the `/history` timeouts.
- Phase 2a branches from main after that work lands. It reuses that fixture generator and must not overwrite it (CLAUDE.md, Repository section).

**F1. Volume (an upper bound inferred from code, not measured)**
- Ledger rows from polls:
  - Day polls run every minute from 08:48 to 13:42: entry is at 08:47 and the primary flatten at 13:43 (`internal/paperday/portfolio_plan.go:65`, `:77-78`; `workspace/automation/definitions/paper-day-plan-3.0.0.yaml:28`, `:41`). That is 295 polls.
  - Night polls run from 15:01 to 04:49 (`portfolio_plan.go:112-117`). That is 829 polls.
  - Each due poll calls `sync`, which appends a `verified_account_snapshot` row (`internal/agentpaperexecution/portfolio_runtime.go:309`; `portfolio_caller.go:532`).
  - The poll is due before the flat check (`internal/multidaypaper/monitor.go:57-62`, `:75`). A poll that fires early is `not_due` and writes nothing (`:57-61`), which is why this is an upper bound.
- Ledger rows from finalize:
  - Day finalize is planned for every minute from 13:45 while the hour is below 15 (`portfolio_plan.go:83-84`). Night finalize runs 04:55–04:59 (`:122-123`).
  - Each finalize runs `close-session` (`internal/papercontrol/work.go:51-52`), which reaches `EndSession`.
  - `EndSession` appends a snapshot through `ReconcileAccount` when the day lane is flat (`portfolio_runtime.go:238-243`). In the day session it also appends a `completed_trading_date` row on every run (`:258-266`), because the store always appends revision+1 (`internal/opsruntime/portfolio_ledger.go:184`, `:212`).
- Totals:
  - Ledger: about 1,290 rows per trading day, or about 320k rows per year.
  - Operation log: each command writes a started row and a terminal row (`cmd/quant-cloud-runtime/main.go:190`, `:197-203`), plus `broker.snapshot_read` rows (`cmd/quant-cloud-runtime/portfolio_active.go:467-485`). That is about 3,700 rows per day, or about 0.9M per year.
- Payload sizes can be measured offline by writing rows through the real `RecordPortfolioLedger`. Each event is also copied into `artifact_outbox` (`internal/opsruntime/opsruntime.go:650-657`).

**F2. Memory and CPU**
- v1 reads every row on each request (`internal/dashboard/reader.go:971`, `:1129`). It hashes each row by building a map and JSON-encoding it (`reader.go:1019-1029`).
- The container runs with 256m, 0.5 CPU, 64 pids, a read-only rootfs and a read-only bind mount (`deploy/host/aiql-dashboard-paper-run:91-96`, `:106`).
- The host is a t4g.small, arm64 by instance family (`deploy/aws/template.yaml:47-52`). It is shared with the Paper container, which has `--cpus 1.5` (`deploy/host/aiql-host:312`).
- Go 1.26 sets GOMAXPROCS from the cgroup quota with a floor of 2 (`/root/go/pkg/mod/golang.org/toolchain@v0.0.1-go1.26.5.linux-amd64/src/runtime/cgroup_linux.go:109-117`). Production therefore runs 2 Ps under a 0.5 quota.
- Per the perf review's measurement (x86, no CPU quota), v1 costs about 32 µs and 10 KB of allocation per row.

**F3. Facts that are not persisted or not filled in**
- Per-lot marks are not stored (`internal/multidaypaper/book.go:73-81`). Persisting the 1-minute mark is excluded (`workspace/decisions/2026-10-20-dashboard-freqtrade-redesign.md:50`).
- The entry fill time is not stored (`ledger.go:12-22`).
- `Transition.Open.Fill.Risk` is empty in production:
  - the fill is built without `Risk` (`portfolio_caller.go:253-262`, `:286`);
  - `Risk` is set only on `WithConfirmedOpen`'s own copy (`ledger.go:106-111`), as `internal/opsruntime/portfolio_daily_review.go:342-343` notes;
  - v1 reads `Fill.Risk` (`internal/dashboard/portfolio_projection.go:214-222`), so it shows short entries as Buy with an empty contract.

**F4. `/healthz` does not change**
- The response shape is at `internal/dashboard/app.go:191-196`.
- The probe checks `status`, `mode`, `read_only`, `data_source`, `configuration` and that an anonymous call gets 401 (`scripts/dashboard.mjs:116-126`). The probe is committed on main (440937fb). The earlier "uncommitted" premise was wrong.
- Host callers use curl with `--max-time 5` or `--max-time 2` (`deploy/host/aiql-host:133-135`, `:977-984`).

**F5. Other writers share the Runtime DB**
- Trials run `paper-day session` against the same `/var/lib/aiql/runtime.sqlite3` (`internal/papercontrol/trial_lifecycle.go:93`). Their context file sits in the directory the dashboard mounts (`internal/papercontrol/trial.go:18-19`, `:35`). It is decodable with `agentpaper.TrialRuntimeContext` (`internal/agentpaper/context.go:54`; `trial_date`, `not_before` and `expires_at` at `:68-70`).
- `tmf.audit` events are in the same chain (`internal/opsruntime/tmf_audit_journal.go:14`).
- v1 combines these sources with the ledger (`reader.go:1629-1681`; `portfolio_projection.go:116`).

**F6. A close can be confirmed under a later cycle**
- `ConfirmClose` records the caller's current cycle (`portfolio_caller.go:353`).
- `CancelPending` confirms a filled pending order from whatever cycle is current (`:416`, `:444-451`).
- `EndSession` and `CloseDayLane` call it in the current tick's cycle (`portfolio_runtime.go:204`, `:234`; `portfolio_active.go:449`). Recovery is the exception: it uses the intent's cycle (`portfolio_active.go:204`).
- The Runtime's own review filters by cycle and also by `created_at` inside [OpenAt, CloseAt+75m) (`portfolio_daily_review.go:338-340`, `:391`, `:437`; `internal/opsruntime/portfolio_observation.go:185`).
- Every Portfolio cycle id is `agent-paper-YYYYMMDD` (`portfolio_active.go:536`).

**F7. The calendar is single-year**
- A calendar holds one year (`internal/tradingcalendar/calendar.go:110-123`).
- The night `Window` needs `PreviousTradingDate` (`session.go:89`). `ExchangeTradingDateAt` needs `NextTradingDate` (`session.go:18-31`, `:60`).
- Only `rules/calendars/taifex-2026.json` exists.

**F8. SQLite facts**
- `idx_events_cycle` is only `(cycle_id, event_sequence)` (`tools/ops/migrations/001_initial.sql:113`). There is no index on `event_type` or `schedule_id`, so the ledger fold is a full scan.
- `alerts` and `alert_delivery_events` are append-only (`003_alert_delivery.sql:29-51`). `cycles`, `schedule_runs` and `releases` are mutable (`001_initial.sql:20-57`).
- In modernc, `BeginTx{ReadOnly}` issues a plain `begin` (`/root/go/pkg/mod/modernc.org/sqlite@v1.56.0/tx.go:22-25`), so it enforces nothing. Read-only access comes from `mode=ro` (`reader.go:931`); opsruntime adds `PRAGMA query_only` (`opsruntime.go:141`).
- v1 uses one pooled connection (`reader.go:935-936`).
- `DataSourceAvailable` closes the Reader after any failed schema query, including one caused by a cancelled context (`internal/dashboard/lazy_reader.go:73-88`; `reader.go:945-949`).
- Operation-log `occurred_at` has second precision (`internal/operationlog/operationlog.go:229`, `:289`).
- The bundled SQLite is 3.53.3 (`modernc.org/sqlite@v1.56.0/lib/sqlite.go`, `SQLITE_VERSION`).

**F9. Ledger payload shape**
- A ledger event is `{ledger, reason, source_sha256, transition}`, encoded with `canonicalJSON` (`portfolio_ledger.go:212`; `opsruntime.go:739-746`).
- `transition` has no json tags, so it carries Go field names, including `At` (`portfolio_ledger.go:24-42`).
- Transitions are exported pure functions (`ledger.go:92`, `:121`, `:161`, `:178`, `:203`). They are dispatched by the unexported `applyPortfolioTransition` (`portfolio_ledger.go:67-113`).
- Intent, cancel and abandon rows leave the state unchanged (`:108-109`). The pending-order rules are at `:185-211`.

## 1. Endpoints

### Shared rules

- **Routing and methods**
  - All routes stay under `/api`. The prefix is stripped and a cookie is required (`app.go:100-109`). Routes are GET only (`internal/dashboard/handler.go:20-24`).
  - New routes reject unknown query keys with 400 `unsupported_query_parameter`, as `/paper/session` already does (`handler.go:40-45`). Bad values return 400 `invalid_request`.
- **New errors** (all 503). They are added to `writeResult`; the other mappings at `handler.go:126-140` are unchanged.
  - `ErrEvidenceWarming` returns `dashboard_warming`.
  - `ErrEvidenceOverBudget` returns `dashboard_capacity_exceeded`.
  - `ErrEvidenceRefreshFailed` returns `dashboard_evidence_refresh_failed`.
- **Live mode:** the portfolio routes return 200 with `data_status:"unavailable"` and the reason `mode_has_no_portfolio_ledger`. They never fall back to Paper (`workspace/decisions/2026-08-28-readonly-web-dashboard.md:33`).
- **Null, zero and empty:** null means unknown or unavailable. 0 appears only when the ledger proves it. `[]` appears only when the source is verified and holds nothing.

### Common metadata

New routes embed this at the top level. The `integrity` object is also added to `ResponseMeta` (`reader.go:365`) and `HistoryMeta` (`history.go:617`, `:664`).

```
schema_version: 2, mode: "paper"|"live", generated_at: string(RFC3339 +08:00), evidence_as_of: string|null,
data_status: "complete"|"partial"|"unknown"|"unavailable"|"empty", unknown_fields: string[],
integrity: {chain:"verified_full"|"verified_incremental"|"unverified"|"untrusted", evidence_tail_sequence:int|null,
            verified_through_sequence:int|null, last_full_verify_at:string|null, untrusted_from_sequence:int|null, reason:string|null}
```

- `data_status` becomes the type `APIDataStatus` in Go and in TypeScript. Today Go defines only three values (`types.go:83-89`), and so does TypeScript.
- `chain:"unverified"` caps `data_status` at `partial` and adds the unknown field `evidence.chain_unverified`.
- `chain:"untrusted"` at or before the tail nulls financial values as described in §3.3.

### 1.1 GET /api/portfolio/positions

This route takes no parameters.

```
status:"holding"|"flat"|"unknown"|"unavailable", status_reasons:string[],
ledger:{revision:int|null, event_sequence:int|null, recorded_at:string|null,
        integrity:"verified"|"untrusted"|"unavailable", untrusted_from_sequence:int|null, untrusted_reason:string|null},
last_verified_state: null | {as_of_sequence:int, revision:int, recorded_at:string, lot_count:int, pending_order:bool},
pending_order: null | {client_order_id, position_effect:"Open"|"Close", lane:"day"|"multi_day", authorized_at, close_reason:string|null},
account:{basis:"model_200k", model_capital_twd:200000, verified_equity_twd:int|null, captured_at:string|null,
         snapshot_age_seconds:int|null, realized_pnl_twd:number|null, unrealized_pnl_twd:number|null,
         unrealized_status:"known"|"zero_flat"|"stale"|"last_session_mark"|"unknown", gross_contracts:int|null},
positions: null | [{lane, position_id, entry_order_id, strategy_id, strategy_version, product:"TMF", contract,
   side:"long"|"short", contracts:int, price_unit:"index_points", entry_price_twd:number, stop_price_twd:number,
   planned_loss_twd:int, model_round_trip_cost_twd:number, entry_cycle_id, entry_trading_date,
   entry_recorded_at:string|null, entry_authorized_at:string|null, holding_trading_days:int, maximum_holding_days:int,
   unrealized_pnl_twd:number|null, unrealized_status:(same enum), unrealized_basis:"single_lot_account_residual"|"shared_mark_solved"|null,
   unknown_fields:string[]}]
```

**When each status applies**

| status | Condition | `positions` | `data_status` |
|---|---|---|---|
| `flat` | Trusted ledger through the tail, no lots, no pending order, no non-portfolio position source (§3.5) | `[]` | `complete` |
| `holding` | The same, with at least one lot | the lots | `complete`; `partial` if any lot's unrealized P&L is not `known` or `last_session_mark` |
| `unknown`, reason `pending_order` | Trusted ledger with a pending order. Exposure is in flight (`portfolio_ledger.go:186-210`) | the confirmed lots | `partial` |
| `unknown`, reason `non_portfolio_position_source` | §3.5 | the confirmed lots | `partial` |
| `unknown`, reason `ledger_untrusted` | Chain break or failed ledger row at or before the tail (§3.3) | `null`; `last_verified_state` is set | `unknown` |
| `unavailable` | The whole chain verifies and there are zero ledger rows, or the mode is Live | `null` | `unavailable` |

If `integrity.chain` is `unverified`, the status is still computed, but `data_status` is at best `partial`.

**Account-level unrealized P&L**
- The value comes from the latest trusted snapshot: `U = verified_equity − 200000 − realized` (`portfolio_projection.go:101-103`).
- The error is under 1 TWD, because `VerifiedEquityTWD = floor(200000+R+U)` (`internal/agentpaperexecution/execution.go:318`, `:329`).
- What `unrealized_status` means:
  - `zero_flat`: there are no lots, and the value is 0.
  - `known`: the snapshot is at most 180 s old (3 × `RiskPollInterval`, `book.go:17`) and was taken inside a calendar session window.
  - `last_session_mark`: now is outside every session window. The value is the last in-session snapshot, labelled with its `captured_at`.
  - `stale`: now is inside a session and the snapshot is more than 180 s old. The value is null.
  - `unknown`: an order is pending, there is no snapshot, or the calendar is unavailable. The value is null.

**Per-lot unrealized P&L.** Each lot's `unrealized_status` follows the account status.

| Lots held | Result |
|---|---|
| One | The account value. |
| Two, same contract and same side | Solve the common mark: `m = mean(entry) + (U+Σcost)/(10·sign·2)` (formula from `ledger.go:239-259`). |
| Two, any other combination | `null`, with the unknown field `per_lot_mark_not_persisted` (F3). |

**Lot fields**
- Lot fields come only from `ledger.state.positions` and never from `Fill.Risk` (F3).
- `contracts` is `Risk.Contracts`, which is always 1 (`book.go:189-191`). `gross_contracts` is the sum, the same way opsruntime counts (`portfolio_observation.go:163-165`).
- `holding_trading_days` is the ledger's own count. Only multi-day lots age (`ledger.go:178-201`).
- `entry_recorded_at` is the `created_at` of the `confirmed_open` row. `entry_authorized_at` is `Risk.OpenedAt`.
- The `*_price_twd` names match the existing trade fields (`frontend/src/workspace/pages/trade-dialog.tsx:88`, `:92`). With `price_unit:"index_points"` they carry index points.

### 1.2 GET /api/portfolio/equity

**Parameters**
- `range`: `today|7d|1w|1m|1month|3m|3month|ytd|all|custom`. The default is `all`, and the aliases match `history.go:681-693`.
- `from`, `to`: `YYYY-MM-DD` cycle trading days, required only for `custom`.
- `max_points`: an integer from 50 to 2000, default 500.

**Response**

```
basis:"model_200k", model_capital_twd:200000,
window:{range, from:string|null, to:string|null, ledger_start_trading_date:string|null, date_basis:"cycle_trading_day"},
summary:{start_equity_twd, start_at, end_equity_twd, end_at, end_status:"current"|"stale"|"last_session_mark"|"unknown",
         change_twd, return_pct, peak_equity_twd, peak_at, trough_equity_twd, trough_at, high_water_twd,
         drawdown_reference:"since_ledger_start", max_drawdown_twd, max_drawdown_pct, max_drawdown_at,
         window_max_drawdown_twd, window_max_drawdown_pct,
         max_drawdown_status:"observed_complete"|"lower_bound"|"unknown", sampling_interval_seconds:60,
         current_drawdown_twd, observation_count:int, missed_gap_count:int, scheduled_unobserved_seconds:int|null},
         // every value field is number|string|null
points:[{at, trading_date, kind:"observation"|"gap", basis:"verified_snapshot"|"flat_realized"|null,
         equity_twd:number|null, drawdown_twd:number|null, drawdown_pct:number|null}],
downsampling:{method:"m4_with_drawdown"|"daily_m4", status:"within_budget"|"budget_raised"|"daily_fallback",
              source_points:int, returned_points:int, max_points:int, applied:bool}
```

**`data_status`**
- `complete`: trusted, verified, no missed or trailing gap, no non-portfolio activity in the window.
- `partial`: any of those conditions fails.
- `unavailable`: there is no ledger, or the mode is Live.
- `unknown`: the window has no points.

### 1.3 GET /api/status and 1.4 GET /api/logs

The fields are listed in §6.

### 1.5 Existing routes

No route is deleted. Their changes are listed in §2.5.

## 2. Contract v2

### 2.1 Version

- `const SchemaVersion = 2` (`types.go:13`). It is one global value on every route.
- TypeScript exports `DASHBOARD_SCHEMA_VERSION = 2` from `frontend/src/contract.ts`. It replaces the literal 1 at `contract.ts:74`, `:93`, `:537` and `frontend/preview/plugin.ts:48`.

### 2.2 Go types

**New types**
- `APIMeta`, `IntegrityView`, `APIDataStatus`.
- Positions: `PortfolioPositionsResponse`, `PortfolioLot`, `PortfolioAccountView`, `PendingOrderView`, `LedgerIntegrityView`, `LastVerifiedState`.
- Equity: `PortfolioEquityRequest`, `PortfolioEquityResponse`, `EquityWindow`, `EquitySummary`, `EquityPoint`, `DownsamplingInfo`.
- Status and logs: `StatusResponse` and its nested types, `LogsRequest`, `LogsResponse`, `LogRow`.

**New optional interfaces**
- `PortfolioQuery`, `StatusQuery` and `LogsQuery`.
- The handler type-asserts them, as it already does for `PaperSessionQuery` (`handler.go:46`). They are not added to `DashboardReadModel` (`types.go:66-69`).
- `LazyReader` delegates all three.

**Changed types**
- `ResponseMeta` and `HistoryMeta` gain `integrity`.
- `HistoricalTrade` (`types.go:188-210`) gains:
  - `lifecycle`: `"closed"|"open"|"observation"`;
  - `lane`, `position_id`, `entry_trading_date`, `exit_trading_date`, `entry_recorded_at`, `entry_authorized_at`, `exit_reason`: string or null;
  - `stop_price_twd`, `planned_loss_twd`: number or null;
  - `holding_trading_days`: integer or null;
  - `price_unit`: `"index_points"|null`;
  - `fee_basis`: `"model_round_trip_cost"|"recorded_fee"|null`.
  - The existing `entry_price_twd` and `exit_price_twd` keep their names.
- `HistoricalTradesResponse` (`types.go:180`) and `HistoricalStrategiesResponse` (`:213`) gain `undated_records:int|null`.
- `HistoricalDayResponse` changes through its embedded `trades` (`types.go:306`) and its meta.
- `PerformancePoint` (`:169`) gains:
  - `day_evidence`: `"closed"|"idle_flat"|"proven_without_marker"|"in_progress"|"unknown"|"pre_ledger"|"future"`. Which of `idle_flat` and `proven_without_marker` exist depends on Q2.
  - `unknown_reason`: string or null.
- `PerformanceMetrics` (`:147`) gains `known_through_trading_date`, `first_unknown_trading_date` and `non_portfolio_trades_excluded:int|null`.

**Shapes unchanged apart from the new `integrity` meta**
- the other daily responses;
- `HistoricalOperationsResponse`;
- the `/paper/session` observation, which belongs to opsruntime.

### 2.3 Fixture

- Add `frontend/contract/dashboard-read-model-v2.json` and delete the v1 file (CLAUDE.md, replace-and-delete).
- Every `schema_version` becomes 2.
- New sections:
  - `portfolio_positions`: one multi-day lot.
  - `portfolio_equity`: one missed gap and one trailing gap.
  - `status`.
  - `logs`: one allowlisted row, one `invalid_json` row, one `omitted_size` row and one `invalid` row.
- Trades appear in both `historical_trades` and `historical_day.trades`: one closed multi-day trip whose entry and exit days differ, one short lot and one open lot.
- Performance lists trading days only, with the new `day_evidence` values.
- Every `omitempty` field (`types.go:269`, `:272`, `:350-351`, `:411`, `:413`, `:483-487`, `:572`, `:575`) appears at least once.
- Existing drift is fixed:
  - `expected_stages` must include `preparation` (`types.go:563-566`).
  - The performance `unknown_fields` must be the full list (`history.go:162-168`).

### 2.4 Verification

**Go (`contract_fixture_test.go`)**
- Use the v2 file.
- Decode each section with `DisallowUnknownFields`.
- Walk the raw JSON and require that every `schema_version` equals `SchemaVersion`.
- Re-marshal each section and compare its key set with the fixture's at every level. The comparison reads struct tags, so an `omitempty` field may be absent when empty.
- Add the new sections, plus the keys that are missing today: `observations`, `library` and `research`.

**TypeScript**
- `contract.ts`: validators for the four new routes, including each `daily[]` item and each `trades[]` item. The `day()` validator already runs `historicalTrades()` on `historical_day.trades` (`contract.ts:365-368`).
- `types.ts`: the new interfaces and `APIDataStatus`.
- `verify-dashboard-contract.ts`: import v2.
- `preview/scenarios.ts`:
  - update both the non-holding `performance.daily` literal (`:88-89`) and the holding `point` helper (`:102-104`);
  - in the holding scenario use 08-21 `closed`, 08-24 `closed`, 08-25 `unknown`/`day_not_closed` and 08-26 `in_progress`, so that `frontend/tests/dashboard.spec.ts:469` still passes.
- `preview/plugin.ts`: add the four routes; otherwise they return 404 (`:38-43`). The `status` fixture carries `clock.current_trading_date`.
- `dashboard.spec.ts`: update the `point()` helper (`:473-492`).

### 2.5 v1 semantics that change

1. **Dates**
   - Every date is the cycle trading day (§3.1). These fallbacks are removed: `localDateFromTrade` (`history.go:1354-1362`), the `belongsDate` fallback to `created_at` (`projection_cache.go:28-29`), `reader.go:2012-2023`, `runtimeTimelineStage`'s date checks (`reader.go:1928-1956`), `runtimeEventDates` (`history.go:1452-1455`), `cycleDate` (`:1046-1048`) and `operationEventDate` (`:1411-1414`).
   - An empty `trading_date`, the named-range anchor, and the `/paper/session` default day (`portfolio_session.go:44-54`) all resolve to the current cycle trading day instead of the Taipei calendar date (`reader.go:349-362`, `history.go:712-731`).
   - "Today" switches to the next trading day at 15:00.
2. **Trades:** each portfolio lot is one round-trip row. v1 split lots into per-cycle partial rows (`history.go:856-942`).
3. **Performance:**
   - lists exchange trading days only (`history.go:734-754`);
   - applies "partial from the first unknown day" (v1: `history.go:129-147`);
   - `missing_dates` and partial status come only from `day_evidence == unknown`.
4. **Integrity:** financial values ignore rows at or after the trust cutoff (§3.3). v1 used them (`reader.go:992-999`), and v1 skipped invalid ledger rows (`portfolio_projection.go:52`).
5. **Daily `/pnl`:** only the missing-baseline fallback to 0 changes (§3.7). v1 used `portfolio_projection.go:108-111`.
6. **Daily `/trades` and `/history/*` trade rows:**
   - side and contract come from the ledger state;
   - this fixes v1's short-shown-as-Buy bug (F3).
7. **Operation-log rejected rows:**
   - v1 reports them only as `system_status` reasons (`reader.go:1151-1162`, `:314`, `:782`). The earlier claim that v1 dropped them "silently" was wrong.
   - History routes now also add the unknown field `history.operation_log_rows_rejected`.

### 2.6 Rollout

- Phase 1b tabs that are already open fail validation after the release. The validators require version 1 (`contract.ts:74`, `:93`) and run on every response (`frontend/src/api.ts:60`). The app never reloads its own code (`frontend/src/app.tsx:39-45`).
- The v1 client cannot be changed after the fact, so the release note says to reload.
- `api.ts` gains a one-time reload on a schema mismatch, guarded against loops. This helps only future version bumps.

## 3. Calendar, ledger fold, round trips and partial performance

### 3.1 Calendar set and cycle trading day (`trading_day.go`)

**Calendar set**
- Load every `rules/calendars/taifex-YYYY.json` under `RepositoryRoot`. Today one file is loaded per request (`portfolio_session.go:40`).
- `IsTradingDate` is dispatched by year. `Next`/`PreviousTradingDate` and the night `Window` step across loaded years, composed from the exported `Calendar` methods (`session.go:18-98`, `calendar.go:110-135`).
- A missing year returns an error, and callers report it as unknown.
- A parity test checks the set against `tradingcalendar` for every date in 2026.

**Runtime events** are dated by the first rule that applies:
1. A cycle id of the form `agent-paper-YYYYMMDD` (`portfolio_projection.go:136-147`).
2. A date declared in the payload, by event type: audit `TradingDate` (`history.go:1420-1426`), `day_result`, broker P&L, selection or decision (`dailySelectionEventDate`), worker receipt (`internal/opsruntime/paper_worker.go:19-35`), or the review date.
3. `cycles.trading_date` (`reader.go:1039-1067`).
4. Otherwise the event is undated. It is counted in `undated_records` and never dated by `created_at`.

**Operation-log rows** use the `agent-paper` cycle date first, then the `trading_date` column (`operationlog.go:343-345`). A `paper-day-*` cycle is marked `date_basis:"civil"` (`main.go:166-185`).

**Current cycle day**
- Let T be the latest trading day on or before today's Taipei date. If now is at or after T 15:00, the current cycle day is `NextTradingDate(T)`; otherwise it is T. The night session of D opens at 15:00 on the previous trading day (`session.go:88-93`).
- When the calendar is unavailable:
  - server defaults use the civil date and add the unknown field `trading_date.calendar_unavailable`;
  - `/api/status` returns `clock.current_trading_date:null` (§6.1).

### 3.2 Ledger fold and replay (`ledger_fold.go`, `ledger_replay.go`)

**Scope of the fold.** One pass in `event_sequence` order over rows with `event_type='paper.portfolio_ledger' AND schedule_id='tmf-paper-portfolio'` (`portfolio_ledger.go:15-16`), up to the chain cutoff (§3.3). The first failure sets `ledgerCutoff = seq` and a reason.

**Checks on each row**
1. **Decode and revision**
   - The schema is 1. The revision is the previous one plus 1. The first row is revision 1, with reason `initial_reconciliation`, no lots and a high-water mark of 0 (`portfolio_ledger.go:82`, `:177`).
   - The same revision rule is enforced by opsruntime (`portfolio_daily_review.go:270`).
2. **Reason and fields**
   - The reason is in the allowed set (`portfolio_ledger.go:163`).
   - The transition fields present match the reason (`:70-78`). This is a field-presence table in the dashboard, covered by the parity test.
3. **Cycle:** the cycle id is `agent-paper-YYYYMMDD` (F6).
4. **State replay.** Compute `expected = apply(prevTrusted.State, transition)` with the exported functions:

   | Reason | Replay |
   |---|---|
   | `confirmed_open` | `WithConfirmedOpen(Open.Before, Open.Request, Open.After, Open.Fill)`, after the time checks at `:87-90` |
   | `confirmed_close` | `WithConfirmedClose(*Close)`, after the time checks at `:91-95`. `FilledQuantity == 1` is checked inside (`ledger.go:123`) |
   | `completed_trading_date` | `CountCompletedTradingDate(TradingDate, SessionClosedAt)` (`:96-100`) |
   | `completed_trend_reset` | `ObserveTrendReset(…, true)` (`:101-105`) |
   | `verified_account_snapshot` | `ObserveVerifiedAccount(*Account, At)` (`:106-107`) |
   | intent, cancel, abandon | state unchanged (`:108-109`) |

   - Both the expected state and the recorded `ledger.state` are decoded into `multidaypaper.Ledger` and re-marshalled with `json.Marshal`.
   - The bytes must be equal; otherwise the row fails with `state_mismatch`.
5. **Pending-order replay**, following `:185-211`:
   - The intent must be valid. That check is built from exported calls: `ObserveVerifiedAccount(intent.Before, AuthorizedAt)`, and for opens `GateNewRisk(state.Book(), intent.Before, intent.Opening).Allowed`, plus the lane rules (`:225-249`).
   - The identifier and SHA-256 patterns are copied from opsruntime (`opsruntime.go:716`) and covered by the parity test.
   - Open and close confirmations must match the intent (`:251-257`).
   - A snapshot row may keep a pending order. Every other reason requires no pending order.
   - The recorded `pending_order_intent` must equal the expected one after the same normalization.
6. **Fast path for snapshot rows**
   - Decode only the raw `positions`, `realized_pnl_twd`, `last_counted_trading_date`, `stopped_at_by_strategy` and `pending_order_intent`, plus `account_high_water_twd`, `transition.Account` and `transition.At`.
   - The raw parts must be byte-equal to the previous trusted row. This works because the writer encodes structs in field order and sorts map keys (`opsruntime.go:739-746`).
   - `ObserveVerifiedAccount(prevState, Account, At)` must pass.
   - The high-water mark must equal max(previous, `VerifiedEquityTWD` if `EquityVerified`) (`ledger.go:170-174`).
   - Any difference falls back to full replay.
7. **Snapshot identity:** a SnapshotID already seen with a different (`CapturedAt`, `VerifiedEquityTWD`) fails with `snapshot_id_conflict`.

The v1 tail-sum check is dropped, because replay already covers it.

**What the fold produces**
- the open index and the round trips;
- per day: row count, whether a `completed_trading_date` marker exists, the state at the end of the day's last trusted row, and the net of closes;
- equity points (§4);
- the latest trusted state, its raw bytes, and the latest snapshot;
- the latest row for each reason;
- the trusted-ledger row count, used in §5.9.

**Parity test:** drive `opsruntime.Store.RecordPortfolioLedger` (`portfolio_ledger.go:158`) through every reason. A forged realized value, pending order, `LastCountedTradingDate`, `StoppedAtByStrategy` or high-water mark must each fail at its own row.

### 3.3 Trust cutoff

- `chainCutoff` is the first sequence that fails the chain check. `verifyFrom` returns that sequence (logic from `reader.go:1002-1017`).
- `untrustedFrom = min(chainCutoff, ledgerCutoff)`.
- After a chain break, `event_type` and `schedule_id` are themselves unverified, because they are inputs to the digest (`reader.go:1020-1024`). "Zero ledger rows" is concluded only when the whole chain verifies.

**Outcomes**

| Situation | Positions and equity | Performance days |
|---|---|---|
| Chain fully verified, zero ledger rows | `unavailable` | `unknown`, reason `portfolio_ledger_unavailable` |
| No trusted revision 1 because of a break | — | `unknown`, reason `ledger_untrusted` |
| `untrustedFrom` at or before the tail | Positions: `unknown` with `last_verified_state`. Equity: points before the cutoff, then a missed gap that forces `lower_bound` | Days from the cutoff's cycle day are `unknown`, reason `ledger_untrusted` |

Rows after the cutoff still appear in timelines, with the unknown field `portfolio.ledger_integrity`. They never feed a financial value.

### 3.4 Pairing and attribution (`round_trips.go`)

**Key and identity**
- The key is (lane, position_id, entry_order_id). Day and night lots have different entry order ids (`portfolio_active.go:544-560`).
- The round-trip id is `portfolio:<open event_sequence>`, which React uses as a key (`frontend/src/components.tsx:257`).

**Fields and P&L**
- Lot fields come from `state.positions`: the new state for opens and the previous trusted state for closes. They never come from `Fill.Risk` or from operation-log identities (`history.go:944-1006`).
- Exit price, time, reason and order come from `Close` (`ledger.go:36-47`).
- P&L:
  - `realized_pnl_twd = sign·(exit−entry)·10`;
  - `fee_twd = costs`, with `fee_basis:"model_round_trip_cost"` (minimum 80, `ledger.go:75`);
  - net is realized minus the fee, and the result is win, loss or flat (`history.go:1381-1390`).

**Exit day**
- `exit_trading_date` is the cycle day of the close intent (the previous trusted row's `pending_order_intent.cycle_id`). The day is always a cycle trading day.
- Cross-check (a): `ExchangeTradingDateAt(Close.FilledAt, day if 08:00–14:59 else night)` (`session.go:37-72`).
- Cross-check (b): the cycle of the row that confirmed the close.
- If (a) differs from the intent day, the trip is `partial` with the unknown field `exit_trading_date.fill_session_mismatch`, and both days are `unknown` with reason `exit_attribution_conflict`.
- If only (b) differs, the confirmation was late (F6). The trip keeps the intent day and gets `exit_trading_date.late_confirmation`.
- Without a calendar, the unknown field is `exit_trading_date.calendar_unavailable`.

**Entry fields:** `entry_trading_date` comes from `entry_cycle_id`. `entry_at` is null, with the unknown field `entry_at` (F3). `holding_trading_days` comes from the previous revision.

**Open lots**
- `lifecycle:"open"`, `partial`, `verified:false`; exit and P&L fields are null.
- They are included in every window whose `window.to` is on or after `entry_trading_date`, so a 15-day lot still appears in `7d`.

**Impossible combinations.** More than one contract or a partial fill is impossible by construction (`book.go:189-191`; `portfolio_caller.go:539-540`); replay would reject it. Cancelled and abandoned intents produce no row. An opposite-side hedge gives one row per lot (`book.go:276-280`).

**Legacy and strategies**
- `tmf.audit` round trips are unchanged (`history.go:791-854`).
- Agent observation rows remain only for cycles that have no ledger rows.
- Portfolio `TradeView`s no longer feed `historicalAgentTrades`.
- Strategies are grouped by the lot's own identity, and trends use the exit day.

### 3.5 Non-portfolio trading sources (`non_portfolio_sources.go`)

**Evidence for day D**
- trusted `tmf.audit` records dated D;
- agent observations dated D (the v1 sources at `reader.go:1629-1681`);
- operation-log `paper-day.session` rows with `trading_date` D (`main.go:166-168`);
- a Trial context in the runtime directory whose `trial_date` is D and whose `expires_at` has not passed (F5). If the file cannot be decoded, it is treated as active for the current cycle day.

**Effects**
- Positions are `unknown` with `non_portfolio_position_source` when such evidence exists for the current cycle day, or is newer than the ledger tail, or an unexpired Trial context is present.
- A day with such evidence can never be `idle_flat` or `proven_without_marker`. It becomes `unknown` with reason `non_portfolio_trading_evidence`.
- On `closed` days the portfolio net is still shown. Trips from other sources are excluded from performance and counted in `metrics.non_portfolio_trades_excluded`, and the response is `partial` with `performance.non_portfolio_trades_excluded`.
- An equity window that contains such days is `partial` with `equity.non_portfolio_activity`.

### 3.6 Performance: partial from the first unknown day

**Days listed.** Exchange trading days from the calendar set. For a year with no calendar file, Monday–Friday are listed as `unknown` with reason `calendar_unavailable`.

**Classification.** The first rule that matches applies.

| # | day_evidence | Rule | Values |
|---|---|---|---|
| 1 | `future` | D is after the current cycle day | empty, ignored |
| 2 | `unknown` | Live mode (`mode_has_no_portfolio_ledger`; the response is `unavailable`), or no trusted revision 1 (§3.3) | nulls |
| 3 | `pre_ledger` | D is before the cycle day of trusted revision 1. **Owner Q1** | depends on Q1 |
| 4 | `unknown`, reason `ledger_untrusted` | D is on or after the cutoff's cycle day | nulls |
| 5 | `unknown`, reason `exit_attribution_conflict` | §3.4 | nulls |
| 6 | `closed` | A trusted `completed_trading_date` row with `TradingDate == D` exists. Any of the repeated rows counts (F1). The marker is blocked while an order is pending (`portfolio_ledger.go:207-210`) and is written only after the day lane closes (`portfolio_runtime.go:244-266`) | net = sum of trips exiting on D (0 if none: proven) |
| 7 | `in_progress` | D is the current cycle day and now is before D's day CloseAt + 75 min (`portfolio_plan.go:84`) | `partial`, nulls, does not start the cascade |
| 8 | `idle_flat` / `proven_without_marker` | **Owner Q2** | net from trips, or 0 |
| 9 | `unknown`, reason `day_not_closed` | anything else | nulls |

**Cascade**
- Walk forward from the later of `window.from` and the ledger start. The first `unknown` day starts the cascade.
- From that day on, cumulative values are null and points are `partial`. A day's own net is still shown if that day is `closed` or one of the Q2 classes.
- `missing_dates` lists only `unknown` days, and only `unknown` days make the response partial. This replaces the "no observed evidence" rule at `history.go:626-641`.

**Metrics**
- Computed only through `known_through_trading_date`.
- `allDaysKnown` counts only days that are not `pre_ledger`, `future`, `in_progress` or a Q2 class. This replaces the count at `history.go:147` and `:1148`.
- Trade statistics use trips whose exit day is on or before `known_through`.
- Drawdown uses the existing algorithm (`history.go:1187-1209`).
- `current_unrealized_pnl_twd` is set only when the window ends on the current cycle day and the positions status is `known`, `zero_flat` or `last_session_mark`.
- The four permanent unknown fields stay (`history.go:162-168`).

### 3.7 Daily `/pnl` keeps its v1 meaning

- The definitions stay those at `portfolio_projection.go:83-89`, `:105-113` and `:149-156`, matching the Phase 1b label "已實現 − 費用 + 目前未實現" (`frontend/src/workspace/pages/home-page.tsx:59`).
- Today's realized value sums the trips whose `exit_trading_date` is D.
- **Baseline:** the total at the last trusted row whose cycle is before D. If trusted revision 1 is on D, the baseline is that row's total (flat, so its realized value). Otherwise the baseline is null, with the unknown field `pnl.today_net_baseline`. This replaces the fallback to 0.
- If the book is holding and the mark is `stale` or `unknown` (§1.1), or an order is pending, then `today_net` and `cumulative` are null, with `pnl.unrealized_mark` or `pnl.pending_order`.

## 4. Equity, drawdown and downsampling

**Points, from trusted rows only**
- `verified_snapshot` points:
  - sources are `Account`, `Open.After` and `Close.After`, plus `Open.Before` only when not already seen;
  - `Intent.Before` is dropped, because it is the account read by the `sync` that just wrote a snapshot row (`portfolio_caller.go:76`, `:148`, `:532`), and `Open.Before` must equal it (`portfolio_ledger.go:252`);
  - only snapshots that are verified and reconciled count;
  - the time is `CapturedAt` and the value is `VerifiedEquityTWD`;
  - duplicates are removed by (SnapshotID, CapturedAt, equity), and an ID conflict fails replay (§3.2).
- `flat_realized` points: one after each trusted row that leaves no lots and no pending order. The value is `floor(200000 + realized)`, the writer's own floor (`execution.go:318`).
- Equal consecutive values are stored as two points (start and end of the run), whatever their basis.
- Exposure (lots held or a pending order) is carried per point. A Before-type point uses the previous row's state. After and Account points use the row's new state.

**Gaps**
- A gap is inserted between p and q when there is exposure after p and `q.at − p.at` is more than 180 s (`book.go:17`).
- A trailing gap runs from the last point to the earlier of now and the end of `window.to`'s last session, when there is exposure after the last point. In that case `current_drawdown_twd` is null and `end_status` is `stale`.
- **Missed or scheduled.** A gap is `missed` only when it overlaps an inner poll window by more than 180 s:
  - day window: OpenAt+5m to CloseAt−5m, i.e. 08:50–13:40. Polls run 08:48–13:42.
  - night window: OpenAt+3m to CloseAt−13m, i.e. 15:03–04:47. Polls run 15:01–04:49.

  Other unobserved time goes to `scheduled_unobserved_seconds`.
- A test pins these margins inside the plan's poll windows (`portfolio_plan.go:65-78`, `:112-117`; plan yaml `:28`, `:41`), so a plan change fails the test.
- Without a calendar, every gap is missed. An untrusted tail always ends in a missed gap.
- Only missed gaps become null `gap` points. Session breaks do not break the line.

**Drawdown**
- The high-water mark is taken since the ledger start. `window_max_drawdown_*` resets it at the window start.
- `max_drawdown_status`:
  - `observed_complete` when the window has no missed gap;
  - `lower_bound` when it has one;
  - `unknown` when there are no points.
- `sampling_interval_seconds` is 60.

**Range**
- Anchored at the current cycle day.
- `all` runs from the ledger start to the tail's cycle day, capped at 3660 days (`history.go:17`).

**Downsampling: deterministic, O(n), exact source values**
1. If n ≤ M, return everything.
2. Reserve these points:
   - every missed-gap point;
   - the first and last point of each segment (segments are split only at missed gaps);
   - the overall peak, the trough, the deepest-drawdown point and that point's high-water point.
3. If the reserved points fit in M, spread ⌊(M − reserved)/5⌋ equal-count buckets over the segments in proportion to their length. Each bucket keeps its first, last, minimum, maximum and deepest-drawdown point, with duplicates removed. Nothing is averaged.
4. If reserved > M but at most 2000, return only the reserved points with `status:"budget_raised"`. `returned_points` is reported, and it is more than `max_points`.
5. If reserved > 2000, keep per trading day the first, last, minimum, maximum and deepest-drawdown point, plus a missed-gap marker. This is `method:"daily_m4"`, `status:"daily_fallback"`.

The summary is always computed at full resolution.

## 5. Cache

### 5.1 Database handles

**DSN for every dashboard handle**

`file:<abs>?mode=ro&_pragma=query_only(1)&_pragma=busy_timeout(2000)&_pragma=temp_store(2)&_pragma=cache_size(-512)`

- The DSN-pragma pattern already exists at `internal/papercontrol/repair.go:327`. `query_only` matches opsruntime (`opsruntime.go:141`).
- `temp_store` is set because the container rootfs is read-only (F2) and SQLite would otherwise write temp files.
- No code relies on `BeginTx{ReadOnly}` (F8).

**Handles**

| Database | Handle | Used for |
|---|---|---|
| Runtime | `buildDB` | cold build, revalidation, appended rows, on-demand day loads |
| Runtime | `probeDB` | the per-request probe, mutable tables, health |
| Operation log | one long-lived handle | everything; today the log is reopened on every request (`reader.go:1124`) |

- `/paper/session` keeps its two `opsruntime.OpenReadOnly` stores (`portfolio_session.go:58`, `:120`), at most one miss at a time (§5.9).
- Peak is five connections.
- Everything stays inside the existing dashboard container process. No host process is added (`2026-10-20-dashboard-freqtrade-redesign.md:49`).

### 5.2 Generation state

Each generation is immutable and published through `atomic.Pointer`. It is held by `LazyReader`, so it survives a Reader reopen.

**Runtime generation**
- File identity (an `os.FileInfo` compared with `os.SameFile`) and size; tail sequence and hash; row count; `sqlite_sequence`; `firstInvalidSeq`.
- **Hash index:** a `uint32` sequence and an 8-byte `event_hash` prefix per row, about 12 B per row, or 3.8 MB per 320k rows. Forging a row would need a full SHA-256 recompute plus a 64-bit second preimage.
- **Checkpoints:** every published tail plus every 10,000th row (sequence and full hash), with a cap of 4,096.
- **Ledger fold:** stored in columns. Equity points are an int64 ms time, an int32 equity, a uint16 day index and flags. It also holds the trips, per-day summaries and the latest state.
- **Per-day compact summaries for the history routes:**
  - the v1 `projectDay` outputs (status, net, fees, verified, partial);
  - audit trips and agent trips;
  - observation counters;
  - the strategy-identity accumulator (`history.go:1000-1004`);
  - the §3.5 flags.
  - Each day's member sequences for non-ledger rows are also stored.
- Raw non-ledger payloads only for the current and previous cycle day.
- The mutable tables (cycles, schedule_runs, releases) and the alerts, captured with this generation. They are never mixed with another generation.

**Operation-log generation**
- Identity, tail sequence and `event_id`, availability, rejected-row counts by reason, and a mode/replay mismatch count.
- **Fold by volume, not by stage name:**
  - any (day, cycle, stage) group with more than 64 rows keeps: counts by status, the first row, the latest row by (`occurred_at`, `event_sequence`), the latest failed row, the latest succeeded row, the latest started sequence and the latest terminal sequence;
  - this keeps v1's tie-break, where the later sequence wins (`internal/dashboard/execution_summary.go:53-56`).
- Some stages are never folded, because per-day projections read them row by row: the agent observation stages (`reader.go:1629-1681`) and the capture stages (`execution_summary.go:44-50`).
- If one of those stages goes over 512 rows in a day, that day reports `history.operation_log_over_budget`.
- The same volume rule applies to non-ledger runtime event types.

**On-demand day loads**
- Runtime rows are read by primary key (`event_sequence IN (…) AND event_sequence <= gen.tailSeq`), and rows after `firstInvalidSeq` are excluded.
- Each fetched row is checked three ways:
  1. its recomputed digest must equal its `event_hash`;
  2. that hash must match the index prefix for its sequence;
  3. its `previous_event_hash` must match the index entry for the previous row.
- A mismatch marks the chain untrusted from that sequence and starts revalidation immediately.
- Operation-log days are read with `mode=? AND trading_date=? AND event_sequence <= opTail`, using `idx_operation_log_day` (`operationlog.go:158`).
- The LRU is keyed by (day, generation id) and holds only closed days.

### 5.3 Probe on every request

**Runtime database**
1. Stat the file before any query. If `os.SameFile` fails, close the pool without querying, reopen and do a cold build.
2. If the file shrank, rebuild.
3. In one short transaction on `probeDB`:
   - read `PRAGMA schema_version` and check that the triggers `runtime_events_no_update` and `runtime_events_no_delete` exist (`001_initial.sql:116-126`). A change or a missing trigger sets `unverified` at once and starts revalidation;
   - read the tail with the writers' own query (`opsruntime.go:634`), the hash at the cached tail and `sqlite_sequence`;
   - read the mutable tables and the alerts.
4. Decide:
   - tail unchanged: reuse the generation;
   - hash differs or the sequence went down: rebuild, then run the divergence check (§5.5);
   - tail advanced: read `event_sequence > prev AND <= newTail` on `buildDB` and check those rows with `verifyFrom(prevSeq, prevHash, rows)`. It returns `(firstInvalidSeq, err)`. A context error means "incomplete", never "invalid".
5. Stat the file again. If the identity changed during the request, discard the result and rebuild.

**Operation-log database:** the same probe, using (sequence, `event_id`).

**When the probe or delta read fails** (busy, timeout, reopen failure):
- If the previous generation is at most 120 s old, serve it together with its own mutable snapshot, as `partial`, with the unknown field `evidence.refresh_failed` and its `evidence_tail_sequence`.
- Otherwise return 503 `dashboard_evidence_refresh_failed`.
- An operation log that fails to open is reported as unavailable and never served as fresh.

**Not covered:** replacement of the whole runtime directory. The bind mount pins the directory inode (`aiql-dashboard-paper-run:106`).

### 5.4 Cold build and warm-up

- **Start.** The build runs in the background from `LazyReader` after its first successful open. `main.go:58` already triggers that through `DataSourceAvailable`.
- **Execution.** There is no per-attempt deadline; only `Close` cancels it. It runs in chunks of 5,000 rows and keeps its progress.
- **While warming:** evidence routes return 503 `dashboard_warming`. `/api/status` answers with `cache.state:"warming"` and the progress. A request never starts a second build.
- **Streaming digest**
  - It writes the exact `canonicalJSON` bytes of the digest map straight into SHA-256, without building the map. Keys are sorted; strings are escaped as `encoding/json` does with `SetEscapeHTML(false)`, including U+2028/U+2029 and invalid UTF-8 replaced by U+FFFD.
  - It is fuzzed against the dashboard's existing `eventDigest` (`reader.go:1019-1029`), which v1 already uses on production chains. The opsruntime `eventDigest` is unexported (`opsruntime.go:729`).
- **After a reopen** (a `LazyReader` swap, `lazy_reader.go:81-87`), the kept generation is checked by (identity, tail sequence, tail hash) instead of starting cold.

### 5.5 Revalidation and integrity state

**Schedule**
- Revalidation resumes from a stored (sequence, running hash).
- Each run verifies up to 20,000 rows during sessions, or 200,000 rows during 05:00–08:45 and 13:45–15:00. Each chunk uses its own short transaction on `buildDB`.
- A run starts at most once a minute, triggered by a request using the injected clock (`reader.go:63-66`). Only one runs at a time, with a detached context.

**Checks**
- Every row is also checked against the hash index.
- A full pass ends at the cached tail, where the row count and final hash must equal the generation's.
- On a mismatch, the chain becomes `untrusted` from that sequence before the rebuild starts. `last_rebuild_reason` is recorded.

**Divergence memory**
- After any rebuild, every remembered checkpoint must still exist with the same hash.
- If one does not, every evidence route is `untrusted` from the smallest diverged sequence, with reason `observed_history_diverged`, until the process restarts.
- The operation log gets the same check, using (sequence, `event_id`).

**`integrity.chain` values**
- `verified_full`: a full pass or the cold build covers the tail.
- `verified_incremental`: appended rows were verified on top of a full pass that is less than 6 h old.
- `unverified`: no full pass in 6 h, or a tamper signal.
- `untrusted`: a break or divergence was detected.

### 5.6 Memory

- **Growth.** Retained state grows with days, not rows, except for the hash index at 12 B per row.
- **Budgets:**
  - runtime generation 40 MiB;
  - operation-log generation 8 MiB;
  - views and LRU 16 MiB;
  - `/paper/session` cache 8 entries.
- **Measurement.** Tests check live heap after GC with `runtime/metrics`. String length plus `unsafe.Sizeof` would undercount maps.
- **Over budget:** the affected routes return 503 `dashboard_capacity_exceeded`. Status still answers and reports `retained_bytes` and `retained_bytes_per_trading_day`. The next build attempt waits 10 minutes.
- **No changes in `cmd/aiql-dashboard`.**
  - There is no memory-limit call and there are no new flags. The runner passes a fixed set of environment variables (`aiql-dashboard-paper-run:97-100`), so new variables would never be set.
  - Budgets and the interval are constants in `internal/dashboard`.
- **Native memory.** Each SQLite connection has about 512 KiB of page cache outside the Go heap. The load test checks cgroup `memory.peak`.
- **Heavy routes:** at most 2 at once (history, equity and `/paper/session` misses), waiting on the request context.

### 5.7 Concurrency

- Refresh is single-flight. The slot is released only when the builder goroutine returns, never when the caller cancels.
- Published slices are capped at `s[:n:n]` or held in fixed-size chunks. The current day's aggregate is copied on write per generation.
- Shared memo work runs under a detached context with an 8 s deadline. Callers select on "done" or on their own context.
- `Reader.Close` stops revalidation. `Open` and `Close` start and stop goroutines cleanly, which the Paper CLI test relies on (§8).

### 5.8 /healthz path

- `DataSourceAvailable` uses `probeDB` with its own 2 s detached timeout and a result cached for 5 s.
- A failure caused by `ctx.Err()` never closes the Reader. The Reader is closed only after 3 consecutive real SQLite errors.
- The response shape is unchanged (`app.go:191-196`).

### 5.9 /paper/session

**Cache key**
- trading day and session;
- the runtime tail (sequence, hash) **read before** opsruntime is called, and the file identity;
- the context file's identity (SameFile, size, mtime) or the review-binding source;
- the calendar files' stat;
- the clock phase.

**Entries**
- The opsruntime evidence is cached. `paperday.ObservePortfolioSession(now, …)` is recomputed on every request (`portfolio_session.go:129`; `internal/paperday/portfolio_observation.go:55`).
- An entry expires at `evidence.ObservedAt + 50 s`. `ObservedAt` is when the query started (`internal/opsruntime/portfolio_observation.go:136`).

**Guards**
- **One call at a time.** A global semaphore of 1 wraps all opsruntime observations. A request that cannot take it within 3 s gets one of these:
  - the last evidence for its key, re-projected with the current time (paperday adds `portfolio_observation_stale` after 60 s, `:71-72`);
  - otherwise the existing `unknown(code)` observation (`portfolio_session.go:55-57`) with `observation_busy`.
- **Capacity.**
  - Before calling opsruntime, if the trusted-ledger row count from the fold is above a threshold, return `unknown("observation_capacity_exceeded")`.
  - The threshold is set by the load test so that one miss peaks at no more than 64 MiB of heap.
  - The cause is that opsruntime keeps every transition in memory (`portfolio_daily_review.go:240-275`) and re-hashes the chain twice (`portfolio_observation.go:147`, `:241`; `opsruntime.go:420-433`).
- **Integrity short-cut.** If the dashboard's own chain state shows a break at or before the tail, return `unknown("sqlite_integrity")` without calling opsruntime.
- **Caching rules.** `sqlite_integrity` and `observation_changed` results are cached for 50 s, keyed by tail. Other errors are never cached. Concurrent misses for the same key are merged.

## 6. /api/status and /api/logs

### 6.1 /api/status

This route takes no parameters. It always answers.
- `clock` depends only on the calendar files and the clock.
- When the store is closed, `runtime_db` is `"unavailable"` and the context-file and operation-log parts are still filled in.

```
clock:{current_trading_date:string|null, session:"day"|"night"|"closed"|null, calendar:"available"|"unavailable"},
identity:{
  paper_release:{release_id:string|null, source:"runtime_context", status:"bound"|"unavailable", reason:string|null,
                 release_state:string|null, release_updated_at:string|null, corroborated:bool|null},
  paper_image:{bound_digest:string|null, recorded_digest:string|null, recorded_at:string|null,
               recorded_source:"decision_worker_receipt"|"control_wake"|null}},
ledger:{status:"verified"|"untrusted"|"unverified"|"unavailable", revision:int|null, event_sequence:int|null, reason:string|null,
        cycle_trading_date:string|null, recorded_at:string|null, pending_order:bool|null, integrity_reasons:string[]},
commands:{source:"operation_log", completeness:"unknown", status:"available"|"unavailable"|"not_configured",
  items:[{stage, cycle_id, trading_date, date_basis:"cycle"|"civil",
          last_process_result:"exit_ok"|"exit_failed"|"started_without_terminal"|null,
          last_started_at, last_terminal_at, started_sequence:int|null, terminal_sequence:int|null,
          error_code:string|null, exit_code:int|null,
          last_outcome:null|"closed"|"opened"|"order_intent_authorized"|"risk_rejected"|"no_action"|"unknown"}]},
alerts:{status:"available"|"unavailable", recorded_total:int|null, resolution:"unknown",
  latest:[{alert_id, severity, code, created_at, occurred_at, release_id, schedule_id,
           delivery_status:"awaiting_authorization"|"pending"|"attempting"|"delivered"|"failed"|"unknown", delivery_at}]},
cache:{state:"warming"|"warm"|"rebuilding"|"over_budget", progress:{rows_done:int, rows_total:int}|null,
       runtime_tail_sequence:int|null, retained_bytes:int, budget_bytes:int, retained_bytes_per_trading_day:int|null,
       last_full_verify_at:string|null, verified_through_sequence:int|null,
       last_full_verify_result:"passed"|"failed"|"not_run", last_rebuild_reason:string|null},
data_sources:{runtime_db:"available"|"unavailable", operation_log:"available"|"unavailable"|"not_configured", missing_tables:string[]}
```

**Always-present unknown fields:** `status.host_state` (timers, services, recovery gate, Host Broker, CloudWatch, Live stopped: these live only on the host and are not mounted), `status.running_paper_image` and `status.dashboard_image`.

**Release**
- The context-file read moves from `portfolio_session.go:67-96` into a shared `runtime_context.go`. It keeps the Lstat check, the 128 KiB cap and the `mode=paper` check. It is cached by file stat and validated with `observedReleaseID` (`portfolio_session.go:22`).
- `release_state` comes from `releases`.
- `corroborated` is true only when all of these agree: `state=canary`, the latest trusted ledger row's `release_id` and the latest worker receipt's `release_id`.
- The current release is never derived from `state='canary'`.

**Image**
- `bound_digest` is the context's `exact_image_digest` (`portfolio_session.go:84`).
- `recorded_digest` comes from the latest worker receipt or control wake (`paper_worker.go:19-35`; `internal/opsruntime/control_wake.go:21-31`).

**Commands**
- One item per stage matching `^(paper-portfolio|paper-day)\.[a-z0-9-]+$` (`main.go:150-205`).
- The latest row is taken by (`occurred_at`, `event_sequence`).
- `started_without_terminal` is decided by sequence: the latest started sequence is greater than the latest terminal sequence.
- `last_process_result` comes from the exit code alone (`main.go:197-203`).
- **`last_outcome`** applies only to `paper-portfolio.*` items.
  - It is derived from trusted runtime rows with the item's `cycle_id` and `created_at` inside [`last_started_at`, `last_terminal_at` + 1 s]. Those rows are:
    - `paper.portfolio_risk_rejected` (`internal/opsruntime/portfolio_risk_observation.go:14`, `:77`);
    - ledger intent rows;
    - `confirmed_open` and `confirmed_close` rows.
  - When several apply, the precedence is closed > opened > order_intent_authorized > risk_rejected.
  - `no_action` requires `exit_ok`, an available operation log, and a chain verified through `last_terminal_at`. Anything else is `unknown`.
  - This matters because a Risk-rejected open still exits 0 (`portfolio_active.go:166-181`).

**Alerts**
- `payload_json` is never sent.
- `alert_id` and `code` are sent only if they match the token pattern.
- Delivery status follows `internal/alertstore/store.go:264-290`.
- Missing columns or tables become null via `pragma_table_info` and `sqlite_master`.
- Alerts are append-only (F8) and low volume, so they are read inside the probe transaction.

**Every string field** is checked against its token or regex. On failure the field is null and listed as an unknown field.

### 6.2 /api/logs

**Parameters**
- `limit`: 1–500, default 100.
- `before_sequence`: integer ≥ 1, for keyset paging.
- `trading_date`: `YYYY-MM-DD`.
- Unknown keys return 400.

**Query**
- `WHERE mode=? AND replay=0 [AND trading_date=?] [AND event_sequence<?] ORDER BY event_sequence DESC LIMIT ?`.
- At most 50k rows are scanned. When the scan stops early, the response sets `scan_truncated:true` and `data_status:"partial"`.
- Details are fetched with `CASE WHEN octet_length(details_json) <= 16384 THEN details_json END`. The bundled SQLite 3.53.3 has `octet_length`. `length()` counts characters and loads the overflow pages.
- Rows with `mode='paper' AND replay=1` are counted in a bounded `COUNT`. The count is reported as `mode_mismatch_rows` with the unknown field `logs.operation_log_mode_mismatch`; v1 flags these rows too (`reader.go:1160-1162`).

**Response**

```
source:{status:"available"|"unavailable"|"not_configured", tail_sequence:int|null}, completeness:"unknown",
rows:[{sequence, event_id, mode, trading_date, date_basis, cycle_id, component, stage, status, error_code, occurred_at, duration_ms,
       row_status:"valid"|"invalid", invalid_fields:string[], details:object|null,
       details_status:"allowlisted"|"none"|"omitted_size"|"invalid_json"|"not_object",
       details_bytes:int, details_dropped_keys:int, details_redacted:bool}],
next_before_sequence:int|null, scan_truncated:bool, mode_mismatch_rows:int|null
```

**Invalid rows**
- The SQL schema constrains only `mode`, `status` and `replay` (`operationlog.go:143-156`).
- Every other field that fails its check is nulled and listed in `invalid_fields`, and the row gets `row_status:"invalid"`. The checks are: the token pattern for cycle, component and stage (`operationlog.go:27`), the date, RFC3339, the status enum, the `error_code` token, and duration ≥ 0.

**Details allowlist**
- It is exactly the uploader's `sanitize_details` (`deploy/host/agent_paper_log_uploader.py:91-139`), minus the free-text `rationale`.
- That includes the uploader's rules:
  - `failure_stage`, `exception_type` and `provider_code` come from fixed sets;
  - `failure_kind` and `elapsed_ms` are accepted only together with a valid stage/exception pair (`:95-104`);
  - `read_attempt` is 1–2 (`:105`).
- Then:
  - keys matching `forbiddenDetailKey` (`operationlog.go:28`) are removed;
  - `[REDACTED]` values set `details_redacted`;
  - nested objects are dropped;
  - unknown keys are dropped and counted.
- New keys are deferred to Phase 2b. Each will come with the writer that emits it and a test.

**Completeness** is always `"unknown"`, because the writer drops rows when its channel is full (`operationlog.go:186-198`).

## 7. Files to add or change

**`internal/dashboard`, changed**
- `types.go`, `handler.go`, `reader.go`, `history.go`, `portfolio_projection.go`;
- `projection_cache.go`: the date rule changes, and the comment at `:3-5` is rewritten;
- `portfolio_session.go`, `lazy_reader.go`;
- `execution_summary.go`, `session.go`, `selection.go`;
- `web/*`: rebuilt, because the probe compares the served assets (`scripts/dashboard.mjs:120-122`).

**`internal/dashboard`, added**
- calendar and caching: `trading_day.go`, `evidence_cache.go`, `evidence_probe.go`, `evidence_revalidate.go`, `chain_digest.go`, `operation_cache.go`;
- ledger and portfolio: `ledger_fold.go`, `ledger_replay.go`, `round_trips.go`, `non_portfolio_sources.go`, `portfolio_positions.go`, `portfolio_equity.go`, `downsample.go`;
- status and logs: `runtime_context.go`, `status.go`, `logs.go`, `log_allowlist.go`;
- tests for each area. The load test extends the generator in `home_load_test.go` once that file lands; it does not add a second one.

**Tests changed**
- `contract_fixture_test.go`, `history_test.go`, `history_load_test.go`;
- `portfolio_projection_test.go`: fixtures without `Fill.Risk` (today they set it at `:19-21`, `:30`);
- `projection_cache_test.go`: the `{}` event without a cycle (`:57-60`) becomes `cycle_id agent-paper-20260924`, and a new case checks that an undated event raises `undated_records`.

**`frontend`**
- `contract/dashboard-read-model-v2.json` (added) and `-v1.json` (deleted);
- `contract/verify-dashboard-contract.ts`, `src/contract.ts`, `src/types.ts`;
- `src/app.tsx`: `today` comes from `/api/status` `clock.current_trading_date`, fetched at start and every 60 s. While it is unknown or fails, the app shows "交易日未確認" and loads no day data;
- `src/api.ts`: the reload on a schema mismatch;
- `preview/plugin.ts`, `preview/scenarios.ts`, `tests/dashboard.spec.ts`.

**`docs/dashboard`**
- Add `read-model-v2.md` and delete `read-model-v1.md`. The v1 file is wrong at `:13`, `:42-55` and `:77-78`.
- Update `web-v1.md` at `:63` and `:89`. That file is committed on main, so this is a normal edit.

**Not touched:** `internal/opsruntime`, `cmd/`, `deploy/`, `rules/`, `/healthz`, and the pages under `frontend/src/workspace/pages`.

**GitHub issues to open at the start of 2a**
1. A bounded-window `portfolioReviewSources`/observation in opsruntime (§5.9).
2. The 2027 TAIFEX calendar: a `rules/` file plus a Paper Release, as a precondition before 2026-12-31.
3. Showing Risk blocks in Phase 2b (safety L3).
4. New `/api/logs` detail keys in Phase 2b.

## 8. Test plan

### Go unit tests

**Replay**
- The parity test through `RecordPortfolioLedger` for every reason.
- Forged fields: realized value, pending order, `LastCountedTradingDate`, `StoppedAtByStrategy` and high-water mark on a snapshot row.
- Other failures: revision gap, invalid row, unparsable cycle, unpaired close, quantity ≠ 1 and a SnapshotID conflict.
- Fixtures without `Fill.Risk`, including a short lot.

**Trust cutoff**
- A break at sequence 1, a break between revisions, and a break after the tail with a changed `event_type`.
- A verified chain with zero ledger rows gives `unavailable`.

**Attribution**
- A night fill at 04:50 on 09-19 for cycle 2026-09-21 is dated 09-21. Friday night is dated Monday.
- A 13:43 close still pending at 15:00 and confirmed under the next cycle is attributed to the intent day and gets `late_confirmation`.
- A fill-session mismatch makes both days unknown.
- A multi-day trip produces exactly one row. A 15-day open lot appears in a `7d` window.

**Non-portfolio sources**
- A Trial day (agent events, `paper-day.session` rows, the context file) makes positions unknown and keeps the day from being idle.
- Legacy audit trips in the window give `partial` plus the excluded count.

**Performance**
- Every `day_evidence` class.
- `missing_dates` lists only unknown days; the `allDaysKnown` exclusions.
- The cascade, and the rule that `in_progress` does not start it.
- The Q1 and Q2 classes.
- 2026-12-31 15:30 (cycle day with no 2027 calendar) and 2027-01-04 (`calendar_unavailable`).

**`/pnl`**
- Golden equality with v1 on normal data.
- A missing baseline gives null. A ledger that starts on D. A stale mark gives null.

**Equity**
- Both bases and the floor; run compression across bases.
- Gaps caused by pending exposure; the trailing gap.
- The plan-pinned margins; `lower_bound`; the window drawdown.
- Downsampling of one year with 50% holding (more than 500 overnight breaks):
  - `max_points` is honoured, or `budget_raised`/`daily_fallback` is reported;
  - the extremes are kept;
  - the result is deterministic and never averaged.

**Positions**
- Every `unrealized_status` value.
- Two lots on the same contract and side are solved; a hedge gives null.
- A pending order; an untrusted ledger with `last_verified_state`.

**Status**
- A context file that is missing, oversized or not `mode=paper`; a missing `releases` table.
- `started_without_terminal` decided by sequence.
- A same-second failed-then-succeeded pair, in both orders, matches v1 `executionFailure` (golden test).
- `last_outcome:"risk_rejected"`; string validation.

**Logs**
- Parity with the uploader's `sanitize_details` cases, including the pairing rule.
- Invalid fields are nulled; the mode/replay mismatch count; the `octet_length` cap.
- Keyset paging; `scan_truncated` gives `partial`.

**Cache**
- After random appends, the incremental generation gives the same output as a cold build, on every route.
- These cases are caught:
  - a tail-hash mismatch, and a smaller file renamed over the original;
  - a dropped trigger plus an old row updated (caught both by on-demand verification and by revalidation);
  - a row inserted into a gap;
  - a `schema_version` change, which gives `unverified`;
  - divergence after a rebuild, which gives `untrusted` until restart.
- A cancelled delta read is "incomplete", not "invalid".
- The refresh-failure path; a cancelled leader never publishes; two builders can never run at once.
- Concurrent readers and an appender pass under `-race`.
- A cancelled `/healthz` request does not close the Reader.
- `EXPLAIN QUERY PLAN` never shows `USE TEMP B-TREE` on `runtime_events` or `operation_log_events`.
- An INSERT fails on every handle.

**`/paper/session`**
- A hit, and a miss on each key component; expiry from `ObservedAt`.
- The semaphore and the busy path; the capacity guard; the integrity short-cut; coalescing of concurrent misses.

**Handler:** GET only, 405, 400, and the new 503 codes.

### Paper-side check

`go test ./cmd/quant-cloud-runtime -run TestPortfolioCLI` must pass. Reasons:
- The test opens the dashboard Reader and checks `Today` and `Timeline` (`cmd/quant-cloud-runtime/portfolio_cli_lifecycle_test.go:194-222`).
- Paper Day Check does not trigger on `internal/dashboard` (`.github/workflows/paper-switch-check.yml:5-36`).
- The dashboard image build runs only `./internal/dashboard ./cmd/aiql-dashboard` (`deploy/container/Dockerfile:51`). The Runtime image build would run this test at `Dockerfile:28`, so a break would block the next Paper image.

### Load test

**Setup**
- Gated by `AIQL_DASHBOARD_LOAD`, shared with `home_load_test.go:31-49`.
- Volumes of 1, 2 and 3 years at the F1 density, including the repeated finalize rows.
- Rows written through the real `RecordPortfolioLedger` and the operation-log writer, so payload sizes are exact.
- The book is flat 50% of the time, holds one lot 40% and two lots 10%. 5% of days are idle; the data includes one Trial day and one month before the ledger.

**Run conditions**
- The compiled test binary runs inside `docker run --cpus 0.5 --memory 256m --pids-limit 64 --read-only`, with a read-only bind mount and a concurrent writer appending at production cadence.
- On arm64 if possible; otherwise arm64 is recorded as `not_observed`.

**Pass criteria (provisional)**

| Measure | Limit |
|---|---|
| Cold build | CPU-seconds per 100k rows recorded; must finish under 120 s wall at 3 years |
| p95 right after an append, in the 60 s burst of 4 requests: positions, status, logs | ≤ 300 ms |
| p95 right after an append: history `range=all`, equity | ≤ 1 s |
| One minute of new rows | ≤ 50 ms |
| One revalidation run during a session | ≤ 0.5 CPU-s |
| cgroup `memory.peak` | ≤ 200 MiB |
| Live heap after GC at 3 years | ≤ 64 MiB |
| Threads | ≤ 32 |
| `/paper/session` miss | peak heap and duration recorded; sets the §5.9 threshold |

### Contract and UI checks

- `node scripts/dashboard.mjs check`, which covers types, contract, Playwright and the Go dashboard tests (`scripts/dashboard.mjs:75-88`).
- Playwright:
  - `dashboard.spec.ts:35-48` and `csp.spec.ts` are unchanged;
  - the holding-label test at `:469` still passes;
  - new tests validate each preview route;
  - with the browser clock at 20:00 on a trading day and on a Saturday, the home page requests the date from `status.clock`, not the browser's civil date.

### Commands to run

- `go test -race ./internal/dashboard/...`
- `go test ./cmd/quant-cloud-runtime -run TestPortfolioCLI`
- `go test ./tests/repositoryhygiene/...`
- the `safety-reviewer` sub-agent before reporting completion (`workspace/decisions/2026-10-20-dashboard-freqtrade-redesign.md:63`)

## 9. Questions for the Owner

See "Owner questions" at the end.

## 10. Remaining UNKNOWNs and risks

- **Production volumes and payload sizes are UNKNOWN.** They need a read-only query: `SELECT event_type, COUNT(*), AVG(LENGTH(payload_json)), MAX(LENGTH(payload_json)) FROM runtime_events GROUP BY event_type`, and the same grouped by `stage` on the operation log. F1 is an upper bound.
- **`/paper/session` miss memory.** The perf review estimates 0.3–0.5 GB at about 280k rows; this is an estimate, not a measurement. Past the capacity threshold, the session cards read `observation_capacity_exceeded` until the opsruntime issue is fixed.
- **Cold-build time on arm64 at 0.5 CPU is UNKNOWN.** The `dashboard_warming` window grows with the number of rows.
- **Memory limit.** If the load test cannot meet `memory.peak` without a memory limit, stop and ask the Owner to widen the scope to `cmd/aiql-dashboard`.
- **2027 calendar.** From 2026-12-31 15:00 the current cycle day cannot be resolved, and from 2027-01-01 every day is `calendar_unavailable` until the calendar is released (issue).
- **Read-only WAL after the last writer closes.** Runtime writers do not set PersistWAL; only the operation log does (`operationlog.go:170-178`). Behaviour is UNKNOWN (`lazy_reader.go:21-25`, issue #102).
- **Pre-ledger days in production are UNKNOWN.** Repo decisions show Paper ran before the portfolio delivery (`workspace/decisions/2026-09-30-bounded-portfolio-paper-delivery.md:3-4`; earlier activations such as `2026-08-15-night-price-shock-experimental-paper-activation.md`), so such days are likely.
- **Trial context removal.** Whether the Trial context file is removed after a Trial is UNKNOWN. The design uses `trial_date` and `expires_at`, so a leftover expired file has no effect.
- **Late rows.** Rows written late for cycle D are attributed by cycle and revise D. This is inferred, not observed.
- **Unused reasons.** `completed_trend_reset` and roll paths have no production writer. The fold accepts the reset; rolls are not modeled.
- **Directory replacement** is not covered (§5.3).
- **T4g CPU credit mode** is UNKNOWN; the template sets none.
- **Concurrent branch.** `claude/dashboard-history-perf` may change the same files. Phase 2a must merge after it, not overwrite it.
- **Open v1 tabs** break once at release (§2.6).

## Review dispositions

### Safety

| Finding | Disposition |
|---|---|
| H1 Ledger treated as the only Paper source | Accepted. §3.5; §1.1 (status `non_portfolio_position_source`); §3.6; Q1/Q2 text. |
| H2 Chain break shown as "no ledger" or as a stale verified book | Accepted. §3.3 `untrustedFrom = min(chain, ledger)`; `last_verified_state`; `unavailable` only when the whole chain verifies; three tests. |
| H3 On-demand timelines skip verification | Accepted. §5.2: bound by tail and `firstInvalidSeq`, recomputed digest plus hash index plus previous-hash check, LRU keyed by generation. The "same transaction" idea is replaced by the tail bound and per-row verification, because perf H3 needs short transactions. The index claim is corrected (F8). |
| M1 "Verified" now means less | Accepted. Common `integrity` block; tamper checks for `schema_version` and triggers (§5.3); the integrity state changes on detection (§5.5). |
| M2 A rebuild hides a rewrite | Accepted. §5.5 divergence memory for both databases. |
| M3 The fold can flip failure and success | Accepted. §5.2 fold by (day, cycle, stage) using (`occurred_at`, seq); §6.1 decides by sequence; golden test. |
| M4 Risk refusals shown as `succeeded` | Accepted in part. Renamed to `last_process_result` and added `last_outcome` (§6.1). The scoping of `domain_evidence` is moot because scope #4 removed it. |
| M5 Stale marks and equity shown as current | Accepted. §1.1 `stale`/`last_session_mark`/`unknown`; §4 trailing gap and pending exposure; §3.7 null `today_net`. |
| M6 The fold does not fully verify transitions | Accepted. §3.2 replay through exported functions and a fast path that compares all state. The cited lines are corrected to `ledger.go:92`/`:121`. |
| M7 What a failed refresh serves is unspecified | Accepted. §5.3: the previous generation (≤ 120 s old, own mutable snapshot) as partial, otherwise 503. §5.9 reads the tail before calling opsruntime. |
| L1 `/api/logs` allowlist looser than the uploader | Accepted. §6.2 uses the exact uploader validators and pairing; §6.1 validates every status string. |
| L2 Invalid and excluded log rows | Accepted. §6.2: fields nulled, mismatch count, partial when `scan_truncated`. |
| L3 Risk-blocking states not shown | Deferred to 2b (issue). Not in the 2a field list; "flat" stays true; Risk still enforces the block (`internal/multidaypaper/book.go:261-263`). |
| L4 Two equity bases; drawdown over-labelled | Accepted. §4 floor, run compression, `observed_complete`, `sampling_interval_seconds`. |
| L5 Read-only hardening and cancellation | Accepted. §5.1 DSN with `query_only` and an INSERT test; §5.3 `verifyFrom` returns `(seq, err)`. |
| L6 Design facts that do not match the repo | Accepted. F0, F4, F8 corrected. |

### Correctness

| Finding | Disposition |
|---|---|
| H1 Downsampling drops extremes and overruns `max_points` | Accepted. §4: pinned extremes, segments split only at missed gaps, `budget_raised`/`daily_fallback`. |
| H2 "No ledger" becomes empty | Accepted. §3.3 and §3.6 give `portfolio_ledger_unavailable`. The suggestion to keep v1 audit nets in Live is moved to Q1 option B. |
| M1 Exit day comes from the confirming cycle | Accepted. §3.4 uses the intent cycle plus a fill-session cross-check, which keeps "always the cycle trading day". |
| M2 Pending order not treated as exposure | Accepted. §4. |
| M3 Unobserved tail never marked | Accepted. §4 trailing gap; an untrusted tail counts as missed. |
| M4 In-session classification noisy by schedule | Accepted. §4 inner windows pinned to the plan by a test, plus `scheduled_unobserved_seconds`. |
| M5 Fold checks weak; snapshot shortcut skips state | Accepted (same as safety M6). §3.2; tail-sum check dropped. |
| M6 Paused and pre-ledger days still turn responses partial | Accepted. §3.6 rules for `missing_dates`, partial and `allDaysKnown`. |
| M7 `closed` requires the marker | Owner Q2 (option A). |
| L1 Open lots drop out of short windows | Accepted. §3.4. |
| L2 `Fill.Risk` empty in production | Accepted. F3; §3.4; §2.5 item 6; tests. |
| L3 Floored and unfloored flat equity mixed | Accepted. §4. |
| L4 Window drawdown includes earlier losses | Accepted. `window_max_drawdown_*`. |
| L5 Single-year calendar | Accepted. §3.1 calendar set; 2027 file goes to an issue. |
| L6 Unrealized shown as known when it isn't | Accepted (same as safety M5). |
| L7 SnapshotID uniqueness assumed | Accepted. §4 dedup on the triple; conflict fails replay; `Intent.Before` dropped. |

### Perf

| Finding | Disposition |
|---|---|
| H1 `/paper/session` misses unbounded | Accepted. §5.9 semaphore, capacity guard, stale re-projection; issue opened now. |
| H2 Cold build cannot fit the 8 s leader context | Accepted. §5.4 background build, `dashboard_warming`, streaming digest. Fuzz target corrected to the dashboard's `eventDigest`; the opsruntime one is unexported (`opsruntime.go:729`). |
| H3 `/healthz` can throw the cache away | Accepted. §5.1 separate handles; §5.4 generation kept in `LazyReader`; §5.8. |
| H4 Retained state grows with rows | Accepted. §5.2 columnar, day-proportional state; §5.6 live-heap tests and trend in status. |
| M5 Load test unrealistic | Accepted. §8 cgroup, read-only mount, live writer, measured after appends, 1–3 years. arm64 is `not_observed` if unavailable. |
| M6 SQLite cannot spill sorts; wrong index claim | Accepted. `temp_store(2)`, `EXPLAIN` test, F8. |
| M7 Revalidation cost unbounded | Accepted. §5.5 cursor and chunks. |
| M8 Concurrency races | Accepted. §5.7. |
| M9 Replaced file read before the identity check | Accepted. §5.3 steps 1 and 5. |
| M10 On-demand loads not tied to the snapshot | Accepted (same as safety H3). |
| M11 Session-cache freshness and negative results | Accepted. §5.9. |
| M12 Folding keyed on two stage names | Accepted. §5.2 fold by volume. |
| L13 `length()` reads the whole value | Accepted. `octet_length`. |
| L14 Non-heap memory not budgeted | Accepted. `cache_size(-512)` and `memory.peak`. |
| L15 Directory replacement invisible | Accepted. Documented as not covered (§5.3, §10). |

### Scope

| Finding | Disposition |
|---|---|
| 1 `/pnl` today net changes meaning | Accepted. §3.7 keeps v1; only the baseline changes. |
| 2 Frontend never sends an empty date | Accepted. `app.tsx` uses `status.clock`; Playwright 20:00 and Saturday tests. |
| 3 Write set leaves `internal/dashboard` | Accepted. No `cmd/` changes; conditional scope question only if the load test fails (§10). |
| 4 `/api/status` too large | Accepted in part. Cut `host`, `dashboard_image`, `domain_evidence`, `identity.context`/`program` and the running digest. Kept `clock` (needed for scope #2) and the cache diagnostics (needed for perf H2/H4 and safety M1). |
| 5 Allowlist looser and larger than claimed; extra filters | Accepted. §6.2 exact uploader rules; `status`/`component` filters cut. |
| 6 `HistoricalDayResponse` called unchanged | Accepted. §2.2 and §2.3. |
| 7 `projection_cache_test.go` will fail | Accepted. §7. |
| 8 A Paper test depends on the package | Accepted. §8. Correction: the Runtime image build runs it (`Dockerfile:28`), so a break would block the next Paper image. |
| 9 Calendar runs out in 2026 | Accepted. Issue, release precondition and tests. |
| 10 Fold re-implements opsruntime rules | Accepted. §3.2 replay plus parity test. |
| 11 Price field names inconsistent | Accepted. `*_price_twd` plus `price_unit`. |
| 12 Two status fields; untyped status values | Accepted. Mapping table and `APIDataStatus`. |
| 13 Unrequested extras | Accepted. Cut. |
| 14 Working-tree description out of date | Accepted. F0/F4; base is main after #112; concurrent-branch note. |
| 15 Schema bump breaks open tabs | Accepted in part. Release note; the reload only helps future bumps (§2.6). |
| 16 Preview scenarios miss new fields | Accepted. §2.4. |
| 17 Strict fixture test trips on `omitempty` | Accepted. §2.4 tag-aware comparison; fixture holds each such field. |

## Owner questions

Ask one at a time.

**Q1. How should days without the 200k model ledger be counted? These are Paper days before the ledger started, and every Live day.**

- **Why it matters.** The model account starts at ledger revision 1. Earlier Paper results (`tmf.audit`, agent sessions) and Live have no model account. The repo suggests pre-ledger Paper days exist (§10). Live is off.
- **Option A (recommended).**
  - Paper pre-ledger days are `pre_ledger`: empty, outside performance and equity, and they do not start the cascade.
  - If old trades fall inside the chosen range, they are still listed under Trades and Strategies, and Performance is marked `partial` with how many trades were excluded.
  - Live performance shows `unavailable`.
  - The `range=all` curve keeps its values.
- **Option B.**
  - Pre-ledger and Live days use the v1 rules based on old audit trades, and the cumulative curve continues across both eras.
  - Old and new strategy eras are mixed in one number, and a second set of day rules must be maintained.
- **Option C.** Treat them as unknown. Every range that includes them is partial from its first day, and the home page's cumulative P&L shows "—" permanently.

**Q2. How should a trading day without the end-of-day marker be counted?**

- **Why it matters.** The marker (`completed_trading_date`) is written after the day session closes. It is missing when Paper was paused that day, or when every finalize attempt between 13:45 and 14:59 failed. Realized P&L changes only through confirmed closes (`ledger.go:150`). A close on day D needs an intent row with cycle D, because the intent is written before any order (`portfolio_caller.go:126-160`).
- **Option A (recommended).** Count such a day as known when all of the following hold:
  - the trusted ledger shows no day-lane lot and no pending order at the end of D's last trusted row (or at the last row before D if D has none);
  - a trusted row with a later cycle exists;
  - D's finalize deadline (13:45 + 75 min) has passed;
  - D has no other-program trading evidence.

  A day with no rows becomes `idle_flat` (net 0). A day with rows becomes `proven_without_marker` (net = its trips).
- **Option B.** Count only paused days with no rows. A day with rows but no marker stays unknown. This was the original Q2 option A.
- **Option C.** Count only marker days. Every planned pause, and every day on which finalize failed, nulls the cumulative values for all later days in any range that includes it.