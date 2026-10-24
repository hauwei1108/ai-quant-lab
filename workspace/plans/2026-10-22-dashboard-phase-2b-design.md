# Phase 2b design: FreqUI widgets on contract v2, issue #128 and issue #119

This design covers the approved Phase 2b items, the five follow-ups in GitHub issue #128 and the seven unused routes in issue #119. It also deletes `/history/operations`, whose last caller goes away when the Logs page moves to `/api/logs` (CLAUDE.md 取代即刪除, §5.4).

No new Owner question is needed. Section 8.5 lists the choices taken here that the Owner can still change.

Paths are relative to `/home/user/ai-quant-lab/`. Nothing was edited and nothing was run against AWS. The base is branch `claude/clever-tesla-hy3ns5` = origin/main `d6632f4a`.

The Owner has taken the service down for now ("是我將服務撤掉"). Production `data_source=unavailable` is therefore expected, and this is code work only: no Dashboard release (§8.3).

This is the revised design. Each review finding is verified against the code and given a disposition in §9. Body text tags a change with the finding that caused it: `FC-` is the fail-closed lens, `CT-` code-truth, `UX-` frequi-ux and `ST-` scope-tests.

## 0. Facts from the code that shape this design

**F1. Production is not observable.**
- Paper is stopped. Every data route except `/api/status` returns 503 `{"error":"dashboard_unavailable"}` (`internal/dashboard/lazy_reader.go:57-91`).
- `/api/status` answers in a degraded shape: `data_sources.runtime_db="unavailable"`, `ledger.status="unavailable"` and alerts `unavailable` (`lazy_reader.go:254-275`).
- Only the fixture and the Go tests can show these widgets working. Production rendering stays `not_observed` (§8.2).

**F2. The frontend reads only part of v2.**
- `loadPortfolioPositions`, `loadPortfolioEquity` and `loadLogs` exist, but no page calls them (`frontend/src/api.ts:195-210`).
- `/api/status` is read every minute only for the clock. The whole `StatusResponse` is held as `AsyncState<unknown>` inside `useTradingClock` (which already records `fetchedAt`), and nothing passes it on (`frontend/src/app.tsx:21-43`).
- Every page gates its whole grid on one primary read (`performance-page.tsx:51`, `trades-page.tsx:47`, `strategies-page.tsx:47`, `logs-page.tsx:62`). `PageFrame` takes exactly one `state` (`workspace/page-primitives.tsx:82-110`).
- Signatures today:
  - `loadTrades(range, from?, to?, strategyID?, signal?)` (`api.ts:141-157`). Its callers pass `signal` fifth (`use-dashboard-data.ts:92,104`).
  - `loadLogs(limit, beforeSequence?, signal?)` (`api.ts:207-210`). It has no caller.

**F3. Units.**
- Every `*_price_twd` on lots and trades is in index points (`price_unit:"index_points"`). TMF is 10 TWD per point.
- `*_pct` values on equity are already percent: 0.399 means 0.399%.
- `formatPercent` multiplies by 100 (`frontend/src/format.ts:274-277`). That is right for `win_rate` (a fraction) and wrong for `*_pct`.

**F4. Day classes and the cascade.**
- `day_evidence` is one of `closed | idle_flat | proven_without_marker | in_progress | unknown | pre_ledger | future` (`internal/dashboard/performance_days.go:27-36`).
- A known day after the first unknown day keeps its own net, but its `data_status` is `partial` (`pointDataStatus`, `performance_days.go:163-184`). This is the Owner rule "條件不成立時仍是 UNKNOWN，績效從那天起標「部分」" (`workspace/decisions/2026-10-20-dashboard-performance-day-rules.md` item 2).
- A pre-ledger day with evidence has `data_status:"unavailable"`.
- Aggregation keys on `day_evidence` for the kind of a day. The cascade is kept as its own flag (§3.2).
- `recordedDays` keeps every day except `data_status==="empty"` and `future` (`frontend/src/charts/options/pnl-trend.ts:11-13`).
- Owner decision item 1: "舊交易仍列在「交易紀錄」與「策略」".

**F5. `/history/trades` does not apply the Owner day rules.**
- It mixes `portfolio_ledger`, `runtime_evidence` (legacy) and `observation` rows, open lots, and closed Portfolio trips whose exit day is unknown.
- `limit` is 1–500 (`handler.go:292-315`). `loadTrades` always sends `limit=100`.
- `total_records` is the filtered count.
- The server's `metrics` cover only trades exiting on known days up to `known_through_trading_date` (`history.go:147-164`).

**F6. `/history/strategies` mixes sources and bases.**
- It counts every source.
- `trend[]` and `max_realized_drawdown_twd` are gross, while `win_rate` and `profit_factor` are net (`internal/dashboard/history.go:332-454`).
- Changing those meanings in Go would be an incompatible contract change (§5.1).

**F7. There is no Portfolio price series.**
- `session.price_series` and `session.orders` come only from legacy `AgentExecutor` stages (`internal/dashboard/session.go:52-176`). Per-lot marks are not persisted (`docs/dashboard/read-model-v2.md:244-246`).
- On every Portfolio day (every production day since 2026-09-23), `SessionPriceChart` renders only "沒有持倉期間的價格紀錄" (`frontend/src/charts/session-price-chart.tsx:59`).
- The day's Portfolio trade rows do carry three prices and two times:
  - entry, exit and stop prices;
  - `exit_at`, the fill time;
  - `entry_recorded_at`, the open confirmation time (not a fill time).
- Owner decision `2026-10-20-dashboard-frequi-layout.md` item 3: "只用現有的 60 秒價格線；空手日不畫假線".

**F8. `/paper/session` outcome is never informative from the Dashboard.** The route passes `host=nil` (`internal/dashboard/portfolio_session.go:71`), so `outcome` is `unknown` or `failed`. Only its `evidence.*` facts are usable.

**F9. ECharts.**
- Registered today: bar, line, scatter, grid, tooltip (with axisPointer), plain legend, inside and slider dataZoom, markArea (`frontend/src/charts/echarts.ts:23-34`). `LabelLayout` (needed for `labelLayout.hideOverlap`) is not registered.
- The artifact check requires the bundle's feature list to equal `registeredEcharts` (`frontend/scripts/verify-dashboard-artifact.mjs:64-75`).
- The budget is 1,100,000 B (`:9`). `dashboard.js` is 896,690 B now.
- Tooltips must be `richText`, because the CSP has `style-src 'self'` with no `'unsafe-inline'`.
- **A markArea covers whole category bands only on a bar series.** `MarkAreaView.js:139-165` uses `seriesModel.getMarkerPosition(…, startingAtTick)` when the series has one. Only `chart/bar/BaseBarSeries.js:60-90` defines it. On a scatter series both corners land on the category centre, so the area has zero width.

**F10. Layout constraints.**
- `span` is ignored inside `.page-column`. The performance page is two `page-column` stacks (`styles.css:173`, `performance-page.tsx:53-58`). Its summary is `h-6` today.
- `.page-column > .panel.panel-stretch` (`contain: size; flex: 1 1 auto; min-height: 300px`) applies only at ≥980 px (`styles.css:463`).
- The `display: contents` and per-`data-section` `order` rules apply only under 640 px (`styles.css:556-564`). At 640–979 px every chart sits under the tables.
- Fill pages assume exactly two grid rows (`styles.css:473`).
- The home right column order and heights are pinned (`frontend/tests/home.spec.ts:41,58`).
- `.pill-part` is `flex: none`, and only `.pill-label` shrinks (`styles.css:128-130`).
- Settings is not refreshable (`shell.tsx:81-82`). Its pill reads 本頁不讀取資料 (`page-primitives.tsx:64`).

**F11. Contract verification.**
- The frontend `required()` fails on a missing key and ignores extra keys (`frontend/src/contract.ts:56-59`).
- `TestDashboardReadModelContractFixture` decodes with `DisallowUnknownFields` and requires equal key sets at every level of `frontend/contract/dashboard-read-model-v2.json` (`internal/dashboard/contract_fixture_test.go:41-264`).
- The page reloads once only on a `schema_version` mismatch (`api.ts:92-102`).
- The web assets are embedded in the Go image. A fresh page load therefore never meets a different server build. A tab left open across a release or a rollback can (§5.1).

**F12. Issue #128, confirmed against the code.**
1. **Wrong reason or time in UNKNOWN text.**
   - `withPortfolioMark` keeps no reason (`reader.go:853-861`).
   - `portfolioPosition` falls back to the ledger row time for `as_of` (`portfolio_projection.go:431-436`).
   - `unrealizedFact` always says 「帳戶 Snapshot HH:MM 已過期」 (`frontend/src/workspace/pages/trade-detail.tsx:116-122`).
   - `fold.markSnapshot()` returns nil when the latest snapshot predates the last book change (`ledger_fold.go:155-161`).
2. **No freshness check for non-Portfolio positions.**
   - Non-Portfolio candidates get no freshness check (`reader.go:796-810`, `:2204-2239`).
   - The Owner-launched Qualified Trial path (`internal/papercontrol/trial_lifecycle.go:93`) still writes such rows, so the path is reachable.
   - Such a candidate also carries `current_price_twd` from the same observation (`reader.go:2229`), which drives `distance_to_stop_points` (`session.go:36-37`).
3. **Random `event_id` rejected.** `event_id` goes through `logIdentifier` (`internal/dashboard/logs.go:201`). Its 12-digit guard (`log_allowlist.go:32`, `:178-182`) rejects about 3% of random 32-hex ids.
4. **A future snapshot counts as current.**
   - When `lastAt` is after now, `end.Sub(lastAt)` is negative, so the route reports `end_status=current` (`portfolio_equity.go:489-531`).
   - `change_twd` and `return_pct` are taken from that same last point (`:495-499`).
5. **Test-writer race.** The failing call at `history_equivalence_test.go:795` is `appendOperationEvents`. That helper (`history_test.go:300-311`) uses `operationlog.OpenSQLite`, which runs `journal_mode = WAL` before `busy_timeout = 1000` (`internal/operationlog/operationlog.go:140-142`).

**F13. Issue #119.**
- Nothing in `frontend/src`, `frontend/preview`, `frontend/tests`, the probe (`scripts/dashboard.mjs:139`), `deploy/` or `tests/` calls the seven routes.
- `/history/day` composes its views itself (`composeDailyViews`, `history.go:635-664`).
- The only non-dashboard caller is `cmd/quant-cloud-runtime/portfolio_cli_lifecycle_test.go:196-222` (`r.Today`, `r.Timeline`).
- The daily routes and the `/history/day` sub-objects differ only in `system_status`: `/history/day` takes `operation_log_mode_mismatch` from the whole Operation Log history.
- Two pieces become dead with the routes:
  - `dashboardData.calendarUnavailable` is set only by `loadDay` (`reader.go:463`) and read only at `:688`.
  - `dailySource.detail` (`evidence_ondemand.go:296-319`) is reached only through `loadDay(detailed)` for `/timeline` (`reader.go:454`). `/history/day` uses the historical source.
- `var _ Query = (*Reader)(nil)` sits at `reader_test.go:803`.
- `.claude/worktrees/*` are other agents' checkouts. Every grep or replace must exclude them.

**F14. Preview gaps.**
- No scenario has an `unknown` or `pre_ledger` performance day.
- `/api/status` has no commands and no alerts.
- Equity has no gaps, no stale end and no snapshots.
- Positions never has a pending order.
- `previewPositions` fabricates a realized 0 (`frontend/preview/portfolio.ts:34`, `?? 0`).
- `previewPositions` builds `verified_equity_twd` from gross realized, while `previewEquity` uses cumulative net (`portfolio.ts:41` against `:54`).
- The server's `account.realized_pnl_twd` is the trusted ledger's lifetime net realized (`portfolio_positions.go:134`, `multidaypaper/ledger.go:150`), never null on a trusted ledger.
- Typed `PositionView` literals: `preview/history.ts:254-260`, `preview/world.ts:381`, `preview/scenarios.ts:94,139-141`.

**F15. Status commands.**
- `/api/status` returns one item per stage (`status.go:445-462`).
- `last_terminal_at` is the latest terminal row of any run of that stage.
- `last_process_result` is `started_without_terminal` whenever the latest start is after the latest terminal (`status.go:478-493`, `status_facts.go:153-163`). That includes a run still in progress, whose `last_terminal_at` is the previous run's end.
- Paper Portfolio stages seen in the code: `open`, `open-daily`, `poll-risk`, `tick`, `close`, `close-day`, `close-session`, `close-all`, `finalize`, `reconcile`, `recover`, `night-session-evidence`.

**F16. The lazy status fallback can serve cached commands.** When the store cannot be opened, `LazyReader.Status` still serves the Operation Log generation the cache holds. It reports `operation_log:"available"` and real command items with `runtime_db:"unavailable"` (`lazy_reader.go:262-271`).

**F17. `/history/operations` loses its only caller.**
- Its only frontend reader is `loadOperations` → `useLogsData` → `logs-page.tsx:32` (`api.ts:171-184`, `use-dashboard-data.ts:117-118`).
- The home timeline reads `/history/day` (`home-overview.tsx:164`).
- After the Logs page moves to `/api/logs`, it is a route the frontend never calls.

**F18. Equity semantics.**
- `max_drawdown_twd` is the deepest drawdown among the window's points, measured against a high water seeded from the points before the window (`portfolio_equity.go:150-157`, `:409-471`). It is not the deepest drawdown since the ledger start.
- `end_status:"current"` is relative to the window end (`window.lastClose`, or now when earlier; `:476-479`). A past custom window that ends flat therefore reports `current` with a `current_drawdown_twd`.
- The unavailable causes are `equity.mode_has_no_portfolio_ledger`, `equity.portfolio_ledger_unavailable`, `equity.equity_capacity_exceeded` and `equity.equity_value_out_of_range` (`equity_series.go:65-66`, `portfolio_equity.go:120-136`). An untrusted ledger without points gives `data_status:"unknown"` with `portfolio.ledger_integrity`.

**F19. Positions `unknown` with no lots.**
- Two cases give `status:"unknown"` with `positions: []`:
  - a pending Open on a flat book;
  - other-program activity on a flat ledger.
- In the second case `account.unrealized_status` is `zero_flat` and `unrealized_pnl_twd` is 0 (`portfolio_positions.go:132-170`).

**F20. A position's `source` does not tell Portfolio from non-Portfolio.** Both are `runtime_evidence` (`reader.go:2239`, `portfolio_projection.go:433`). The only way to word an observation time correctly is a new field (§5.2.1).

## 1. Goal and observable completion conditions

**Goal:** every Phase 2b widget in the approved plan (`/root/.claude/plans/jolly-launching-prism.md`, Phase 2b) reads the v2 endpoints and shows evidence or an explicit UNKNOWN/"—".
- Issue #128 items 1–5 are fixed.
- Issue #119's routes and the replaced `/history/operations` are deleted.
- Everything stays inside `internal/dashboard`, `cmd/aiql-dashboard`, `frontend/`, the listed tests and docs.

Completion is judged only against these conditions:

- **C1 Placeholders and orphans.** Both greps return nothing:
  - `grep -rn "Phase 2b" frontend/src frontend/tests`
  - `grep -rnE "PhasePanel|phase-note|phase-panel|button-group-current|settings-version|settings-panel" frontend/src` [ST-F11]
- **C2 Performance page.** It shows all of the following:
  - **Bars.** Day/week/month P&L bars from `/history/performance`, with the toggle also switching the period table. A bucket holding an `unknown` day has no bar and a grey band that spans its whole category (a rendered-width test).
  - **Partial buckets.** These are hatched and labelled 部分 in the tooltip and table: buckets with today's in-progress day, pre-ledger days, days after the first unknown day, or a window edge.
  - **Cumulative.** The cumulative step line, unchanged.
  - **Equity.** The 200k model equity line with a drawdown area from `/api/portfolio/equity`, broken at `gap` points.
  - **Trade charts.** A P&L histogram (unique bin labels) and a trade scatter of the counted trades (§3.3), with the excluded counts shown.
  - **Facts.**
    - Model return, the window's maximum drawdown and the current drawdown.
    - Current drawdown is "—" unless `summary.end_status==="current"` and the window ends on the current cycle day. A past window shows 期末回撤.
    - 區間模型報酬 is "—" when the end snapshot is after now.
- **C3 Home/day page.**
  - Today's "目前部位" panel lists lots from `/api/portfolio/positions` (Paper mode). Every `status` other than `flat`/`holding` leads with **部位 UNKNOWN**, never 0 or flat. An empty list under `unknown` is never an empty table.
  - A Portfolio day without `price_series` draws the recorded entry, exit and stop levels (`data-chart="trade-levels"`). It draws no price line and no entry-price line.
  - The 一般 tab shows Runtime facts from `/api/status`.
- **C4 Shell and Settings.**
  - The pill and the menu show the Runtime command in a fixed short form. Today's failed `paper-portfolio.*` command wins over a later success. A start without an end is shown with its start time.
  - Settings shows the Paper Release, the image digests, one UNKNOWN line for host, running image and Dashboard image, the command and alert lists, and the status read time. Its ↻ re-reads `/api/status` only.
  - No "UI —" remains.
- **C5 Strategies.**
  - Per-strategy Paper performance is computed only from counted trades (§3.3, the known prefix).
  - Over strategies, the sum of net equals `metrics.net_realized_pnl_twd`, and the sum of trades equals `metrics.verified_trades`. This is tested on a Go-produced fixture and on the preview worlds [ST-F6].
  - Old and other-program records are shown as a separate count [ST-F7].
- **C6 Logs.**
  - The page reads `/api/logs` only and pages with `before_sequence`.
  - It filters by `trading_date`, also preset from `#/logs/D`.
  - It shows invalid rows, details status, `scan_truncated` and `mode_mismatch_rows`.
- **C7 Issue #128.**
  - **Item 1.**
    - `PositionView.mark_reason`, `mark_captured_at` and `mark_basis` exist, and so does `account.unrealized_reason`.
    - A flat position has `mark_captured_at:null`.
    - Tests cover a pending order, a future snapshot and no snapshot after the last book change.
  - **Item 2.**
    - Non-Portfolio candidates are checked for freshness, and their stale mark price is withheld.
    - The day's P&L says why its net is unknown (test).
  - **Item 3.** A 32-hex `event_id` containing 12 digits is valid (test).
  - **Item 4.** A future end snapshot gives `end_status:"unknown"`, with `current_drawdown_twd`, `change_twd` and `return_pct` all null (test).
  - **Item 5.**
    - The Operation Log test writer sets a busy timeout before its first statement.
    - A deterministic contention test passes.
    - `go test -race -run TestCacheConcurrentReadersAndAppender -count=8 ./internal/dashboard` passes.
- **C8 Issue #119 and `/history/operations`.**
  - GET `/today`, `/position`, `/trades`, `/pnl`, `/timeline`, `/system-status`, `/history/bounds` and `/history/operations` return 404 `not_found` through `Handler` and through `/api/` in `NewApp` (test).
  - The exact-pattern grep in §5.3 returns only the literal paths inside `TestRemovedRoutesAreNotFound` [CT-F5, ST-F2].
- **C9 Invariants.**
  - GET-only.
  - CSP unchanged: `frontend/contract/content-security-policy.txt` and the Go equality test both pass.
  - "PAPER · SIMULATION" stays visible.
  - No control buttons.
  - Taiwan colours with signs.
  - `schema_version` stays 2 (§5.1).
- **C10 Checks green.**
  - `node scripts/dashboard.mjs check`
  - `go test ./internal/dashboard/... ./cmd/aiql-dashboard/...`
  - `go test ./cmd/quant-cloud-runtime/...` and `go vet ./cmd/quant-cloud-runtime`
  - `go test ./tests/repositoryhygiene/...`
  - `python -B -m unittest discover -s tests/harness`

## 2. Pages and widgets

### 2.0 Shared rules

**Grid.**
- **Widths.**
  - **≥980 px:** 12 columns.
  - **640–979 px:** 6 columns. Span-4/6/8/9 take the full row and span-3 stays half.
  - **Under 640 px:** one column. Every `h-*` becomes `auto` and a chart is 280 px (`echart-lg` 360 px).
- No drag or resize.
- All new panels are `Panel` children. A chart panel is `flush`, so `.panel-column > .echart` fills it.

**Words** [UX-R12]. Every new string uses one term per concept:
- 帳戶快照 (never "Snapshot");
- 模型帳本 (Portfolio only inside an ⓘ);
- 持倉類型 with 日內 / 跨日 (the existing 跨日 wording, `format.ts:89`);
- 停損（點） and 進場（點） for prices in index points.

The source label of `portfolio_ledger` (`format.ts:130`) becomes 模型帳本.

**Colours and signs.**
- Profit uses `--pnl-up` (red) and loss `--pnl-down` (green). Zero and unknown are muted (`pnlColor`, `palette.ts:93-96`; `pnlClass`, `format.ts:339-342`).
- Every money or point value is shown with `formatMoney` / `formatSignedNumber` and carries its sign. Tooltips are plain text, so the sign is the only cue there.
- Drawdown is a magnitude labelled 回撤, shown unsigned in neutral text (as `最大已實現回撤` is today). On charts it is plotted below zero in `--pnl-down`.
- Trade direction never uses a P&L colour or a ▲▼ glyph:
  - ▲▼ already mean profit/loss on `PnlTag` (`styles.css:209-214`).
  - Direction uses shape (§4) or `--fill-long` / `--fill-short`.

**UNKNOWN, "—" and gaps.**
- A null value is "—" in text. A value that evidence withholds (the server named a reason) is "UNKNOWN" plus the reason line.
- A null chart value is a break (`connectNulls:false`).
- A whole bucket or panel with nothing reliable gets one of two treatments, never a canvas with fake data:
  - a grey band attached to a bar series (F9) and its status in the tooltip and table;
  - `p.chart-empty` with one reason line and no canvas.
- 0 appears only when the server sent 0: `idle_flat` net, `zero_flat` unrealized, or a bin count among the counted trades (§3.4).

**ⓘ.**
- Each panel keeps one plain line of conclusion and its evidence line.
- Longer explanations go into the Panel `info` text (the ⓘ in the title bar) or into `InfoTip` (decision `workspace/decisions/2026-10-20-dashboard-frequi-layout.md` item 2).
- The texts are given per widget below. Wording may be tightened, but the intent may not change.
- A caveat is stated once per page, not repeated per row [UX-R21].

**Data loading.**
- A page keeps one required read that gates its grid.
- Every additional read is folded into the page loader with `Promise.allSettled` and degrades to `null`.
- A null read renders a one-line failure in its own panel: "<X> 讀取失敗：<what> 未知，不是 0／不是沒有". Pages never call `ErrorBlock` with its default page-reload for a secondary read.
- When a page's required read fails and `useRuntimeStatus()` holds `data_sources.runtime_db==="unavailable"`, the error adds 無法讀取 Runtime 資料庫；這不代表 Paper 已停止或仍在執行 [UX-R17].
- All reads stay on the 60 s tick and ↻.

**Runtime status store (new `frontend/src/workspace/runtime-status.ts`).**
- `useTradingClock` (`app.tsx:28-43`) types its read as `AsyncState<StatusResponse>` and calls `publishRuntimeStatus(state)` after every settle.
- Consumers call `useRuntimeStatus()`, a `useSyncExternalStore` module store (the same pattern as `page-status.ts`). Nothing reads `/api/status` a second time.

```ts
export function publishRuntimeStatus(state: AsyncState<StatusResponse>): void;
export function useRuntimeStatus(): AsyncState<StatusResponse>;
export type CommandWord = "完成" | "失敗" | "已開始" | "未見結束" | "結果未知";
export interface CommandPick {
  item: StatusCommand;
  word: CommandWord;
  at: string | null;            // the time the word refers to
  basis: "failed_today" | "unfinished" | "newest";
}
/** §2.0 rules; null when there is no paper-portfolio.* item. now is ms since epoch. */
export function pickRuntimeCommand(status: StatusResponse, now: number): CommandPick | null;
export interface RuntimeSummary {
  short: string;      // pill: "Runtime 12:35 完成" / "Runtime 10/17 完成"
  line: string;       // menu and 一般: "最近指令 盤中風控輪詢 完成 · 12:35"
  detail: string;     // InfoTip: completeness, cache and host caveats
  hostUnknown: boolean;
  cacheOnly: boolean; // data_sources.runtime_db === "unavailable"
}
export function runtimeSummary(state: AsyncState<StatusResponse>, now: number): RuntimeSummary;
```

The pick works on `paper-portfolio.*` items [FC-F1, UX-R1, UX-R2]:
- `activityAt(item)` is the later of `last_started_at` and `last_terminal_at`.
- *Today* means items whose `trading_date === status.clock.current_trading_date`. It is empty when the clock date is null.

The rules apply in order:
1. A today item with `last_process_result === "exit_failed"` wins. With several, the newest `last_terminal_at` wins. The word is 失敗, `at` is `last_terminal_at` and the basis is `failed_today`.
2. Else a today item that is `started_without_terminal` with `now − last_started_at > 10 min` wins, the latest start first. The word is 未見結束, and `at` is `last_started_at`.
3. Else the newest item by `activityAt`, from today's items when there are any, otherwise from all items. The word depends on its result:
   - `started_without_terminal` → 已開始 within 10 min of `last_started_at`, 未見結束 after it, with `at = last_started_at`. The previous run's end time is never printed next to a new start.
   - `exit_ok` → 完成, with `at = last_terminal_at`.
   - null → 結果未知, with `at = activityAt`.

The 10-minute bound is a display bound, not evidence of health. 已開始 claims only that a start was recorded.

`runtimeSummary` applies its own rules in order:
1. Loading with no data yet → `short` is "Runtime 讀取中".
2. The read failed → `short` is "Runtime —", and `line` is 伺服器狀態讀取失敗.
3. `commands.status === "not_configured"` → "Runtime 未設定指令紀錄". `"unavailable"` → "Runtime 指令紀錄無法讀取".
4. No pick → "Runtime 尚無指令紀錄".
5. Otherwise:
   - `short = "Runtime " + (at is on today's civil date ? HH:MM : MM/DD) + " " + word`. This fixed short form [UX-R3] holds no stage name and no year.
   - `line = "最近指令 " + stageLabel(stage) + " " + word + " · " + formatEventTime(at)`. For `failed_today` the line starts with "今日" instead of "最近指令".
   - The runtime part has **no status light**. It never claims "online".

`detail` always includes 指令紀錄可能不完整（寫入端佇列滿時會丟棄）. It adds a sentence per condition:
- `hostUnknown`: Dashboard 無法探測主機，主機是否在線 UNKNOWN.
- `cacheOnly` [FC-F17]: Runtime 資料庫無法讀取，指令紀錄來自快取，可能不是最新. The same sentence is appended to `line`.
- The word is 已開始: 已開始不代表正在正常執行.

**New formatters (`frontend/src/format.ts`).**
- `formatPercentValue(value, signed = false)`: the value is already a percent, so it is not multiplied.
- `formatDigest(value)`: `sha256:` plus the first 12 hex characters plus "…", or "—".
- `formatDuration(ms)`: "850 毫秒" / "1.2 秒" / "—".
- `stageLabel(stage)` [UX-R13] uses these proposed labels:
  - `paper-portfolio.open` 開倉流程, `open-daily` 日內開倉流程;
  - `poll-risk` 盤中風控輪詢, `tick` 盤中輪詢;
  - `close` 平倉, `close-day` 日盤收盤平倉, `close-session` 時段收盤處理, `close-all` 全部平倉;
  - `finalize` 收盤結算, `reconcile` 對帳, `recover` 復原;
  - `night-session-evidence` 夜盤證據.

  Each label is checked against the command's definition in `cmd/quant-cloud-runtime` before it is committed. An unlabelled stage renders `CodeLabel(stage)`. Raw stage codes appear only in the Settings command table and on the Logs page.
- `laneLabel(lane)`: `day` 日內, `multi_day` 跨日.
- `dayEvidenceLabel(point, firstUnknown)` [UX-R7]:
  - `closed` 已結算, `idle_flat` 帳本證明空手, `proven_without_marker` 無標記已證明;
  - `in_progress` 進行中, `unknown` 未知（{reason label}）, `pre_ledger` 帳本前;
  - a known day after `firstUnknown` gets the short suffix 「（部分）」, so the narrow 期間明細 and 交易日 cells keep one line (dates do not wrap); `dayEvidenceNote` gives the reason, 第一個未知日（{date}）之後：只有當日淨損益，不計入累計, as the badge's and the flag's tooltip.

**New `frontend/src/mark-reason.ts`** [FC-F9].

```ts
export type MarkReason = "pending_order" | "no_snapshot" | "snapshot_after_now" | "snapshot_stale" | "session_close_not_covered" | "calendar_unavailable";
export type MarkBasis = "account_snapshot" | "observation";
export function markReasonText(reason: MarkReason | null, capturedAt: string | null, basis: MarkBasis | null): string | null;
export function markTimeNote(capturedAt: string | null, basis: MarkBasis | null): string | null; // "帳戶快照 12:35" / "觀測 12:35"
```

`w` is 帳戶快照 for `account_snapshot`, 觀測 for `observation`, and 紀錄 for null. `t = formatTime(capturedAt)`, or 時間未知 when null.

| Reason | Text |
|---|---|
| `pending_order` | 有未完成委託，部位可能正在變動 (no time) |
| `no_snapshot` | `account_snapshot`/null: 部位變動後尚無帳戶快照; `observation`: 沒有可用的部位觀測時間 (never prints `as_of`) |
| `snapshot_after_now` | {w} {t} 晚於目前時間，不能當成目前損益 |
| `snapshot_stale` | {w} {t} 已過期，不是目前損益 |
| `session_close_not_covered` | {w} {t} 未涵蓋該時段收盤 |
| `calendar_unavailable` | 交易日曆無法判斷時段 |

### 2.1 Performance (`#/performance`, FreqUI's Dashboard): `frontend/src/workspace/pages/performance-page.tsx`

**Loader** (`usePerformanceData`, `frontend/src/workspace/use-dashboard-data.ts`).
- `Promise.allSettled([loadPerformance(range, from, to, signal), loadTrades(range, from, to, undefined, signal, 500), loadPortfolioEquity(range, from, to, 500, signal)])`.
- Performance is required. Trades and equity degrade to null.
- `PerformanceData` gains `equity: PortfolioEquityResponse | null`.
- `loadTrades` gains `limit` as its **sixth** parameter (`limit = 100`), so existing calls keep compiling [CT-F4, ST-F3].

**Toolbar.**
- `RangeControls includeCustom` is unchanged.
- `data-testid="performance-counts"` counts by `dayKind` [UX-R7]: `{from} — {to} · 已確認 a 日 · 未知 b 日 · 帳本前 c 日` (only non-zero counts after 已確認).

**Grid** [UX-R8, UX-R9]. One `div.grid` holds `DataStatusNotice` and then two `page-column`s. The left column follows FreqUI's left w8 stack, with the trade chart under the trade list.

| Widget | `data-section` | ≥980 | 640–979 | Under 980 order | Height |
|---|---|---|---|---|---|
| Summary | `performance-summary` | left `span-8`, 1st | full | 1 | `h-8` (400) |
| Trade records | `closed-trades` | left, 2nd | full | 7 | `h-10` (500) |
| Trade scatter | `trade-scatter` | left, 3rd | half | 6 | `h-6` (300) |
| Period table | `periods` | left, 4th, `panel-stretch` ≥300 | full | 8 | `h-8` under 980 |
| P&L bars (日/週/月) | `pnl-trend` | right `span-4`, 1st | half | 2 | `h-6` |
| Cumulative P&L | `cumulative` | right, 2nd | half | 3 | `h-6` |
| Model equity and drawdown | `equity` | right, 3rd, `panel-stretch` ≥400 | full | 4 | `h-8` under 980 |
| P&L distribution | `distribution` | right, 4th | half | 5 | `h-6` |

**Heights at ≥980 px.**
- The left minimum is 400+500+300+300 plus 3 gaps of 6 = 1518 px.
- The right minimum is 300+300+400+300 plus 3 gaps = 1318 px.
- The row takes the taller, so the stretched equity panel grows to 600 px and both columns end together.
- The new rule `.page-column > .panel.panel-stretch[data-section="equity"] { min-height: 400px }` sets the equity minimum.

**Under 980 px** the `display: contents` and `order` rules (`styles.css:556-564`) apply to the whole range below 980, not only under 640.
- From 640 to 979 px, `pnl-trend` + `cumulative` and `distribution` + `trade-scatter` sit as half-width pairs (`grid-column: span 3`).
- `summary`, `equity`, `closed-trades` and `periods` take full rows.
- Under 640 px everything is one column in the same order.

**Summary panel** (`SummaryPanel`, `h-8`) [UX-R4].
- It holds 12 facts in 6 rows of the two-column `facts-columns`. The four model-equity facts come first, so model return and drawdown are always in view.
- 平均淨獲利 and 平均淨虧損 merge into one row.
- The row 帳戶報酬率／回撤 is deleted.
- When `equity === null`, the four equity facts read "—" with the note 模型權益讀取失敗.

  | Row | Value | Note |
  |---|---|---|
  | 模型權益（期末） | by `end_status`, below | below |
  | 區間模型報酬 | `PnlTag(change_twd)` and `formatPercentValue(return_pct, true)` in `pnlClass(change_twd)` | 自 {formatEventTime(start_at)} 至 {formatEventTime(end_at)}, naming both ends of the change. "—" when null; with `equity.end_after_now` the note is 期末帳戶快照晚於目前時間 [FC-F5]. "—" with the note 區間內只有一筆觀測 when `observation_count < 2` or `start_at === end_at`: a change over one point is 0 by construction, not evidence that nothing moved |
  | 本區間最大回撤 [FC-F8, CT-F7] | `formatMoney(max_drawdown_twd, false)` and `formatPercentValue(max_drawdown_pct)`, prefixed 至少 when `max_drawdown_status==="lower_bound"`. "—" when `unknown` | 高點自帳本開始起算 · 自本區間高點起算 {至少 }{formatMoney(window_max_drawdown_twd, false)}; with `lower_bound`, also 有 {missed_gap_count} 段漏觀測，實際可能更深 |
  | 目前回撤 / 期末回撤 [FC-F4] | see the rule below | |
  | 區間淨損益 | `PnlTag(metrics.net_realized_pnl_twd)` | 已實現損益 − 已知費用; when `first_unknown_trading_date` is set: 至 {known_through_trading_date ?? "—"}（之後有無法確認的交易日） [FC-F15] |
  | 完整交易 | as today | the same 至 {date} note |
  | 勝率, Profit Factor | as today | |
  | 平均淨獲利／虧損 | two `PnlTag`s, "—" without trades | |
  | 交易費用, 最大已實現回撤, 觀察日 | as today | |

  The 目前回撤 / 期末回撤 row:
  - When `end_status==="current"` and `equity.window.to === today` (the current cycle day), it is labelled 目前回撤 and shows `formatMoney(current_drawdown_twd, false)`.
  - When `end_status==="current"` on a window ending earlier, it is labelled 期末回撤（截至 {formatEventTime(end_at)}） with the same value.
  - Otherwise it is labelled 目前回撤 with "—" and the reason from the table below.

  模型權益（期末）, by `end_status`:

  | `end_status` | Value | Note |
  |---|---|---|
  | `current` | `formatMoney(end_equity_twd, false)` | 截至 {formatEventTime(end_at)} |
  | `last_session_mark` | the value | 上個時段收盤 {t} |
  | `stale` | the value | 最後觀測 {t}，之後漏觀測，不是目前權益 |
  | `unknown` | "—" | 期末權益未知. With `unknown_fields` containing `equity.end_after_now`: 最後一筆帳戶快照 {t} 晚於目前時間 |

- New info text: 「已實現數字只用已保存且可驗證的 Paper 紀錄，算到第一個無法確認的交易日之前；部分紀錄另列。模型權益以 200,000 TWD 模型資金計算，不含入出金；本區間最大回撤只看區間內的點，高點從帳本開始起算，區間前更深的回撤不在內。已實現回撤只看已實現損益，不是帳戶回撤。這些數字不代表策略已證明有效。」

**P&L bars** (`pnl-trend`).
- **Toggle.** `PeriodSwitch` becomes a real toggle: `div.button-group[role=group][aria-label=彙總期間]` with three buttons, 日/週/月, each with `aria-pressed`.
  - The state is lifted to `PerformancePage` (default 日) and drives this chart and the period table [UX-R10].
  - Switching does not refetch.
- **Note** [UX-R18]. One short line for the current choice: 每日淨損益, 每週（週一至週五）淨損益 or 每月淨損益. The cycle rule stays in the ⓘ.
- **Chart.** `PnlTrendChart({ points, period, context })` → `pnlTrendOption(pnlBuckets(points, period, context), period, palette)` (§3.2, §4). `context` is `{ firstUnknown: metrics.first_unknown_trading_date, from: requested_from, to: requested_to }`.
- **Empty.** When no bucket has a number, show `p.chart-empty` 這段期間沒有可靠的損益，不畫長條.
- **ⓘ.** 「長條是每個交易日／週／月的扣費後淨損益（紅賺綠賠，附正負號）；灰點是完整交易筆數。只要一個期間含無法確認的交易日，整個期間標「未知」、不畫長條。期間含進行中的今天、帳本開始前的日子、第一個無法確認日之後的日子，或只有一部分落在所選區間內時，長條只加總已確認的日子，畫成淡色虛框並標「部分」。週六日與休市日不在橫軸上；夜盤歸到下一個交易日。」

**Cumulative** (`cumulative`): unchanged (`cumulative-pnl.ts`). Its info text stays.

**Model equity and drawdown** (`equity`, `panel-stretch`).

| Case | What is shown |
|---|---|
| `equity === null` | `p.chart-empty` 模型權益讀取失敗：帳戶報酬與回撤未知，不是 0 |
| `data_status === "unavailable"` | One line chosen by `unknown_fields` [FC-F14, CT-F10]. `equity.mode_has_no_portfolio_ledger` → Live 沒有模型帳戶權益. `equity.portfolio_ledger_unavailable` → 沒有可用的模型帳本. `equity.equity_capacity_exceeded` → 權益序列超過伺服器記憶體上限，暫不顯示. `equity.equity_value_out_of_range` → 權益值超出可驗證範圍，暫不顯示. Any other token → 模型權益無法讀取：`CodeLabel(token)` |
| `data_status === "unknown"` with `portfolio.ledger_integrity` and no points | 帳本完整性未通過驗證：模型權益未知 |
| `data_status === "unknown"` or `points.length === 0` otherwise | 這段期間沒有可驗證的權益觀測 |
| Otherwise | `ModelEquityChart` (`data-chart="model-equity"`, size `lg`), then `p.chart-note` |

The `p.chart-note` lists only the facts that apply:
- 帳本自 {window.ledger_start_trading_date} 起，之前不列入
- 漏觀測 {missed_gap_count} 段（斷線）
- 排除帳本前的日子 (`equity.pre_ledger_days_excluded`)
- 含其他程式交易日 (`equity.non_portfolio_activity`)
- 最後一筆帳戶快照晚於目前時間 (`equity.end_after_now`)
- 伺服器降採樣 {returned_points}/{source_points} 點 when `downsampling.applied`. With `daily_fallback`: 長區間改為每日高低點

ⓘ: 「以 200,000 TWD 模型資金計算的權益：持倉時用帳戶快照，空手時用帳本已實現損益。漏觀測的時段斷線、不補線；回撤從帳本開始以來的最高點起算，下方綠色面積是回撤。伺服器降採樣保留每段的高低點，不平均。不含入出金。」

**P&L distribution** (`distribution`).
- **Input.** `countedTrades(trades, performance)` (§3.3) → `histogramBins(counted.map(t => t.net_pnl_twd))` (§3.4).
- **Empty states, in order:**
  - `trades === null` → 交易紀錄讀取失敗：分布未知.
  - `metrics.known_through_trading_date === null` while rows were loaded → 第一個交易日未確認：分布未知 [FC-F3].
  - No counted trade in a capped read → 只載入最近 {loaded} 筆，其中沒有可計入的交易；較早的交易未載入，分布未知. The trades come newest first, so a capped read drops the oldest rows, the ones the known prefix counts; the period is not claimed empty.
  - No counted trade → 這段期間沒有可計入的完整交易.
- **Chart.** `PnlDistributionChart` (`data-chart="pnl-distribution"`).
- **Note** (`data-testid="distribution-note"`):
  - always: 計入 n 筆
  - each non-zero exclusion: 排除：未平倉 a · 部分紀錄 b · 非模型帳本 c · 交易日未確認 d · 第一個未知日（{first_unknown_trading_date}）之後 e
  - when capped: 只用最近 {loaded} 筆，共 {total} 筆（部分）
- **ⓘ.** 「只計模型帳本已平倉、紀錄完整、出場交易日已確認、且在第一個無法確認的交易日之前的交易，和左側摘要的完整交易相同。每格寬度是固定的整數 TWD，0 是格界，所以每格只有獲利或只有虧損；淨損益剛好 0 的另成「= 0」一格。」

**Trade scatter** (`trade-scatter`, left column w8, FreqUI's trades log chart).
- **Input and chart.** It uses the same `counted` trades. Chart: `TradeScatterChart` (`data-chart="trade-scatter"`).
- **Note.** The same exclusion line, plus 符號 ● 多單 ◆ 空單 [UX-R19]. Plus 沒有出場時間 k 筆未畫 when k > 0.
- **ⓘ.** 「每點一筆交易：橫軸是出場成交時間，縱軸是扣費後淨損益。點的顏色是紅賺綠賠；圓點是多單、菱形是空單。模型帳本不保存進場成交時間，所以只用出場時間。」

**Trade records** (`closed-trades`): unchanged, except the trades read is now `limit=500`, so the footnote "只列出最近…" appears only past 500 rows.

**Period table** (`periods`, title 期間明細) [UX-R7, UX-R10]. It follows the 日/週/月 toggle, newest first.
- **日.** One row per recorded day.
  - The date is a link to `#/day/D` (home for today).
  - The other cells are 淨損益 (`PnlTag`, "—" when null) and 筆數.
  - 狀態 is `dayEvidenceLabel` in its tone: known → positive; in progress, after the first unknown or pre-ledger → warning; unknown → negative.
  - The phone shows 7 rows before 顯示全部, as today.
- **週 / 月.** One row per bucket.
  - 期間: `YYYY/MM/DD–MM/DD` or `YYYY 年 M 月`, plus 區間只含 {from}–{to} on a window edge.
  - 淨損益: `PnlTag`, or 未知 for an unknown bucket and "—" for in-progress or pre-ledger.
  - 筆數.
  - 狀態: 已確認 / 部分（{partial reasons}） / 未知（{unknown reasons}） / 進行中 / 帳本前.
- The panel action reads 有紀錄日 n or {n} 個期間.
- A visually hidden caption names the period, so the bucket values are readable without the canvas.

**Not fed, so not shown:**
- FreqUI's Rel % toggle (no daily starting balance).
- Bot comparison (one account).
- CAGR, Sharpe, Sortino, SQN, expectancy.
- The `/performance` `unknown_fields` `performance.sharpe` stays unknown.
- Open trades on this page (§8.5): the positions table lives on the home page, per layout decision item 1.

### 2.2 Home `#/` and day `#/day/:date` (FreqUI's Trade view)

**Loader** (`loadHome`, `use-dashboard-data.ts:62-78`).
- The signature becomes `loadHome(tradingDate, current: boolean, signal)`.
- When `current && body[data-mode]==="paper"`, it adds `loadPortfolioPositions()` to `Promise.allSettled`.
- `HomeData` gains `positions: PortfolioPositionsResponse | null | "not_read"`. `"not_read"` covers past days and Live. A failed read is null.
- `useHomeData(date, today, nonce)` passes `current = date === today`.

**Left 總覽** (unchanged layout).

*StatusBlock 系統 InfoTip* (`home-overview.tsx:109`).
- New text: 「系統狀態來自當日 Runtime 證據。Dashboard 唯讀，沒有 Host timer 與 Gate 的證據來源，所以寫 UNKNOWN。Runtime 最近一次指令紀錄見「一般」分頁。」
- The note "Host 排程與 Gate UNKNOWN" stays. It is a real permanent UNKNOWN (`status.host_state`), not a placeholder.

*一般 tab* (`GeneralTab`, `home-overview.tsx:302-322`). The row "Runtime 在線" is replaced by four rows from `useRuntimeStatus()`:

| Row | Content |
|---|---|
| Runtime 最近指令 | value: `runtimeSummary.line`. Note: the pick's `last_outcome` label (`closed` 已平倉, `opened` 已開倉, `order_intent_authorized` 已授權委託, `risk_rejected` 風控拒絕, `no_action` 無動作, `unknown`/null 結果未知), plus 主機是否在線 UNKNOWN when `hostUnknown` |
| Paper Release | `identity.paper_release.release_id ?? "—"`. Note: `release_state` plus 已互相印證 / 未印證 / 無法檢查 (`corroborated` true/false/null). `status:"unavailable"` → `CodeLabel(reason)` |
| 帳本 | `ledger.status` label (verified 已驗證, untrusted 未通過驗證, unverified 驗證未更新, unavailable 無法讀取) plus 第 {revision} 版 · {formatEventTime(recorded_at)}. With `pending_order===true` → 有待處理委託 |
| 告警 | `alerts.recorded_total` 筆 · newest `severity`/`code` label. `alerts.status:"unavailable"` → 告警無法讀取. The tab ends with one footnote: 告警是否已處理：UNKNOWN（Dashboard 看不到處理紀錄） [UX-R21] |

When the status read failed, each row value is "—" with the note 伺服器狀態讀取失敗.

*交易日 tab* (`DaysTab`, `home-overview.tsx:224`): the flag uses `dayEvidenceLabel`, not `data_status` [UX-R7].

*執行原因 →* (`home-overview.tsx:80`): links to `routeHash({ name: "logs", date: tradingDate })` [UX-R15].

**Right column.**
- Sections stay `price, position-detail, trade-detail, trades`.
- Heights stay `max(640px, 100vh-56)`, 250, 300 and 300, except that `position-detail` may grow (below).

*Price chart* (`PriceChartPanel` → `SessionPriceChart`).
- **With marks.** When `session.price_series` has marks, the legacy chart is unchanged.
- **Levels only.** When the series is empty and `tradeLevelsModel(trades, tradingDate)` (§4) has at least one pin, render `EChart name="trade-levels" size="lg"`.
  - The toolbar stays: 策略 / 合約 / "模型帳本 · 進場 n · 出場 n".
  - Chart note: 「模型帳本不保存逐分鐘價格：只畫已記錄的進出場價與停損價，不畫價格線；進場點的時間是帳本確認時間，不是成交時間。」
- **Otherwise** the existing `price-empty` line. If an open lot is known from the session, it appends 持倉中：進場 {entry} 點 · 停損 {stop} 點（沒有價格紀錄）.

*目前部位* (`position-detail`, a new component `CurrentPositionsPanel` in `trading-details.tsx`).
- It is used when `positions !== "not_read"`. Otherwise the existing `PositionPanel` (session row) stays for past days and Live.
- Every `status` other than `flat`/`holding` leads with the headline **部位 UNKNOWN** [FC-F2].

| `/api/portfolio/positions` | Panel body |
|---|---|
| read failed (null) | `panel-line` **部位 UNKNOWN** 持倉讀取失敗，不能當成空手 |
| `status:"unavailable"` | **部位 UNKNOWN** plus `CodeLabel(status_reasons[0])` (mode_has_no_portfolio_ledger / portfolio_ledger_unavailable) |
| `status:"unknown"`, `positions:null` | **部位 UNKNOWN** 帳本完整性未通過驗證, plus `last_verified_state` as 最後可信狀態：{lot_count} 口 · 第 {revision} 版 · {formatEventTime(recorded_at)}{pending_order ? " · 當時有待處理委託" : ""} |
| `status:"unknown"`, `positions:[]` | **部位 UNKNOWN**, the reason banner (below) and the line 帳本沒有已確認的口數，但部位無法確認. No table |
| `status:"unknown"`, `positions:[…]` | **部位 UNKNOWN**, the reason banner and the lot table |
| `status:"flat"` | **目前沒有部位**（帳本證明）· 帳本第 {ledger.revision} 版 {t} |
| `status:"holding"` | the lot table |

Reason banners:
- `pending_order` → 委託待確認：{Open→開倉 / Close→平倉} · {laneLabel(lane)} · 授權 {t} · {close_reason label}；部位可能正在變動.
- `non_portfolio_position_source` → 當日有模型帳本以外的 Paper 交易證據，部位以 UNKNOWN 處理.

**Account line** [UX-R16]. It is placed above the table and always shown.
- 模型權益 {verified_equity_twd}（帳戶快照 {captured_at}，{age} 秒前；"—" when null）.
- 自帳本開始已實現（淨） {PnlTag(realized_pnl_twd)}.
- 未實現合計 {PnlTag, or UNKNOWN plus `markReasonText(account.unrealized_reason, account.captured_at, "account_snapshot")`}.

Two rules limit the account line:
- A verified equity is never called current unless `unrealized_status` is `known` or `zero_flat`.
- With `non_portfolio_position_source`, 模型權益 and 未實現合計 both read UNKNOWN（當日有其他程式的 Paper 交易，帳戶快照不只含模型帳本） [FC-F2]. Only the realized figure stays.

**Lot table** [UX-R12].
- `table.data-table.position-table` (its card layout is reused under 940 px).
- One row per lot. Columns: 持倉類型 (`laneLabel`), 策略 (`strategyLabel`), 合約, 方向, 口數, 進場（點）, 停損（點）, 計畫損失 (`formatMoney(planned_loss_twd, false)`), 持有 ({holding_trading_days}/{maximum_holding_days} 日), 開倉確認 (`formatTime(entry_recorded_at)`), 未實現.
- The past-day `PositionPanel` uses the same names for the columns it shares: 停損價 → 停損（點）, 最近價格 → 最近價格（點）.
- The 未實現 cell:
  - Non-null: `PnlTag`, with the note `markTimeNote(account.captured_at, "account_snapshot")`. The note is 上個時段收盤 {t} for `last_session_mark`, and 同合約同方向共用 mark for `shared_mark_solved`.
  - Null: UNKNOWN.
    - With `per_lot_mark_not_persisted` in the lot's `unknown_fields`, the note is 不同合約或方向，無法逐口拆分；帳戶合計見上方.
    - Otherwise it is `markReasonText(account.unrealized_reason, account.captured_at, "account_snapshot")`.

**Height.** `h-5` (250) for one lot and no banner. With two lots or a banner, the panel takes `panel-grow` (`height: auto; min-height: 250px`), so the account line and every row stay outside an inner scroll at 980–1279 px [UX-R16].

The `明細 ›` dialog action stays.

ⓘ: 「目前部位來自模型帳本（/api/portfolio/positions），每分鐘讀取；左側「部位」一行來自當日證據，兩者讀取時間可能差幾秒。逐口沒有保存最新價格，只在能由帳戶快照精確推出時顯示逐口未實現。」

*交易明細* and *最近交易*: unchanged, except the #128 item 1 text (§5.2.1).

**Not fed:**
- per-lot current price (FreqUI "Current rate");
- entry fill time;
- profit %;
- candles and volume (Phase 3);
- the intraday model-equity sub-chart (out of scope, §8.3).

### 2.3 Trades (`#/trades`): `trades-page.tsx`

- The layout and loader are unchanged (`limit=100`).
- The trade-detail panel gains the action link 當日圖表 →. It points to `routeHash({ name: "day", date: selected.exit_trading_date ?? selected.trading_date })`, or home when that date is today.
- The price chart with markers lives on the day page, so the trades page draws no second chart.

### 2.4 Strategies (`#/strategies`): `strategies-page.tsx`

**Loader** (`useStrategiesData`): `Promise.allSettled([loadStrategies(range, …, signal), loadPerformance(range, …, signal), loadTrades(range, …, undefined, signal, 500)])`. Strategies is required. The other two degrade to null.

**Layout:** unchanged (list `span-3 column-fill`; `strategy-main span-9` with rules 5, paper 4, research 9).

**Per-strategy performance** comes from `strategyStats(countedTrades(trades, performance), performance)` (§3.5), keyed `strategy_id@strategy_version`.

*List row meta* (`strategy-row-meta`) [FC-F3]:
- It appends " · 淨 {signed text in pnlClass} · {n} 筆".
- When `netPnlTwd`/`trades` is null, it appends " · 淨 — · — 筆".
- When `selection.capped` or `uncountedResults(excluded) > 0` for that strategy, it adds " · 部分". `uncountedResults` adds the `partial`, `no_net`, `day_not_known` and `after_first_unknown` rows: every closed model-ledger trip whose result the figures miss. A trip exiting on the first unknown day itself (rule 5 classes it `day_not_known` before rule 6) is past the known prefix as much as one exiting a day later.
- When either secondary read failed, it appends " · 淨 —".

*Paper 績效 panel facts:*
- 淨損益 (`PnlTag`).
- 完整交易 n 筆 ("— 筆" with the note 第一個交易日未確認 when null).
- 勝率 (`formatPercent(wins/n)`; "—" when n is 0 or null).
- Profit Factor ("—" without losses).
- 平均淨獲利, 平均淨虧損.
- 最大已實現回撤（依已確認交易日）.
- 最近出場日.

A strategy with no counted row shows 0 筆 and 淨 0 only when three conditions all hold: `known_through_trading_date` is set, the selection is not capped, and `uncountedResults(excluded) === 0` for the strategy. Otherwise it shows "—", and the 完整交易 note names the rules its trips failed.

*From the server row* (`StrategyPerformance`) only: 使用次數 (`usage_count`) and 最近使用 (`last_used_at`).

*Old records* [ST-F7] (Owner decision 2026-10-20 item 1, "舊交易仍列在「策略」"):
- The fact 舊 Paper／其他程式紀錄（不計入績效） shows {excluded.not_portfolio} 筆 with a link 交易紀錄 → (`#/trades`).
- It is a count only. No aggregate mixes gross and net.

*Exclusion line* (`data-testid="strategy-excluded"`): 不計入：部分紀錄 a · 未平倉 b · 交易日未確認 d · 第一個未知日（{first_unknown_trading_date}）之後 e, plus 只用最近 500 筆（部分） when capped.

*Failure:* when performance or trades is null, the panel shows **績效讀取失敗**：淨損益與勝率未知，不是 0.

ⓘ: 「依 Owner 的績效日規則：只計模型帳本已平倉、紀錄完整、出場交易日已確認、且在第一個無法確認日之前的交易，與「交易績效」頁的區間合計一致。舊 Paper 與其他程式的紀錄仍列在這裡的筆數與交易紀錄，但不計入績效。回測是點數，不與 TWD 合併。」

The server's `strategies[].net_realized_pnl_twd`, `win_rate`, `profit_factor`, `max_realized_drawdown_twd` and `trend` are no longer displayed. §8.4 opens an issue for them.

### 2.5 Logs (`#/logs`, `#/logs/:date`): `logs-page.tsx`, reading `/api/logs` only

**Route** [UX-R15].
- `router.ts` gains `{ name: "logs"; date?: string }`: `#/logs` and `#/logs/YYYY-MM-DD` (validated like `#/day/`).
- The 交易日 input initialises from `route.date`. Changing it navigates to `#/logs/D`, and 清除 navigates to `#/logs`.
- The nav link is active for both.

**Loader.** A new `useLogsFeed(tradingDate, nonce)` in `use-dashboard-data.ts`, plus pure helpers in the new `frontend/src/workspace/log-pages.ts`.
- `loadLogs` becomes `loadLogs(limit, beforeSequence?, tradingDate?, signal?)`. It has no caller today (F2), so nothing else changes.
- The newest page is `loadLogs(200, undefined, tradingDate || undefined, signal)`, read on every nonce and every filter change.
- 載入更早 calls `loadLogs(200, lastPage.next_before_sequence, tradingDate, signal)` and appends the page to the loaded range (`joinOlderPage`). A page whose `source.status` is not `available` is not appended: it is the error line 較早紀錄讀取失敗：更早的日誌未知，不是沒有, and 載入更早 stays (a failed read is never 已到最早紀錄).
- `joinLogPages(newest: LogsResponse, join: LogJoin): { rows: LogRow[]; join: LogJoin; reset: boolean }`, where `LogJoin` holds the older pages, the rows of earlier newest pages the current one no longer holds, and the newest page it was last joined to (`base`):
  - Rows are deduplicated by `sequence` and sorted ascending (oldest first, as FreqUI).
  - A newest page read again replaces `base`, whose rows stay loaded. `base` covered every row up to its `source.tail_sequence`, so the join holds when `newest.next_before_sequence === null || newest.next_before_sequence <= base.tail_sequence + 1`. One new row therefore adds one line; the tail, not the top row, is the bound, because rows of other days or replay rows fall in between under a filter.
  - Otherwise more than a page of rows came in between: the older pages are dropped, `reset:true` is returned, and the toolbar shows 有大量新紀錄，已重新從最新開始.
  - A newest page that is not `available` changes nothing; the next readable page is joined to the last one shown.
- A `trading_date` change discards the older pages.

**Toolbar:**
- 交易日 `input[type=date]` with a 清除 button. Empty means all days. It replaces `SelectRange`, because `/api/logs` has no range parameter.
- The status filter group is 全部 / 失敗 / 略過 / 欄位無效. The first three filter `row.status`; 欄位無效 filters `row_status==="invalid"`.
- `data-testid="logs-count"`: 已載入 {rows.length} 列. A filter appends · 篩選 {k} 列. The drop caveat lives only in the `DataStatusNotice` [UX-R21].

**Grid:** two rows, unchanged.
- `DataStatusNotice status={data_status} message="寫入端在佇列滿時會丟棄紀錄，日誌可能不完整"`.
- `div.log-pane` with `Panel "執行日誌" section="logs" className="log-panel"`, with the ↻ ⤓ buttons outside it.

**Panel body, top to bottom:**
1. `source.status` not `available` → `panel-line` 日誌來源無法讀取 / 沒有設定日誌來源. No lines.
2. A banner line for each of:
   - `scan_truncated` on any loaded page → 掃描達上限：可能還有更早的紀錄，請按「載入更早」
   - `mode_mismatch_rows > 0` → 已隱藏 {n} 列非 Paper（replay）紀錄
3. A `button.text-link` 載入更早 200 列 ↑, or the text 已到最早紀錄 when the last `next_before_sequence` is null.
4. `div.log-lines` as today. Each row has these parts:
   - `log-time`: `formatTime(occurred_at)`, or 時間無效 when null.
   - `log-status`: 開始/成功/失敗/略過/未知. `failed` is orange `--bad`.
   - `log-source`: `component ?? "—"`, then " - ".
   - `log-message`: `stage ?? "—"`, plus `：{codeLabel(error_code) ?? "未知代碼"} ({error_code})`, plus ` · {formatDuration(duration_ms)}`.

   Two markings apply to a row:
   - An invalid row gets class `log-invalid` (amber `--warn`) and the suffix 欄位無效：{invalid_fields.join("、")}.
   - A row with `details` or `details_status !== "none"` gets `<details class="log-details"><summary>細節</summary>…`. It holds `key = value` pairs from `details`, plus notes:
     - `omitted_size` 細節超過 16 KiB，未顯示;
     - `invalid_json` 細節不是有效 JSON;
     - `not_object` 細節不是物件;
     - `details_dropped_keys>0` 另有 {n} 個欄位不在允許清單;
     - `details_redacted` 含已遮蔽的值.

   An identifier the server nulled shows "—".
5. Filtered empty [UX-R15]: 已載入的 {rows.length} 列中沒有{filter name}紀錄；按「載入更早」查看更多 (or 已到最早紀錄 when the end is reached). It never claims absence for a whole period.

The auto-scroll behaviour is kept: the view follows the newest line while the reader is at the bottom (`logs-page.tsx:36-45`).

The status pill uses the new `apiStatus(meta)` in `page-primitives.tsx`:
- tone: complete → ok, partial or unknown → warn, unavailable or empty → unknown;
- event: 最新紀錄 plus `evidence_as_of`.

ⓘ: 「Operation Log 的原始列，只顯示允許清單內的細節欄位。欄位不合格時顯示「—」與「欄位無效」，不猜測。」

`loadOperations` and `useLogsData` are deleted in this stage. `/history/operations` is deleted right after (§5.4) [FC-F13, CT-F6, ST-F4].

### 2.6 Shell (`frontend/src/workspace/shell.tsx`)

- Delete `runtimeUnknown` (`:14`).
- **Pill.** `StatusPill`'s `.pill-runtime` renders `runtimeSummary(useRuntimeStatus(), now).short`. It stays visible only at ≥1366 px, as today (`styles.css:478-483`).
  - `.pill-runtime` becomes `flex: 0 100 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis`. It therefore shrinks before `.pill-label`, which keeps its full width [UX-R3].
- **InfoTip** [UX-R14]. An `InfoTip` placed directly after the pill (≥1366 px) carries `summary.detail`. It opens by keyboard and tap. No `title` is the only carrier.
- **Menu.** `.menu-status` (`:155-161`): the line at `:159` is replaced with two lines. The first is `summary.line`. The second, when `hostUnknown`, is 主機是否在線：UNKNOWN（Dashboard 無法探測主機）.
- No light and no colour is added for Runtime.
- `refreshable` becomes true on every route. On Settings ↻ re-reads only `/api/status` (`refreshNonce`, `app.tsx:68,92-95`) [UX-R11].

### 2.7 Settings (`#/settings`): `settings-page.tsx`

- **Reads and pill.** The page reads the shared store only, so `shell.spec.ts:137-143` still sees no page reads besides `/api/status`.
  - The page publishes its pill status from the store: label 伺服器狀態 (讀取成功 / 讀取失敗), tone from the read, and `readAt = fetchedAt` [UX-R11].
- **Grid.** At ≥980 px it holds two panels, `span-6` each. The rule `.grid > .settings-panel` (`styles.css:460`) and the class `settings-panel` (`settings-page.tsx:14`) are deleted [ST-F11]. Under 980 px both panels take full rows.
- **Dashboard 設定** (`section="settings"`): delete the version line (`:15`) and `.settings-version` (`styles.css:249`). Keep the 主題, 時區 and 損益顏色 groups.
- **Runtime 狀態** (new, `section="runtime-status"`, `pad`). Its first line is 伺服器狀態讀取 {formatClock(fetchedAt)} · 每分鐘隨導覽列讀取 [UX-R11].

  Facts:

  | Row | Content |
  |---|---|
  | Paper Release | `release_id`, state, corroboration |
  | Paper image（綁定） | `formatDigest(bound_digest)` |
  | Paper image（Worker 回報） | `formatDigest(recorded_digest)` · {recorded_source label} · {t} |
  | Image 一致 | 一致 / 不一致 / — (both non-null and equal; both non-null and different; otherwise) |
  | 看不到的項目 [UX-R21] | 主機狀態、執行中 Paper image 與 Dashboard image：Dashboard 看不到（UNKNOWN）. This replaces "UI —", for which no field exists anywhere |
  | 時段 | `clock.session` 日盤 / 夜盤 / 休市 / — · 日曆 {available/unavailable} |
  | 帳本 | as in 一般 |
  | 資料來源 | Runtime DB {可讀取 / 無法讀取} · Operation Log {…} · 缺少資料表 {missing_tables} |
  | 快取 | `cache.state` · {retained}/{budget} MB · 最近重驗 {t} |

  When `runtime_db==="unavailable"`, the 資料來源 note is 無法讀取 Runtime 資料庫；這不代表 Paper 已停止或仍在執行. When the commands are also available, it adds 指令紀錄來自快取，可能不是最新 [FC-F17].

  **Command table.** `table.data-table` with `aria-label="指令紀錄"`. Columns: 指令 (`<code>stage</code>` plus `stageLabel`), 交易日, 結果, 結果內容, 開始, 結束, 錯誤碼. A `started_without_terminal` row shows its 結束 as "—（未見結束）", never the previous run's end. Footnote: 指令紀錄可能不完整. Empty → 沒有指令紀錄.

  **Alerts list.** Each entry: severity badge (`critical`/`major_anomaly` negative, `warning` warning, null neutral) · `CodeLabel(code)` · `formatEventTime(created_at)` · 通知 {delivery_status label}. Then 共 {recorded_total} 筆, and one footnote 告警是否已處理：UNKNOWN [UX-R21]. `alerts.status:"unavailable"` → 告警無法讀取.

  ⓘ: 「來自 /api/status，每分鐘隨導覽列一起讀取，↻ 也會重新讀取。Dashboard 看不到主機、執行中 image 與 Dashboard image，這些固定是 UNKNOWN；指令紀錄可能不完整。」

### 2.8 Placeholder and orphan resolution

| Placeholder | Resolution |
|---|---|
| `shell.tsx:14` `runtimeUnknown` | deleted; the detail goes to the pill InfoTip |
| `shell.tsx:46` "Runtime UNKNOWN" | `runtimeSummary.short` |
| `shell.tsx:159` | `summary.line` + 主機是否在線 UNKNOWN |
| `home-overview.tsx:109` InfoTip | new text (§2.2) |
| `home-overview.tsx:318` | four Runtime rows (§2.2) |
| `settings-page.tsx:15` | Runtime 狀態 panel (§2.7) |
| `performance-page.tsx:21` comment, `:70-73` PhasePanels, `:86-89` PeriodSwitch, `:101` info, `:113` row | §2.1 |
| `logs-page.tsx:24` comment | page rewritten (§2.5) |
| `components.tsx:411-426` `PhasePanel`; `styles.css:416-418,543` | deleted in Stage 4 (last user) |
| `.button-group-current` (`styles.css:232,237,238,240`) | deleted in Stage 4 [ST-F11] |
| `.settings-version` (`styles.css:249`), `settings-panel` (`styles.css:460`, `settings-page.tsx:14`) | deleted in Stage 5 [ST-F11] |
| `docs/dashboard/web-v1.md:128-130,153` | rewritten per stage |
| tests `pages.spec.ts:41,58-75,228,250-253`; `shell.spec.ts:317,323,359,421`; `home.spec.ts:219-222` | rewritten (§6) |

## 3. `frontend/src/charts/aggregate.ts`

This module is pure. It does no DOM access at module level, and the test runner imports it directly.

### 3.1 Day kinds

```ts
export type Period = "day" | "week" | "month";
export type DayKind = "known" | "unknown" | "in_progress" | "pre_ledger" | "skip";
export function dayKind(point: PerformancePoint): DayKind;
/** A known day after the first unknown day (Owner rule: 績效從那天起標「部分」). */
export function afterFirstUnknown(point: PerformancePoint, firstUnknown: string | null): boolean;
```

| `day_evidence` | Kind |
|---|---|
| `closed`, `idle_flat`, `proven_without_marker` | `known` when `net_realized_pnl_twd !== null`; a defensive null is treated as `unknown` |
| `unknown` | `unknown` (whatever `data_status`: `unknown`, or `unavailable` on Live) |
| `in_progress` | `in_progress` |
| `pre_ledger` | `pre_ledger` when `data_status !== "empty"` (it has evidence); otherwise `skip` |
| `future` | `skip` |

`afterFirstUnknown` is true when `dayKind === "known"`, `firstUnknown !== null` and `trading_date > firstUnknown` [FC-F6].

### 3.2 Buckets

```ts
export function weekStart(tradingDate: string): string;   // the Monday, by UTC date arithmetic on "YYYY-MM-DD"
export function bucketKey(period: Period, tradingDate: string): string; // day: the date; week: weekStart; month: "YYYY-MM"
export type BucketStatus = "complete" | "partial" | "unknown" | "in_progress" | "pre_ledger";
export type PartialReason = "in_progress" | "pre_ledger" | "after_first_unknown" | "window_edge" | "not_ended";
export interface BucketContext { firstUnknown: string | null; from: string; to: string } // metrics.first_unknown_trading_date, requested_from, requested_to
export interface PnlBucket {
  key: string; period: Period;
  from: string; to: string;            // first and last included trading_date
  periodFrom: string; periodTo: string;// Monday–Friday or the month's first and last calendar day
  status: BucketStatus;
  partialReasons: PartialReason[];
  netPnlTwd: number | null;            // sum over known days; null unless complete or partial
  verifiedTrades: number | null;       // same rule
  knownDays: number; unknownDays: number; inProgressDays: number; preLedgerDays: number; futureDays: number; afterUnknownDays: number;
  unknownReasons: string[];            // distinct unknown_reason codes, in date order
}
export function pnlBuckets(daily: PerformancePoint[], period: Period, context: BucketContext): PnlBucket[];
```

**Week and month bucketing.**
- A week is the Monday-to-Friday trading week, keyed by its Monday. This equals the ISO week; keying by date avoids ISO week-year edge cases at New Year.
- A month is the calendar month of `trading_date`.
- `trading_date` is the cycle trading day. A Friday night session therefore belongs to Monday's bucket, and a month-end night session can belong to the next month. The ⓘ says so.
- Buckets come out in ascending `key` order. Only days of kind `skip` are left out. A bucket made only of `skip` days is not emitted. A `future` day still counts in `futureDays` of the bucket its earlier days opened.

**Bucket status, applied in order:**
1. `unknownDays > 0` → `unknown`. `netPnlTwd` and `verifiedTrades` are null. This is the plan rule: a bucket containing an unknown day is wholly UNKNOWN.
2. `knownDays === 0`: `inProgressDays > 0` → `in_progress`; otherwise `pre_ledger`. Values are null.
3. Any of the following → `partial`, with the reasons listed. The values are sums over the known days.
   - `inProgressDays > 0` → `in_progress`.
   - `preLedgerDays > 0` → `pre_ledger`.
   - `afterUnknownDays > 0` → `after_first_unknown` [FC-F6].
   - For week and month, `periodFrom < context.from || periodTo > context.to` → `window_edge` [FC-F18].
   - `futureDays > 0` → `not_ended` (期間尚未結束): a custom range may end after today, and the tooltip's day count includes the days to come.
4. Otherwise → `complete`.

**Why `in_progress` is partial and not unknown.**
- The current cycle day is `in_progress` until its end-of-day marker; after 15:00 it is already the next trading day. Between the marker and 15:00 it is `closed`, so a period that is still running is held partial by its `future` days (`not_ended`) or by the window edge, never by `in_progress` alone.
- If it made the bucket unknown, the current week and month would never show a value.
- `partial` sums only the proven days, is drawn hatched-light and is labelled 部分, so it is never read as a full period.
- A pre-ledger day is not unknown (Owner decision 2026-10-20 item 1), but its period is "部分", as that decision requires.
- A known day after the first unknown day is 部分 under decision item 2, so a bucket of such days is partial even when every day in it is known.

### 3.3 Counted trades

```ts
export type TradeExclusion = "not_portfolio" | "open" | "partial" | "no_net" | "day_not_known" | "after_first_unknown";
export interface TradeSelection {
  counted: HistoricalTrade[];          // newest first, as served
  excluded: Record<TradeExclusion, number>;
  knownThrough: string | null;         // metrics.known_through_trading_date
  firstUnknown: string | null;
  loaded: number; total: number | null; capped: boolean; // capped: total !== null && total > loaded
}
export function countedTrades(trades: HistoricalTradesResponse, performance: HistoricalPerformanceResponse): TradeSelection;
```

A row is checked in this order, and the first failing test names its exclusion:
1. `source !== "portfolio_ledger"` → `not_portfolio` (legacy audit trips, observations, pre-ledger trades).
2. `lifecycle !== "closed"` → `open`.
3. `completeness !== "complete"` → `partial`.
4. `net_pnl_twd === null` → `no_net`. This is defensive and shown together with partial.
5. The `exit_trading_date` day in `performance.daily` is missing or does not have `dayKind === "known"` → `day_not_known`. This includes today's `in_progress` exits and trips on unknown days, which `/history/trades` still serves with `verified:true` (F5).
6. `knownThrough === null || exit_trading_date > knownThrough` → `after_first_unknown` [FC-F15, CT-F8].

With rule 6, the counted set is exactly the server's metrics prefix (F5). The distribution, the scatter, the summary's 完整交易 and the strategy totals therefore cover the same trades when the selection is not capped.

### 3.4 Histogram bins

```ts
export interface HistogramBin { from: number; to: number; count: number; kind: "loss" | "flat" | "profit" }
export function binWidth(values: number[]): number;
export function histogramBins(values: number[]): HistogramBin[];
/** Unique category label and tooltip range text [FC-F11, UX-R6]. */
export function binLabel(bin: HistogramBin): string;   // "−1,000～−500", "= 0", "+0～+500", "+500～+1,000"
export function binRange(bin: HistogramBin): string;   // "−1,000 ≤ 淨損益 < −500", "淨損益 = 0", "0 < 淨損益 < +500"
```

**Rule:** a fixed TWD width anchored at 0.
- `span = max(values ∪ {0}) − min(values ∪ {0})`.
- `width` is the smallest number in {1, 2, 5} × 10^k that is ≥ `span / 12`, and at least 100 TWD. 100 TWD is 10 TMF points, less than one model round-trip cost of 160. With `span === 0`, `width = 100`.
- A value `v < 0` goes to `[−⌈−v/width⌉·width, (−⌈−v/width⌉+1)·width)`, so −500 with width 500 lands in [−500, 0).
- A value `v > 0` goes to `[⌊v/width⌋·width, …)`. The first profit bin therefore holds 0 < v < width, and its label and range say so ("+0～+500", "0 < 淨損益 < +500").
- `v === 0` goes to one `flat` bin `{from:0, to:0}`, labelled "= 0". It is emitted only when there is a flat trade.
- Bins are contiguous from the lowest to the highest occupied bin. An empty bin in between has count 0: a true count among the counted trades, not missing evidence.

**Justification.**
- It is deterministic and integer-labelled, and the labels are unique.
- Every bin lies wholly on one side of 0, so profit red and loss green are exact and flat trades are never coloured as profit.
- There are at most about 14 bins. The category axis's automatic label interval keeps the labels from overlapping.
- With few Paper trades, Freedman–Diaconis is unstable: the IQR is often 0. FreqUI's `(max − min)·1.01/bins` gives NaN for equal values.

### 3.5 Per-strategy statistics

```ts
export const strategyKey = (id: string | null, version: string | null) => (id ?? "unknown") + "@" + (version ?? "");
export interface StrategyStats {
  key: string;
  trades: number | null; wins: number | null; losses: number | null; flats: number | null; // null when knownThrough is null [FC-F3]
  netPnlTwd: number | null;
  winRate: number | null; profitFactor: number | null; averageWinTwd: number | null; averageLossTwd: number | null;
  maxRealizedDrawdownTwd: number | null; lastExitDate: string | null;
  partial: boolean;                    // capped, or uncountedResults(excluded) > 0 for this strategy
  excluded: Record<TradeExclusion, number>;
}
export function strategyStats(selection: TradeSelection, performance: HistoricalPerformanceResponse): Map<string, StrategyStats>;
```

- **Totals** use `selection.counted`, which is already the known prefix. With a null `knownThrough`, every count and money value is null, never 0 [FC-F3].
- **Result** is by the sign of `net_pnl_twd`.
- **Profit factor** is Σwins / |Σlosses|, null without a loss.
- **Maximum realized drawdown** is taken over the known days of `performance.daily` with `trading_date <= knownThrough`, in order [CT-F8]. It is null when `knownThrough` is null.
  - A strategy's day net is the sum of its counted trades exiting that day.
  - A known day without its trade adds 0, which the day class proves.
  - The drawdown is the peak minus the running sum, with the peak starting at 0.
- `excluded` is per strategy, from the rows carrying its key. `excluded.not_portfolio` feeds the 舊 Paper／其他程式紀錄 count (§2.4).
- **Invariant (tested):** when `!selection.capped`, the sum of `netPnlTwd` over all strategies equals `metrics.net_realized_pnl_twd`. The sum of `trades` and the histogram's total count both equal `metrics.verified_trades`.

## 4. Chart options and ECharts registrations

**No new ECharts feature is registered.**
- Bars, the histogram (category bar), the scatter, area (`areaStyle`), bands (`markArea` on a bar series) and reference lines (two-point line series) all use registered features.
- `frontend/src/charts/echarts.ts`, its `ChartOption` union and `registeredEcharts` in `frontend/scripts/verify-dashboard-artifact.mjs:64-67` stay unchanged.
- `markLine`, `markPoint`, `visualMap` and `LabelLayout` would cost 3–30 KB each and buy nothing these widgets need. Bar labels are dropped instead of using `labelLayout` [UX-R5].
- Tooltips stay `renderMode:"richText"` through `tooltipFrame`. Every option sets `animation:false` and gives every series a stable `id`.
- The bundle is expected to stay well under 1.1 MB (current headroom 203 KB). The artifact check enforces this.

**`frame.ts` additions:**

```ts
/** Item tooltips (scatter, levels): trigger "item", no crosshair, same frame and richText. */
export function itemTooltipFrame(palette: ChartPalette, formatter: (params: unknown) => string): Tooltip;
/** A time axis on top whose labels are clocks for a span ≤ 2 days and MM/DD otherwise. */
export function timeTopAxis(palette: ChartPalette, from: number, to: number, gridIndex?: number): Axis;
```

**`options/pnl-trend.ts`** is rewritten in place (`recordedDays` stays). `pnlTrendOption(buckets: PnlBucket[], period: Period, palette): ChartOption`:
- **Axes.** The category x-axis holds `key`. Its labels are `MM/DD` for days, `MM/DD` of the Monday for weeks, and `YYYY/MM` for months. The right axis is net TWD. The left axis is the count, with `min: 0`.
- **Series `id:"net"`** is a bar.
  - A bucket with a value draws `{ value, itemStyle: { color: pnlColor(value) } }`.
  - A `partial` bucket adds `opacity: 0.45`, `borderType: "dashed"` and `borderColor` set to the same colour.
  - Every other status draws null.
  - There are no bar labels: the values are in the tooltip, the aria-label and the period table [UX-R5].
- **Bands** [CT-F2, ST-F5]. The **`net` bar series** carries the `markArea`, so each area spans whole category bands (F9).
  - Consecutive buckets with the same non-drawn status (`unknown`, `in_progress`, `pre_ledger`) merge into one area `[{ xAxis: firstKey }, { xAxis: lastKey }]` [UX-R5].
  - The fill is `palette.line` at 0.6.
  - The label is 未知 / 進行中 / 帳本前 (muted, 10 px, top). It is shown only when the run covers at least 3 buckets or the chart has at most 12 buckets. Otherwise the band is unlabelled, and the tooltip, aria-label and table name it.
- **Series `id:"count"`** is a scatter with `symbol:"rect"`, size 6, muted, opacity 0.6, on `yAxisIndex:1`, with `verifiedTrades` or null.
- **Tooltip (axis).**
  - The header is the day as `longDay`, a week as `YYYY/MM/DD–MM/DD`, or a month as `YYYY 年 M 月`.
  - 淨損益: `formatMoney`, or "— (無可靠資料)".
  - 完整交易筆數.
  - 已確認 {knownDays}/{total} 日.
  - One line per status or partial reason: 含無法確認日：{unknownReasons labels}; 今日進行中不計; 帳本開始前 {n} 日不計; 第一個未知日之後（部分）; 區間只含 {from}–{to}.
- `compactMedia()`, no zoom.
- **Wrapper.** `PnlTrendChart({ points, period, context })` gives the aria-label "每{日|週|月}淨損益，共 N 個期間：已確認 a、部分 b、未知 c；最近 {label} {status} {formatMoney}". The data-chart name stays `pnl-trend`.

**`options/model-equity.ts` (new).** `modelEquityOption(equity: PortfolioEquityResponse, palette): ChartOption` and `describeModelEquity(equity): string`:
- **Layout.** Two grids share a time axis with a linked axisPointer: equity on the top 64%, drawdown on the bottom 36%. `timeTopAxis` spans [first `at`, last `at`].
- **`id:"equity"`.** A line of `[ms(at), equity_twd]`. A `gap` point gives `[ms, null]`. `connectNulls:false`, `symbol:"none"`, colour `palette.price`.
- **`id:"capital"`.** A line with two points, `[first, 200000]` and `[last, 200000]`, dashed and muted, with the endLabel 模型資金 200,000.
- **`id:"drawdown"`** on grid 1: `[ms, drawdown_twd === null ? null : −drawdown_twd]`, with `areaStyle` and line in `palette.pnlDown`, y `max: 0` and `connectNulls:false`.
- **Tooltip (axis, snap).**
  - the time (`formatTime`)
  - 權益: `formatMoney(v, false)` plus the basis (`verified_snapshot` 帳戶快照 / `flat_realized` 空手·帳本已實現)
  - 回撤: `formatMoney(dd, false)` and `formatPercentValue(drawdown_pct)`
  - at a gap point: 漏觀測（斷線）
- No zoom. The aria-label names the window, the observation count, the end value with `end_status`, the window maximum drawdown with its status, and the gap count.

**`options/pnl-distribution.ts` (new).** `pnlDistributionOption(bins: HistogramBin[], palette): ChartOption`:
- The category x labels are `binLabel(bin)` (unique) [FC-F11, UX-R6].
- One bar series `id:"count"` with `barCategoryGap:"8%"`. Colours by `kind`: loss `pnlDown`, profit `pnlUp`, flat `muted`.
- The count axis has `minInterval:1`.
- Tooltip: `binRange(bin)` · n 筆 (share %).
- The aria-label gives the bin width, the counts of loss / flat / profit trades, and the largest bin.

**`options/trade-scatter.ts` (new).** `tradeScatterOption(trades: HistoricalTrade[], palette): ChartOption`:
- **Axes.** The time x-axis is `exit_at`. The value y-axis is `net_pnl_twd`.
- **Series.** Two scatter series, `id:"long"` (`symbol:"circle"`) and `id:"short"` (`symbol:"diamond"`), each `symbolSize` 9, with each item coloured `pnlColor(net)` [UX-R19].
- **Tooltip.** `itemTooltipFrame`: exit time · 策略 · 合約 · 多單/空單 · 淨損益 (signed) · 出場原因 label · 持有 {holding_trading_days} 日.
- A trade with a null `exit_at` is not drawn. The note counts it as 沒有出場時間.
- The aria-label gives the count, wins and losses, and the best and worst net.

**`options/trade-levels.ts` (new; used by `session-price-chart.tsx`).**

```ts
export interface LevelPin { at: number; price: number; kind: "entry_confirmed" | "entry_authorized" | "exit"; direction: 1 | -1 | null; points: number | null; netTwd: number | null; tradeId: string }
export interface StopMark { from: number; to: number | null; price: number; tradeId: string } // to null: a tick at `from` only
export interface TradeLevelsModel { pins: LevelPin[]; stops: StopMark[]; start: number; end: number }
export function tradeLevelsModel(trades: HistoricalTrade[], tradingDate: string): TradeLevelsModel;
export function tradeLevelsOption(model: TradeLevelsModel, palette: ChartPalette): ChartOption;
export function describeTradeLevels(model: TradeLevelsModel): string;
```

Only `portfolio_ledger` rows are used [FC-F7, ST-F13].
- **Entry pin.** Drawn when `entry_trading_date === tradingDate` and a time exists. The time is `entry_recorded_at` (kind `entry_confirmed`), else `entry_authorized_at` (kind `entry_authorized`). Its price is `entry_price_twd`.
- **Exit pin.** Drawn when `lifecycle==="closed"`, `exit_trading_date === tradingDate` and `exit_at` is set. Its price is `exit_price_twd`, and its points are `grossPoints(direction, entry, exit)`.
- **Stop.**
  - When both the trade's entry pin and its exit pin exist on this date, the stop is a segment at `stop_price_twd` from the entry pin to the exit pin.
  - When only one pin exists (a lot carried in, or still open), the stop is a short tick at that pin's time (`to: null`). No segment is extended to `start` or `end`.
- **There is no entry-price segment.** The entry price is given by its pin and tooltip only.
- `start`/`end` are the minimum and maximum pin time ∓ max(2% of the span, 30 minutes). They only frame the axis; nothing is drawn across them.

Option:
- **Pins.** Scatter series `entries-long` / `entries-short` (fill colours, `pin` symbol) and `exits`.
  - The exit label is `formatMoney(netTwd)`, coloured `pnlColor(netTwd)` on `palette.panel` with a border in the same colour, as in the trade table [UX-R20].
  - Gross points appear only in the tooltip as 毛 {±points} 點.
- **Stops.**
  - A stop segment is a line series with only its two endpoints set, in `warn`, dashed, with the endLabel 停損 {price}.
  - A stop tick is a scatter item with `symbol:"rect"`, `symbolSize:[14, 2]`, in `warn`, labelled 停損 {price}.
- **Tooltip.** `itemTooltipFrame`:
  - entry confirmed: 開倉確認 {clock} · 多單/空單 · {price} 點（成交時間未保存）
  - entry authorized: 授權時間 {clock}（非確認、非成交） · 多單/空單 · {price} 點 [FC-F7]
  - exit: 出場成交 {clock} · {price} 點 · 毛 {±points} 點 · 淨 {formatMoney(net)}
- No price line, no zoom, no session bands. Every line series has an endLabel.

## 5. Backend changes

### 5.1 Schema version: stays 2

Every contract change in 2b is additive or a route removal:
- new nullable fields `PositionView.mark_reason`, `PositionView.mark_captured_at` and `PositionView.mark_basis`;
- a new nullable field `PortfolioAccountView.unrealized_reason`;
- a new `unknown_fields` token `equity.end_after_now` (the arrays are unvalidated strings), with `change_twd`/`return_pct` null in that case (both are already nullable: `contract.ts:712`);
- `pnl.unrealized_mark` on a non-Portfolio withheld mark, an existing token;
- removal of the seven #119 routes, which are in neither the fixture nor any served frontend type;
- removal of `/history/operations` and its fixture section `historical_operations` once nothing calls it (§5.4).

No kept field is removed or renamed, no type changes, no existing enum gains a value, and no kept field changes meaning. So there is no v3 and no file rename.

Why the verifiers allow it:
- **Go.** `TestDashboardReadModelContractFixture` only requires the fixture's key set to equal the Go structs. Both are updated in the same stage, including the removed section.
- **Frontend validators.** They require the new keys (`required()`) and ignore extra ones. A tab built before the release receives responses with extra keys, validates them, and shows the old text until it reloads.
- **Fresh page loads.** A fresh page load always meets its own server, because the bundle is embedded in the same image (F11).

**Tabs left open** [CT-F12]. The validators stay strict, so both cases fail closed and nothing shows wrong data:
- **Across a release.** An old tab's Logs page calls `/history/operations` and gets 404. The page shows its read error, whose default action reloads the page and fetches the new bundle.
- **Across a rollback.** A new bundle meeting an old server fails validation on the positions and day reads (the missing `mark_*` / `unrealized_reason` keys). The page shows a read error and does not reload by itself, because `schema_version` is still 2. The Owner reloads the tab (§8.2).

### 5.2 Issue #128

#### 5.2.1 Item 1: reason, capture time and basis for a withheld mark

**`internal/dashboard/mark_status.go`.**
- Replace `markStatus`, `markForDate` and `closedSessionMark` with classifiers that also return a reason. Following "replaced means deleted", no wrappers stay.
- Callers to update: `history.go:199`, `portfolio_positions.go:133`, `reader.go:847`, `reader.go:1108` (`pnl()`) [CT-F9], `round_trips_test.go:229` and `mark_status_test.go`.

```go
type markReason string

const (
	markReasonNone            markReason = ""
	markReasonPending         markReason = "pending_order"
	markReasonNoSnapshot      markReason = "no_snapshot"
	markReasonAfterNow        markReason = "snapshot_after_now"
	markReasonCalendar        markReason = "calendar_unavailable"
	markReasonStale           markReason = "snapshot_stale"
	markReasonCloseNotCovered markReason = "session_close_not_covered"
)

// markClassify is markStatus with the reason a value is withheld; known,
// zero_flat and last_session_mark have no reason.
func markClassify(now time.Time, calendars *calendarSet, lots int, pending bool, snapshot *multidaypaper.AccountSnapshot) (markState, markReason) {
	switch {
	case pending:
		return markUnknown, markReasonPending
	case lots == 0:
		return markZeroFlat, markReasonNone
	case snapshot == nil || snapshot.CapturedAt.IsZero():
		return markUnknown, markReasonNoSnapshot
	case calendars == nil || now.IsZero():
		return markUnknown, markReasonCalendar
	case snapshot.CapturedAt.After(now):
		return markUnknown, markReasonAfterNow
	}
	session, _, err := calendars.sessionAt(now)
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	if session == "" {
		return closedSessionClassify(calendars, snapshot.CapturedAt, now)
	}
	capturedIn, _, err := calendars.sessionAt(snapshot.CapturedAt)
	if err != nil {
		return markUnknown, markReasonCalendar
	}
	if age := now.Sub(snapshot.CapturedAt); capturedIn != "" && age >= 0 && age <= markFreshness {
		return markKnown, markReasonNone
	}
	return markStale, markReasonStale
}
// closedSessionClassify: innerPollOverlap error → (unknown, calendar);
// missed > markFreshness → (stale, session_close_not_covered); else (last_session_mark, "").
// markClassifyForDate: as markForDate, with pending → pending_order, lots 0 →
// zero_flat, nil or zero snapshot → no_snapshot, nil calendars → calendar_unavailable,
// a parse or window error → calendar_unavailable, then closedSessionClassify against
// the day session's CloseAt.
```

The states returned are identical to today's for every input. The current `mark_status_test.go` tables keep their expected state and gain a reason column.

**`reader.go`.**
- `positionEvidence` (`:1918-1936`) gains `markReason markReason`, `markCapturedAt *time.Time` and `markBasis string`.
- `portfolioMark` (`:842-848`) returns `(markState, markReason, bool)`.
- `withPortfolioMark` (`:853-861`) stores the reason when it withholds.
- `portfolioPosition` (`portfolio_projection.go:431-436`) behaves differently for held and flat books [FC-F9]:
  - When lots are held and `account != nil && !account.CapturedAt.IsZero()`, it sets `markCapturedAt = &account.CapturedAt` and `markBasis = "account_snapshot"`.
  - A flat book leaves both unset (null): its 0 is proven by the ledger, not by a snapshot.
- `as_of` keeps its meaning: the evidence time of this position.

**`types.go` `PositionView` (`:550-562`)** gains, after `AsOf`:

```go
	MarkReason     *string    `json:"mark_reason"`      // null unless the unrealized value is withheld
	MarkCapturedAt *time.Time `json:"mark_captured_at"` // the time of the mark that prices a held book; null when flat or unknown
	MarkBasis      *string    `json:"mark_basis"`       // "account_snapshot" | "observation"; null exactly when mark_captured_at is null
```

All three are filled in `positionView()` (`reader.go:877-891`). `position.unrealized_mark` stays as the generic withheld token.

**`types_portfolio.go` `PortfolioAccountView` (`:87-97`)** gains `` UnrealizedReason *string `json:"unrealized_reason"` `` from the same `markClassify` call (`portfolio_positions.go:133`). It is null in two cases:
- the value is known;
- the mark was never classified (Live, untrusted, unavailable). Those causes are in `status_reasons`.

**`frontend/src/types.ts`.**
- `PositionView` gains `mark_reason: Nullable<MarkReason>`, `mark_captured_at: Nullable<string>` and `mark_basis: Nullable<MarkBasis>`.
- The positions `account` gains `unrealized_reason: Nullable<MarkReason>`.

**`frontend/src/contract.ts`.**
- `position()` (`:166-182`) checks the three new fields:
  - `mark_reason` with a nullable `oneOf` of the six values;
  - `mark_captured_at` with `nullableString`;
  - `mark_basis` with a nullable `oneOf` of the two values.
- It fails when `mark_reason !== null && unrealized_pnl_twd !== null`, or when exactly one of `mark_captured_at` / `mark_basis` is null.
- The positions validator (`:670-687`) checks `account.unrealized_reason` and its consistency with `unrealized_status`:
  - `known` / `zero_flat` / `last_session_mark` → null;
  - `stale` → `snapshot_stale` or `session_close_not_covered`;
  - `unknown` → null or one of `pending_order`, `no_snapshot`, `snapshot_after_now`, `calendar_unavailable`.
- A new pure test feeds each inconsistent combination and expects a throw, and feeds every valid combination and expects none [ST-F12]. A wrong rule would otherwise turn valid production responses into page errors.

**Fixture `frontend/contract/dashboard-read-model-v2.json`.**
- Every `PositionView` (`historical_day.today.position`, `.position.position`, `.session.position`, about lines 81/116/123/408) gets the classifier's values:
  - a flat position: `"mark_reason": null`, `"mark_captured_at": null`, `"mark_basis": null`;
  - a held Portfolio position: its account capture and `"account_snapshot"`.
- `portfolio_positions.account` gets `"unrealized_reason": null`.
- In `portfolio_positions_cases`, the pending case gets `"pending_order"` and the untrusted case `null`.
- `contract_fixture_test.go` additionally requires the pending case's `unrealized_reason == "pending_order"`.

**v1 golden** [CT-F1, FC-F12, ST-F1]. After Stage 1 the golden compares `/history/day` sub-objects, which carry `PositionView`. Stage 2 therefore edits `testdata/v1-golden/{full,no_ledger}.json` (by script, not by regenerating) to add the three keys to every stored position:
- **Flat dates:** all null.
- **`full` 2026-09-21 held lot:** `mark_reason` null, `mark_captured_at` `"2026-09-21T13:42:59+08:00"`, `mark_basis` `"account_snapshot"`.
- **`full` 2026-09-22 and 2026-09-23:** the reader runs at 2026-09-22 14:30, outside every session, and the polls to the close are missing. The withheld lot gets `mark_reason` `"session_close_not_covered"`, `mark_captured_at` `"2026-09-22T09:59:59+08:00"` and `mark_basis` `"account_snapshot"`. `v1GoldenCorrections` sets these next to its existing `as_of` correction.

**Frontend text** (`trade-detail.tsx`, `trading-details.tsx`).
- `unrealizedFact` uses `markReasonText(position.mark_reason, position.mark_captured_at, position.mark_basis)`.
  - When the value is known, its note is `markTimeNote(mark_captured_at, mark_basis)`, or nothing when null.
  - When `mark_reason` is null and the value is null, it reads "—".
  - The old fallback text "沒有涵蓋目前部位的帳戶 Snapshot" is deleted.
- `holdingDuration` caps its end at `Math.min(as_of ?? now, now)`.

**Docs:** `docs/dashboard/read-model-v2.md:164-176` and `:236-243` describe the three fields, the basis rule and the reason enum.

#### 5.2.2 Item 2: freshness of non-Portfolio positions (apply the rule)

Unreachability cannot be proven: the Owner-launched Trial (`paper-day session`) writes `broker.position_poll` rows into the same store (F12). Add to `reader.go`, next to `withPortfolioMark`:

```go
// withObservationMark withholds a non-Portfolio position's unrealized P&L and
// mark price when its own observation time is not a known mark for the
// requested date under the Portfolio rule; as in that rule the pending order
// comes first, so a flat observation while an order of its cycle may still
// fill is withheld as pending_order (amended after the final review, GO-1).
func (d dashboardData) withObservationMark(p positionEvidence) positionEvidence {
	if !p.known {
		return p
	}
	pending := d.agent.orderPending(p.cycleID)
	if p.contracts == 0 {
		if pending { /* unrealized, current price nil; unverified; markUnknown; pending_order */ }
		return p
	}
	var snapshot *multidaypaper.AccountSnapshot
	if p.asOf != nil {
		snapshot = &multidaypaper.AccountSnapshot{CapturedAt: *p.asOf}
		p.markCapturedAt, p.markBasis = p.asOf, "observation"
	}
	lots := p.contracts
	if lots < 0 {
		lots = -lots
	}
	state, reason := markClassifyForDate(d.tradingDate, d.currentDay, d.now, d.calendars, lots, false, snapshot)
	if markValueKnown(state) {
		return p
	}
	p.unrealized, p.currentPrice, p.verified, p.markUnknown, p.markReason = nil, nil, false, true, reason
	return p
}
```

- It is applied in `choosePosition` (`reader.go:795-835`) to the audit candidates (`:797-801`) and to the non-Portfolio agent candidates (the `else` of `:804-806`).
- `markClassify` reads only `CapturedAt`, so the synthetic snapshot is enough. Agent polls run every 60 s against a 180 s freshness window.
- Nulling `currentPrice` also nulls the session's `distance_to_stop_points` (`session.go:36-37`), so 最近價格 and 距停損 never show a stale observation as current [CT-F11].
- **`pnl()`** [FC-F10] (`reader.go:1053-1060`). When `d.position.markUnknown` is set and the Portfolio branch (`:1083`) does not apply:
  - append `pnl.unrealized_mark`;
  - set `evidenceStatus` to `partial`;
  - set the message to 本日已實現已核對，但部位的未實現損益無法確認.

  Today net is already null in this case. The left column then shows a warning, not a green 核對 next to "—".

Contract: nothing beyond §5.2.1.

#### 5.2.3 Item 3: random `event_id`

`log_allowlist.go` adds, next to `logSHA256Pattern` (`:26`):

```go
// operationlog.newID: 16 random bytes in hex; the night diagnostic's batch id. Like a
// SHA-256 digest, random hex names no account, so the 12-digit AWS guard does not apply.
logEventIDPattern           = regexp.MustCompile(`^[0-9a-f]{32}$`)
logDiagnosticEventIDPattern = regexp.MustCompile(`^agent-paper-stage-[0-9a-f]{32}$`)

func logEventID(value string) bool {
	return logEventIDPattern.MatchString(value) || logDiagnosticEventIDPattern.MatchString(value) || logIdentifier(value)
}
```

- `logs.go:201` uses `logEventID`. `cycle_id`, `component`, `stage` and `error_code` keep `logIdentifier`.
- The sentence at `read-model-v2.md:293-294` is replaced with the exemption.
- Contract: nothing.

#### 5.2.4 Item 4: end snapshot after now

In `equityTrace` (`portfolio_equity.go:489-531`):
- `traceResult` (`:380`) gains `endAfterNow bool`.
- Before the trailing-gap case comes `case exposedAfterLast && !s.now.IsZero() && lastAt.After(s.now): result.endAfterNow = true`.
- The end switch puts `case result.endAfterNow:` first. It sets `summary.EndStatus = equityEndUnknown` and `summary.ChangeTWD, summary.ReturnPct = nil, nil` [FC-F5], so `CurrentDrawdownTWD` stays nil.

In `PortfolioEquity` (`:163-209`):
- `trace.endAfterNow` appends `equity.end_after_now` and sets `partial`.
- `end_equity_twd`/`end_at` stay the recorded point, so the UI can name the time. The UI does not call it current (§2.1).
- A flat book whose last row is after now keeps today's result. This mirrors `markClassify`, where `zero_flat` comes first.
- The token is added to the docs (`read-model-v2.md:246-262`).

The pending-order difference (equity `current`, positions `unknown`) predates this issue and stays as it is (§8.4).

#### 5.2.5 Item 5: test writer busy timeout (test-only)

`appendOperationEvents` (`history_test.go:300-311`) is rewritten:
1. If the file does not exist, create the schema once with `operationlog.OpenSQLite` and `Close` it. No reader can hold a file that does not exist yet.
2. Open with `openTestWriter(path)` (`evidence_cache_test.go:79`). Its busy timeout of 10,000 ms is set in the DSN, before any statement.
3. In one transaction, insert `operationlog.Normalize(event)` for each event, with the same columns and formats as `writeLoop` (`operationlog.go:283-296`): `event_id, mode, trading_date, cycle_id, component, stage, status, error_code (NULL when empty), occurred_at RFC3339, duration_ms, replay, details_json`.
4. Skip an event that `Normalize` rejects, as `Record` does, so existing tests keep their meaning. `Normalize` also redacts, as `Record` does.

**Deterministic test** [ST-F14]. `TestAppendOperationEventsWaitsForWriter`:
- A second connection holds `BEGIN IMMEDIATE` on the Operation Log for 2 s, longer than the old helper's 1,000 ms busy timeout.
- Meanwhile `appendOperationEvents` runs. It must wait and succeed, and the events must be readable afterwards.
- The test fails against the old helper and passes with the new one.
- The `-race -count=8` run stays as extra evidence for the `SQLITE_BUSY_RECOVERY` (261) case, which a test cannot force deterministically.

The `internal/operationlog` pragma order is a Runtime write path, so its fix is issue §8.4(1).

### 5.3 Issue #119: deletions

**Production code.**

| File | Delete |
|---|---|
| `internal/dashboard/handler.go` | the cases `/today`, `/position`, `/trades`, `/pnl`, `/timeline`, `/system-status` (`:59-81`) and `/history/bounds` (`:89-91`); `parseLimit` (`:317-326`). `tradingDate` moves inside the `/paper/session` case |
| `internal/dashboard/types.go` | `Query` (`:52-61`); `HistoryBounds` in `HistoricalQuery` (`:67`); `HistoryBoundsResponse` (`:158-162`); `TradesResponse` (`:588-592`). `DashboardReadModel` (`:75-83`) embeds only `HistoricalQuery` (plus the existing optional interfaces), and its comment is rewritten |
| `internal/dashboard/reader.go` | `Today`, `Position`, `Trades`, `PNL`, `Timeline`, `SystemStatus` (`:211-350`); `load`, `loadDetail`, `loadDay` (`:419-466`); `dashboardData.trades()` (`:894-953`); `dashboardData.calendarUnavailable` (`:414`) and its meta branch (`:688-690`) [ST-F10] |
| `internal/dashboard/evidence_source.go`, `evidence_ondemand.go` | `dailySource.detail` (`evidence_ondemand.go:296-319`). `detail` moves out of the shared source interface (`evidence_source.go:30`) into a `detailSource` interface that only the historical `generationSource` implements. `detailForDate` on a snapshot without one returns an internal error, which no route can reach and a unit test pins [ST-F9] |
| `internal/dashboard/lazy_reader.go` | the seven passthroughs (`:123-177`) |
| `internal/dashboard/history.go` | `HistoryBounds` (`:41-57`), `evidenceSources` (`:801-814`), `boundsMeta` (`:816-840`); the comment at `:552-553` is rewritten |
| `internal/dashboard/evidence_probe.go:146` | comment |
| `frontend/src/types.ts` | `TradeView`, `TradesResponse` (`:201-221`) |
| `docs/dashboard/read-model-v2.md` | `:90-91` and `:143-181` become a description of `/history/day` and its views; `/history/bounds` is dropped at `:185`; `:203` |

**Kept:**
- the response types nested in `HistoricalDayResponse`;
- `composeDailyViews` and all daily helpers;
- the daily acquisition path, which `/portfolio/positions` and `/status` use (without `detail`);
- Go `TradeView` (internal).

`/history/day` behaviour does not change. With an empty date it still resolves through `resolveTradingDate`; the frontend always sends an explicit date (`api.ts` `loadDay`).

**Tests.**
- **`v1_golden_test.go` and `testdata/v1-golden/{full,no_ledger}.json`** [ST-F2]:
  - Re-key the stored bodies by script, without regenerating any value. `/today?trading_date=D`, `/position?trading_date=D`, `/timeline?trading_date=D` and `/system-status?trading_date=D` become `/history/day?trading_date=D#today`, `#position`, `#timeline` and `#system_status`.
  - Drop the `/history/bounds` and `/trades?…` keys.
  - The test serves `/history/day?trading_date=D` once per date and compares each sub-object.
  - Keep `/history/operations` until Stage 7.
  - Delete the `/trades` normalizer branch (`:114-125`) and re-key `v1GoldenCorrections` (`:147-160`).
  - `system_status` is compared too (it was first left out, which dropped every check of `pnl_observation_unavailable` but 09-22; restored after the final review, GO-2). `/history/day` reads Operation Log mode-mismatch warnings from the whole history (F13), so `v1GoldenCorrections` adds `operation_log_mode_mismatch` to every day's reasons (a warning), and `pnl_observation_unavailable` on the full fixture's 09-22, whose held lot loses its mark.
- **`history_test.go`:**
  - delete `TestDailyAndHistoricalDayShareOneEvidenceProjection` (`:123-160`);
  - move `TestHistoricalModeIsolation` (`:58-63`, `:244-252`) to `HistoricalPerformance(range=all)` `AvailableFrom`/`AvailableTo`;
  - add `TestRemovedRoutesAreNotFound`.
- **Warm-up and probe call sites:**
  - These files move to a test-only helper `warmEvidence(t, r)`:
    - `evidence_cache_test.go` (about 45; `historyBoundsUnknown` `:419-426`; `:451`; `:1075,1239,1294,1511`);
    - `evidence_failure_test.go` (`:27` `reviewTargets`, `:535` and about 22 more);
    - `evidence_derived_test.go` (`:458,463` and about 19);
    - `history_equivalence_test.go` (`:160,213,229,232,267-273,369-380`);
    - `status_test.go` (`:32,372,400`);
    - `home_load_test.go` (`:40,299-302,358,443-452`);
    - `lazy_reader_test.go` (`:30,58`).
  - `warmEvidence` runs `r.HistoricalTrades(ctx, HistoryRequest{Range: HistoryRangeAll, Limit: 1})`, which is as cheap as bounds was.
  - Date-specific checks move to `/history/day?trading_date=D` or `/portfolio/positions`. The fixture clock is 2026-09-22, so `/today?trading_date=2026-09-22` is the same daily acquisition.
  - Tests that exercised only the daily `detail` path move to the historical path or are deleted.
- **Rewritten against `HistoricalDay(ctx, D)`** and its `.Today`, `.Position`, `.PNL`, `.Timeline`, `.System`:
  - `reader_test.go` `:177`, `:239`, `:286` (bounds becomes an `AvailableFrom == AvailableTo` check), `:339`, `:371`, `:397`, `:541`;
  - `:214-220` asserts the audit round trip in `day.Trades.Trades`;
  - `:568-597` moves to `/history/day?…&mode=live`;
  - `fakeQuery` (`:609-628`) counts `HistoricalDay` calls;
  - `:803` `var _ Query = (*Reader)(nil)` is deleted [CT-F9].
- **`app_test.go`** `:45,187-205`: `/api/history/day…` decoding `HistoricalDayResponse`.
- **`round_trips_test.go`:** delete `:57-65`; `:217-288` use `.PNL` of `HistoricalDay`.
- **`portfolio_positions_test.go`** `:304-318`: drop the `/today` and `/position` views.
- **`performance_days_test.go:330`:** the `Today(ctx, "")` assertion of `trading_date.calendar_unavailable` moves to `PortfolioPositions(ctx)` on the same reader, which reports the same token (`portfolio_positions.go:49-58`). The named-range assertion stays.
- **`projection_cache_test.go`** `:53,58,72`: `AvailableTo` and the performance meta.
- **`cmd/quant-cloud-runtime/portfolio_cli_lifecycle_test.go:194-222`:** `assertDashboardFault` uses `r.HistoricalDay(ctx, date)` and its `.Today.Status`, `.Today.Position`, `.Timeline.Events`. This triggers the Paper Day Check workflow. The file is classified `documentation_or_test`.

**Verification grep** [CT-F5, ST-F2]. It excludes `.claude/worktrees` (through `--exclude-dir=.claude`), `node_modules` and the built `web/` assets. The patterns match the removed names exactly:
- `TradesResponse` is word-bounded, so `HistoricalTradesResponse` does not match.
- A route path must start after a quote, backtick or space, so `/history/trades`, `/portfolio/positions` and `#/trades` do not match.
- A route path must end before a character that cannot continue a name (`-`, a letter, a digit or `_`), so the Playwright class regexes `/pnl-down/`, `/pnl-up/` and `/pnl-flat/` do not match. `\b` alone lets them through.

```
grep -rnE '\bHistoryBounds(Response)?\b|/history/bounds|(^|[^A-Za-z])TradesResponse\b|\bparseLimit\b|(^|[^A-Za-z0-9_/#-])/(today|position|trades|pnl|timeline|system-status)([^-A-Za-z0-9_]|$)' \
  --exclude-dir=.claude --exclude-dir=node_modules --exclude-dir=web \
  internal cmd frontend/src frontend/preview frontend/tests frontend/contract docs scripts
```

After Stage 1, its only matches are the literal paths in `TestRemovedRoutesAreNotFound`. Stage 7 extends the pattern (§5.4).

### 5.4 `/history/operations`: deleted after the Logs switch (Stage 7)

The Logs page was its only caller (F17). CLAUDE.md 取代即刪除 and issue #119's own rule (delete routes the frontend never calls) both apply [FC-F13, CT-F6, ST-F4].

| Area | Delete |
|---|---|
| Go | the `/history/operations` handler case, `HistoricalOperations` and its projection helpers in `history.go`, `HistoricalOperationsResponse` and its nested types in `types.go`, and the `lazy_reader.go` passthrough |
| Go tests | the operations targets in `v1_golden_test.go` and both golden JSON files; the uses in `evidence_cache_test.go`, `evidence_derived_test.go`, `evidence_failure_test.go`, `evidence_reference_test.go`, `history_equivalence_test.go`, `history_load_test.go`, `home_load_test.go` and `reader_test.go`; the `historical_operations` checks in `contract_fixture_test.go` |
| Contract | the `historical_operations` section of `frontend/contract/dashboard-read-model-v2.json` and its assert in `verify-dashboard-contract.ts` |
| Frontend | `assertHistoricalOperationsResponse` and its helpers in `contract.ts`; `HistoricalOperation(s)Response` in `types.ts`; the preview route and `assertWorld` entry (`preview/plugin.ts:89,116`) and the builders in `preview/portfolio.ts` and `preview/world.ts` |
| Docs | `docs/dashboard/web-v1.md:153`, `docs/dashboard/read-model-v2.md:186` |

`TestRemovedRoutesAreNotFound` gains `/history/operations`. The verification grep gains these patterns:

```
\bHistoricalOperations?(Response)?\b|/history/operations|\bloadOperations\b|\buseLogsData\b|historical_operations
```

If the Phase 2a load test (`AIQL_DASHBOARD_LOAD=1`, `history_load_test.go`) is rerun, its minute burst uses `/logs?limit=200` in place of `/history/operations`.

### 5.5 No other Go changes

Every Phase 2b widget is fed by existing fields:

| Widget | Source |
|---|---|
| Bars, cumulative, distribution, scatter, strategies | `/history/performance` + `/history/trades` (§3) |
| Equity | `/portfolio/equity` |
| Positions | `/portfolio/positions` + #128 `unrealized_reason` |
| Runtime | `/status` |
| Logs | `/logs` |
| Trade levels | `/history/day.trades` |

One new Go **test** produces data for the client aggregation [ST-F6] (§6.4).

Changing `/history/strategies` to the Owner rules would change field meanings (a v3 bump). The client-side `strategyStats` gives the same result, bound to Go by that test, so the server change is deferred to issue §8.4(2).

## 6. Preview scenarios, fixtures and tests

### 6.1 Preview (`frontend/preview/`)

**Fixes** (`portfolio.ts`):
- `previewPositions` [FC-F16, CT-F13]:
  - `realized_pnl_twd` is the sum of `net_pnl_twd` over all closed `portfolio_ledger` trips in the world's ledger, as the server's ledger state does. It is never null for a trusted ledger.
  - `verified_equity_twd = floor(200000 + realized + unrealized)`, the same base as `previewEquity`.
  - Null applies only to untrusted or unavailable books.
- Fill `account.unrealized_reason` (null when known or zero_flat).
- `previewStatus` synthesizes three commands from the scenario clock, all `exit_ok`, with `last_outcome` `opened` / `no_action`:
  - `paper-portfolio.open` at 08:47;
  - `paper-portfolio.poll-risk` at clock − 30 s (13:42 for closed scenarios);
  - `paper-portfolio.finalize` at 13:45 when the clock is past it.

  The existing `paper-day.*` items stay.
- The PositionView builders get `mark_reason: null` and the classifier's `mark_captured_at`/`mark_basis` (null when flat):
  - `history.ts:254-260`;
  - `scenarios.ts:94,139-141`;
  - `world.ts:381` (the empty day) [ST-F1].

  Re-grep every `PositionView` literal before fixing the Stage 2 write set.

**`world.ts` `createWorld` options** gain:
- `ledgerStart?: string` (default `2026-07-06`);
- `portfolio?: { positions?(r): PortfolioPositionsResponse; equity?(r, query): PortfolioEquityResponse; status?(r): StatusResponse; logs?(r, limit, before, date): LogsResponse }`, post-processors applied to the generated responses.

**New scenarios.** They go in `scenarios.ts` (`scenarios`, `clocks`) and `plugin.ts` (`scenarioLabels`), with builders in the new `preview/degraded.ts`.

| Scenario | Clock | What it serves |
|---|---|---|
| `unknown-day` | 14:00 | completed history with `ledgerStart = "2026-07-08"` (see below) |
| `degraded` | 10:30:00 | holding history plus a pending Close for the multi-day lot, with degraded positions, equity, status and logs (see below) |
| `stopped` | 14:00 | every route except `/api/status` returns 503 `{"error":"dashboard_unavailable"}`. Status has the `LazyReader.Status` fallback shape with an empty cache (see below). This is today's production fact |
| `stopped-cache` [FC-F17] | 14:00 | as `stopped`, but the cache still holds the Operation Log generation: `operation_log:"available"`, `commands.status:"available"` with the `holding` command items, `runtime_db:"unavailable"`, `cache.state:"warm"` |

`unknown-day` serves:
- 07-06 and 07-07 as `pre_ledger` days with evidence, so the week of 07-06 is partial;
- the 2026-08-12 record set to evidence `unknown` / `day_not_closed`. Its week and August are UNKNOWN, the cascade sets `first_unknown_trading_date`, its trip is `day_not_known`, and later trips are `after_first_unknown`. The week of 08-17 is `partial` (`after_first_unknown`);
- `session.price_series = []` on 2026-08-25, so `#/day/2026-08-25` draws `trade-levels`.

`degraded` serves:
- **Positions:** `status:"unknown"`, `pending_order`, `account.unrealized_status:"unknown"`, `unrealized_reason:"pending_order"`.
- **Equity:** 2 gap points, `missed_gap_count:2`, `max_drawdown_status:"lower_bound"`, `end_status:"stale"`, `current_drawdown_twd:null`.
- **Status:** `paper-portfolio.open` `exit_failed`/`action_failed` at 08:47, then `paper-portfolio.poll-risk` `exit_ok` at 10:29:30 (R1); alerts `[warning paper_poll_failed delivered, critical … failed]` with `recorded_total:2`.
- **Logs:** the newest page has `scan_truncated:true`, an invalid row (`event_id:null`, `invalid_fields:["event_id"]`), one `allowlisted` details row, one `omitted_size`, one `invalid_json`, one row with `duration_ms`, and `mode_mismatch_rows:3`.

`stopped` status shape:
- `runtime_db:"unavailable"` and `operation_log:"unavailable"`;
- `ledger.status:"unavailable"` with `runtime_db_unavailable`;
- `commands.status:"unavailable"` and `items:[]`;
- `alerts.status:"unavailable"`;
- `cache.state:"empty"` and `data_status:"partial"`.

**`assertWorld`** (`plugin.ts:106-128`) also covers:
- equity `1m`/`3m`/`ytd` and custom D..D;
- trades `limit=500`;
- logs `(200)`, `(200, next_before)` and `(200, undefined, date)`;
- the new scenarios (`stopped` and `stopped-cache` assert only their status).

`frontend/README.md` lists the scenarios. The fixture-leak markers stay out of `src/`.

### 6.2 Pure tests (Playwright `ui` project, no navigation)

**`frontend/tests/aggregate.spec.ts` (new).**
- **`dayKind`** for all seven `day_evidence` values; a pre-ledger day with and without evidence; and a known day after the cascade (`data_status` partial, kind `known`, `afterFirstUnknown` true).
- **`weekStart`** for Monday, Friday and across New Year (2026-12-31 → 2026-12-28); **`bucketKey`** for months.
- **`pnlBuckets`:**
  - a week with one unknown day → `unknown`, null values, its reasons listed;
  - a week with known days and today `in_progress` → `partial` [`in_progress`], the sum of the known days;
  - a new week holding only `in_progress` → `in_progress`, null;
  - a week of pre-ledger days only → `pre_ledger`;
  - a week of known days after the first unknown → `partial` [`after_first_unknown`] [FC-F6];
  - a 7d window starting on a Wednesday → the first week is `partial` [`window_edge`], and a 1m window starting mid-month gives the same for its first month [FC-F18];
  - `idle_flat` adds 0;
  - `future` is omitted;
  - the month rule;
  - a day period equal to `recordedDays`.
- **`countedTrades`:** one row per exclusion in the documented order, including `after_first_unknown` and the null-`knownThrough` case; `capped`.
- **`binWidth`/`histogramBins`/`binLabel`:**
  - equal values (width 100, no NaN);
  - −500 with width 500 → [−500, 0);
  - 0 in its own flat bin, labelled "= 0";
  - the first profit bin labelled "+0～+…";
  - all labels unique [FC-F11, UX-R6];
  - no bin straddles 0;
  - contiguous empty bins count 0;
  - ≤ 14 bins for random input (seeded).
- **`strategyStats`:**
  - all counts and money null when `knownThrough` is null [FC-F3];
  - `partial` when capped or after the first unknown;
  - profit factor null without losses;
  - drawdown only over days ≤ `knownThrough` [CT-F8];
  - the **reconciliation invariant** on two inputs [ST-F6]:
    - **(a)** the Go-produced `frontend/tests/fixtures/go-history.json` (§6.4);
    - **(b)** `scenarioWorld("completed")` and `"unknown-day"` (imported from `../preview/scenarios`).

    It asserts that Σ net = `metrics.net_realized_pnl_twd` and that Σ trades = the histogram count = `metrics.verified_trades`.
- **`joinLogPages`:** one new row and a full page of new rows kept, one row more reset, two ticks in a row, the tail bound under a 交易日 filter, an unavailable newest page, dedupe, ascending order.
- **`pickRuntimeCommand`/`runtimeSummary`** [FC-F1, UX-R1, UX-R2, FC-F17]:
  - loading, failed, `not_configured`, `unavailable`, no portfolio item;
  - each `last_process_result`;
  - a stale date (MM/DD in `short`, the full date in `line`);
  - a failed `open` followed by an `exit_ok` `poll-risk` → 失敗 wins;
  - an unfinished run whose earlier terminal is older than another stage's terminal → ranked by its start, printed with its start;
  - an unfinished run with no earlier terminal;
  - an in-flight run 2 minutes old → 已開始, and 12 minutes old → 未見結束;
  - `runtime_db:"unavailable"` with available commands → the cache sentence in `line` and `detail`.
- **`markReasonText`/`markTimeNote`:** every reason with each basis, and a null `capturedAt`.

**`frontend/tests/contract.spec.ts` (new)** [ST-F12]. `contract.ts` rejects each inconsistent `mark_reason`/`mark_captured_at`/`mark_basis` and `unrealized_reason`/`unrealized_status` combination, and accepts every valid one.

**`frontend/tests/chart-options.spec.ts` (extend).**
- **`pnlTrendOption`:**
  - per-item colours equal `pnlUp`/`pnlDown`/`muted`;
  - an unknown bucket's data is null;
  - consecutive unknown buckets give one `markArea` entry on the `net` series;
  - a partial bucket has `opacity 0.45` and a dashed border;
  - there are no series labels;
  - the tooltip text for each status and partial reason;
  - **a rendered band check** [CT-F2, ST-F5]. The option is rendered through ECharts SSR (`init(null, null, { renderer: "svg", ssr: true, width: 400, height: 300 })`, with the test registering `SVGRenderer` itself). It asserts that the band's polygon width equals one category width ±1 px.
- **`modelEquityOption`:**
  - a gap gives null in both series;
  - drawdown values ≤ 0 in `pnlDown`;
  - the capital line at 200000;
  - tooltip text at a gap and at a point;
  - no `dataZoom`.
- **`pnlDistributionOption`:** colours by kind; unique labels; tooltip ranges and shares.
- **`tradeScatterOption`:** `long` uses circle and `short` uses diamond; colour by sign; no `triangle` symbol; `tooltip.trigger === "item"`.
- **`tradeLevelsModel`/`Option`** [FC-F7, ST-F13, UX-R20]:
  - an entry pin uses `entry_recorded_at`, else `entry_authorized_at`, with the authorized tooltip wording;
  - an exit uses `exit_at`, and its label is the net TWD in `pnlColor(net)`;
  - a carried-in lot has no entry pin and a stop tick only;
  - a stop segment exists only when both pins exist;
  - no series id `entry-level` exists;
  - every line series has an `endLabel`;
  - no line series has more than two non-null points;
  - no price series exists.

### 6.3 UI tests

**`frontend/tests/performance.spec.ts` (new).** The performance test in `pages.spec.ts:41-94` moves here, rewritten.
- **Layout at 1440 px.**
  - The left column sections are `[performance-summary, closed-trades, trade-scatter, periods]`, and the right are `[pnl-trend, cumulative, equity, distribution]`.
  - Heights: 400/500/300/≥300 on the left and 300/300/≥400/300 on the right.
  - Both column bottoms are within 1 px, and the ratio is 8:4.
  - The summary body does not scroll (`scrollHeight <= clientHeight`) [UX-R4].
- **Toggle.**
  - 日/週/月 are buttons with `aria-pressed`. 週 gives 8 buckets on `holding` all, and the period table switches to 8 bucket rows [UX-R10].
  - The aria-label counts.
  - `unknown-day` 週 and 月 show 未知 in the aria-label and no bar for 2026-08-10–08-14.
  - The week of 07-06 is 部分, and the week of 08-17 shows 部分（第一個未知日之後） in the table [FC-F6].
  - In the period band, the canvas pixels inside the 2026-08-10 week differ from an empty bucket's [ST-F5].
- **Equity.**
  - `holding` draws a canvas. The summary shows 模型權益（期末）, 區間模型報酬 (signed, red), 本區間最大回撤 and 目前回撤 values.
  - `degraded`: 本區間最大回撤 starts with "至少", 目前回撤 is "—" with 之後漏觀測, and the chart note shows 漏觀測 2 段.
  - `page.route` with `end_status:"unknown"`, `change_twd:null` and `equity.end_after_now` → 模型權益（期末） and 區間模型報酬 are both "—", with 晚於目前時間 [FC-F5].
  - A custom past window with `end_status:"current"` → the row is labelled 期末回撤（截至 …）, and no 目前回撤 value is shown [FC-F4].
  - `page.route` with `equity.equity_value_out_of_range` → its line, and with an unmapped token → 模型權益無法讀取 [FC-F14].
  - An equity 503 via `page.route` → the panel failure line, while the rest of the page renders.
- **Distribution and scatter.**
  - `unknown-day` `distribution-note` contains 交易日未確認 1, 第一個未知日（2026-08-12）之後 and 計入 n 筆, where n equals the summary's 完整交易.
  - The canvas is drawn.
  - A trades 503 → both panels show their failure line, and the summary still renders.
- **Phone order (390 px):** summary, pnl-trend, cumulative, equity, distribution, trade-scatter, closed-trades, periods.
- **At 800 px** [UX-R9]: the same order, with pnl-trend beside cumulative and distribution beside trade-scatter (equal `top`).
- `PAPER · SIMULATION` is visible, and there is no `button` whose name is a control verb (下單, 平倉, 停止).

**`frontend/tests/home.spec.ts` (extend).**
- **`holding` today.**
  - `position-detail tbody tr` has 1 row with 跨日 and the 開倉確認 time.
  - The account line above the table shows 模型權益 and 自帳本開始已實現（淨）.
  - The panel height is 250.
- **`degraded`.**
  - **部位 UNKNOWN** heads the panel, followed by the banner 委託待確認：平倉.
  - The 未實現 cell is UNKNOWN with 有未完成委託. It has no "快照" time and no "TWD".
- **`page.route` cases** [FC-F2]:
  - a pending Open on a flat book (`positions:[]`) → **部位 UNKNOWN**, the line 帳本沒有已確認的口數, and no table;
  - `non_portfolio_position_source` on a flat ledger → **部位 UNKNOWN**, with 模型權益 and 未實現合計 UNKNOWN and no 0;
  - two lots plus a banner at 1100 px → the panel grows, and the account line and both rows are visible without inner scroll [UX-R16];
  - `portfolio_positions_cases` (untrusted) → 帳本完整性未通過驗證 plus 最後可信狀態.
- **Failures.** A positions 503 → 部位 UNKNOWN 持倉讀取失敗, while the left status still renders.
- **Past day.** It uses the session row (no positions request), with the column names 停損（點）/最近價格（點）.
- **Trade levels.** `unknown-day` `#/day/2026-08-25` → `[data-chart="trade-levels"]` with an aria-label naming 出場 and 停損. There is no `session-price` chart, and the chart note is shown.
- **一般 tab.** It has the rows Runtime 最近指令, Paper Release, 帳本 and 告警 and the single 告警是否已處理 footnote. There is no "Runtime 在線".
- **交易日 tab.** `unknown-day` flags 2026-08-12 as 未知 and 2026-08-13 as 第一個未知日之後 [UX-R7].
- **Logs link.** 執行原因 → on `#/day/2026-08-25` links to `#/logs/2026-08-25` [UX-R15].
- **Request sets.** Today on `holding` reads `/api/history/day`, `/api/history/performance`, `/api/paper/session` ×2 and `/api/portfolio/positions`. A past day has no positions read.

**`frontend/tests/runtime.spec.ts` (new).**
- **Pill at 1440 px** (`holding`): `.pill-runtime` matches `/^Runtime \d{2}:\d{2} 完成$/`, and the InfoTip next to it opens by keyboard and shows 指令紀錄可能不完整 [UX-R14].
- **Pill at 1366 px** [UX-R3]: with a past-date command via `page.route`, `.pill-label` has `clientWidth === scrollWidth`.
- **At 1280 px:** the pill is hidden, and the menu shows 最近指令 and 主機是否在線：UNKNOWN.
- **`degraded`:** the pill shows 失敗 (the failed `open`), not the later 完成 [UX-R1].
- **`stopped`:**
  - the pill shows Runtime 指令紀錄無法讀取;
  - Settings → 資料來源 shows 無法讀取 Runtime 資料庫；這不代表 Paper 已停止或仍在執行;
  - the home and performance pages show their read failure with the same sentence, never 0 or 空手 [UX-R17].
- **`stopped-cache`** [FC-F17]: the menu line and the InfoTip contain 指令紀錄來自快取，可能不是最新.
- **Settings at 1440 px:**
  - two panels side by side;
  - the read time line;
  - the command table rows (a `started_without_terminal` row's 結束 reads 未見結束);
  - the alert list (`degraded`: 2 entries and one 告警是否已處理：UNKNOWN footnote);
  - shortened digests;
  - the single UNKNOWN line;
  - no "UI —".
- **Settings ↻** [UX-R11]: ↻ is enabled and issues one `/api/status` request and no page read. Settings issues no page reads on the tick (as `shell.spec.ts:137-143`).

**`frontend/tests/logs.spec.ts` (new).** It replaces `pages.spec.ts:177-215` and `:268-280`.
- **`holding`.**
  - 200 lines, oldest first, scrolled to the newest.
  - `logs-count` reads 已載入 200 列.
  - 載入更早 → 400 lines, then 已到最早紀錄.
  - The tick keeps 400 (`page.clock`).
  - The 交易日 filter navigates to `#/logs/D` and reloads with `trading_date`.
  - 失敗 keeps 3 orange lines.
  - 略過 with no skipped row among the loaded ones → 已載入的 200 列中沒有略過紀錄 [UX-R15].
  - Fill layout to the window bottom with no page scroll.
- **`degraded`.**
  - the 掃描達上限 banner;
  - 已隱藏 3 列;
  - the invalid line is amber with 欄位無效：event_id;
  - 細節 expands key = value;
  - `omitted_size` shows 細節超過 16 KiB;
  - a duration text such as 850 毫秒;
  - the pill tone is warn [ST-F12].
- **Request set:** `/api/logs` only.

**`frontend/tests/safety.spec.ts`** (#128 item 1).
- Rewrite `:242-268` to set `mark_reason:"snapshot_stale"`, `mark_captured_at` and `mark_basis:"account_snapshot"`.
- New tests on a past-day (`#/day/…`) session table and on the trade detail:
  - pending: no "已過期", no "快照" time;
  - future: 晚於目前時間;
  - no snapshot: no "帳戶快照 HH:MM", and never the ledger row time;
  - an observation basis: 觀測 HH:MM, never 帳戶快照 [FC-F9].

  Each asserts UNKNOWN, no `TWD` and `pnl-flat`.
- A future `as_of` caps 持有時間 at now [ST-F12].
- A week bucket with an unknown day is never a 0 bar (aria-label 未知).

**`frontend/tests/shell.spec.ts`.**
- `:6-24` request sets, compared as full paths:
  - performance → `/api/history/performance`, `/api/history/trades`, `/api/portfolio/equity`;
  - strategies → `/api/history/strategies`, `/api/history/performance`, `/api/history/trades`;
  - logs → `/api/logs`.
- `:317-338`, `:359` and `:416-421`: the new runtime texts.

**`frontend/tests/pages.spec.ts`.**
- Chart labels (`:18-39`) add `model-equity`, `pnl-distribution` and `trade-scatter`.
- The settings test (`:217-229`) checks the two panels.
- **Strategies.**
  - The test checks the row meta, `strategy-excluded` and the 舊 Paper／其他程式紀錄 count.
  - `page.route` 503 for `/api/history/performance` and for `/api/history/trades` → 績效讀取失敗 and the row meta 淨 — [ST-F12].
- **Trades** [ST-F12]: the 當日圖表 → link targets `#/day/D` for a past trade and `#/` for today's.

**`frontend/tests/csp.spec.ts:30`.** The drawn-pixels and hover-tooltip loop adds `model-equity`, `pnl-distribution` and `trade-scatter` (`holding`, `#/performance`), and `trade-levels` (`unknown-day`, `#/day/2026-08-25`).

**`frontend/tests/status.spec.ts`.** Contract checks for the new scenarios' v2 routes. For `stopped`, the 503 shape.

### 6.4 Go tests

| Test | File | Cases |
|---|---|---|
| reason column | `mark_status_test.go:20-90` | every row has a reason: pending → pending_order; nil snapshot → no_snapshot; nil calendar → calendar_unavailable; future → snapshot_after_now; in-session old → snapshot_stale; closed-session missed → session_close_not_covered; markClassifyForDate past → session_close_not_covered; known/zero_flat/last_session_mark → "" |
| `TestDailyPositionMarkReason` | `portfolio_positions_test.go` (next to `:291`) | `/history/day` today, position and session, see below |
| account reason | `portfolio_positions_test.go` `:100`, `:158` | `account.unrealized_reason` `snapshot_after_now` / `pending_order`; null on the untrusted path |
| `TestNonPortfolioPositionWithholdsStaleMark` | `reader_test.go` | a reader with calendars and an Operation Log `broker.position_poll`, see below |
| updated | `reader_test.go:485`, `:541` | add calendars, set now ≤ 180 s after the poll, plus the stale counterpart |
| `TestEquityEndAfterNowIsUnknown` | `portfolio_equity_test.go` | open 09:00, snapshots 09:00:59–09:05:59, see below |
| `TestLogsAcceptRandomEventIDs` | `logs_test.go` (next to `:225`) | valid and invalid ids, see below |
| `TestAppendOperationEventsWaitsForWriter` | `history_test.go` | a 2 s `BEGIN IMMEDIATE` on a second connection; the helper waits and succeeds (§5.2.5) |
| `TestRemovedRoutesAreNotFound` | `history_test.go` (next to `:257`) | the seven paths (Stage 1), plus `/history/operations` (Stage 7) → 404 `not_found` via `Handler` and via `NewApp` `/api/` with a session cookie |
| detail source | `evidence_ondemand_test.go` or `history_test.go` | `detailForDate` on a daily snapshot returns the internal error (§5.3) |
| fixture semantics | `contract_fixture_test.go` | the pending case has `unrealized_reason == "pending_order"` |
| `TestClientAggregationGolden` [ST-F6] | `client_aggregate_golden_test.go` (new) | see below |
| v1 golden | `v1_golden_test.go` | re-keyed `/history/day` sub-objects (Stage 1); the `mark_*` keys and corrections (Stage 2); no operations targets (Stage 7) |
| race | — | `go test -race -run TestCacheConcurrentReadersAndAppender -count=8 ./internal/dashboard` (outside `check`, which never runs `-race`) |

`TestDailyPositionMarkReason` cases:
- a pending close with a 1 s old snapshot → value nil, `pending_order`, `mark_captured_at` = the capture, basis `account_snapshot`;
- a reader at capture − 30 s → `snapshot_after_now`;
- open at 09:00 with the last snapshot before the open → `no_snapshot`, `mark_captured_at` nil, `as_of` = the ledger row time;
- the existing stale case → `snapshot_stale`;
- a past day not covered → `session_close_not_covered`;
- no calendar → `calendar_unavailable`;
- fresh → nil reason;
- a flat book → `mark_captured_at` and `mark_basis` nil [FC-F9].

`TestNonPortfolioPositionWithholdsStaleMark` uses position 1, unrealized 500, mark price 23000, `as_of` 09:30, verified:
- at 09:31 → shown and verified, basis `observation`;
- at 13:30 → unrealized and `current_price_twd` nil and `distance_to_stop_points` nil [CT-F11], unverified, `position.unrealized_mark`, `snapshot_stale`. The day's `pnl` is `partial` with `pnl.unrealized_mark` [FC-F10];
- `as_of` after now → `snapshot_after_now`;
- a runtime event `agent_entry_reconciled` → the same;
- a `tmf.audit` residual position read on a later date → `session_close_not_covered`;
- a flat observation → unchanged; a flat observation while the cycle's entry or exit order has no terminal state → `pending_order`, contracts 0 with unrealized, current price and the day's current unrealized null (the frontend reads an unverified 0 as UNKNOWN, not 空手); once a reconciled `agent_end_of_day_safety_completed` follows, its flat row is shown verified.
- **Closing the orders.** A broker-side cancel the session sees only through `refreshPending` writes no journal row, so without an end such a day would stay `pending_order` for good. A reconciled `agent_end_of_day_safety_completed` ends the cycle's orders seen so far (`closeOrders`): the safety run records it only after `RecoverPendingForRiskReduction` found the entry no longer working (or cancelled it) and `Reconcile` found the book flat. The day result (`paper.agent_session.day_result`) does not: it is recorded on a flat, reconciled book also when `CancelPending` failed.

`TestEquityEndAfterNowIsUnknown`:
- now 09:05:30 → `unknown`, with `CurrentDrawdownTWD`, `ChangeTWD` and `ReturnPct` nil [FC-F5], `equity.end_after_now`, `partial`, and `EndEquityTWD` = the last point;
- the same evidence at 09:06:30 → `current`, with change and return set;
- positions on the same fixture → `unknown` / `snapshot_after_now`;
- flat with the last row after now → unchanged.

`TestLogsAcceptRandomEventIDs`:
- `"aaaa"+"123456789012"+16×"b"` and `"agent-paper-stage-"+` the same → valid;
- 31 and 33 hex, upper-case 32 hex, and `"x"`+31 hex, each with a 12-digit run → invalid;
- 10,000 ids from a seeded `math/rand/v2` PCG in `newID` format → all valid.

`TestClientAggregationGolden`:
- A ledger fixture (`performance_days_test.go` helpers) holds two strategies, a closed day, an idle-flat day, a `day_not_closed` day and later known days.
- The test serves `/history/performance?range=all` and `/history/trades?range=all&limit=500`.
- It compares both with the committed `frontend/tests/fixtures/go-history.json`, regenerated only with `AIQL_DASHBOARD_UPDATE_CLIENT_GOLDEN=1`.
- It asserts in Go that `first_unknown_trading_date` is set.

## 7. Implementation stages

Each stage branches from the previous stage's commit. **The order is strictly 1 → 2 → 3 → 4 → 5 → 6 → 7.** There is no parallel option [CT-F3, ST-F3]:
- Stage 3 uses Stage 2's types and `mark-reason.ts`.
- Stages 2 and 3 both write `frontend/preview/*` and `web/`.
- Stages 4–7 share `styles.css`, `shell.spec.ts` and `web/`.

Every stage must pass on its own:
- `node scripts/dashboard.mjs check`;
- `go test ./internal/dashboard/... ./cmd/aiql-dashboard/...`.

Stages that change `frontend/src` run `node scripts/dashboard.mjs build` and commit the three files in `internal/dashboard/web/`. Commit and push at the end of each stage. One agent runs per stage.

**Effort and stop condition** [ST-F8]. The approved plan estimates Phase 2b's widgets at 10–15 agent hours.

| Stage | Content | Estimate |
|---|---|---|
| 1 | #119 routes and #128 item 5 | 5–7 h |
| 2 | #128 items 1–4 | 4–6 h |
| 3 | frontend foundation and preview | 4–5 h |
| 4 | Performance page | 5–7 h |
| 5 | Home/day, shell, settings | 5–7 h |
| 6 | Strategies, Logs, Trades link | 3–5 h |
| 7 | delete `/history/operations` | 2–3 h |
| **Total** | | **28–40 h** |

- The widgets alone (stages 3–6) are 17–24 h against the plan's 10–15 h. The review added the period table, the layout pairs, the Runtime rules and the Go-produced golden.
- The computed task adds #119, #128 and the operations deletion: 11–16 h.
- **Stop condition.** If a stage passes 1.5× its upper estimate, or needs a file outside its write set other than a test fixture, stop the stages that depend on it, commit what is green, and report to the Owner with the remaining work. If Stage 1 overruns, ship #128 item 5 alone and move #119 to its own PR (the split in §8.5).

**Stage 1: issue #119 and #128 item 5 (Go, plus one TS deletion).**
- Write set:
  - `internal/dashboard/{handler.go, types.go, reader.go, lazy_reader.go, history.go, evidence_probe.go, evidence_source.go, evidence_ondemand.go}`
  - tests: `v1_golden_test.go` and `testdata/v1-golden/{full,no_ledger}.json` (re-keyed by script), `history_test.go`, `history_equivalence_test.go`, `evidence_cache_test.go`, `evidence_failure_test.go`, `evidence_derived_test.go`, `evidence_ondemand_test.go` (if it covers the daily detail), `reader_test.go`, `app_test.go`, `round_trips_test.go`, `portfolio_positions_test.go`, `performance_days_test.go`, `lazy_reader_test.go`, `projection_cache_test.go`, `status_test.go`, `home_load_test.go`
  - `cmd/quant-cloud-runtime/portfolio_cli_lifecycle_test.go`
  - `frontend/src/types.ts` (delete `TradeView`/`TradesResponse`; types are erased, so `web/` does not change)
  - `docs/dashboard/read-model-v2.md`
- Extra checks:
  - `go test ./cmd/quant-cloud-runtime/...`
  - `go vet ./cmd/quant-cloud-runtime`
  - the §5.3 grep
  - `TestAppendOperationEventsWaitsForWriter`
  - the `-race` run

**Stage 2: #128 items 1–4 (Go, contract, minimal UI text).**
- Write set:
  - `internal/dashboard/{mark_status.go, reader.go, portfolio_projection.go, history.go (:199 caller), types.go, types_portfolio.go, portfolio_positions.go, portfolio_equity.go, logs.go, log_allowlist.go}`
  - tests: `mark_status_test.go`, `round_trips_test.go`, `portfolio_positions_test.go`, `reader_test.go`, `portfolio_equity_test.go`, `logs_test.go`, `contract_fixture_test.go`, `v1_golden_test.go`, `testdata/v1-golden/{full,no_ledger}.json` [CT-F1, FC-F12, ST-F1]
  - `frontend/contract/{dashboard-read-model-v2.json, verify-dashboard-contract.ts}`
  - `frontend/src/{types.ts, contract.ts, mark-reason.ts (new), workspace/pages/trade-detail.tsx, workspace/pages/trading-details.tsx}`
  - `frontend/preview/{history.ts, scenarios.ts, portfolio.ts, world.ts}` (new fields only; `world.ts:381`)
  - `frontend/tests/{safety.spec.ts, contract.spec.ts (new)}`
  - `internal/dashboard/web/*`
  - `docs/dashboard/read-model-v2.md`
- Then run the `safety-reviewer` sub-agent on stages 1–2 (§8.1).

**Stage 3: frontend foundation and preview.**
- Write set:
  - `frontend/src/{app.tsx, api.ts (loadTrades 6th parameter limit; loadLogs(limit, before, tradingDate, signal)), format.ts (formatters, stageLabel, laneLabel, dayEvidenceLabel, the 模型帳本 label), workspace/runtime-status.ts (new), workspace/page-primitives.tsx (apiStatus), charts/aggregate.ts (new), workspace/log-pages.ts (new)}`
  - `frontend/preview/{scenarios.ts, plugin.ts, world.ts, portfolio.ts, degraded.ts (new)}`
  - `frontend/tests/{aggregate.spec.ts (new), status.spec.ts, fixtures/go-history.json (new)}`, plus any spec that asserts the old Portfolio 帳本 label
  - `internal/dashboard/client_aggregate_golden_test.go` (new)
  - `frontend/README.md`
  - `internal/dashboard/web/*`
- `use-dashboard-data.ts` is not touched, because `limit` comes after `signal` [CT-F4].
- Nothing visible changes except the source label. The new scenarios appear in the dev banner.

**Stage 4: Performance page.**
- Write set:
  - `frontend/src/charts/options/{frame.ts, pnl-trend.ts, model-equity.ts, pnl-distribution.ts, trade-scatter.ts}`
  - `frontend/src/charts/{pnl-trend-chart.tsx, model-equity-chart.tsx, pnl-distribution-chart.tsx, trade-scatter-chart.tsx}`
  - `frontend/src/workspace/{use-dashboard-data.ts, pages/performance-page.tsx}`
  - `frontend/src/components.tsx` (delete `PhasePanel`)
  - `frontend/src/styles.css`:
    - delete `.phase-note`/`.phase-panel` and `.button-group-current`;
    - the new column stacks and the equity stretch minimum;
    - the `display: contents`/`order` rules under 980 px and the 640–979 pairs;
    - the period-switch buttons
  - tests: `chart-options.spec.ts`, `performance.spec.ts` (new), `pages.spec.ts` (remove the old performance test; chart labels), `shell.spec.ts` (performance request set), `csp.spec.ts`, `safety.spec.ts` (bucket test)
  - `internal/dashboard/web/*`
  - `docs/dashboard/web-v1.md` (performance paragraph, `:120-134`)

**Stage 5: Home and day, shell, settings.**
- Write set:
  - `frontend/src/charts/options/trade-levels.ts` (new), `frontend/src/charts/session-price-chart.tsx`
  - `frontend/src/workspace/{shell.tsx, use-dashboard-data.ts, page-primitives.tsx (the runtime_db sentence on read errors), pages/home-page.tsx, pages/home-overview.tsx, pages/trading-details.tsx, pages/settings-page.tsx}`
  - `frontend/src/styles.css`:
    - the settings grid;
    - delete `.settings-version` and `.grid > .settings-panel`;
    - the `.pill-runtime` shrink;
    - the positions banner and `panel-grow`
  - tests: `home.spec.ts`, `runtime.spec.ts` (new), `shell.spec.ts`, `pages.spec.ts` (settings), `safety.spec.ts`, `chart-options.spec.ts`, `csp.spec.ts`
  - `internal/dashboard/web/*`
  - `docs/dashboard/web-v1.md` (home and settings)

**Stage 6: Strategies, Logs, Trades link.**
- Write set:
  - `frontend/src/{router.ts (logs date), api.ts (delete loadOperations)}`
  - `frontend/src/workspace/{use-dashboard-data.ts (delete useLogsData; useLogsFeed), pages/strategies-page.tsx, pages/logs-page.tsx, pages/trades-page.tsx, pages/home-overview.tsx (執行原因 → link)}`
  - `frontend/src/styles.css` (log invalid and details)
  - tests: `logs.spec.ts` (new), `pages.spec.ts` (strategies, trades link; delete the old logs tests), `shell.spec.ts` (strategies and logs request sets), `aggregate.spec.ts` (reconciliation with the strategies data), `home.spec.ts` (logs link)
  - `internal/dashboard/web/*`
  - `docs/dashboard/web-v1.md` (`:146-158`)

**Stage 7: delete `/history/operations` (§5.4).**
- Write set:
  - `internal/dashboard/{handler.go, history.go, types.go, lazy_reader.go}`
  - tests: `contract_fixture_test.go`, `evidence_cache_test.go`, `evidence_derived_test.go`, `evidence_failure_test.go`, `evidence_reference_test.go`, `history_equivalence_test.go`, `history_load_test.go`, `home_load_test.go`, `reader_test.go`, `history_test.go`, `v1_golden_test.go`, `testdata/v1-golden/{full,no_ledger}.json`
  - `frontend/contract/{dashboard-read-model-v2.json, verify-dashboard-contract.ts}`
  - `frontend/src/{contract.ts, types.ts}`
  - `frontend/preview/{plugin.ts, portfolio.ts, world.ts}`
  - `internal/dashboard/web/*`
  - `docs/dashboard/{read-model-v2.md, web-v1.md}`
- Final checks:
  - C1 and C8 greps;
  - `go test ./tests/repositoryhygiene/...`;
  - `python -B -m unittest discover -s tests/harness`;
  - the final `safety-reviewer` run (§8.1).

## 8. Risks, what stays not_observed, and out of scope

### 8.1 Risks

- **Evidence semantics.**
  - Stages 1, 2 and 7 change how evidence becomes UNKNOWN (#128 items 1, 2, 4). They also remove the routes that pinned the daily views.
  - All changes go in the fail-closed direction and touch read-only projections only. No Risk, Broker, Execution or Paper control path changes.
  - As in Phase 2a, run the `safety-reviewer` sub-agent after Stage 2, focused on §5.2. Run it again before reporting completion, focused on the UNKNOWN rules in §2 and §3.
- **Load on 0.5 CPU / 256 MiB.**
  - The performance page goes from 2 to 3 reads per minute (it adds equity).
  - Today's home goes from 4 to 5 (it adds positions).
  - Strategies goes from 1 to 3.
  - Logs reads 200 rows instead of 500 events.
  - Under the production limits these reads are `not_observed` (Paper is stopped, F1).
  - If the Phase 2a load test (`AIQL_DASHBOARD_LOAD=1`) is rerun, include `/portfolio/equity?range=all`, `/history/trades?limit=500` and `/logs?limit=200` in the minute burst.
- **The trades cap.**
  - The histogram, scatter and strategy totals use at most the newest 500 rows.
  - When capped, every one of them says so (`capped`, 部分), and the reconciliation invariant does not hold.
  - The newest rows are served first while the known prefix is the oldest part, so capped totals can be far from the summary. The 部分 label is the only guard.
- **Two position sources on the home page.**
  - The left 部位 line comes from `/history/day`, and the right table from `/portfolio/positions`. They are read in the same `allSettled`, a few milliseconds apart.
  - They can disagree in an edge case: a pending order or another program's activity makes the table UNKNOWN while the line shows a lot.
  - Each fails closed on its own, and the panel ⓘ explains the difference.
- **Client-side strategy metrics** duplicate the `knownPrefixMetrics` rules in TypeScript.
  - `TestClientAggregationGolden` binds them to Go output. A Go change to the metric rules changes the golden, and `aggregate.spec.ts` then fails until `aggregate.ts` follows.
  - Issue §8.4(2) proposes moving this to the server in a v3.
- **Trade levels.**
  - The entry pin sits at the ledger's open-confirmation time, not the fill time. The pin label, the tooltip and the chart note say so.
  - There is no price line and no entry-price line. A stop segment is drawn only between two recorded pins.
- **Test coverage after #119 and Stage 7.**
  - The v1 golden keeps pinning `today`, `position`, `timeline` and `system_status` through `/history/day`, with the whole-history mode mismatch as a correction. The Operations events lose their golden together with the route.
  - Warm-ups that move from bounds to `HistoricalTrades(limit=1)` may change Go test runtime. `internal/dashboard` takes 141 s today, and the CI job allows 10 minutes. The measured runtime is `not_observed`.
- **Bundle size.** Four option modules and `aggregate.ts` are expected to add tens of kilobytes against 203 KB of headroom. The artifact check fails the build when the budget is exceeded.

### 8.2 Stays not_observed

- How every new widget renders on production data. The Owner has stopped the service, and production `data_source=unavailable` is expected, so only the fixture and the Go tests show them. `node scripts/dashboard.mjs probe` will report `data_source` unavailable, which is not a regression.
- CPU and memory of the new read mix inside the 0.5 CPU / 256 MiB container.
- Whether any caller outside the repository uses the #119 routes or `/history/operations`. The tunnel configuration and Owner bookmarks are not visible. Every call needs the OAuth cookie, and the frontend no longer uses these routes.
- The `SQLITE_BUSY_RECOVERY` part of the #128 item 5 flake. It was not reproduced. The deterministic test covers the busy timeout, and the `-race` run is evidence only for that run.
- Tabs left open across a release or a rollback (§5.1). They fail closed with a read error until they are reloaded. This is accepted, not tested in a browser across two builds.
- Pixel-level layout at 640–979 px and at 980–1279 px beyond the named tests.

### 8.3 Explicitly out of scope

- `internal/opsruntime`, `internal/operationlog`, `deploy/`, `rules/` and the Host bundle.
- Phase 3: daily K-line, `/api/market/bars` and the runner mount.
- Any write path or control button.
- The intraday model-equity sub-chart on the day page.
- Per-lot mark persistence.
- An entry fill time.
- A UI build version: no field exists, and embedding one would break the committed-artifact equality.
- Changing `/history/strategies` or `/history/trades` semantics.
- The pending-order difference between equity and positions.
- CAGR, Sharpe and other unapproved metrics.
- Open trades on the performance page (§8.5).
- A strategy filter in the 交易紀錄 link (the router has no trades parameter).
- A Dashboard release. The Owner has taken the service down, and `node scripts/dashboard.mjs release` is a separate Owner-confirmed step.

### 8.4 GitHub issues to open (side work, not done in 2b)

1. **Operation Log pragma order.** `internal/operationlog.OpenSQLite` runs `journal_mode` before `busy_timeout`. In production, `OpenBestEffort` (`operationlog.go:191-197`) then returns nil on SQLITE_BUSY, and the command runs without its SQLite Operation Log. This is a Runtime write path.
2. **Strategies on the Owner rules.** Align `/history/strategies` with the Owner day rules (Portfolio-only, net, known prefix) in a contract v3. Until then the UI computes per-strategy performance client-side (§3.5). `strategies[].net_realized_pnl_twd`, `win_rate`, `profit_factor`, `max_realized_drawdown_twd` and `trend` are served but not displayed.
3. **Legacy audit cycles are carried forward** (`reader.go:797`, `cycle.latestDate <= d.tradingDate`), so `/history/day` shows a weeks-old verified flat as current on later dates.
4. **Newest-wins position selection** can prefer a Portfolio flat over a concurrent Trial lot on `/history/day`, which has no `non_portfolio_activity` flag. (`/portfolio/positions` already turns this case unknown.)
5. **Pending order across routes.** A pending order makes equity `end_status:"current"` while positions reports `unknown` (`portfolio_equity_test.go:190-200`).
6. **Window-relative `end_status`.** `/portfolio/equity` `end_status:"current"` and `current_drawdown_twd` are relative to the window end, not to now (F18). The UI relabels past windows (§2.1). A v3 could name the field `window_end_status` or null the current drawdown for past windows.

### 8.5 Choices taken here that the Owner may change

- **Period P&L style.** It is drawn as signed bars (the plan's word), not FreqUI's line. Trade counts become grey dots, and there are no bar labels.
- **Partial buckets.** A bucket is `partial` when it holds today's `in_progress` day, pre-ledger days, days after the first unknown day, or only part of its period inside the window. Its known days are summed and labelled 部分 (§3.2). A bucket holding any `unknown` day is wholly UNKNOWN.
- **Trade-level coverage.** The distribution, scatter and strategy figures use the same known prefix as the summary metrics (§3.3). Trades on known days after the first unknown day are counted out and named in the notes.
- **Histogram bins** have a fixed width anchored at 0, from {1, 2, 5}×10^k TWD, at least 100 (§3.4).
- **Runtime status** shows today's failed command first, then an unfinished start, then the newest command. It never claims "online", and host state stays UNKNOWN.
- **Portfolio days show recorded levels, not a price line.** This follows layout decision item 3 (只用現有的 60 秒價格線；不畫假線).
- **No Open Trades widget on the performance page.** The positions table is on the home page (layout decision item 1). The performance page follows FreqUI otherwise, with the trade scatter at the left as FreqUI's trades log chart.
- **Old Paper and other-program trades on Strategies** are a count with a link to 交易紀錄, not a statistic (Owner decision 2026-10-20 item 1 keeps them listed).
- **`/history/operations` is deleted** under 取代即刪除 once the Logs page uses `/api/logs`.
- **Issue #119 is included** because the computed task scopes it. The issue's own body calls it a read-only Dashboard change verified by `check`. If the Owner wants it separate, Stage 1 drops it and keeps only #128 item 5.

## 9. Review dispositions

Each finding was checked against the code at `d6632f4a`. Ids repeat across lenses, so a finding is identified by its id together with its lens. Duplicates point to the row that carries the change.

| Finding id | Lens | Severity | Disposition |
|---|---|---|---|
| F1 | fail-closed | medium | accepted: `status_facts.go:153-163` keeps the latest terminal of any run, so the item is ranked by the later of start and terminal, and an unfinished run is printed with its start (§2.0) |
| F2 | fail-closed | medium | accepted: `portfolio_positions.go:157-170` returns `unknown` with `[]`. Every unknown leads with 部位 UNKNOWN, `[]` gets a line and no table, and non-Portfolio activity hides equity and unrealized (§2.2) |
| F3 | fail-closed | medium | accepted: counts and win rate are null when `known_through` is null, and the row meta shows 部分 when capped or after the first unknown (§3.5, §2.4) |
| F4 | fail-closed | medium | accepted: `end` is `window.lastClose` (`portfolio_equity.go:476-479`), so 目前回撤 needs `window.to === today` and a past window shows 期末回撤 (§2.1) |
| F5 | fail-closed | medium | accepted: with `end_after_now` the server also nulls `change_twd`/`return_pct`, and the UI shows "—" (§5.2.4, §2.1) |
| F6 | fail-closed | medium | accepted: Owner decision item 2 and `performance_days.go:163-170`; `after_first_unknown` makes a bucket partial (§3.2) |
| F7 | fail-closed | medium | accepted: the entry-price segment is dropped, a stop segment needs both pins, and the authorized-time wording is fixed (§4) |
| F8 | fail-closed | low | accepted: confirmed at `portfolio_equity.go:150-161`; relabelled 本區間最大回撤 with 至少 on both values and an ⓘ sentence (§2.1) |
| F9 | fail-closed | low | accepted: a new `mark_basis` (`account_snapshot`/`observation`), and `mark_captured_at` is null for a flat book (§5.2.1, §2.0) |
| F10 | fail-closed | low | accepted: confirmed at `reader.go:1003-1009,1108`; `pnl()` adds `pnl.unrealized_mark` and becomes partial (§5.2.2) |
| F11 | fail-closed | low | accepted: unique range labels via `binLabel`/`binRange`, with a test (§3.4, §4) |
| F12 | fail-closed | low | accepted: same as CT F1; the golden is added to Stage 2 with explicit values (§5.2.1, §7) |
| F13 | fail-closed | low | accepted: the "home drill-down" reason was false (F17); `/history/operations` is deleted in Stage 7 (§5.4) |
| F14 | fail-closed | low | accepted: confirmed at `equity_series.go:65-66`; `equity_value_out_of_range`, a ledger-integrity line and a generic fallback (§2.1) |
| F15 | fail-closed | low | accepted: counted trades apply the known prefix everywhere, and the realized rows show 至 {known_through} (§3.3, §2.1) |
| F16 | fail-closed | low | accepted: confirmed at `portfolio_positions.go:132-135`; preview realized is the sum of net over all ledger trips (§6.1) |
| F17 | fail-closed | low | accepted: confirmed at `lazy_reader.go:266-271`; a `stopped-cache` scenario and a cache caveat when `runtime_db` is unavailable (§2.0, §6.1) |
| F18 | fail-closed | low | accepted: a `window_edge` partial reason for weeks and months cut by the window (§3.2) |
| F1 | code-truth | high | accepted: reproduced from `v1_golden_test.go:93-106`; the golden files and `v1GoldenCorrections` join Stage 2, with the `session_close_not_covered` value for 09-22/09-23 (§5.2.1) |
| F2 | code-truth | medium | accepted: confirmed in `MarkAreaView.js:139-165` and `BaseBarSeries.js:60-90`; the band moves to the `net` bar series and gets an SSR width test (§4, §6.2) |
| F3 | code-truth | medium | accepted: the order is strictly 1→7, and the parallel allowance is removed (§7) |
| F4 | code-truth | medium | accepted: `limit` becomes the 6th parameter, after `signal`, so callers compile; `loadLogs` gets `tradingDate` before `signal` (it has no caller) (§2.1, §2.5) |
| F5 | code-truth | medium | accepted: word-bounded exact patterns; C8 is restated as the literal paths in the test only (§1, §5.3) |
| F6 | code-truth | medium | accepted: same as FC F13 (§5.4). §5.1 explains why removing the fixture section keeps v2 |
| F7 | code-truth | low | accepted: same as FC F8 (§2.1) |
| F8 | code-truth | low | accepted: the drawdown runs only over days up to `known_through` and is null without it (§3.5) |
| F9 | code-truth | low | accepted: `reader.go:1108` and `reader_test.go:803` are added to the change lists (§5.2.1, §5.3) |
| F10 | code-truth | low | accepted: same as FC F14 (§2.1) |
| F11 | code-truth | low | accepted: confirmed at `reader.go:2229`; `currentPrice` is nulled, so 距停損 is null, and the case is tested (§5.2.2) |
| F12 | code-truth | low | accepted as a stated caveat: the validators stay strict, and a rolled-back tab fails closed until reloaded (§5.1, §8.2) |
| F13 | code-truth | low | accepted: same as FC F16 (§6.1) |
| R1 | frequi-ux | medium | accepted: today's failed `paper-portfolio.*` command wins over a later success, and the test uses a failed `open` then an ok `poll-risk` (§2.0, §6.1) |
| R2 | frequi-ux | medium | accepted: confirmed at `status.go:492-493`; 已開始 within 10 min and 未見結束 after, always with the start time (§2.0) |
| R3 | frequi-ux | medium | accepted: the fixed short form, `.pill-runtime` shrinks first, and a 1366 px test (§2.0, §2.6) |
| R4 | frequi-ux | medium | accepted: `h-8`, the equity facts first, the averages merged into one row, and a no-scroll test (§2.1) |
| R5 | frequi-ux | medium | accepted: no bar labels (`LabelLayout` is not registered), merged band runs and a band-label rule (§4) |
| R6 | frequi-ux | medium | accepted: same as FC F11 (§3.4) |
| R7 | frequi-ux | medium | accepted: the period table, DaysTab and toolbar counts use `day_evidence` labels (§2.0, §2.1, §2.2) |
| R8 | frequi-ux | medium | accepted in part: the scatter moves to the left w8 column, and equity stretches so the columns align. No Open Trades widget on this page, because positions live on the home page per layout decision item 1; recorded in §8.5 |
| R9 | frequi-ux | low | accepted: confirmed at `styles.css:512,522,556-564`; the order rules apply below 980 px, with half-width pairs at 640–979 (§2.1) |
| R10 | frequi-ux | low | accepted: the period table follows the 日/週/月 toggle with bucket rows (§2.1) |
| R11 | frequi-ux | low | accepted: Settings ↻ re-reads `/api/status`, the read time line, and a pill label (§2.6, §2.7) |
| R12 | frequi-ux | low | accepted in part: one term per concept (帳戶快照, 模型帳本, 持倉類型 日內/跨日) and shared column names. The column sets still differ, because the data differ (§2.0, §2.2) |
| R13 | frequi-ux | low | accepted: `stageLabel` with `CodeLabel` fallback; codes only in Settings and Logs (§2.0) |
| R14 | frequi-ux | low | accepted: an InfoTip next to the pill carries `detail` (§2.6) |
| R15 | frequi-ux | low | accepted: filtered-empty wording, and a `#/logs/D` route preset from 執行原因 → (§2.5, §2.2) |
| R16 | frequi-ux | low | accepted: the account line is placed above the table, `panel-grow` applies with 2 lots or a banner, and the label reads 自帳本開始已實現（淨） (§2.2) |
| R17 | frequi-ux | low | accepted: the `runtime_db` sentence is appended to page read errors (§2.0) |
| R18 | frequi-ux | low | accepted: one short line per period choice (§2.1) |
| R19 | frequi-ux | low | accepted: circle for long and diamond for short; ▲▼ stay P&L-only (§4) |
| R20 | frequi-ux | low | accepted: the exit label is net TWD in the net colour; gross points move to the tooltip (§4) |
| R21 | frequi-ux | low | accepted: one line for the permanent UNKNOWNs, one alert footnote, and the Logs caveat only in `DataStatusNotice` (§2.2, §2.5, §2.7) |
| F1 | scope-tests | high | accepted: same as CT F1, plus `preview/world.ts:381` in Stage 2 (§6.1, §7) |
| F2 | scope-tests | high | accepted: the golden keys are re-keyed to `/history/day…#view`, and the grep uses exact patterns with no leftovers but the test (§5.3) |
| F3 | scope-tests | medium | accepted: same as CT F3 and CT F4 (§7, §2.1) |
| F4 | scope-tests | medium | accepted: same as FC F13; the validator, preview route and docs go too (§5.4) |
| F5 | scope-tests | medium | accepted: same as CT F2, plus a pixel check in `performance.spec` (§6.3) |
| F6 | scope-tests | medium | accepted: `TestClientAggregationGolden` writes a Go-produced fixture that `aggregate.spec` reconciles against (§6.2, §6.4, §8.1) |
| F7 | scope-tests | medium | accepted: Owner decision item 1; old records stay on Strategies as a count, recorded in §8.5 (§2.4) |
| F8 | scope-tests | medium | accepted: per-stage estimates (28–40 h against the plan's 10–15 h) and a stop condition (§7) |
| F9 | scope-tests | low | accepted: confirmed at `evidence_ondemand.go:296-319` and `reader.go:454`; `dailySource.detail` is deleted and the interface narrowed (§5.3) |
| F10 | scope-tests | low | accepted: `dashboardData.calendarUnavailable` is deleted, the test moves to `/portfolio/positions`, and `/history/day` is unchanged (§5.3) |
| F11 | scope-tests | low | accepted: `.button-group-current`, `.settings-version` and `settings-panel` are deleted, and C1 greps them (§1, §2.8) |
| F12 | scope-tests | low | accepted: tests for the trades link, contract rejections, holding duration, the Strategies 503, the log duration and the pill tone (§6.2, §6.3) |
| F13 | scope-tests | low | accepted: same as FC F7, and the levels-only chart is listed in §8.5 (§4) |
| F14 | scope-tests | low | accepted: `TestAppendOperationEventsWaitsForWriter` holds a write lock for 2 s; the race run stays as extra evidence (§5.2.5) |

**Totals:** 66 findings (18 fail-closed, 13 code-truth, 21 frequi-ux, 14 scope-tests). 66 accepted, two of them in part (frequi-ux R8 and R12). 0 rejected.
