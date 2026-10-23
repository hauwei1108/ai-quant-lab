# Dashboard development

Run from the repository root:

~~~text
npm ci --ignore-scripts --prefix frontend
node frontend/node_modules/@playwright/test/cli.js install --only-shell chromium

node scripts/dashboard.mjs preview
node scripts/dashboard.mjs check
node scripts/dashboard.mjs release
node scripts/dashboard.mjs probe
~~~

Install dependencies/browser once per version. Preview starts at http://127.0.0.1:4173 and serves synthetic data only. It never connects to AWS, a database, OAuth or Broker. The banner and fixed date (2026-08-26) identify the preview. Hot reload reflects local UI edits.

The fixture (`frontend/preview/`) is seven weeks of Paper history from 2026-07-06, answered per date and range the way `internal/dashboard/history.go` projects it: weekends and the 2026-07-10 typhoon closure are empty, missing dates; day, night and multi-day trades with wins, losses and stop-outs; a partial-evidence day, a day without P&L evidence, a failed run and a Risk refusal; 60-second marks over day and night sessions while a position is held (with missed polls). The scenarios incomplete, cash, completed trade, loss, holding the multi-day position and read failure change only the preview date itself. Four more show missing evidence: unknown-day (the model ledger starts on 2026-07-08, so 07-06 and 07-07 are pre-ledger days; 2026-08-12 never closed, so the performance is partial from that day on; 2026-08-25 kept no 60-second marks), degraded (holding with a pending close: the mark withheld on the day and on the positions route, equity gaps with a stale end since the last account snapshot, a failed open and alerts in the status, and every kind of Operation Log row), stopped (every data route answers 503 `dashboard_unavailable` and the status is the store-unavailable fallback) and stopped-cache (the same, with the command log still in the cache). The production bundle reads the real clock, so under `vite preview` open `#/day/2026-08-26` to see the fixture's date.

Check uses the same command locally and in push/PR CI: delivery-command regression, TypeScript, contract validation, production build and artifact verification (size budget, ECharts license notice, no fixture content), a byte comparison with the checked-in `internal/dashboard/web`, real Chromium UI interactions (including the production bundle under the production CSP), scoped Dashboard Go tests. Any nonzero step stops the command. Generated files stay in a temporary directory and are removed; a check never rewrites the checked-in Go web assets. If it reports drift, run `node scripts/dashboard.mjs build` and commit the result. Tests use ports 4174 (dev server) and 4175 (production build under the real CSP, `vite preview --mode fixture`) so the manual preview can stay open.

Release publishes a committed, pushed revision. With no explicit ref, uncommitted Dashboard changes are rejected. Use release --ref <branch-or-tag> to select a committed version explicitly. The command invokes the Dashboard-only workflow, waits for its exact run, and reports the observed image, source commit and Paper-preservation result. The workflow runs check, reuses the component image builder, passes its immutable digest directly to the existing Dashboard deployer, and verifies the final SSM result. A failed check cannot reach AWS build/deployment. No manual digest transfer is needed. If result observation is interrupted, use node scripts/dashboard.mjs release --resume <run-id>; it reads the same run and cannot rebuild or redeploy.

Probe verifies the live site after a release without signing in (GET only, no credentials): health with `data_source` and `configuration`, the served build against this checkout's `internal/dashboard/web`, the contract CSP, and the sign-in wall on `/` and `/api/*`. Run it from the released commit; behind an HTTPS proxy it re-runs itself with `NODE_USE_ENV_PROXY=1`.

Build and deployment remain separate reusable workflows. Direct component build/deploy remains available for an already reviewed artifact or recovery; ordinary Dashboard work uses the single delivery command. Paper/Live/Risk/Broker paths are not part of the Dashboard check or release.

React pages live under src/workspace/pages/. The Go server still owns OAuth, read-only SQLite access and mode isolation. Preview modules are Vite serve-only plugins; production artifact checks reject leaked fixture content.
