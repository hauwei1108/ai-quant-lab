# AI Quant Lab Web Dashboard v1

## Purpose

The Dashboard answers the daily operator's first questions in a few seconds:

1. Did Paper or Live run today?
2. Is there a verified current position?
3. What P&L is actually evidenced?
4. Which trading stage is complete or missing?
5. What were the recent trades?
6. Is there a warning that needs attention?

This is a read-only observation surface, not an AWS admin console and not a
trading control panel. Paper and Live are separate processes with a fixed mode,
separate SQLite paths, separate Google OAuth callback URLs, and separate pages.
The browser cannot switch a process from Paper to Live.

## Design direction

Use a calm quantitative workspace: restrained typography, high information
density, short labels, dark-mode support, and no decorative AI glow, gradients,
or animated trading theatrics. Status is always written as text; color only
supports the text. A Paper page carries a persistent `Simulation` label.

The first viewport is a compact operational summary. Detail is progressively
revealed below it: the canonical stage timeline, then performance and recent
trades. System health is a small summary and does not dominate the page.

## Information architecture

### Header

- Fixed environment label: `PAPER` or `LIVE`.
- `Simulation` label on Paper; `Live read-only` on Live.
- Trading-date picker.
- Last-updated timestamp.
- Manual refresh button.
- Google owner-only logout link.

### First viewport

Four small summaries are shown in this order:

1. Today status: cash, long, short, holding, completed, or `UNKNOWN`.
2. Current position: verified quantity and direction, or `UNKNOWN`.
3. Today P&L: only a reliable value; otherwise `UNKNOWN`.
4. System: `Normal`, `Warning`, or `UNKNOWN`.

### Detail sections

- Agent decision: action, strategy identity, timestamp, source, and the
  white-language rationale when the read model exposes it.
- Position detail: product, contract, direction, entry, mark, unrealized P&L,
  stop, and verification. A cash day keeps this compact.
- Today timeline: Decision → Gap Check → Risk → Order → Fill → Exit → EOD →
  Reconcile. Internal Runtime events are not shown as the homepage's primary
  list.
- Performance: scalar P&L values currently available from the read model;
  missing equity curve, win rate, and drawdown remain visibly unavailable.
- Recent trades: a desktop table that becomes a horizontally contained table on
  narrow screens; no trade control actions are offered.

## Current HTTP contract mapping

The page uses the existing GET-only Handler and never sends a mode override:

| Page need | Existing endpoint | Contract treatment |
| --- | --- | --- |
| Today status / decision / position / system | `/today` | Read `status`, `decision`, `position`, `system_status`, and `unknown_fields`. |
| Position detail | `/position` | Render nullable prices and stop as `UNKNOWN`, never zero. |
| Today and cumulative P&L | `/pnl` | Render only non-null, evidenced TWD values. |
| Stage progress | `/timeline` | Render expected, missing, and observed stages. |
| Recent trades | `/trades?limit=20` | Render observed trades and the reliable `total_trades`; nullable values stay `UNKNOWN`. |

The existing `internal/dashboard` Reader opens SQLite read-only and keeps Paper
and Live mode fixed at construction. The UI does not re-compute positions,
P&L, risk, or strategy results.

## Frontend implementation

The web client is a React 19 + Vite bundle in `frontend/`. It is intentionally
not a second public service: Vite produces `index.html`, `dashboard.js`, and
`dashboard.css` into `internal/dashboard/web/`, and the existing Go process
embeds and serves those files. The release Docker build runs the pinned Node
stage before compiling the Go binary. This keeps one public domain and one
same-origin `/api` surface while allowing the client to use reusable components,
Tabs, responsive tables, and SVG charts.

The browser workspace keeps root navigation/state, page implementations, page
data lifecycles, and the trade dialog in separate internal modules. The
versioned fixture at frontend/contract/dashboard-read-model-v1.json is
verified by both Go and TypeScript checks, protecting nullable / partial /
UNKNOWN semantics from contract drift. The Vite artifact verifier also ensures
the exact files embedded and served by Go remain index.html, dashboard.js, and
dashboard.css.

The first historical read-model extension is available to future tabs without
changing the current single-page UI:

| Future view | Endpoint | Evidence semantics |
| --- | --- | --- |
| Date bounds | `/api/history/bounds` | Lists only observed dates; it does not infer market-open days. |
| Performance | `/api/history/performance` | Inclusive named/custom ranges; verified round trips only contribute to statistics. |
| Trades | `/api/history/trades` | Paged round-trip rows, including partial observations; `total_records` is nullable when the range has no evidence. |
| Strategies | `/api/history/strategies` | Counts known strategy decisions and aggregates verified outcomes; unknown strategy identity is reported separately. |
| Operations | `/api/history/operations` | Technical timeline drill-down with human status text; raw error codes stay here. |
| Daily drill-down | `/api/history/day?trading_date=...` | Composes the existing Today, Position, P&L, Timeline, and System views for any selected date. |

Historical responses expose `data_status` (`complete`, `partial`, or `empty`), a
plain-language `data_message`, `missing_dates`, and nullable fields. A missing
date is never rendered as a zero-value day. `realized_drawdown_twd` is the
drawdown of the evidenced realized-P&L line only; there is no formal account
equity, cash, return percentage, Sharpe, or account-drawdown contract yet.
`current_unrealized_pnl_twd` is only populated for the current date when a
verified current-position mark exists.

## Known data gaps

The current read model intentionally does not invent these values:

- Formal account-equity time-series for `1W`, `1M`, `3M`, and `ALL`; the
  historical API now exposes an explicitly named realized-P&L line instead.
- Formal account-equity maximum drawdown; the historical API provides win rate
  and realized-P&L drawdown only when complete trades exist.
- Reliable initial capital, account equity, cash balance, or percentage return.
- Strategy identity on every observed trade when the source event does not have
  it.
- Stop price when no reliable evidence exists.

The first page shows these as `UNKNOWN` or `Unavailable`. A future performance
extension must be a read-only, mode-separated contract backed by append-only
Evidence; it must not be inferred by the browser.

## Reference patterns adopted

- FreqUI's overview of bot status, current trades, balance, and responsive light
  and dark presentation informed the first viewport and cash/holding states:
  <https://docs.freqtrade.io/en/latest/freq-ui/>.
- QuantConnect's live results organization informed separating equity/P&L,
  holdings, orders, logs, and errors while keeping an updating page independent
  of the running algorithm:
  <https://www.quantconnect.com/docs/v2/cloud-platform/live-trading/results>.
- TradingView's placement of positions and orders alongside market information
  informed keeping position context close to the trading timeline, without
  adding any order controls:
  <https://www.tradingview.com/support/solutions/43000763362-positions-and-orders/>.
- Grafana's status history, state timeline, time-series, and drill-down ideas
  informed the secondary system status and timeline treatment, not the overall
  page structure:
  <https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/>.

## Security and deployment

- Google OAuth allows exactly one configured owner email and requires a verified
  account. OAuth client secrets stay in the deployment secret store.
- `/healthz` is the only unauthenticated route. Data and page routes require a
  session; all data routes are GET-only.
- The server has a fixed mode and read-only Reader. No Buy, Sell, Flatten,
  strategy switch, risk change, Live activation, or Runtime control route is
  present.
- The same binary can run twice, once with Paper paths and once with Live paths.
  Actual public HTTPS endpoints, Google OAuth client registrations, and the
  owner email are deployment configuration, not source code.

The server command is `aiql-dashboard`. Each process requires:

- `AIQL_DASHBOARD_MODE=paper` or `live`.
- `AIQL_DASHBOARD_RUNTIME_DB` and `AIQL_DASHBOARD_OPERATION_LOG_DB` pointing to
  that environment's existing SQLite files.
- `AIQL_DASHBOARD_PUBLIC_URL` and `AIQL_DASHBOARD_LISTEN`.
- `AIQL_DASHBOARD_GOOGLE_CLIENT_ID`,
  `AIQL_DASHBOARD_GOOGLE_CLIENT_SECRET`, and
  `AIQL_DASHBOARD_ALLOWED_EMAIL`.

The Google client secret is injected only from the deployment secret store. A
public HTTPS reverse proxy, DNS names, and the two Google OAuth callback URLs
are still deployment prerequisites; this code change does not open an EC2
inbound port or activate a public service.
