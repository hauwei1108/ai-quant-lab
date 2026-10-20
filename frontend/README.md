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

Install dependencies/browser once per version. Preview starts at http://127.0.0.1:4173 and uses the existing synthetic contract fixture with incomplete, cash, completed-trade, loss, holding-position and read-failure scenarios. It never connects to AWS, a database, OAuth or Broker. The banner and fixed date identify the preview. Hot reload reflects local UI edits.

Check uses the same command locally and in push/PR CI: delivery-command regression, TypeScript, contract validation, production build and artifact verification (size budget, ECharts license notice, no fixture content), a byte comparison with the checked-in `internal/dashboard/web`, real Chromium UI interactions (including the production bundle under the production CSP), scoped Dashboard Go tests. Any nonzero step stops the command. Generated files stay in a temporary directory and are removed; a check never rewrites the checked-in Go web assets. If it reports drift, run `node scripts/dashboard.mjs build` and commit the result. Tests use ports 4174 (dev server) and 4175 (production build under the real CSP, `vite preview --mode fixture`) so the manual preview can stay open.

Release publishes a committed, pushed revision. With no explicit ref, uncommitted Dashboard changes are rejected. Use release --ref <branch-or-tag> to select a committed version explicitly. The command invokes the Dashboard-only workflow, waits for its exact run, and reports the observed image, source commit and Paper-preservation result. The workflow runs check, reuses the component image builder, passes its immutable digest directly to the existing Dashboard deployer, and verifies the final SSM result. A failed check cannot reach AWS build/deployment. No manual digest transfer is needed. If result observation is interrupted, use node scripts/dashboard.mjs release --resume <run-id>; it reads the same run and cannot rebuild or redeploy.

Probe verifies the live site after a release without signing in (GET only, no credentials): health with `data_source` and `configuration`, the served build against this checkout's `internal/dashboard/web`, the contract CSP, and the sign-in wall on `/` and `/api/*`. Run it from the released commit; behind an HTTPS proxy it re-runs itself with `NODE_USE_ENV_PROXY=1`.

Build and deployment remain separate reusable workflows. Direct component build/deploy remains available for an already reviewed artifact or recovery; ordinary Dashboard work uses the single delivery command. Paper/Live/Risk/Broker paths are not part of the Dashboard check or release.

React pages live under src/workspace/pages/. The Go server still owns OAuth, read-only SQLite access and mode isolation. Preview modules are Vite serve-only plugins; production artifact checks reject leaked fixture content.
