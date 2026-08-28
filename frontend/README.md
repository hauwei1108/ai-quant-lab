# AI Quant Lab Dashboard frontend

This is the React + Vite source for the read-only Dashboard. It is deliberately
kept as a browser-only bundle: the Go Dashboard server remains responsible for
Google OAuth, fixed Paper/Live mode, `/api` routing, and SQLite reads.

The contract fixture in `contract/` is synthetic interface data only. It is
not Runtime Evidence, an account export, or a second trading truth.

```text
npm ci
npm run contract
npm run typecheck
npm run build
npm run verify:artifact
```

`npm run build` writes the three files embedded by `internal/dashboard`:
`internal/dashboard/web/index.html`, `dashboard.js`, and `dashboard.css`.
The Docker release build runs the same command in a pinned Node stage before
compiling the Go binary. No frontend code can call a trading or Runtime control
route; the browser only issues GET requests to the read-only Dashboard API.

Page modules live under `src/workspace/pages/`; shared fetch lifecycles live in
`src/workspace/use-dashboard-data.ts`. The React app does not own Paper/Live
selection; the Go server injects the fixed mode into the page.
