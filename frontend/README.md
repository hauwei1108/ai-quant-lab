# Dashboard development

Run from the repository root:

~~~text
npm ci --ignore-scripts --prefix frontend
node frontend/node_modules/@playwright/test/cli.js install --only-shell chromium

node scripts/dashboard.mjs preview
node scripts/dashboard.mjs check
node scripts/dashboard.mjs probe
node scripts/dashboard.mjs screenshot <out-dir> [scenario | --replay <dir>]
~~~

Install dependencies/browser once per version. Preview starts at http://127.0.0.1:4173 and serves synthetic data only. It never connects to a database, Cloudflare Access or Broker. The banner and fixed date (2026-08-26) identify the preview. Hot reload reflects local UI edits.

The fixture (`frontend/preview/`) is seven weeks of Paper history from 2026-07-06, answered per date and range the way `internal/dashboard/history.go` projects it: weekends and the 2026-07-10 typhoon closure are empty, missing dates; day, night and multi-day trades with wins, losses and stop-outs; a partial-evidence day, a day without P&L evidence, a failed run and a Risk refusal; 60-second marks over day and night sessions while a position is held (with missed polls). The scenarios incomplete, cash, completed trade, loss, holding the multi-day position and read failure change only the preview date itself. Four more show missing evidence: unknown-day (the model ledger starts on 2026-07-08, so 07-06 and 07-07 are pre-ledger days; 2026-08-12 never closed, so the performance is partial from that day on; 2026-08-25 kept no 60-second marks), degraded (holding with a pending close: the mark withheld on the day and on the positions route, equity gaps with a stale end since the last account snapshot, a failed open and alerts in the status, and every kind of Operation Log row), stopped (every data route answers 503 `dashboard_unavailable` and the status is the store-unavailable fallback) and stopped-cache (the same, with the command log still in the cache). The production bundle reads the real clock, so under `vite preview` open `#/day/2026-08-26` to see the fixture's date.

Screenshot starts the fixture preview on port 4176 and saves a full-page PNG of every navbar page and Settings at 1440×900 and 390×844 into `<out-dir>` (optionally under one preview scenario, e.g. `holding`). A page that throws, logs a console error or has a request fail is reported and the command exits nonzero. With `--replay <dir>` the preview serves the Paper host's own read API answers saved in `<dir>` (one file per route, read with the host command `dashboard-read`; workspace/decisions/2026-10-29-agent-dashboard-read.md) instead of the fixture; each answer passes the page's contract check first and a route without a file reads as failed. After a UI change, look at the screenshots of the pages it touches before asking the Owner to look, and attach them to the PR conversation.

Check uses the same command locally and in push/PR CI: delivery-command regression, TypeScript, contract validation, production build and artifact verification (size budget, ECharts license notice, no fixture content), a byte comparison with the checked-in `internal/dashboard/web`, real Chromium UI interactions (including the production bundle under the production CSP), scoped Dashboard Go tests. Any nonzero step stops the command. Generated files stay in a temporary directory and are removed; a check never rewrites the checked-in Go web assets. If it reports drift, run `node scripts/dashboard.mjs build` and commit the result. Tests use ports 4174 (dev server) and 4175 (production build under the real CSP, `vite preview --mode fixture`) so the manual preview can stay open.

Release runs on the Paper host and is the Owner's: build the Dashboard image from a clean checkout of a committed, pushed revision (`docker buildx build --file deploy/container/Dockerfile --target dashboard --load -t aiql-dashboard:local .`, then `docker image inspect --format '{{.Id}}' aiql-dashboard:local`), then run `sudo aiql-agent-paper release-dashboard <image ID>`. It replaces only the Dashboard's own unit, runner and pointer, proves the Paper state unchanged and restores the previous Dashboard on failure (`docs/operations/paper-host.md`).

Probe verifies the public site without signing in (GET only, no credentials): health with `data_source` and `configuration`, the served build against this checkout's `internal/dashboard/web`, the contract CSP, and the sign-in wall on `/` and `/api/*`. Run it from the released commit; behind an HTTPS proxy it re-runs itself with `NODE_USE_ENV_PROXY=1`.

Paper/Live/Risk/Broker paths are not part of the Dashboard check or release.

React pages live under src/workspace/pages/. The Go server still owns the Cloudflare Access check, the read API forwarding and mode isolation. Preview modules are Vite serve-only plugins; production artifact checks reject leaked fixture content.
