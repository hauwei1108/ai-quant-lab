# AI Quant Lab Web Dashboard

The Owner's personal quantitative trading workspace is read-only. It helps
separate strategy results, execution failures, verified positions, and missing
data. Browser pages cannot place orders, change risk, select a trading strategy,
or activate Paper/Live.

## Shell, routes and display settings

The page is a FreqUI-style shell over a fixed 12-column grid that is 6 columns
under 980px and 1 column under 640px. The layout is not draggable and has no
control buttons. The teal navbar is one 50px row and sticky at every width, so the
"PAPER · SIMULATION" badge (the only Paper/Live cue; both modes use the same teal)
never scrolls off the screen. From 1366px it holds the wordmark, the badge, five
text links, the theme icon, the status pill (state · event time · read time ·
Runtime part) with an ⓘ beside it, "每分鐘自動更新", ↻ and the AQ ▾ menu (settings,
logout). The Runtime part is the newest `paper-portfolio.*` command of `/api/status`
in a fixed short form ("Runtime 12:35 完成", "Runtime 10/17 完成" for another day):
today's failed command wins over a later success, then a run of today without its
end for over 10 minutes (未見結束, by its start time), then the newest (today's when
there is any); a start within 10 minutes is 已開始, which claims only that a start
was recorded. It has no light and never claims the Runtime or the host is online;
it is the first part to shrink, so the page's own state keeps its width. Its ⓘ
(keyboard and tap) says the command log may be incomplete, that the host is
UNKNOWN, and, when the Runtime database cannot be read, that the commands come from
the cache and may not be current. Narrower laptops move the Runtime part (as the
line "最近指令 … · time" and 主機是否在線：UNKNOWN), the auto-refresh note and then
(under 1200px) the event time into the AQ menu. Under 980px the links become a fixed bottom bar of
icons and the top row keeps the wordmark, the badge, the short status, ↻ and ≡;
on phones the status pill is a row under it that scrolls away. Status lights are
never green: teal, amber, orange or grey (the navbar's lights keep their dark-theme
colours in both themes, since the bar is teal in both).

Go serves the page only at `/`, so routes are URL hashes and only the active
route's page is mounted: `#/` (today), `#/day/YYYY-MM-DD`, `#/performance`,
`#/trades`, `#/strategies`, `#/logs`, `#/settings`. Unknown or malformed hashes
open home. Sign-in is Cloudflare Access in front of the tunnel
(workspace/decisions/2026-10-30-dashboard-cloudflare-access.md): Access signs the
Owner in at the edge, and Go serves the page and `/api/*` only with an Access JWT
(`Cf-Access-Jwt-Assertion`) signed for this application and the allowed email. An
API 401 reloads the page once a minute at most, so a lapsed sign-in goes through
Access again. Logout is Access's `/cdn-cgi/access/logout`.

"Today" is the server's current cycle trading day, `clock.current_trading_date`
of `/api/status`, read when the page opens, every minute and on ↻: it turns to the
next trading day at 15:00 and skips weekends and holidays, so it is never the
browser's civil date. While the server has not confirmed it (the read is pending
or failed, or no exchange calendar covers the date) home says 交易日未確認 and
reads no day data; a day view (`#/day/...`) and the other pages still read their
own data. That `/api/status` read is shared: the shell publishes each settled read
(`src/workspace/runtime-status.ts`) and the pill, the menu, the home 一般 tab and
Settings show it, so nothing reads the route a second time. ↻ works on every route;
on Settings it reads only `/api/status`. When a page's required read fails while
`/api/status` says the Runtime database cannot be read, the failure adds
無法讀取 Runtime 資料庫；這不代表 Paper 已停止或仍在執行.

Settings (`#/settings`) has two cards, side by side from 980px. Dashboard 設定 holds
the display preferences, stored only in the browser (`localStorage`, every access
guarded): theme (dark by default, light, or follow the system) and display time zone
(Asia/Taipei by default, UTC, or the browser's). Runtime 狀態 shows the shared
`/api/status` read and its read time: the Paper Release with its state and
corroboration, the bound and Worker-reported Paper image digests (shortened) and
whether they match, one line for what the Dashboard cannot see (host state, the
running Paper image and the Dashboard image: UNKNOWN), the session and calendar, the
model ledger, the data sources (with the Runtime-database sentence above when it is
unreadable, and that commands then come from the cache), the cache, every command
stage with its raw code (a run without its end shows 未見結束 and no error code,
never the previous run's end or error; the log may be incomplete), and the latest
alerts with their delivery, the total and that whether they were handled is UNKNOWN.
The theme is applied before the first render because CSP forbids inline scripts. The time zone changes instants
(fills, decisions, events); trading dates are always the Taipei exchange date.
Profit is red and loss is green (Taiwan convention) through the `--pnl-up` and
`--pnl-down` variables, and the +/- sign is always shown as well.

Charts use Apache ECharts 6.0.0 (tree-shaken, canvas, richText tooltips so no
inline style is needed under `style-src 'self'`). `src/charts/echart.tsx` is the
only component that touches ECharts. `frontend/contract/content-security-policy.txt`
must equal the policy in `internal/dashboard/app.go`; a Go test enforces it and the
browser check runs the production bundle under that exact policy.

`internal/dashboard/web/` is the committed build output. `node scripts/dashboard.mjs
check` fails if it differs from a fresh build; regenerate it with
`node scripts/dashboard.mjs build`. The artifact stays exactly `index.html`,
`dashboard.js` and `dashboard.css`; `dashboard.js` has a 1,100,000 byte budget,
must keep the ECharts Apache-2.0 notice, and must bundle exactly the ECharts series
and components that `src/charts/echarts.ts` registers (bar, line, scatter, grid,
tooltip with its axis pointer, plain legend, inside and slider data zoom, mark area).

Every chart uses FreqUI's frame (`src/charts/options/frame.ts`): the time or date
axis on top, the value axis on the right with whole-number ticks and solid grid
lines, a crosshair with value labels, a legend at the top right and a grouped
richText tooltip. Only the price chart zooms (mouse wheel plus a slider
underneath); the performance charts are small panels without zoom. The minute
refresh and a theme change keep the viewer's zoom (`src/charts/zoom.ts`); another
date starts from the full view. The chart element's `data-zoom` attribute names the
window shown.

## Current pages

- Trading overview (`#/`, `#/day/<date>`) has FreqUI's trade-page layout
  (2026-10-20 Owner decision `workspace/decisions/2026-10-20-dashboard-frequi-layout.md`).
  The left 3 columns (4 under 1280px) are 總覽: the window's height, staying in
  view while the right column scrolls, its content scrolling inside.
  Its top is four bold status lines, the first things on the page (2026-08-28
  decision 5): the day's run result and cause, the last reconciled position and
  its time, the day's net P&L with realized/fees/unrealized and the one-line P&L
  evidence, and the system state with its reasons and Host/Gate UNKNOWN. Below
  are tabs: 今日 (當日 for another date; default) with the decision (final
  execution, Selector choice, TX Regime whose confidence is labelled as not a
  win probability; AI advice, rationales and the frozen candidates under
  展開), the vertical stage timeline and four performance rows for the Paper
  period; 交易日 with the date picker and the recorded days (net P&L tags, the
  selected day teal, a click switches the page; a day that is not plainly proven
  is flagged by its class: unknown with its reason, in progress, before the
  ledger, or a proven day after the first unknown one); 風險 with the system-level
  limits only (contracts, daily loss, EOD flat, broker connection); 覆盤 with
  the Paper day/night evidence; 一般 with the mode,
  strategy version, contract, Paper period and data sources, then the Runtime
  rows of `/api/status` (the newest command with its outcome and the host
  UNKNOWN, the Paper Release, the model ledger, the alerts) and one footnote that
  whether alerts were handled is UNKNOWN. The right 9 (8)
  columns are the price chart (viewport height − 56, at least 640px, on a day
  without marks too), 目前部位, 交易明細 and 最近交易. On today's Paper page
  目前部位 is the model ledger's book from `/api/portfolio/positions`: every
  status other than flat or holding leads with 部位 UNKNOWN (a failed read, an
  unavailable or untrusted ledger with its last trusted state, a pending order or
  another program's Paper trades, each named in a banner), and an unknown book
  without lots is a line, never an empty table. Above the lots is the model
  account: its equity with the snapshot time (not called current unless the
  unrealized part is known), the net realized since the ledger began and the
  unrealized total, or UNKNOWN with the reason; another program's trades make the
  equity and the unrealized total UNKNOWN. A lot row shows its holding type
  (日內/跨日), strategy, contract, side, contracts, entry and stop in index points,
  planned loss, holding days of its maximum, the open confirmation time and its
  unrealized P&L, shown only when the account snapshot determines it. The panel is
  250px for one lot and grows with two lots or a banner. A past day and Live keep
  the day's session position (250px; UNKNOWN, an unverified zero, a reconciled
  zero and an open position are distinct: only a reconciled zero is 空手, and an
  unverified one reads "0 口 · 未核對，不能當成空手" in the pill, the tab title
  "(—)" and the panel; a frame narrower than the table shows cells as cards).
  交易明細 is 300px (一般 | 停損 with the distance to the stop | 委託 [n], opening on
  the date's newest trade, else the open position), and so is 最近交易 (the date's
  trades, five rows, "全部 →"). The date's trades are the Portfolio round trips
  entered or exited that trading day (read model v2); an open lot is listed on
  its entry day only, and after it the open position stands for it. When the day or night session recorded a Risk
  refusal, the run line names it and its reason (風控原因（日盤）：…) without
  opening a tab. Recent trades are the selected date's: a cross-day list
  would add a fifth full history read to every home refresh. Under 980px both
  columns take the full row; phones show 總覽, the chart (360px), the position
  card and the last three trade cards, and a trade opens its detail as a
  dialog. UNKNOWN, — and each one-line evidence status are always visible;
  longer explanations open from ⓘ (a button with aria-expanded; click, tap,
  Enter or Space, Escape closes). Selector choice and final execution are
  distinct: a selected strategy can still remain cash when its frozen Signal
  gate has no eligible signal.
  The price chart pane always shows its toolbar (strategy version, contract,
  decision-signal and fill counts). It draws the 60-second marks recorded while a
  position is held, breaking the line where marks are more than 2 minutes apart;
  the decision signal as a teal ▲ (long) or ▼ (short); fills as blue (long) or
  purple (short) pins, an exit labelled with its signed gross points; the stop as
  an amber solid line from the entry; holding and day/night session shading; and a
  sub-chart of broker-reported unrealized P&L, where 0 may mean the broker did not
  report; it is a 90px strip under the main chart. An exit's points label sits on
  the panel colour in a frame of its P&L colour, beside the pin. A position carried
  in from an earlier day is named in the toolbar ("進場 … @ price（不在本日圖內）").
  A Portfolio date has no marks (the model ledger keeps none), so the pane draws
  only the levels its model-ledger trades recorded: entry pins at the ledger's open
  confirmation (or the Risk authorization, said so), exit pins labelled with the
  net TWD in its P&L colour, and the stop as a dashed segment between a trade's two
  pins or a tick at its one pin; there is no price line and no entry-price line,
  and the note says the entry time is not a fill time. A date with neither keeps
  the full pane and shows one centred line instead of a chart (with the open
  position's entry and stop in words when the session knows one, a missing price
  as "—").
- Performance (`#/performance`, FreqUI's Dashboard) reads `/history/performance`
  (required), `/history/trades?limit=500` and `/portfolio/equity`; a failed trades or
  equity read is one line in its own panels, never 0 or "no trades". The toolbar
  has the period and its trading days by class (已確認, then 未知 and 帳本前 when
  not zero). The days follow the Owner day rules of read model v2. The left 8
  columns are the summary (12 "name: value" facts, the model equity first: end
  equity by `end_status`, the period's model return from its first observation to
  its last (— when the window has one observation), the window's maximum drawdown
  with "至少" for a lower bound, and the current drawdown, which is — unless the
  window ends on the current cycle day and the end is current; a past window shows
  期末回撤 at its end), the period's trades (10 a page), a scatter of the counted
  trades (exit time × net P&L, circle long, diamond short; a capped read without a
  counted trade says the older trades were not loaded, not that none exist) and the
  period table.
  The right 4 columns are the P&L bars, the cumulative step line, the model equity
  and drawdown (stretched so both columns end together; gaps break the line) and a
  histogram of the counted trades (fixed TWD bins anchored at 0, unique labels). A
  日｜週｜月 toggle switches the bars and the period table without a new read: a
  bucket holding an unknown day has no bar and a grey band over its whole
  category; one holding today's in-progress day, pre-ledger days, days after the
  first unknown day or days still to come (a custom range past today), or cut by
  the window edge, sums its known days, is drawn light
  with a dashed frame and is labelled 部分. The counted trades are the summary's
  complete trades (closed, complete model-ledger trips exiting on a known day up
  to the first unknown day); every other row is named in the chart notes. The
  cumulative line runs across weekends and breaks at a weekday without reliable
  P&L; when the broker reports an unrealized P&L a dotted tail adds it. Under 980px
  the columns become one ordered list (summary, bars, cumulative, equity,
  distribution, scatter, trades, periods), with the bars beside the cumulative line
  and the distribution beside the scatter from 640px; phones show five trades and
  seven rows ("顯示全部" for the rest).
- Trades (`#/trades`): the trades (20 a page) in 8 columns and the selected
  trade's detail in 4, both ending at the bottom of the window. Observed and
  missing fields are shown without promoting partial records to complete trades;
  a record without an exit reads "未記錄出場" rather than passing for a closed
  trade, and a partial record that lists no missing field says "未列出". Exit price
  never falls back to entry price. The detail's orders are the trade's own (inside
  its entry-to-exit window; a Portfolio round trip keeps no entry fill time, so its
  window starts at its Risk authorization) and say so when others of the day are
  left out. The
  selected trade's day is read again every minute only when it is today. 當日圖表 →
  opens the day page of the trade's exit day (its own day while it is open; today's
  is the home page), which draws its price or its recorded levels. On phones
  a trade is a two-line card (the contract code stands for the product) and opens
  the detail as a dialog.
- Strategy research (`#/strategies`) shows the deployed version's library
  definitions/current lifecycle state, Paper statistics, and the latest retained
  Development research summaries in FreqUI's selector layout (list 3 columns, rules
  and Paper 5 + 4, backtests 9). It reads `/history/strategies`, and the period's
  `/history/performance` and `/history/trades` (500 rows): each strategy's Paper
  figures (net, count, win rate, profit factor, averages, drawdown over the proven
  days) are computed from the same counted trades as the performance page, so the
  rows add up to its totals; a capped selection or a closed trip the figures miss
  (an incomplete record, or an exit on the first unknown day, an unproven day or
  after the first unknown day) marks them 部分, and a count that cannot be proven
  is "—", not 0. Old Paper and
  other-program records are a separate count linked to 交易紀錄, and the rows each
  rule left out are listed. When either secondary read fails the figures read
  績效讀取失敗 and the list shows 淨 —. The server row's own net, ratios, drawdown and
  trend mix sources and bases and are not shown; its usage count is. Research
  product, sample, cost assumptions and point units are separate from Paper TWD
  results. No comparison grants trading eligibility.
- Logs (`#/logs`, `#/logs/YYYY-MM-DD`) is FreqUI's log viewer over the raw
  Operation Log rows of `/api/logs`: one monospace frame ending at the bottom of
  the window (a fixed frame on phones), oldest first and scrolled to the newest,
  failures orange and rows with an invalid field amber, each "component - stage"
  with its error code and duration. The newest 200 rows are read on every tick;
  載入更早 adds the 200 before the oldest loaded row (by `before_sequence`) and says
  when the first row is reached; an older page the server could not read is an
  error line, never the first row. A tick keeps the rows of the newest page it
  replaces, so the loaded rows grow with the new ones; only when more than a page
  of rows came in between (the new page no longer reaches the replaced page's
  `tail_sequence`) does it start over from the newest. The 交易日 filter is the route's
  date (執行原因 → on the home page presets it); the status filter counts only the
  loaded rows and never claims a period has none. The server's caveats are shown as
  sent: dropped rows (the writer's queue), the scan limit, hidden replay rows, nulled
  identifiers ("—", 欄位無效) and the details' allowlisted pairs or why they are not
  shown. It is the technical drill-down, including failed input preparation and
  session events, with the append-only source events' own stage names and codes.

## Freshness and outcome

The browser refreshes every 60 seconds and on manual request. The displayed
fetch time changes only after a successful response; each position and daily
evidence view retain source observation times. Fetch failure does not manufacture
a fresh timestamp. A selected historical date is retained across midnight;
an unmodified Today selection follows the new Taipei date.

A successful safety cleanup or final reconciliation alone cannot establish a
completed day. Failed input followed by zero position must show both facts.
A completed audited legacy trade may be flat without a completed daily run.
AI advice with no position effect is not substituted for the executed decision.
Broker reports recorded after midnight remain attached to their declared
trading date. A verified empty Simulation ledger is shown as NT$0 realized P&L,
while missing, ambiguous or incomplete fill/fee evidence remains unavailable.

## Architecture and data

React + Vite in frontend/ produces the three assets embedded by the existing Go
Dashboard binary. The fixed mode, Google owner-only authentication and GET-only
same-origin API remain enforced in Go. The five pages share one explicit
TypeScript/Go fixture contract; no browser-side financial ledger is maintained.

The Runtime and Operation Log stores have one owner, the Paper container
(workspace/plans/2026-10-27-storage-single-owner.md). The read model in
internal/dashboard runs there, in a child process of `serve` (`quant-cloud-runtime
read-api`) with its own 192 MiB soft memory limit, one CPU, oom_score_adj 1000 and
none of the container's secrets, and answers the same GET-only routes on the Unix
socket `<paper>/read-api/dashboard.sock`. The Dashboard container mounts only that
directory read-only and forwards `/api/*` to it unchanged (RemoteReadAPI); it never
mounts or opens a Runtime database. While Paper or its read API is down, data routes
answer dashboard_unavailable and /healthz reports `data_source=unavailable`; the
Dashboard itself stays up and retries on every request.

The release uses the exact image the Owner built and loaded on the host; nothing
is pulled (every create and run uses --pull never). A missing image stops the
runner with a path_missing journal reason until the next dashboard release. A never-started `aiql-dashboard-image-pin`
container keeps the image referenced so a Host image prune during a Paper release
cannot remove it while the Dashboard is down. There is no start limit
(StartLimitIntervalSec=0 in [Unit]); RestartSec=30s paces retries, so a hit limit
can never block the next release's restart. The Cloudflare Access file is read before the
container starts, so a failed read keeps its reason as the last journal line.

When the existing Development research-trials.sqlite3 file is available,
only that file is mounted read-only at /var/lib/aiql-research/ in the Dashboard
container, which adds the research view to the strategies response; the Paper
read API never reads Development research. Its summaries
are hash-checked, limited to the latest 200 records, and explicitly carry
authority_effect=none. There is no copy into Paper SQLite and no research
source access in Live mode. Missing or invalid research data leaves Paper
views available and reports the research gap.

Versioned strategy metadata comes from the deployed repository. Registration
paths inside YAML are not followed. Strategy phase comes from the matching
current state file, not the original candidate's initial phase.

## Verification

Use the repository-root commands documented in frontend/README.md:
node scripts/dashboard.mjs preview, check, build and probe. Push/PR CI runs the same
check against four synthetic browser scenarios and the scoped Go Dashboard API.
Checks stop on failure and do not use AWS or trading state. Production artifact
checks exclude preview data and code.

Dashboard release is the Owner's on the Paper host: build the image from a clean
checkout of a committed revision (docker buildx build --file
deploy/container/Dockerfile --target dashboard --load -t aiql-dashboard:local .,
then docker image inspect --format '{{.Id}}' aiql-dashboard:local), then run
sudo aiql-agent-paper release-dashboard <image ID>. It replaces only the
Dashboard's unit, runner and pointer, proves the Paper fingerprint unchanged and
restores the previous Dashboard on failure. It does not pause Paper or establish
a completed trading day.

After a release, node scripts/dashboard.mjs probe checks the public site the way
an anonymous visitor sees it, with GET requests and no cookie or credential: every
path, `/healthz` included, must answer with the Cloudflare Access sign-in, so
nothing reaches the origin unsigned. Health (`dashboard.health`) is read on the
host with `aiql-agent-paper status`, and the data with `dashboard-read`.
