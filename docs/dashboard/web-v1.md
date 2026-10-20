# AI Quant Lab Web Dashboard

The Owner's personal quantitative trading workspace is read-only. It helps
separate strategy results, execution failures, verified positions, and missing
data. Browser pages cannot place orders, change risk, select a trading strategy,
or activate Paper/Live.

## Shell, routes and display settings

The page is a FreqUI-style shell: top bar (brand, a persistent
"PAPER · SIMULATION" badge, refresh, logout, navigation) over a fixed 12-column
grid that is 6 columns under 980px and 1 column under 640px. The layout is not
draggable and has no control buttons.

Go serves the page only at `/`, so routes are URL hashes and only the active
route's page is mounted: `#/` (today), `#/day/YYYY-MM-DD`, `#/performance`,
`#/trades`, `#/strategies`, `#/logs`, `#/settings`. Unknown or malformed hashes
open home. Google OAuth returns to `/`, so a login always lands on home; open the
hash route again afterwards.

Settings are stored only in the browser (`localStorage`, every access guarded):
theme (dark by default, light, or follow the system) and display time zone
(Asia/Taipei by default, UTC, or the browser's). The theme is applied before the
first render because CSP forbids inline scripts. The time zone changes instants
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
and components that `src/charts/echarts.ts` registers (line, scatter, grid, tooltip
with its axis pointer, plain legend, inside and slider data zoom, mark area).

Every chart uses FreqUI's frame (`src/charts/options/frame.ts`): the time or date
axis on top, the value axis on the right with whole-number ticks and solid grid
lines, a crosshair with value labels, mouse-wheel zoom plus a slider underneath,
a legend at the top right and a grouped richText tooltip. The minute refresh and a
theme change keep the viewer's zoom; another date or range starts from the full view.

## Current pages

- Trading overview (`#/`, `#/day/<date>`) has FreqUI's trade-page layout
  (2026-10-20 Owner decision `workspace/decisions/2026-10-20-dashboard-frequi-layout.md`).
  The left 3 columns are 總覽: as tall as the right column, scrolling inside.
  Its top is four bold status lines, the first things on the page (2026-08-28
  decision 5): the day's run result and cause, the last reconciled position and
  its time, the day's net P&L with realized/fees/unrealized and the one-line P&L
  evidence, and the system state with its reasons and Host/Gate UNKNOWN. Below
  are tabs: 今日 (當日 for another date; default) with the decision (final
  execution, Selector choice, TX Regime whose confidence is labelled as not a
  win probability; AI advice, rationales and the frozen candidates under
  展開), the vertical stage timeline and four performance rows for the Paper
  period; 交易日 with the date picker and the recorded days (net P&L tags, the
  selected day teal, a click switches the page); 風險 with the system-level
  limits only (contracts, daily loss, EOD flat, broker connection); 覆盤 with
  the Paper day/night evidence and the daily review; 一般 with the mode,
  strategy version, contract, Paper period and data sources. The right 9
  columns are the price chart (viewport height − 56, at least 640px), 目前部位
  (250px; flat and UNKNOWN are one line each, never conflated), 交易明細 (300px:
  一般 | 停損 with the distance to the stop | 委託 [n], opening on the date's
  newest trade, else the open position) and 最近交易 (300px, the date's trades,
  five rows, "全部 →"). Recent trades are the selected date's: a cross-day list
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
  report. A date without marks shows one line instead of a chart.
- Performance presents evidenced net realized P&L, costs, realized-P&L drawdown,
  complete/partial trade counts and daily observation counts. Win rate,
  profit factor and average wins/losses use known fees. This is not account
  equity, account return, or an equity-based Sharpe ratio.
- Trades shows observed fields and missing fields without promoting partial
  records to complete trades. Exit price never falls back to entry price.
- Strategy research shows the deployed version's library definitions/current
  lifecycle state, Paper statistics, and the latest retained Development
  research summaries. Research product, sample, cost assumptions and point units
  are separate from Paper TWD results. No comparison grants trading eligibility.
- Logs (`#/logs`, still the `/history/operations` data) is the technical drill-down, including failed input preparation
  and session events. Daily selection acceptance, deterministic Regime audit and
  broker P&L observation are visible without renaming their append-only source
  events. Safety reconciliation is distinct from daily completion.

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

The Docker runner mounts Paper runtime/operation databases read-only. Operation
Log writers retain SQLite WAL/SHM files using PERSIST_WAL so a read-only mount
can query after the last writer closes. Checkpointing and append-only evidence
remain unchanged; the reader does not mark a changing database immutable.
Before the Dashboard starts, the runner performs one mode=ro schema probe inside
the writable Paper container so SQLite can establish the live Runtime WAL shared
memory sidecar. The Dashboard itself still receives only the read-only mount;
the probe does not migrate or write trading evidence. When the Paper container
is not running the probe is skipped with a journal line and the Dashboard still
starts: it opens the store lazily, retries every 15 seconds, answers data routes
with dashboard_unavailable and reports `data_source=unavailable` on /healthz
until the store opens (issue #102). If the Program/strategy configuration mounts
are unavailable, /healthz reports `configuration=unavailable`.

The release pulls the exact image as root. The unit keeps ProtectHome, so the
runner never pulls: a missing image stops it with a path_missing journal reason
until the next dashboard release. A never-started `aiql-dashboard-image-pin`
container keeps the image referenced so a Host image prune during a Paper release
cannot remove it while the Dashboard is down. There is no start limit
(StartLimitIntervalSec=0 in [Unit]); RestartSec=30s paces retries, so a hit limit
can never block the next release's restart. The OAuth secret is read before the
container starts, so a failed read keeps its reason as the last journal line.

When the existing Development research-trials.sqlite3 file is available,
only that file is mounted read-only at /var/lib/aiql-research/. Its summaries
are hash-checked, limited to the latest 200 records, and explicitly carry
authority_effect=none. There is no copy into Paper SQLite and no research
source access in Live mode. Missing or invalid research data leaves Paper
views available and reports the research gap.

Versioned strategy metadata comes from the deployed repository. Registration
paths inside YAML are not followed. Strategy phase comes from the matching
current state file, not the original candidate's initial phase.

## Verification

Use the three repository-root commands documented in frontend/README.md:
node scripts/dashboard.mjs preview, check, and release. Push/PR CI runs the same
check against four synthetic browser scenarios and the scoped Go Dashboard API.
Checks stop on failure and do not use AWS or trading state. Production artifact
checks exclude preview data and code.

Dashboard release builds the selected source, transfers its exact digest to the
existing Dashboard-only deployer, and checks its terminal result and unchanged
Paper fingerprint. It does not pause Paper or establish a completed trading day.

After a release, node scripts/dashboard.mjs probe checks the public site the way
an anonymous visitor sees it, with GET requests and no cookie or credential. It
requires `/healthz` to be ok, paper, read-only, `data_source=available` and
`configuration=available`; the served dashboard.js and dashboard.css to equal
this checkout's internal/dashboard/web; the contract CSP on every response; `/`
to redirect to Google sign-in; and `/api/*` to answer 401. It cannot see the
signed-in pages' data.
